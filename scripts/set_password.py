#!/usr/bin/env python3
"""Configure or rotate the PocketHost Admin username, salted password hash, and Flask secret key."""

from __future__ import annotations

import argparse
import getpass
import os
import secrets
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash


def _read_env_lines(env_path: Path) -> list[str]:
    if not env_path.exists():
        return []
    return env_path.read_text(encoding="utf-8").splitlines()


def update_env_file(env_path: Path, updates: dict[str, str], ensure_secret: bool = True) -> None:
    """Write updated credentials into `env_path` while preserving unrelated keys."""
    lines = _read_env_lines(env_path)
    existing_keys: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            existing_keys[k.strip()] = v.strip()

    merged_updates = dict(updates)
    if ensure_secret and not existing_keys.get("PH_SECRET_KEY") and "PH_SECRET_KEY" not in merged_updates:
        merged_updates["PH_SECRET_KEY"] = secrets.token_hex(32)

    remaining = dict(merged_updates)
    out_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            out_lines.append(line)
            continue
        k, _ = line.split("=", 1)
        key = k.strip()
        if key in remaining:
            out_lines.append(f"{key}={remaining.pop(key)}")
        else:
            out_lines.append(line)

    for key, val in remaining.items():
        out_lines.append(f"{key}={val}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass


def main() -> int:
    default_env = Path("/opt/pockethost/.env")
    if not default_env.parent.exists():
        default_env = Path(__file__).resolve().parent.parent / ".env"

    parser = argparse.ArgumentParser(description="Set PocketHost Admin credentials in .env")
    parser.add_argument("--env-file", default=str(default_env), help="Path to .env file")
    parser.add_argument("--username", help="Admin username (default: prompt or 'admin')")
    parser.add_argument("--password", help="Admin password (omit for secure interactive prompt)")
    args = parser.parse_args()

    env_path = Path(args.env_file)
    username = args.username
    if not username:
        entered = input("Admin username [admin]: ").strip()
        username = entered or "admin"

    password = args.password
    if not password:
        pw1 = getpass.getpass("New admin password (min 8 chars): ")
        pw2 = getpass.getpass("Confirm admin password: ")
        if pw1 != pw2:
            print("Error: passwords do not match.", file=sys.stderr)
            return 1
        password = pw1

    if len(password) < 8:
        print("Error: password must be at least 8 characters long.", file=sys.stderr)
        return 1

    pw_hash = generate_password_hash(password)
    update_env_file(
        env_path,
        {
            "PH_ADMIN_USER": username,
            "PH_ADMIN_PASSWORD_HASH": pw_hash,
        },
        ensure_secret=True,
    )
    print(f"Updated credentials for user '{username}' in {env_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
