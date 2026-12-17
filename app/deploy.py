"""Safe ZIP deployment, atomic symlink switching, 3-version retention, and site file management."""

from __future__ import annotations

import argparse
import io
import os
import shutil
import stat
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

ALLOWED_SITES = ("site1", "site2", "site3")
MAX_RELEASES_PER_SITE = 3
MAX_ZIP_ENTRIES = 10_000
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024  # 500 MB safety cap against zip bombs

EDITABLE_EXTENSIONS = {
    ".html",
    ".htm",
    ".css",
    ".js",
    ".mjs",
    ".json",
    ".txt",
    ".md",
    ".svg",
    ".xml",
    ".yaml",
    ".yml",
    ".csv",
    ".webmanifest",
    ".robots",
}

IGNORED_WRAPPER_NAMES = {"__MACOSX", ".DS_Store", "Thumbs.db"}


class DeploymentError(ValueError):
    """Raised when a ZIP archive, site name, version, or file path is invalid or unsafe."""


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata describing one stored release version of a site."""

    version: str
    is_active: bool
    created_at: str
    file_count: int
    total_bytes: int
    total_size_human: str


def validate_site_id(site_id: str) -> str:
    """Validate that `site_id` is one of `site1`, `site2`, `site3`."""
    cleaned = (site_id or "").strip().lower()
    if cleaned not in ALLOWED_SITES:
        raise DeploymentError(f"Unsupported site '{site_id}'. Expected one of: {', '.join(ALLOWED_SITES)}.")
    return cleaned


def _human_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024.0 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def get_site_dir(base_dir: str | Path, site_id: str) -> Path:
    site = validate_site_id(site_id)
    return Path(base_dir) / "sites" / site


def get_releases_dir(base_dir: str | Path, site_id: str) -> Path:
    return get_site_dir(base_dir, site_id) / "releases"


def get_current_link(base_dir: str | Path, site_id: str) -> Path:
    return get_site_dir(base_dir, site_id) / "current"


def _marker_file(site_dir: Path) -> Path:
    return site_dir / ".current_release"


def get_active_version(base_dir: str | Path, site_id: str) -> str | None:
    """Return the version directory name currently pointed to by `current`."""
    site_dir = get_site_dir(base_dir, site_id)
    current = site_dir / "current"

    if current.is_symlink():
        try:
            target = current.resolve()
            if target.parent.name == "releases" and target.exists():
                return target.name
        except OSError:
            pass

    marker = _marker_file(site_dir)
    if marker.exists():
        version = marker.read_text(encoding="utf-8").strip()
        if version and (site_dir / "releases" / version).is_dir():
            return version
    return None


def get_active_release_dir(base_dir: str | Path, site_id: str) -> Path:
    """Return the active release directory path on disk."""
    site_dir = get_site_dir(base_dir, site_id)
    version = get_active_version(base_dir, site_id)
    if version:
        rel_dir = site_dir / "releases" / version
        if rel_dir.is_dir():
            return rel_dir
    current = site_dir / "current"
    if current.is_dir():
        return current
    raise DeploymentError(f"Site '{site_id}' has no active release.")


def _remove_path_any(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _sync_windows_fallback_current(site_dir: Path, target_dir: Path) -> None:
    """Windows fallback when unprivileged symlink creation raises OSError."""
    current = site_dir / "current"
    _remove_path_any(current)
    shutil.copytree(target_dir, current)


def set_active_release(base_dir: str | Path, site_id: str, version: str) -> Path:
    """Atomically switch `current` symlink to `releases/<version>` (with Windows fallback)."""
    site_dir = get_site_dir(base_dir, site_id)
    releases_dir = site_dir / "releases"
    _validate_version_name(version)
    target_dir = releases_dir / version
    if not target_dir.is_dir():
        raise DeploymentError(f"Release version '{version}' does not exist for {site_id}.")

    current = site_dir / "current"
    tmp_link = site_dir / f".current.tmp.{os.getpid()}"
    _remove_path_any(tmp_link)

    rel_target = Path("releases") / version
    try:
        os.symlink(rel_target, tmp_link, target_is_directory=True)
        if current.exists() and not current.is_symlink() and current.is_dir():
            shutil.rmtree(current)
        os.replace(tmp_link, current)
    except OSError:
        _remove_path_any(tmp_link)
        _sync_windows_fallback_current(site_dir, target_dir)

    _marker_file(site_dir).write_text(version, encoding="utf-8")
    return target_dir


def _refresh_current_if_copy(base_dir: str | Path, site_id: str, release_dir: Path) -> None:
    """If `current` is a Windows fallback directory copy (not a symlink), keep it synced."""
    current = get_current_link(base_dir, site_id)
    if not current.is_symlink() and release_dir.is_dir():
        _sync_windows_fallback_current(get_site_dir(base_dir, site_id), release_dir)


def _validate_version_name(version: str) -> None:
    if not version or "/" in version or "\\" in version or ".." in version:
        raise DeploymentError(f"Invalid release version '{version}'.")


def _default_index_html(site_id: str) -> str:
    site_num = site_id.replace("site", "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>PocketHost — Site {site_num}</title>
  <style>
    :root {{ color-scheme: dark; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
      background: radial-gradient(circle at top, #182848 0%, #0b101b 70%);
      color: #e6edf7;
    }}
    .card {{
      max-width: 540px;
      margin: 1.5rem;
      padding: 2rem;
      border-radius: 16px;
      background: rgba(255, 255, 255, 0.05);
      border: 1px solid rgba(255, 255, 255, 0.12);
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.4);
    }}
    .badge {{
      display: inline-block;
      font-size: 0.78rem;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #5eead4;
      background: rgba(94, 234, 212, 0.12);
      padding: 0.3rem 0.7rem;
      border-radius: 999px;
    }}
    h1 {{ margin: 0.8rem 0 0.5rem; font-size: 1.8rem; }}
    p {{ color: #a9b8cf; line-height: 1.6; }}
    a {{ color: #60a5fa; text-decoration: none; font-weight: 600; }}
    a:hover {{ text-decoration: underline; }}
  </style>
</head>
<body>
  <main class="card">
    <span class="badge">PocketHost Slot {site_num}</span>
    <h1>Site {site_num} is Online</h1>
    <p>
      This site slot is served directly by Nginx from <code>sites/{site_id}/current</code>
      on your self-hosted Android node.
    </p>
    <p>
      Upload a <code>.zip</code> static site bundle or edit files directly from the
      <a href="/admin">PocketHost Admin Control Panel</a>.
    </p>
  </main>
</body>
</html>
"""


