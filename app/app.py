"""PocketHost Flask Admin Control Panel & Multi-Site Management Application."""

from __future__ import annotations

import functools
import hmac
import os
import re
import secrets
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from dotenv import dotenv_values, load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from .deploy import (
    ALLOWED_SITES,
    DeploymentError,
    build_release_zip_bytes,
    create_site_entry,
    delete_site_entry,
    deploy_zip,
    get_sites_overview,
    init_sites,
    list_site_files,
    read_site_file,
    resolve_safe_site_path,
    save_uploaded_single_file,
    set_active_release,
    write_site_file,
)
from .netinfo import get_full_network_snapshot


def _resolve_env_file(base_dir: Path) -> Path:
    explicit = os.environ.get("PH_ENV_FILE")
    if explicit:
        return Path(explicit)
    base_env = base_dir / ".env"
    if base_env.exists():
        return base_env
    repo_env = Path(__file__).resolve().parent.parent / ".env"
    if repo_env.exists():
        return repo_env
    return base_env


def update_env_values(env_path: Path, updates: dict[str, str]) -> None:
    """Safely update or append key=value entries in `.env` while preserving comments/other keys."""
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key, _ = line.split("=", 1)
        key_clean = key.strip()
        if key_clean in remaining:
            new_lines.append(f"{key_clean}={remaining.pop(key_clean)}")
        else:
            new_lines.append(line)

    for key_clean, val in remaining.items():
        new_lines.append(f"{key_clean}={val}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    """Flask application factory for PocketHost Admin Panel."""
    default_base = Path(os.environ.get("PH_BASE_DIR", "/opt/pockethost"))
    env_file = _resolve_env_file(default_base)
    if env_file.exists():
        load_dotenv(env_file, override=False)

    base_dir = Path(
        (test_config or {}).get("BASE_DIR")
        or os.environ.get("PH_BASE_DIR")
        or (Path(__file__).resolve().parent.parent if os.name == "nt" else "/opt/pockethost")
    )
    resolved_env_file = Path((test_config or {}).get("ENV_FILE") or _resolve_env_file(base_dir))
    env_values = dotenv_values(resolved_env_file) if resolved_env_file.exists() else {}

    secret_key = (
        (test_config or {}).get("SECRET_KEY")
        or os.environ.get("PH_SECRET_KEY")
        or env_values.get("PH_SECRET_KEY")
        or secrets.token_hex(32)
    )

    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
        static_url_path="/admin/static",
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)  # type: ignore[method-assign]

    app.config.update(
        SECRET_KEY=secret_key,
        NODE_NAME=(
            (test_config or {}).get("NODE_NAME")
            or os.environ.get("PH_NODE_NAME")
            or env_values.get("PH_NODE_NAME")
            or "PocketHost"
        ),
        BASE_DIR=str(base_dir),
        ENV_FILE=str(resolved_env_file),
        ADMIN_USER=(
            (test_config or {}).get("ADMIN_USER")
            or os.environ.get("PH_ADMIN_USER")
            or env_values.get("PH_ADMIN_USER")
            or "admin"
        ),
        ADMIN_PASSWORD_HASH=(
            (test_config or {}).get("ADMIN_PASSWORD_HASH")
            or os.environ.get("PH_ADMIN_PASSWORD_HASH")
            or env_values.get("PH_ADMIN_PASSWORD_HASH")
            or ""
        ),
        PUBLIC_PORT=int((test_config or {}).get("PUBLIC_PORT") or os.environ.get("PH_PORT", "8080")),
        SPEAK_TRIGGER_FILE=str(
            (test_config or {}).get("SPEAK_TRIGGER_FILE")
            or os.environ.get("PH_SPEAK_TRIGGER_FILE")
            or (base_dir / "run" / "speak_ip.trigger")
        ),
        FAILED_LOGIN_DELAY=float(os.environ.get("PH_FAILED_LOGIN_DELAY", "1.0")),
        CSRF_ENABLED=True,
        MAX_CONTENT_LENGTH=100 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
    )

    if test_config:
        app.config.update(test_config)

    init_sites(app.config["BASE_DIR"])

    def get_csrf_token() -> str:
        token = session.get("_csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["_csrf_token"] = token
        return token

    def verify_csrf() -> None:
        if not app.config.get("CSRF_ENABLED", True):
            return
        expected = session.get("_csrf_token", "")
        provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        if not expected or not provided or not hmac.compare_digest(expected, provided):
            abort(403, description="Invalid or missing CSRF token.")

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "csrf_token": get_csrf_token,
            "admin_user": session.get("user"),
            "allowed_sites": ALLOWED_SITES,
            "public_port": app.config["PUBLIC_PORT"],
            "node_name": app.config["NODE_NAME"],
        }

    def login_required(view: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            if not session.get("authenticated"):
                if request.path.startswith("/admin/api/"):
                    return jsonify({"error": "Authentication required"}), 401
                return redirect(url_for("login", next=request.full_path.rstrip("?")))
            return view(*args, **kwargs)

        return wrapped

    def _is_safe_next_url(target: str | None) -> bool:
        if not target:
            return False
        parsed = urlparse(target)
        return not parsed.scheme and not parsed.netloc and target.startswith("/admin")

    @app.route("/")
    def root_redirect() -> Any:
        return redirect(url_for("dashboard"))

    @app.route("/healthz")
    def healthz() -> Any:
        return jsonify({"status": "ok", "service": "pockethost-admin"}), 200

    @app.route("/admin/login", methods=["GET", "POST"])
    def login() -> Any:
        if session.get("authenticated"):
            return redirect(url_for("dashboard"))

        configured = bool(app.config.get("ADMIN_PASSWORD_HASH"))
        if request.method == "POST":
            verify_csrf()
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""

            expected_user = app.config.get("ADMIN_USER", "admin")
            expected_hash = app.config.get("ADMIN_PASSWORD_HASH", "")

            if not expected_hash:
                flash(
                    "Admin password is not configured yet. Run scripts/set_password.py on the host.",
                    "error",
                )
                return render_template("login.html", configured=False), 503

            user_ok = hmac.compare_digest(username, expected_user)
            pass_ok = bool(password) and check_password_hash(expected_hash, password)

            if user_ok and pass_ok:
                session.clear()
                session["authenticated"] = True
                session["user"] = expected_user
                session.permanent = True
                get_csrf_token()
                next_url = request.args.get("next") or request.form.get("next")
                if _is_safe_next_url(next_url):
                    return redirect(next_url)  # type: ignore[arg-type]
                return redirect(url_for("dashboard"))

            delay = float(app.config.get("FAILED_LOGIN_DELAY", 1.0))
            if delay > 0:
                time.sleep(delay)
            flash("Invalid username or password.", "error")
            return render_template("login.html", configured=configured), 401

        return render_template("login.html", configured=configured)

    @app.route("/admin/logout", methods=["POST"])
    @login_required
    def logout() -> Any:
        verify_csrf()
        session.clear()
        flash("You have been signed out.", "info")
        return redirect(url_for("login"))

    @app.route("/admin/")
    @app.route("/admin")
    @login_required
    def dashboard() -> Any:
        snapshot = get_full_network_snapshot(
            port=app.config["PUBLIC_PORT"],
            base_dir=app.config["BASE_DIR"],
            node_name=app.config["NODE_NAME"],
        )
        sites = get_sites_overview(app.config["BASE_DIR"])
        return render_template(
            "dashboard.html",
            snapshot=snapshot,
            sites=sites,
            host_origin=request.host_url.rstrip("/"),
        )

    @app.route("/admin/password", methods=["POST"])
    @login_required
    def change_password() -> Any:
        verify_csrf()
        current_pw = request.form.get("current_password") or ""
        new_pw = request.form.get("new_password") or ""
        confirm_pw = request.form.get("confirm_password") or ""

        expected_hash = app.config.get("ADMIN_PASSWORD_HASH", "")
        if not expected_hash or not check_password_hash(expected_hash, current_pw):
            flash("Current password is incorrect.", "error")
            return redirect(url_for("dashboard"))

        if len(new_pw) < 8:
            flash("New password must be at least 8 characters long.", "error")
            return redirect(url_for("dashboard"))

        if new_pw != confirm_pw:
            flash("New password and confirmation do not match.", "error")
            return redirect(url_for("dashboard"))

        new_hash = generate_password_hash(new_pw)
        app.config["ADMIN_PASSWORD_HASH"] = new_hash
        env_path = Path(app.config["ENV_FILE"])
        update_env_values(env_path, {"PH_ADMIN_PASSWORD_HASH": new_hash})
        flash("Admin password updated successfully.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/admin/api/status")
    @login_required
    def api_status() -> Any:
        snapshot = get_full_network_snapshot(
            port=app.config["PUBLIC_PORT"],
            base_dir=app.config["BASE_DIR"],
            node_name=app.config["NODE_NAME"],
        )
        sites = get_sites_overview(app.config["BASE_DIR"])
        return jsonify({"network": snapshot, "sites": sites})

    @app.route("/admin/api/speak-ip", methods=["POST"])
    @login_required
    def api_speak_ip() -> Any:
        verify_csrf()
        snapshot = get_full_network_snapshot(
            port=app.config["PUBLIC_PORT"],
            base_dir=app.config["BASE_DIR"],
            node_name=app.config["NODE_NAME"],
        )
        trigger_path = Path(app.config["SPEAK_TRIGGER_FILE"])
        trigger_path.parent.mkdir(parents=True, exist_ok=True)
        trigger_path.write_text(f"{time.time():.3f}\n", encoding="utf-8")

        if request.headers.get("Accept", "").startswith("application/json") or request.is_json:
            return jsonify(
                {
                    "ok": True,
                    "announcement": snapshot["tts_announcement"],
                    "trigger_file": str(trigger_path),
                }
            )
        flash(f"IP announcement triggered: {snapshot['tts_announcement']}", "success")
        return redirect(url_for("dashboard"))

    def _restart_cloudflared_proc() -> None:
        if app.config.get("TESTING") or os.name == "nt":
            return
        try:
            subprocess.run(["pkill", "-x", "cloudflared"], capture_output=True, timeout=2, check=False)
        except (OSError, subprocess.SubprocessError):
            pass

    @app.route("/admin/api/restart-server", methods=["POST"])
    @login_required
    def api_restart_server() -> Any:
        verify_csrf()
        nginx_conf = Path(app.config["BASE_DIR"]) / "nginx" / "nginx.conf"
        reloaded: list[str] = []

        if not app.config.get("TESTING") and os.name != "nt":
            if nginx_conf.is_file():
                try:
                    proc = subprocess.run(
                        ["nginx", "-s", "reload", "-c", str(nginx_conf)],
                        capture_output=True,
                        text=True,
                        timeout=4,
                        check=False,
                    )
                    if proc.returncode == 0:
                        reloaded.append("Nginx")
                except (OSError, subprocess.SubprocessError):
                    pass

            _restart_cloudflared_proc()
            reloaded.append("Tunnel")

            server_sw = (request.environ.get("SERVER_SOFTWARE") or "").lower()
            if "gunicorn" in server_sw:
                ppid = os.getppid()
                if ppid > 1:
                    threading.Timer(0.35, lambda: os.kill(ppid, signal.SIGHUP)).start()
                    reloaded.append("Gunicorn")
        else:
            reloaded.append("Simulated (test mode)")

        msg = f"Server refresh triggered ({', '.join(reloaded) or 'services'})."
        if request.headers.get("Accept", "").startswith("application/json") or request.is_json:
            return jsonify({"ok": True, "message": msg, "reloaded": reloaded})
        flash(msg, "success")
        return redirect(url_for("dashboard"))

    @app.route("/admin/tunnel/configure", methods=["POST"])
    @login_required
    def configure_tunnel() -> Any:
        verify_csrf()
        action = (request.form.get("action") or "").strip().lower()
        env_path = Path(app.config["ENV_FILE"])

        if action == "quick":
            update_env_values(
                env_path,
                {
                    "PH_TUNNEL_MODE": "quick",
                    "PH_CLOUDFLARED_TOKEN": "",
                },
            )
            _restart_cloudflared_proc()
            flash(
                "Free Cloudflare Quick Tunnel enabled. Your public https://*.trycloudflare.com URL will appear shortly.",
                "success",
            )
        elif action == "named":
            token = (request.form.get("token") or "").strip()
            public_url = (request.form.get("public_url") or "").strip()
            if not token or token == "YOUR_TOKEN" or not re.fullmatch(r"[A-Za-z0-9._=-]{20,}", token):
                flash(
                    "Invalid Cloudflare Tunnel token. Paste the exact token from Cloudflare Zero Trust (starts with eyJ...).",
                    "error",
                )
                return redirect(url_for("dashboard"))
            updates = {
                "PH_TUNNEL_MODE": "named",
                "PH_CLOUDFLARED_TOKEN": token,
            }
            if public_url:
                updates["PH_PUBLIC_URL"] = public_url
            update_env_values(env_path, updates)
            _restart_cloudflared_proc()
            flash("Cloudflare Named Tunnel token saved and tunnel restarted.", "success")
        elif action == "off":
            update_env_values(
                env_path,
                {
                    "PH_TUNNEL_MODE": "off",
                    "PH_CLOUDFLARED_TOKEN": "",
                },
            )
            _restart_cloudflared_proc()
            flash("Public Cloudflare Tunnel disabled (LAN-only mode).", "info")
        else:
            flash("Unsupported tunnel action.", "error")

        return redirect(url_for("dashboard"))

    @app.route("/admin/sites/<site_id>/deploy", methods=["POST"])
    @login_required
    def deploy_site(site_id: str) -> Any:
        verify_csrf()
        uploaded = request.files.get("archive")
        if uploaded is None or not uploaded.filename:
            flash("Please choose a .zip file to upload.", "error")
            return redirect(url_for("dashboard"))

        filename = secure_filename(uploaded.filename) or "upload.zip"
        if not filename.lower().endswith(".zip"):
            flash("Only .zip archives are supported.", "error")
            return redirect(url_for("dashboard"))

        uploads_dir = Path(app.config["BASE_DIR"]) / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        temp_zip = uploads_dir / f"{site_id}_{int(time.time() * 1000)}_{filename}"

        try:
            uploaded.save(temp_zip)
            release = deploy_zip(app.config["BASE_DIR"], site_id, temp_zip)
            flash(
                f"Deployed {site_id} version {release.version} ({release.file_count} files, {release.total_size_human}).",
                "success",
            )
        except DeploymentError as exc:
            flash(f"Deployment failed for {site_id}: {exc}", "error")
        finally:
            temp_zip.unlink(missing_ok=True)

        return redirect(url_for("dashboard"))

    @app.route("/admin/sites/<site_id>/rollback/<version>", methods=["POST"])
    @login_required
    def rollback_site(site_id: str, version: str) -> Any:
        verify_csrf()
        try:
            set_active_release(app.config["BASE_DIR"], site_id, version)
            flash(f"Switched {site_id} active release to {version}.", "success")
        except DeploymentError as exc:
            flash(f"Rollback failed: {exc}", "error")
        return redirect(url_for("dashboard"))

    @app.route("/admin/sites/<site_id>/download/<version>")
    @login_required
    def download_release(site_id: str, version: str) -> Any:
        try:
            buf, download_name = build_release_zip_bytes(app.config["BASE_DIR"], site_id, version)
        except DeploymentError as exc:
            flash(str(exc), "error")
            return redirect(url_for("dashboard"))
        return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=download_name)

    @app.route("/admin/sites/<site_id>/files")
    @login_required
    def site_files(site_id: str) -> Any:
        rel_dir = request.args.get("path", "")
        edit_rel = request.args.get("edit", "")
        try:
            listing = list_site_files(app.config["BASE_DIR"], site_id, rel_dir)
        except DeploymentError as exc:
            flash(str(exc), "error")
            return redirect(url_for("dashboard"))

        editor_content: str | None = None
        editor_error: str | None = None
        if edit_rel:
            try:
                editor_content = read_site_file(app.config["BASE_DIR"], site_id, edit_rel)
            except DeploymentError as exc:
                editor_error = str(exc)

        return render_template(
            "files.html",
            site_id=site_id,
            listing=listing,
            edit_rel=edit_rel,
            editor_content=editor_content,
            editor_error=editor_error,
        )

    @app.route("/admin/sites/<site_id>/files/save", methods=["POST"])
    @login_required
    def site_file_save(site_id: str) -> Any:
        verify_csrf()
        rel_path = request.form.get("path", "")
        current_dir = request.form.get("current_dir", "")
        content = request.form.get("content", "")
        try:
            write_site_file(app.config["BASE_DIR"], site_id, rel_path, content)
            flash(f"Saved {rel_path}.", "success")
        except DeploymentError as exc:
            flash(f"Could not save {rel_path}: {exc}", "error")
        return redirect(url_for("site_files", site_id=site_id, path=current_dir, edit=rel_path))

    @app.route("/admin/sites/<site_id>/files/create", methods=["POST"])
    @login_required
    def site_file_create(site_id: str) -> Any:
        verify_csrf()
        current_dir = request.form.get("current_dir", "").strip("/")
        name = (request.form.get("name") or "").strip().lstrip("/")
        entry_type = request.form.get("entry_type", "file")
        rel_path = f"{current_dir}/{name}" if current_dir and name else name
        try:
            create_site_entry(app.config["BASE_DIR"], site_id, rel_path, is_dir=(entry_type == "dir"))
            flash(f"Created {'folder' if entry_type == 'dir' else 'file'}: {rel_path}", "success")
        except DeploymentError as exc:
            flash(f"Create failed: {exc}", "error")
        return redirect(url_for("site_files", site_id=site_id, path=current_dir))

    @app.route("/admin/sites/<site_id>/files/delete", methods=["POST"])
    @login_required
    def site_file_delete(site_id: str) -> Any:
        verify_csrf()
        current_dir = request.form.get("current_dir", "")
        rel_path = request.form.get("path", "")
        try:
            delete_site_entry(app.config["BASE_DIR"], site_id, rel_path)
            flash(f"Deleted {rel_path}.", "success")
        except DeploymentError as exc:
            flash(f"Delete failed: {exc}", "error")
        return redirect(url_for("site_files", site_id=site_id, path=current_dir))

    @app.route("/admin/sites/<site_id>/files/upload", methods=["POST"])
    @login_required
    def site_file_upload(site_id: str) -> Any:
        verify_csrf()
        current_dir = request.form.get("current_dir", "")
        uploaded = request.files.get("file")
        if uploaded is None or not uploaded.filename:
            flash("Choose a file to upload.", "error")
            return redirect(url_for("site_files", site_id=site_id, path=current_dir))
        try:
            save_uploaded_single_file(app.config["BASE_DIR"], site_id, current_dir, uploaded.filename, uploaded.stream)
            flash(f"Uploaded {uploaded.filename}.", "success")
        except DeploymentError as exc:
            flash(f"Upload failed: {exc}", "error")
        return redirect(url_for("site_files", site_id=site_id, path=current_dir))

    @app.route("/admin/sites/<site_id>/files/download")
    @login_required
    def site_file_download(site_id: str) -> Any:
        rel_path = request.args.get("path", "")
        try:
            _, target = resolve_safe_site_path(app.config["BASE_DIR"], site_id, rel_path)
            if not target.is_file():
                raise DeploymentError("File does not exist.")
            return send_file(target, as_attachment=True, download_name=target.name)
        except DeploymentError as exc:
            flash(str(exc), "error")
            return redirect(url_for("site_files", site_id=site_id))

    return app


if __name__ == "__main__":  # pragma: no cover
    application = create_app()
    application.run(
        host=os.environ.get("PH_FLASK_HOST", "127.0.0.1"),
        port=int(os.environ.get("PH_FLASK_PORT", "5050")),
    )
