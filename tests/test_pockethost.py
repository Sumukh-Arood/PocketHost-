"""Automated verification test suite for PocketHost."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app.app import create_app
from app.deploy import get_active_release_dir, get_active_version, list_releases
from app.netinfo import (
    _extract_quick_tunnel_url,
    format_tts_announcement,
    get_network_interfaces,
    parse_ip_addr_output,
)
from scripts.button_ip_speaker import SequenceDetector


def _extract_csrf(html_text: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    assert match is not None, "CSRF token input not found in HTML response"
    return match.group(1)


def _make_zip_bytes(entries: dict[str, str | bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, content in entries.items():
            zf.writestr(arcname, content)
    buf.seek(0)
    return buf


@pytest.fixture()
def ph_client(tmp_path: Path):
    base_dir = tmp_path / "pockethost_opt"
    env_file = base_dir / ".env"
    trigger_file = base_dir / "run" / "speak_ip.trigger"
    pw_hash = generate_password_hash("StrongTestPass123!")

    app = create_app(
        {
            "TESTING": True,
            "NODE_NAME": "PocketHost",
            "BASE_DIR": str(base_dir),
            "ENV_FILE": str(env_file),
            "ADMIN_USER": "admin",
            "ADMIN_PASSWORD_HASH": pw_hash,
            "SECRET_KEY": "test-secret-key-not-for-prod",
            "SPEAK_TRIGGER_FILE": str(trigger_file),
            "FAILED_LOGIN_DELAY": 0.01,
        }
    )
    with app.test_client() as client:
        yield client, app, base_dir


def _login(client, username: str = "admin", password: str = "StrongTestPass123!"):
    login_page = client.get("/admin/login")
    assert login_page.status_code == 200
    csrf = _extract_csrf(login_page.get_data(as_text=True))
    return client.post(
        "/admin/login",
        data={"username": username, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )


def test_1_authentication_flow_and_protection(ph_client):
    """Unauthenticated /admin redirects to login; CSS/JS load; wrong password fails; valid login succeeds."""
    client, _app, _base_dir = ph_client

    res = client.get("/admin", follow_redirects=False)
    assert res.status_code == 302
    assert "/admin/login" in res.headers["Location"]

    css_res = client.get("/admin/static/style.css")
    js_res = client.get("/admin/static/app.js")
    assert css_res.status_code == 200
    assert js_res.status_code == 200

    api_res = client.get("/admin/api/status")
    assert api_res.status_code == 401

    bad_res = _login(client, username="admin", password="WrongPassword!")
    assert bad_res.status_code == 401
    assert b"Invalid username or password" in bad_res.data

    ok_res = _login(client)
    assert ok_res.status_code == 302
    assert ok_res.headers["Location"].endswith("/admin")

    dash = client.get("/admin")
    assert dash.status_code == 200
    assert b"System &amp; Network Overview" in dash.data

    csrf = _extract_csrf(dash.get_data(as_text=True))
    out = client.post("/admin/logout", data={"csrf_token": csrf}, follow_redirects=False)
    assert out.status_code == 302
    after_out = client.get("/admin", follow_redirects=False)
    assert after_out.status_code == 302
    assert "/admin/login" in after_out.headers["Location"]


def test_2_zip_deploy_flatten_and_zip_slip_rejection(ph_client):
    """ZIP deploy promotes single wrapper dir to root and blocks ../ Zip-Slip archives."""
    client, _app, base_dir = ph_client
    _login(client)
    dash = client.get("/admin")
    csrf = _extract_csrf(dash.get_data(as_text=True))

    valid_zip = _make_zip_bytes(
        {
            "my-build/index.html": "<h1>Flattened Site 1</h1>",
            "my-build/css/style.css": "body { color: white; }",
        }
    )
    res = client.post(
        "/admin/sites/site1/deploy",
        data={"csrf_token": csrf, "archive": (valid_zip, "site1-build.zip")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Deployed site1 version" in res.data

    active_dir = get_active_release_dir(base_dir, "site1")
    assert (active_dir / "index.html").read_text(encoding="utf-8") == "<h1>Flattened Site 1</h1>"
    assert (active_dir / "css" / "style.css").is_file()
    assert not (active_dir / "my-build").exists()
    assert (base_dir / "sites" / "site1" / "current" / "index.html").is_file()

    evil_zip = _make_zip_bytes({"../../evil.txt": "pwned", "index.html": "ok"})
    evil_res = client.post(
        "/admin/sites/site1/deploy",
        data={"csrf_token": csrf, "archive": (evil_zip, "evil.zip")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert evil_res.status_code == 200
    assert b"Zip-Slip" in evil_res.data or b"traversal" in evil_res.data
    assert not (base_dir / "sites" / "site1" / "evil.txt").exists()


def test_3_five_deploys_retain_only_three_latest_versions(ph_client):
    """Uploading 5 sequential versions keeps only the 3 most recent releases on disk."""
    client, _app, base_dir = ph_client
    _login(client)
    dash = client.get("/admin")
    csrf = _extract_csrf(dash.get_data(as_text=True))

    for idx in range(1, 6):
        zbytes = _make_zip_bytes({"index.html": f"<h1>Version {idx}</h1>"})
        res = client.post(
            "/admin/sites/site1/deploy",
            data={"csrf_token": csrf, "archive": (zbytes, f"v{idx}.zip")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert res.status_code == 200

    releases_dir = base_dir / "sites" / "site1" / "releases"
    on_disk = sorted(p.name for p in releases_dir.iterdir() if p.is_dir())
    assert len(on_disk) == 3

    listed = list_releases(base_dir, "site1")
    assert len(listed) == 3
    assert listed[0].is_active is True

    active_index = (get_active_release_dir(base_dir, "site1") / "index.html").read_text(encoding="utf-8")
    assert active_index == "<h1>Version 5</h1>"

    dl_res = client.get(f"/admin/sites/site1/download/{listed[1].version}")
    assert dl_res.status_code == 200
    assert dl_res.mimetype == "application/zip"
    with zipfile.ZipFile(io.BytesIO(dl_res.data), "r") as zf:
        assert "index.html" in zf.namelist()


def test_4_rollback_and_in_browser_file_editor(ph_client):
    """Rollback switches active release; File Editor reads, edits, saves, and creates/deletes files."""
    client, _app, base_dir = ph_client
    _login(client)
    dash = client.get("/admin")
    csrf = _extract_csrf(dash.get_data(as_text=True))

    for label in ("Release One", "Release Two"):
        zbytes = _make_zip_bytes({"index.html": f"<p>{label}</p>"})
        client.post(
            "/admin/sites/site2/deploy",
            data={"csrf_token": csrf, "archive": (zbytes, "site2.zip")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    releases = list_releases(base_dir, "site2")
    newest_ver = releases[0].version
    older_ver = releases[1].version
    assert get_active_version(base_dir, "site2") == newest_ver

    rb_res = client.post(
        f"/admin/sites/site2/rollback/{older_ver}",
        data={"csrf_token": csrf},
        follow_redirects=True,
    )
    assert rb_res.status_code == 200
    assert get_active_version(base_dir, "site2") == older_ver
    assert (get_active_release_dir(base_dir, "site2") / "index.html").read_text(encoding="utf-8") == "<p>Release One</p>"

    fm = client.get("/admin/sites/site2/files?edit=index.html")
    assert fm.status_code == 200
    assert b"&lt;p&gt;Release One&lt;/p&gt;" in fm.data

    save_res = client.post(
        "/admin/sites/site2/files/save",
        data={
            "csrf_token": csrf,
            "current_dir": "",
            "path": "index.html",
            "content": "<h1>Edited Live In Browser</h1>",
        },
        follow_redirects=True,
    )
    assert save_res.status_code == 200
    assert (base_dir / "sites" / "site2" / "current" / "index.html").read_text(encoding="utf-8") == (
        "<h1>Edited Live In Browser</h1>"
    )

    client.post(
        "/admin/sites/site2/files/create",
        data={"csrf_token": csrf, "current_dir": "", "name": "notes.txt", "entry_type": "file"},
        follow_redirects=True,
    )
    assert (get_active_release_dir(base_dir, "site2") / "notes.txt").is_file()

    client.post(
        "/admin/sites/site2/files/delete",
        data={"csrf_token": csrf, "current_dir": "", "path": "notes.txt"},
        follow_redirects=True,
    )
    assert not (get_active_release_dir(base_dir, "site2") / "notes.txt").exists()


def test_5_network_collector_tts_formatting_and_button_sequence(ph_client):
    """Parses wlan0 + eth0 IPv4s, formats TTS string, triggers remote speak-ip, and detects UP->DOWN->UP."""
    sample_ip_output = (
        "1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever\n"
        "14: wlan0    inet 192.168.1.45/24 brd 192.168.1.255 scope global wlan0\n"
        "19: eth0    inet 10.0.50.12/24 brd 10.0.50.255 scope global eth0\n"
        "21: bt-pan    inet 192.168.44.8/24 brd 192.168.44.255 scope global bt-pan\n"
    )
    raw_map = parse_ip_addr_output(sample_ip_output)
    assert raw_map["wlan0"] == ["192.168.1.45"]
    assert raw_map["eth0"] == ["10.0.50.12"]
    assert raw_map["bt-pan"] == ["192.168.44.8"]
    assert "lo" not in raw_map

    interfaces = get_network_interfaces(raw_map=raw_map)
    assert [i.category for i in interfaces] == ["wifi", "ethernet", "bluetooth"]

    spoken = format_tts_announcement(interfaces, port=8080, tunnel_connected=True, node_name="PocketHost")
    assert "PocketHost online." in spoken
    assert "Wi-Fi Admin address is 192 dot 168 dot 1 dot 45 port 8080 slash admin." in spoken
    assert "Ethernet Admin address is 10 dot 0 dot 50 dot 12 port 8080 slash admin." in spoken
    assert "Bluetooth Admin address is 192 dot 168 dot 44 dot 8 port 8080 slash admin." in spoken
    assert "Cloudflare tunnel is connected." in spoken

    client, app, _base_dir = ph_client
    _login(client)
    dash = client.get("/admin")
    csrf = _extract_csrf(dash.get_data(as_text=True))
    speak_res = client.post(
        "/admin/api/speak-ip",
        headers={"Accept": "application/json", "X-CSRF-Token": csrf},
    )
    assert speak_res.status_code == 200
    payload = speak_res.get_json()
    assert payload["ok"] is True
    assert Path(app.config["SPEAK_TRIGGER_FILE"]).is_file()

    detector = SequenceDetector(target=("UP", "DOWN", "UP"), window_seconds=4.0)
    assert detector.feed("UP", timestamp=10.0) is False
    assert detector.feed("DOWN", timestamp=11.0) is False
    assert detector.feed("UP", timestamp=12.5) is True

    assert detector.feed("UP", timestamp=20.0) is False
    assert detector.feed("DOWN", timestamp=22.0) is False
    assert detector.feed("UP", timestamp=24.6) is False


def test_6_in_app_password_change_persists_to_env(ph_client):
    """Changing Admin password updates .env hash and allows signing in with new password."""
    client, _app, base_dir = ph_client
    _login(client)
    dash = client.get("/admin")
    csrf = _extract_csrf(dash.get_data(as_text=True))

    res = client.post(
        "/admin/password",
        data={
            "csrf_token": csrf,
            "current_password": "StrongTestPass123!",
            "new_password": "NewUpdatedPass456!",
            "confirm_password": "NewUpdatedPass456!",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Admin password updated successfully" in res.data
    assert (base_dir / ".env").is_file()
    assert "PH_ADMIN_PASSWORD_HASH=" in (base_dir / ".env").read_text(encoding="utf-8")

    csrf2 = _extract_csrf(res.get_data(as_text=True))
    client.post("/admin/logout", data={"csrf_token": csrf2})

    old_login = _login(client, password="StrongTestPass123!")
    assert old_login.status_code == 401

    new_login = _login(client, password="NewUpdatedPass456!")
    assert new_login.status_code == 302


def test_7_server_restart_and_tunnel_configuration(ph_client):
    """Restart Server endpoint works; Quick/Named/Off tunnel config updates .env & parses trycloudflare URL."""
    client, _app, base_dir = ph_client
    _login(client)
    dash = client.get("/admin")
    csrf = _extract_csrf(dash.get_data(as_text=True))

    restart_res = client.post(
        "/admin/api/restart-server",
        headers={"Accept": "application/json", "X-CSRF-Token": csrf},
    )
    assert restart_res.status_code == 200
    assert restart_res.get_json()["ok"] is True

    q_res = client.post(
        "/admin/tunnel/configure",
        data={"csrf_token": csrf, "action": "quick"},
        follow_redirects=True,
    )
    assert q_res.status_code == 200
    assert "PH_TUNNEL_MODE=quick" in (base_dir / ".env").read_text(encoding="utf-8")

    bad_tok = client.post(
        "/admin/tunnel/configure",
        data={"csrf_token": csrf, "action": "named", "token": "YOUR_TOKEN"},
        follow_redirects=True,
    )
    assert bad_tok.status_code == 200
    assert b"Invalid Cloudflare Tunnel token" in bad_tok.data

    ok_tok = client.post(
        "/admin/tunnel/configure",
        data={
            "csrf_token": csrf,
            "action": "named",
            "token": "eyJhIjoiMTIzNDU2Nzg5MDEyMzQ1Njc4OTAiLCJ0IjoiYWJjZGVmIn0=",
            "public_url": "https://host.example.com",
        },
        follow_redirects=True,
    )
    assert ok_tok.status_code == 200
    env_text = (base_dir / ".env").read_text(encoding="utf-8")
    assert "PH_TUNNEL_MODE=named" in env_text
    assert "PH_PUBLIC_URL=https://host.example.com" in env_text

    log_file = base_dir / "logs" / "cloudflared.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_file.write_text(
        "INF +------------------------------------------------------------+\n"
        "INF |  https://demo-pockethost-node.trycloudflare.com            |\n",
        encoding="utf-8",
    )
    assert _extract_quick_tunnel_url(log_file) == "https://demo-pockethost-node.trycloudflare.com"
