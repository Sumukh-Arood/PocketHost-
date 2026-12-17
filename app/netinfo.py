"""Network interface discovery, system health metrics, and TTS formatting for PocketHost."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover - optional fallback for minimal Termux Python
    psutil = None

WIFI_PREFIXES = ("wlan", "wlp")
ETHERNET_PREFIXES = ("eth", "usb", "rndis", "enx", "enp")
BLUETOOTH_PREFIXES = ("bt-pan", "bnep")
IGNORED_PREFIXES = ("lo", "dummy", "tun", "tap", "rmnet", "ccmni", "veth", "docker")


@dataclass(frozen=True)
class NetworkInterface:
    """Represents a discovered local network interface with IPv4 addresses."""

    name: str
    category: str  # "wifi" | "ethernet" | "bluetooth" | "other"
    label: str
    ipv4_addresses: list[str]


def classify_interface(name: str) -> tuple[str, str] | None:
    """Return `(category, display_label)` for an interface name, or None if ignored."""
    lowered = name.strip().lower()
    if not lowered or any(lowered.startswith(prefix) for prefix in IGNORED_PREFIXES):
        return None
    if any(lowered.startswith(prefix) for prefix in WIFI_PREFIXES):
        return ("wifi", f"Wi-Fi ({name})")
    if any(lowered.startswith(prefix) for prefix in ETHERNET_PREFIXES):
        return ("ethernet", f"Ethernet ({name})")
    if any(lowered.startswith(prefix) for prefix in BLUETOOTH_PREFIXES):
        return ("bluetooth", f"Bluetooth ({name})")
    return ("other", f"Interface ({name})")


def parse_ip_addr_output(output: str) -> dict[str, list[str]]:
    """Parse `ip -4 -o addr show` or multi-line `ip addr show` output into `{iface: [ips]}`."""
    result: dict[str, list[str]] = {}
    current_iface: str | None = None

    oneline_re = re.compile(r"^\d+:\s+([^\s:@]+)(?:@[^\s:]+)?\s+inet\s+(\d+\.\d+\.\d+\.\d+)/\d+")
    header_re = re.compile(r"^\d+:\s+([^\s:@]+)(?:@[^\s:]+)?:")
    inet_re = re.compile(r"^\s*inet\s+(\d+\.\d+\.\d+\.\d+)/\d+")

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_one = oneline_re.match(line)
        if m_one:
            iface, ip = m_one.group(1), m_one.group(2)
            _append_unique_ip(result, iface, ip)
            current_iface = iface
            continue

        m_hdr = header_re.match(line)
        if m_hdr:
            current_iface = m_hdr.group(1)
            continue

        m_inet = inet_re.match(raw_line)
        if m_inet and current_iface:
            _append_unique_ip(result, current_iface, m_inet.group(1))

    return result


def parse_ifconfig_output(output: str) -> dict[str, list[str]]:
    """Fallback parser for `ifconfig` output into `{iface: [ips]}`."""
    result: dict[str, list[str]] = {}
    current_iface: str | None = None

    hdr_re = re.compile(r"^([A-Za-z0-9_.-]+)(?::\s+|\s+Link\b)")
    inet_re = re.compile(r"\binet(?:\s+addr:|\s+)(\d+\.\d+\.\d+\.\d+)\b")

    for raw_line in output.splitlines():
        if raw_line and not raw_line[0].isspace():
            m_hdr = hdr_re.match(raw_line)
            if m_hdr:
                current_iface = m_hdr.group(1)
        if current_iface:
            m_inet = inet_re.search(raw_line)
            if m_inet:
                _append_unique_ip(result, current_iface, m_inet.group(1))

    return result


def _append_unique_ip(mapping: dict[str, list[str]], iface: str, ip: str) -> None:
    if ip.startswith("127.") or ip == "0.0.0.0":
        return
    ips = mapping.setdefault(iface, [])
    if ip not in ips:
        ips.append(ip)


def collect_raw_interfaces() -> dict[str, list[str]]:
    """Collect IPv4 addresses by interface from `ip` or `ifconfig`."""
    for cmd in (["ip", "-4", "-o", "addr", "show"], ["ip", "-4", "addr", "show"]):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = parse_ip_addr_output(proc.stdout)
                if parsed:
                    return parsed
        except (OSError, subprocess.SubprocessError):
            continue

    try:
        proc = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=3, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            parsed = parse_ifconfig_output(proc.stdout)
            if parsed:
                return parsed
    except (OSError, subprocess.SubprocessError):
        pass

    if psutil is not None:
        try:
            import socket

            addrs = psutil.net_if_addrs()
            collected: dict[str, list[str]] = {}
            for iface, addr_list in addrs.items():
                for addr in addr_list:
                    if addr.family == socket.AF_INET and addr.address:
                        _append_unique_ip(collected, iface, addr.address)
            return collected
        except Exception:
            pass

    return {}


def get_network_interfaces(raw_map: dict[str, list[str]] | None = None) -> list[NetworkInterface]:
    """Return prioritized NetworkInterface entries (`wifi`, `ethernet`, `bluetooth`, `other`)."""
    source = raw_map if raw_map is not None else collect_raw_interfaces()
    priority = {"wifi": 0, "ethernet": 1, "bluetooth": 2, "other": 3}
    items: list[NetworkInterface] = []

    for iface, ips in source.items():
        if not ips:
            continue
        classified = classify_interface(iface)
        if classified is None:
            continue
        category, label = classified
        items.append(
            NetworkInterface(
                name=iface,
                category=category,
                label=label,
                ipv4_addresses=list(ips),
            )
        )

    items.sort(key=lambda item: (priority.get(item.category, 99), item.name))
    return items


def _extract_quick_tunnel_url(log_path: Path) -> str | None:
    """Extract the most recent `https://*.trycloudflare.com` URL from cloudflared logs."""
    if not log_path.is_file():
        return None
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    matches = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", content, flags=re.IGNORECASE)
    return matches[-1] if matches else None


def check_cloudflared_status(base_dir: str | Path = "/opt/pockethost") -> dict[str, Any]:
    """Check whether `cloudflared` is running and surface active tunnel mode / public URL."""
    running = False
    pids: list[int] = []
    mode = "off"

    if psutil is not None:
        try:
            for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                name = (proc.info.get("name") or "").strip().lower()
                cmdline_parts = proc.info.get("cmdline") or []
                exe_base = os.path.basename(cmdline_parts[0]).lower() if cmdline_parts else ""
                if name == "cloudflared" or exe_base == "cloudflared":
                    running = True
                    if proc.info.get("pid"):
                        pids.append(int(proc.info["pid"]))
                    cmd_str = " ".join(cmdline_parts)
                    if "--token" in cmd_str:
                        mode = "named"
                    elif "--url" in cmd_str:
                        mode = "quick"
        except Exception:
            pass
    else:
        try:
            proc = subprocess.run(["pgrep", "-x", "cloudflared"], capture_output=True, text=True, timeout=2, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                running = True
                pids = [int(p) for p in proc.stdout.split() if p.isdigit()]
        except (OSError, subprocess.SubprocessError):
            pass

    base_path = Path(base_dir)
    env_public_url = os.environ.get("PH_PUBLIC_URL", "").strip()
    env_mode = os.environ.get("PH_TUNNEL_MODE", "").strip().lower()
    env_token = os.environ.get("PH_CLOUDFLARED_TOKEN", "").strip()
    env_file = base_path / ".env"
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("PH_PUBLIC_URL="):
                    env_public_url = line.split("=", 1)[1].strip()
                elif line.startswith("PH_TUNNEL_MODE="):
                    env_mode = line.split("=", 1)[1].strip().lower()
                elif line.startswith("PH_CLOUDFLARED_TOKEN="):
                    env_token = line.split("=", 1)[1].strip()
        except OSError:
            pass

    if not running and mode == "off":
        mode = "named" if env_token else (env_mode or "off")

    public_url = env_public_url or None
    if running and mode == "quick":
        public_url = _extract_quick_tunnel_url(base_path / "logs" / "cloudflared.log") or public_url

    return {
        "connected": running,
        "status": "Connected" if running else "Disconnected",
        "mode": mode,
        "has_token": bool(env_token),
        "public_url": public_url,
        "pids": pids,
    }


def get_system_metrics(base_dir: str | Path = "/opt/pockethost") -> dict[str, Any]:
    """Gather CPU, memory, and disk usage metrics cleanly across Linux and test hosts."""
    target = Path(base_dir)
    while not target.exists() and target != target.parent:
        target = target.parent
    if not target.exists():
        target = Path(".")

    disk = shutil.disk_usage(target)
    disk_total_gb = round(disk.total / (1024**3), 2)
    disk_free_gb = round(disk.free / (1024**3), 2)
    disk_used_pct = round(((disk.total - disk.free) / disk.total) * 100, 1) if disk.total else 0.0

    cpu_percent = 0.0
    mem_total_mb = 0.0
    mem_used_mb = 0.0
    mem_total_gb = 0.0
    mem_percent = 0.0

    if psutil is not None:
        try:
            cpu_percent = round(float(psutil.cpu_percent(interval=0.05)), 1)
            vm = psutil.virtual_memory()
            mem_total_mb = round(vm.total / (1024**2), 1)
            mem_used_mb = round(vm.used / (1024**2), 1)
            mem_total_gb = round(vm.total / (1024**3), 1)
            mem_percent = round(float(vm.percent), 1)
        except Exception:
            pass
    elif os.path.exists("/proc/meminfo"):
        try:
            meminfo: dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="utf-8") as fh:
                for line in fh:
                    parts = line.split(":")
                    if len(parts) == 2:
                        val = parts[1].strip().split()[0]
                        if val.isdigit():
                            meminfo[parts[0].strip()] = int(val)
            total_kb = meminfo.get("MemTotal", 0)
            avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
            if total_kb > 0:
                mem_total_mb = round(total_kb / 1024, 1)
                mem_used_mb = round((total_kb - avail_kb) / 1024, 1)
                mem_total_gb = round(total_kb / (1024 * 1024), 1)
                mem_percent = round(((total_kb - avail_kb) / total_kb) * 100, 1)
        except OSError:
            pass

    return {
        "hostname": platform.node() or "pockethost",
        "arch": platform.machine(),
        "cpu_percent": cpu_percent,
        "mem_total_mb": mem_total_mb,
        "mem_used_mb": mem_used_mb,
        "mem_total_gb": mem_total_gb,
        "mem_percent": mem_percent,
        "disk_total_gb": disk_total_gb,
        "disk_free_gb": disk_free_gb,
        "disk_used_pct": disk_used_pct,
    }


def format_ip_for_tts(ip: str) -> str:
    """Format an IPv4 address for clear spoken TTS (`192.168.1.45` -> `192 dot 168 dot 1 dot 45`)."""
    return " dot ".join(part.strip() for part in ip.strip().split(".") if part.strip())


def format_tts_announcement(
    interfaces: list[NetworkInterface],
    port: int = 8080,
    tunnel_connected: bool = False,
    node_name: str = "PocketHost",
) -> str:
    """Build a slow, clear spoken status string for all active node interfaces."""
    parts = [f"{node_name} online."]
    spoken_any = False

    category_names = {
        "wifi": "Wi-Fi",
        "ethernet": "Ethernet",
        "bluetooth": "Bluetooth",
        "other": "Network",
    }

    for iface in interfaces:
        if iface.category == "other":
            continue
        if not iface.ipv4_addresses:
            continue
        spoken_any = True
        prefix = category_names.get(iface.category, iface.name)
        ip_spoken = format_ip_for_tts(iface.ipv4_addresses[0])
        parts.append(f"{prefix} Admin address is {ip_spoken} port {port} slash admin.")

    if not spoken_any:
        parts.append("No active Wi-Fi, Ethernet, or Bluetooth IPv4 address detected.")

    if tunnel_connected:
        parts.append("Cloudflare tunnel is connected.")
    else:
        parts.append("Cloudflare tunnel is disconnected.")

    return " ".join(parts)


def get_full_network_snapshot(
    port: int = 8080,
    base_dir: str | Path = "/opt/pockethost",
    node_name: str = "PocketHost",
    raw_map: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Return complete network, tunnel, system, and TTS snapshot for dashboard and API."""
    interfaces = get_network_interfaces(raw_map=raw_map)
    tunnel = check_cloudflared_status(base_dir=base_dir)
    system = get_system_metrics(base_dir=base_dir)
    announcement = format_tts_announcement(
        interfaces=interfaces,
        port=port,
        tunnel_connected=bool(tunnel["connected"]),
        node_name=node_name,
    )

    access_urls: list[dict[str, str]] = []
    for iface in interfaces:
        if not iface.ipv4_addresses:
            continue
        ip = iface.ipv4_addresses[0]
        access_urls.append(
            {
                "label": iface.label,
                "interface": iface.name,
                "category": iface.category,
                "ip": ip,
                "admin_url": f"http://{ip}:{port}/admin",
                "site1_url": f"http://{ip}:{port}/site1/",
                "site2_url": f"http://{ip}:{port}/site2/",
                "site3_url": f"http://{ip}:{port}/site3/",
            }
        )

    return {
        "interfaces": [asdict(item) for item in interfaces],
        "access_urls": access_urls,
        "tunnel": tunnel,
        "system": system,
        "tts_announcement": announcement,
    }