def init_sites(base_dir: str | Path) -> None:
    """Idempotently create PocketHost runtime directories and default landing pages for site1-3."""
    base = Path(base_dir)
    for folder in ("uploads", "logs", "run", "sites"):
        (base / folder).mkdir(parents=True, exist_ok=True)

    for site_id in ALLOWED_SITES:
        site_dir = base / "sites" / site_id
        releases_dir = site_dir / "releases"
        releases_dir.mkdir(parents=True, exist_ok=True)

        existing_releases = sorted(p for p in releases_dir.iterdir() if p.is_dir())
        if not existing_releases:
            initial_version = datetime.now().strftime("%Y%m%d_%H%M%S")
            initial_dir = releases_dir / initial_version
            initial_dir.mkdir(parents=True, exist_ok=True)
            (initial_dir / "index.html").write_text(_default_index_html(site_id), encoding="utf-8")
            set_active_release(base, site_id, initial_version)
        elif get_active_version(base, site_id) is None:
            set_active_release(base, site_id, existing_releases[-1].name)


def _validate_zip_member_path(raw_name: str) -> PurePosixPath:
    if "\x00" in raw_name:
        raise DeploymentError("ZIP entry contains null byte.")
    normalized = raw_name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise DeploymentError(f"Unsafe absolute path in ZIP archive: {raw_name}")

    pure = PurePosixPath(normalized)
    if any(part in ("..", "") and idx == 0 and normalized.startswith("/") for idx, part in enumerate(pure.parts)):
        raise DeploymentError(f"Unsafe path in ZIP archive: {raw_name}")
    if ".." in pure.parts:
        raise DeploymentError(f"Zip-Slip path traversal blocked: {raw_name}")
    return pure


