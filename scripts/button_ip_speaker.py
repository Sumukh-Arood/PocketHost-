#!/usr/bin/env python3
"""Physical Volume Button Sequence Listener & TTS IP Announcer for PocketHost (Termux + Termux:API).

Detects Volume Up -> Volume Down -> Volume Up within 4 seconds, watches an IPC trigger file
from the Flask Admin Dashboard ("Speak IP Now"), and speaks all active Wi-Fi, USB-C OTG
Ethernet, Bluetooth PAN addresses, and Cloudflare Tunnel state via `termux-tts-speak`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import deque
from pathlib import Path
from typing import Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.netinfo import check_cloudflared_status, format_tts_announcement, get_network_interfaces  # noqa: E402


class SequenceDetector:
    """Sliding-window detector for physical button direction sequences."""

    def __init__(
        self,
        target: tuple[str, ...] = ("UP", "DOWN", "UP"),
        window_seconds: float = 4.0,
    ) -> None:
        self.target = target
        self.window_seconds = window_seconds
        self._events: deque[tuple[str, float]] = deque(maxlen=max(len(target) * 2, 8))

    def reset(self) -> None:
        self._events.clear()

    def feed(self, direction: str, timestamp: float | None = None) -> bool:
        """Record a button press (`UP` or `DOWN`) and return True if target sequence matched."""
        norm = direction.strip().upper()
        if norm not in ("UP", "DOWN"):
            return False

        now = time.monotonic() if timestamp is None else float(timestamp)
        self._events.append((norm, now))

        while self._events and (now - self._events[0][1]) > self.window_seconds:
            self._events.popleft()

        n = len(self.target)
        if len(self._events) < n:
            return False

        tail = list(self._events)[-n:]
        if tuple(ev[0] for ev in tail) == self.target and (tail[-1][1] - tail[0][1]) <= self.window_seconds:
            self.reset()
            return True
        return False


def get_termux_volumes() -> dict[str, tuple[int, int]]:
    """Query `termux-volume` and return `{stream_name: (volume, max_volume)}`."""
    try:
        proc = subprocess.run(["termux-volume"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        data = json.loads(proc.stdout)
        volumes: dict[str, tuple[int, int]] = {}
        for entry in data:
            stream = str(entry.get("stream", "")).lower()
            vol = int(entry.get("volume", 0))
            max_vol = int(entry.get("max_volume", 15))
            if stream:
                volumes[stream] = (vol, max_vol)
        return volumes
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def set_audible_tts_volume(target_ratio: float = 0.70, dry_run: bool = False) -> None:
    """Ensure Android media/TTS stream is audible (~70%) before speaking."""
    volumes = get_termux_volumes()
    music_info = volumes.get("music")
    level = 10
    if music_info:
        _, max_vol = music_info
        level = max(1, min(max_vol, round(max_vol * target_ratio)))

    cmd = ["termux-volume", "music", str(level)]
    if dry_run:
        print(f"[DRY-RUN] {' '.join(cmd)}")
        return
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def build_announcement(port: int = 8080, node_name: str = "PocketHost") -> str:
    """Collect active network interfaces & tunnel status and build spoken announcement."""
    interfaces = get_network_interfaces()
    tunnel = check_cloudflared_status(base_dir=PROJECT_ROOT)
    return format_tts_announcement(
        interfaces=interfaces,
        port=port,
        tunnel_connected=bool(tunnel["connected"]),
        node_name=node_name,
    )


def pick_tts_engine() -> str | None:
    """Choose explicit PH_TTS_ENGINE if set, else pick default or offline-ready Android engine."""
    override = os.environ.get("PH_TTS_ENGINE", "").strip()
    if override:
        return override
    try:
        proc = subprocess.run(["termux-tts-engines"], capture_output=True, text=True, timeout=4, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            engines = json.loads(proc.stdout)
            names = [str(e.get("name", "")) for e in engines if e.get("name")]
            for entry in engines:
                if entry.get("default") and entry.get("name"):
                    return str(entry["name"])
            if "com.samsung.SMT" in names:
                return "com.samsung.SMT"
            if names:
                return names[0]
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def speak_ip_announcement(port: int = 8080, node_name: str = "PocketHost", dry_run: bool = False) -> str:
    """Ensure volume is audible and speak all PocketHost Admin URLs via `termux-tts-speak`."""
    message = build_announcement(port=port, node_name=node_name)
    set_audible_tts_volume(target_ratio=0.70, dry_run=dry_run)

    cmd = ["termux-tts-speak", "-r", "0.9"]
    if not dry_run:
        engine = pick_tts_engine()
        if engine:
            cmd.extend(["-e", engine])
    cmd.append(message)

    if dry_run:
        print(f"[DRY-RUN] {' '.join(cmd)}")
        return message

    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Warning: termux-tts-speak failed ({exc}). Message: {message}", file=sys.stderr)
    return message


def detect_volume_changes(
    previous: dict[str, tuple[int, int]],
    current: dict[str, tuple[int, int]],
    streams: Iterable[str] = ("music", "ring", "notification", "system"),
) -> list[str]:
    """Compare consecutive `termux-volume` snapshots and return `UP`/`DOWN` events."""
    events: list[str] = []
    for stream in streams:
        if stream in previous and stream in current:
            prev_val = previous[stream][0]
            curr_val = current[stream][0]
            if curr_val > prev_val:
                events.append("UP")
                break
            if curr_val < prev_val:
                events.append("DOWN")
                break
    return events


def run_daemon(
    port: int = 8080,
    node_name: str = "PocketHost",
    boot_delay: float = 0.0,
    trigger_file: Path | None = None,
    poll_interval: float = 0.35,
    dry_run: bool = False,
) -> None:
    """Run continuous listener for physical volume sequence, boot announcement, and web trigger."""
    detector = SequenceDetector(target=("UP", "DOWN", "UP"), window_seconds=4.0)
    prev_volumes = get_termux_volumes()
    start_time = time.monotonic()
    boot_announced = boot_delay <= 0

    print(
        f"PocketHost IP speaker daemon started (port={port}, boot_delay={boot_delay}s, "
        f"trigger_file={trigger_file})"
    )

    while True:
        now = time.monotonic()

        if not boot_announced and (now - start_time) >= boot_delay:
            boot_announced = True
            speak_ip_announcement(port=port, node_name=node_name, dry_run=dry_run)
            prev_volumes = get_termux_volumes()
            detector.reset()

        if trigger_file is not None and trigger_file.exists():
            try:
                trigger_file.unlink(missing_ok=True)
            except OSError:
                pass
            speak_ip_announcement(port=port, node_name=node_name, dry_run=dry_run)
            prev_volumes = get_termux_volumes()
            detector.reset()

        curr_volumes = get_termux_volumes()
        if curr_volumes:
            if prev_volumes:
                for direction in detect_volume_changes(prev_volumes, curr_volumes):
                    if detector.feed(direction, timestamp=now):
                        print("Volume Up -> Down -> Up sequence detected; announcing IP...")
                        speak_ip_announcement(port=port, node_name=node_name, dry_run=dry_run)
                        curr_volumes = get_termux_volumes()
                        detector.reset()
                        break
            prev_volumes = curr_volumes

        time.sleep(poll_interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="PocketHost Physical Volume Button & TTS IP Speaker")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PH_PORT", "8080")))
    parser.add_argument("--node-name", default=os.environ.get("PH_NODE_NAME", "PocketHost"))
    parser.add_argument("--speak-now", action="store_true", help="Speak current IP announcement and exit")
    parser.add_argument(
        "--boot-delay",
        type=float,
        default=0.0,
        help="Speak once automatically after N seconds (e.g. 45 after boot)",
    )
    parser.add_argument(
        "--trigger-file",
        default=os.environ.get("PH_SPEAK_TRIGGER_FILE", "/opt/pockethost/run/speak_ip.trigger"),
        help="Optional IPC trigger file watched for remote Admin Panel button clicks",
    )
    parser.add_argument("--poll-interval", type=float, default=0.35, help="Volume polling interval in seconds")
    parser.add_argument("--dry-run", action="store_true", help="Print TTS command without calling Termux:API")
    args = parser.parse_args()

    if args.speak_now:
        msg = speak_ip_announcement(port=args.port, node_name=args.node_name, dry_run=args.dry_run)
        print(msg)
        return 0

    trigger = Path(args.trigger_file) if args.trigger_file else None
    try:
        run_daemon(
            port=args.port,
            node_name=args.node_name,
            boot_delay=args.boot_delay,
            trigger_file=trigger,
            poll_interval=args.poll_interval,
            dry_run=args.dry_run,
        )
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