def safe_extract_zip(zip_path: str | Path, dest_dir: str | Path) -> None:
    """Safely extract a ZIP archive into `dest_dir`, blocking Zip-Slip, symlinks, and bombs."""
    dest_root = Path(dest_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise DeploymentError(f"ZIP archive exceeds maximum allowed entries ({MAX_ZIP_ENTRIES}).")

            total_uncompressed = 0
            for info in infos:
                if not info.filename or info.filename in (".", "./"):
                    continue

                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise DeploymentError(f"Symbolic link entry blocked in ZIP archive: {info.filename}")

                pure = _validate_zip_member_path(info.filename)
                if not pure.parts:
                    continue

                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                    raise DeploymentError("ZIP archive uncompressed size exceeds safety limit.")

                target_path = (dest_root / Path(*pure.parts)).resolve()
                if not target_path.is_relative_to(dest_root):
                    raise DeploymentError(f"Zip-Slip destination escape blocked: {info.filename}")

                if info.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                else:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                        shutil.copyfileobj(src, dst, length=65536)
    except zipfile.BadZipFile as exc:
        raise DeploymentError("Uploaded file is not a valid ZIP archive.") from exc


def flatten_single_wrapper_dir(release_dir: Path) -> None:
    """If `release_dir` contains only one top-level folder, promote its contents to `release_dir`."""
    for junk in IGNORED_WRAPPER_NAMES:
        junk_path = release_dir / junk
        if junk_path.exists() or junk_path.is_symlink():
            _remove_path_any(junk_path)

    entries = [p for p in release_dir.iterdir() if p.name not in IGNORED_WRAPPER_NAMES]
    if len(entries) == 1 and entries[0].is_dir():
        wrapper = entries[0]
        for child in list(wrapper.iterdir()):
            dest = release_dir / child.name
            if dest.exists():
                _remove_path_any(dest)
            shutil.move(str(child), str(dest))
        wrapper.rmdir()


def _next_release_version(releases_dir: Path) -> str:
    base_name = datetime.now().strftime("%Y%m%d_%H%M%S")
    candidate = base_name
    suffix = 1
    while (releases_dir / candidate).exists():
        candidate = f"{base_name}_{suffix:02d}"
        suffix += 1
    return candidate


def prune_old_releases(
    base_dir: str | Path,
    site_id: str,
    keep: int = MAX_RELEASES_PER_SITE,
) -> list[str]:
    """Delete older releases so at most `keep` newest versions remain on disk."""
    releases_dir = get_releases_dir(base_dir, site_id)
    if not releases_dir.is_dir():
        return []

    versions = sorted((p for p in releases_dir.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    active = get_active_version(base_dir, site_id)
    kept: list[Path] = []
    removed: list[str] = []

    for rel in versions:
        if len(kept) < keep:
            kept.append(rel)
        elif rel.name == active:
            kept.append(rel)
        else:
            shutil.rmtree(rel, ignore_errors=False)
            removed.append(rel.name)

    return removed


def deploy_zip(base_dir: str | Path, site_id: str, zip_path: str | Path) -> ReleaseInfo:
    """Validate, safely extract, flatten, atomically activate, and prune releases to 3 max."""
    site = validate_site_id(site_id)
    init_sites(base_dir)
    releases_dir = get_releases_dir(base_dir, site)

    version = _next_release_version(releases_dir)
    staging_dir = releases_dir / f".staging_{version}_{os.getpid()}"
    final_dir = releases_dir / version

    try:
        safe_extract_zip(zip_path, staging_dir)
        flatten_single_wrapper_dir(staging_dir)

        has_any_file = any(staging_dir.rglob("*"))
        if not has_any_file:
            raise DeploymentError("ZIP archive contained no files after extraction.")

        os.replace(staging_dir, final_dir)
        set_active_release(base_dir, site, version)
        prune_old_releases(base_dir, site, keep=MAX_RELEASES_PER_SITE)
    except Exception:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise

    for rel in list_releases(base_dir, site):
        if rel.version == version:
            return rel
    raise DeploymentError("Deployment finished but release metadata could not be read.")


def _dir_stats(directory: Path) -> tuple[int, int]:
    file_count = 0
    total_bytes = 0
    for item in directory.rglob("*"):
        if item.is_file():
            file_count += 1
            total_bytes += item.stat().st_size
    return file_count, total_bytes


def _format_version_timestamp(version: str) -> str:
    core = version[:15]
    try:
        dt = datetime.strptime(core, "%Y%m%d_%H%M%S")
        suffix = version[15:]
        return dt.strftime("%Y-%m-%d %H:%M:%S") + (f" ({suffix.lstrip('_')})" if suffix else "")
    except ValueError:
        return version


def list_releases(base_dir: str | Path, site_id: str) -> list[ReleaseInfo]:
    """List saved releases (newest first, up to 3 kept) with size and file stats."""
    site = validate_site_id(site_id)
    releases_dir = get_releases_dir(base_dir, site)
    if not releases_dir.is_dir():
        return []

    active_version = get_active_version(base_dir, site)
    dirs = sorted(
        (p for p in releases_dir.iterdir() if p.is_dir() and not p.name.startswith(".staging_")),
        key=lambda p: p.name,
        reverse=True,
    )

    items: list[ReleaseInfo] = []
    for d in dirs[:MAX_RELEASES_PER_SITE]:
        count, total_bytes = _dir_stats(d)
        items.append(
            ReleaseInfo(
                version=d.name,
                is_active=(d.name == active_version),
                created_at=_format_version_timestamp(d.name),
                file_count=count,
                total_bytes=total_bytes,
                total_size_human=_human_size(total_bytes),
            )
        )
    return items


def build_release_zip_bytes(base_dir: str | Path, site_id: str, version: str) -> tuple[io.BytesIO, str]:
    """Create an in-memory ZIP archive of `site_id/releases/<version>` for download."""
    site = validate_site_id(site_id)
    _validate_version_name(version)
    rel_dir = get_releases_dir(base_dir, site) / version
    if not rel_dir.is_dir():
        raise DeploymentError(f"Version '{version}' not found for {site}.")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(rel_dir.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=path.relative_to(rel_dir).as_posix())
    buf.seek(0)
    return buf, f"{site}_{version}.zip"


def resolve_safe_site_path(base_dir: str | Path, site_id: str, rel_path: str = "") -> tuple[Path, Path]:
    """Resolve `rel_path` safely inside the active release of `site_id`."""
    release_root = get_active_release_dir(base_dir, site_id).resolve()
    cleaned = (rel_path or "").replace("\\", "/").strip("/")
    if "\x00" in cleaned:
        raise DeploymentError("Invalid path.")

    pure = PurePosixPath(cleaned) if cleaned else PurePosixPath(".")
    if ".." in pure.parts:
        raise DeploymentError("Path traversal outside site directory is not allowed.")

    target = (release_root / Path(*pure.parts)).resolve() if cleaned else release_root
    if target != release_root and not target.is_relative_to(release_root):
        raise DeploymentError("Resolved path escapes active site release directory.")
    return release_root, target


def is_editable_text_file(path: Path) -> bool:
    return path.suffix.lower() in EDITABLE_EXTENSIONS


def list_site_files(base_dir: str | Path, site_id: str, rel_path: str = "") -> dict[str, Any]:
    """List directory contents inside the active release for the File Manager."""
    root, target = resolve_safe_site_path(base_dir, site_id, rel_path)
    if not target.exists() or not target.is_dir():
        raise DeploymentError("Requested directory does not exist.")

    entries: list[dict[str, Any]] = []
    for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        item_rel = item.relative_to(root).as_posix()
        stat_res = item.stat()
        entries.append(
            {
                "name": item.name,
                "rel_path": item_rel,
                "is_dir": item.is_dir(),
                "size_bytes": 0 if item.is_dir() else stat_res.st_size,
                "size_human": "--" if item.is_dir() else _human_size(stat_res.st_size),
                "editable": (not item.is_dir()) and is_editable_text_file(item),
                "modified_at": datetime.fromtimestamp(stat_res.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

    current_rel = "" if target == root else target.relative_to(root).as_posix()
    parent_rel = ""
    if current_rel:
        parent = PurePosixPath(current_rel).parent
        parent_rel = "" if str(parent) == "." else str(parent)

    return {
        "site_id": validate_site_id(site_id),
        "active_version": get_active_version(base_dir, site_id),
        "current_path": current_rel,
        "parent_path": parent_rel,
        "entries": entries,
    }


def read_site_file(base_dir: str | Path, site_id: str, rel_path: str) -> str:
    """Read a UTF-8 text/code file from the active release."""
    _, target = resolve_safe_site_path(base_dir, site_id, rel_path)
    if not target.is_file():
        raise DeploymentError("Requested file does not exist.")
    if not is_editable_text_file(target):
        raise DeploymentError(f"File type '{target.suffix or 'unknown'}' is not editable in browser.")
    return target.read_text(encoding="utf-8", errors="replace")


def write_site_file(base_dir: str | Path, site_id: str, rel_path: str, content: str) -> Path:
    """Write text content to a file in the active release."""
    root, target = resolve_safe_site_path(base_dir, site_id, rel_path)
    if target == root:
        raise DeploymentError("Cannot overwrite site root directory.")
    if target.is_dir():
        raise DeploymentError("Target path is a directory.")
    if not is_editable_text_file(target):
        raise DeploymentError(f"File type '{target.suffix or 'unknown'}' cannot be edited as text.")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _refresh_current_if_copy(base_dir, site_id, root)
    return target


def create_site_entry(base_dir: str | Path, site_id: str, rel_path: str, is_dir: bool = False) -> Path:
    """Create a new empty file or folder inside the active release."""
    root, target = resolve_safe_site_path(base_dir, site_id, rel_path)
    if target == root:
        raise DeploymentError("Please provide a valid file or folder name.")
    if target.exists():
        raise DeploymentError(f"'{rel_path}' already exists.")

    if is_dir:
        target.mkdir(parents=True, exist_ok=False)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("", encoding="utf-8")
    _refresh_current_if_copy(base_dir, site_id, root)
    return target


def delete_site_entry(base_dir: str | Path, site_id: str, rel_path: str) -> None:
    """Delete a file or directory inside the active release (root cannot be deleted)."""
    root, target = resolve_safe_site_path(base_dir, site_id, rel_path)
    if target == root:
        raise DeploymentError("Cannot delete the site root directory.")
    if not target.exists():
        raise DeploymentError("Target does not exist.")
    _remove_path_any(target)
    _refresh_current_if_copy(base_dir, site_id, root)


def save_uploaded_single_file(
    base_dir: str | Path,
    site_id: str,
    rel_dir: str,
    filename: str,
    stream: Any,
) -> Path:
    """Save a single uploaded file into `rel_dir` inside the active release."""
    clean_name = Path(filename).name
    if not clean_name or clean_name in (".", ".."):
        raise DeploymentError("Invalid uploaded filename.")
    combined = f"{rel_dir.strip('/')}/{clean_name}" if rel_dir.strip("/") else clean_name
    root, target = resolve_safe_site_path(base_dir, site_id, combined)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as fh:
        shutil.copyfileobj(stream, fh, length=65536)
    _refresh_current_if_copy(base_dir, site_id, root)
    return target


def get_sites_overview(base_dir: str | Path) -> list[dict[str, Any]]:
    """Return summary + release history for all 3 hosted sites."""
    overview: list[dict[str, Any]] = []
    for site_id in ALLOWED_SITES:
        releases = list_releases(base_dir, site_id)
        active = next((r for r in releases if r.is_active), None)
        overview.append(
            {
                "site_id": site_id,
                "label": f"Site {site_id.replace('site', '')}",
                "active_version": active.version if active else None,
                "active_file_count": active.file_count if active else 0,
                "active_size_human": active.total_size_human if active else "0 B",
                "releases": [asdict(r) for r in releases],
            }
        )
    return overview


def main() -> None:
    parser = argparse.ArgumentParser(description="PocketHost site deployment & initialization tool")
    parser.add_argument("--init", action="store_true", help="Initialize site1-3 directories and default pages")
    parser.add_argument("--base-dir", default="/opt/pockethost", help="PocketHost base directory")
    args = parser.parse_args()

    if args.init:
        init_sites(args.base_dir)
        print(f"Initialized PocketHost site directories under {args.base_dir}")


if __name__ == "__main__":  # pragma: no cover
    main()
