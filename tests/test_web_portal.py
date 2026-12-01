import gzip
import json
import os
import re
import ssl
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

from photoframe.app import SlideshowApp, parse_args
from photoframe.config import FrameConfigStore
from photoframe.hardware import HARDWARE_PROFILES
from photoframe.web_portal import (
    SUPPORTED_LANGUAGES,
    WEB_PORTAL_HTML,
    _ThreadingHTTPServer,
    create_portal_handler,
    create_portal_ssl_context,
)


class TestFrameConfigStoreAndWebPortal(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cfg_path = os.path.join(self.tmp_dir.name, "frame_config.json")
        self.store = FrameConfigStore(path=self.cfg_path)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_default_password_and_pbkdf2_change(self):
        self.assertTrue(self.store.is_default_password())
        self.assertTrue(self.store.verify_password("admin"))
        self.assertFalse(self.store.verify_password("wrong-password"))

        old_token = self.store.create_session_token()
        self.assertTrue(self.store.verify_session_token(old_token))

        # Change password -> old session token must immediately be invalidated
        self.store.change_password("MyNewSecret123")
        self.assertFalse(self.store.is_default_password())
        self.assertFalse(self.store.verify_password("admin"))
        self.assertTrue(self.store.verify_password("MyNewSecret123"))
        self.assertFalse(self.store.verify_session_token(old_token))

        # Reload store from disk to verify persistence
        reloaded = FrameConfigStore(path=self.cfg_path)
        self.assertFalse(reloaded.is_default_password())
        self.assertTrue(reloaded.verify_password("MyNewSecret123"))

    def test_session_token_tamper_and_expiry(self):
        token = self.store.create_session_token()
        self.assertTrue(self.store.verify_session_token(token))
        self.assertFalse(self.store.verify_session_token(""))
        self.assertFalse(self.store.verify_session_token("invalid_token"))
        self.assertFalse(self.store.verify_session_token(token + "a"))

        # Expired token (> 30 days old)
        expired_ts = str(int(time.time()) - 31 * 86400)
        sig = token.split(".", 1)[1]
        self.assertFalse(self.store.verify_session_token(f"{expired_ts}.{sig}"))

    def test_i18n_six_languages_completeness(self):
        """
        Verifies all 6 supported languages (`en`, `zh`, `ja`, `ko`, `es`, `de`) are present in
        `WEB_PORTAL_HTML` and have complete parity of translation keys with `en`.
        """
        self.assertEqual(SUPPORTED_LANGUAGES, ("en", "zh", "ja", "ko", "es", "de"))

        # Extract keys per language block in WEB_PORTAL_HTML
        lang_keys = {}
        for lang in SUPPORTED_LANGUAGES:
            pattern = rf"\b{lang}:\s*\{{(.*?)\n\s*\}}"
            match = re.search(pattern, WEB_PORTAL_HTML, flags=re.DOTALL)
            self.assertIsNotNone(match, f"Language block '{lang}' missing from WEB_PORTAL_HTML")
            block = match.group(1)
            keys = set(re.findall(r"^\s*([a-zA-Z0-9_]+)\s*:", block, flags=re.MULTILINE))
            lang_keys[lang] = keys

        en_keys = lang_keys["en"]
        self.assertGreaterEqual(len(en_keys), 60, "Expected at least 60 i18n keys in English dictionary")
        self.assertIn("btn_theme_light", en_keys)
        self.assertIn("btn_theme_dark", en_keys)
        self.assertIn("title_toggle_theme", en_keys)
        for lang in SUPPORTED_LANGUAGES:
            missing = en_keys - lang_keys[lang]
            extra = lang_keys[lang] - en_keys
            self.assertEqual(
                missing,
                set(),
                f"Language '{lang}' is missing i18n keys: {missing}",
            )
            self.assertEqual(
                extra,
                set(),
                f"Language '{lang}' has unexpected extra i18n keys: {extra}",
            )

    def test_portal_light_dark_theme_toggle_support(self):
        self.assertIn(':root[data-theme="light"]', WEB_PORTAL_HTML)
        self.assertIn('id="header-theme-switch"', WEB_PORTAL_HTML)
        self.assertIn('id="login-theme-switch"', WEB_PORTAL_HTML)
        self.assertIn("<md-switch", WEB_PORTAL_HTML)
        self.assertIn("--md-sys-color-primary", WEB_PORTAL_HTML)
        self.assertIn("prefers-color-scheme", WEB_PORTAL_HTML)
        self.assertIn("function onThemeSwitchChange(el)", WEB_PORTAL_HTML)
        self.assertIn("function toggleTheme()", WEB_PORTAL_HTML)
        self.assertIn('id="panel-control"', WEB_PORTAL_HTML)
        self.assertIn('id="panel-display"', WEB_PORTAL_HTML)
        self.assertIn('id="panel-system"', WEB_PORTAL_HTML)
        self.assertIn('role="tabpanel"', WEB_PORTAL_HTML)
        self.assertIn('id="desktop-m3-tabs"', WEB_PORTAL_HTML)
        self.assertIn('id="mobile-bottom-nav"', WEB_PORTAL_HTML)
        self.assertIn('id="advanced-settings-disclosure"', WEB_PORTAL_HTML)
        self.assertIn('class="skip-link"', WEB_PORTAL_HTML)
        self.assertIn('aria-live="polite"', WEB_PORTAL_HTML)
        self.assertIn("lbl_dark_theme_switch", WEB_PORTAL_HTML)
        self.assertIn("nav_control", WEB_PORTAL_HTML)
        self.assertIn("nav_display", WEB_PORTAL_HTML)
        self.assertIn("nav_system", WEB_PORTAL_HTML)
        self.assertIn("sec_advanced_options", WEB_PORTAL_HTML)
        self.assertIn("--btn-hover-bg", WEB_PORTAL_HTML)
        self.assertIn("--md-sys-color-primary-hover", WEB_PORTAL_HTML)
        self.assertIn("--md-sys-color-control-border", WEB_PORTAL_HTML)
        self.assertIn("--md-sys-color-accent-text", WEB_PORTAL_HTML)
        self.assertNotIn('id="active-frame-tie-strip"', WEB_PORTAL_HTML)
        self.assertIn('id="broadcast-pw-note"', WEB_PORTAL_HTML)
        self.assertIn('id="card-system-control"', WEB_PORTAL_HTML)
        self.assertIn("frame-badge", WEB_PORTAL_HTML)
        self.assertIn('id="header-frame-select"', WEB_PORTAL_HTML)
        self.assertIn('id="broadcast-admin-note"', WEB_PORTAL_HTML)
        self.assertIn("function controlFrame(", WEB_PORTAL_HTML)
        self.assertIn("function setManageMode(", WEB_PORTAL_HTML)
        self.assertIn('class="m3-card hidden" id="fleet-card"', WEB_PORTAL_HTML)
        self.assertIn("fleet_manage_hint", WEB_PORTAL_HTML)
        self.assertNotIn('id="header-fleet-chip"', WEB_PORTAL_HTML)
        # Task-first tabs: fleet management and the Web Viewer live in Frames & Admin (panel-system)
        sys_idx = WEB_PORTAL_HTML.index('id="panel-system"')
        self.assertGreater(WEB_PORTAL_HTML.index('id="fleet-card"'), sys_idx)
        self.assertGreater(WEB_PORTAL_HTML.index('id="webframe-card"'), sys_idx)
        self.assertLess(WEB_PORTAL_HTML.index('id="btn-pause"'), sys_idx)
        self.assertNotIn("filter: brightness", WEB_PORTAL_HTML)

    def test_web_portal_http_api_endpoints(self):
        """
        Spins up an ephemeral in-process `_ThreadingHTTPServer` and tests login, status,
        settings save & sanitization, remote actions, password change, and logout.
        """
        args = parse_args([])
        app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        handler_cls = create_portal_handler(app, self.store, login_fail_delay=0.0)
        server = _ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        base_url = f"http://127.0.0.1:{port}"

        def request_json(path: str, method: str = "GET", payload=None, cookie: str = ""):
            headers = {}
            data = None
            if payload is not None:
                data = json.dumps(payload).encode("utf-8")
                headers["Content-Type"] = "application/json"
            if cookie:
                headers["Cookie"] = cookie
            req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8")), resp.headers.get("Set-Cookie", "")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8")), e.headers.get("Set-Cookie", "")

        try:
            # 1. GET / serves HTML with custom in-page exit confirmation modal (never native window.confirm)
            with urllib.request.urlopen(f"{base_url}/", timeout=5) as resp:
                html = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertIn("Photo Frame Control Portal", html)
                self.assertIn('id="exit-confirm-modal"', html)
                self.assertIn('id="system-confirm-banner"', html)
                self.assertIn("executeConfirmedExit()", html)
                self.assertIn("closeExitModal()", html)
                self.assertNotIn("confirm(t(", html)

            # 1b. GET /assets/m3/*.js serves bundled Material 3 ES modules (plain, gzip, and traversal 404)
            with urllib.request.urlopen(f"{base_url}/assets/m3/index.js", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.headers.get("Content-Type", ""))
                self.assertIn("material-web-2.5.0-switch-switch.js", resp.read().decode("utf-8"))

            with urllib.request.urlopen(f"{base_url}/assets/m3/material-web-2.5.0-switch-switch.js", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.headers.get("Content-Type", ""))
                self.assertIn("MdSwitch", resp.read().decode("utf-8"))

            gzip_req = urllib.request.Request(
                f"{base_url}/assets/m3/material-web-2.5.0-switch-switch.js",
                headers={"Accept-Encoding": "gzip"},
            )
            with urllib.request.urlopen(gzip_req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Content-Encoding", "").lower(), "gzip")
                self.assertIn("MdSwitch", gzip.decompress(resp.read()).decode("utf-8"))

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base_url}/assets/m3/../../etc/passwd", timeout=5)
            self.assertEqual(ctx.exception.code, 404)

            # 2. Unauthenticated GET /api/status
            code, st_unauth, _ = request_json("/api/status")
            self.assertEqual(code, 200)
            self.assertFalse(st_unauth["authenticated"])
            self.assertTrue(st_unauth["is_default_password"])

            # 3. Unauthenticated POST /api/settings is rejected with 401
            code, _, _ = request_json("/api/settings", method="POST", payload={"duration": 20})
            self.assertEqual(code, 401)

            # 4. Login with wrong password -> 401
            code, _, _ = request_json("/api/login", method="POST", payload={"password": "wrong"})
            self.assertEqual(code, 401)

            # 5. Login with default 'admin' password -> 200 + session cookie
            code, login_data, set_cookie = request_json("/api/login", method="POST", payload={"password": "admin"})
            self.assertEqual(code, 200)
            self.assertTrue(login_data["ok"])
            self.assertIn("frame_session=", set_cookie)
            session_cookie = set_cookie.split(";", 1)[0]

            # 6. Authenticated GET /api/status returns full status & settings with 0° default rotation
            code, st_auth, _ = request_json("/api/status", cookie=session_cookie)
            self.assertEqual(code, 200)
            self.assertTrue(st_auth["authenticated"])
            self.assertEqual(st_auth["settings"]["rotate"], 0)
            self.assertEqual(st_auth["status"]["canvas_w"], 1920)
            self.assertEqual(st_auth["status"]["canvas_h"], 1080)

            # 7. Save & apply settings via POST /api/settings
            code, save_res, _ = request_json(
                "/api/settings",
                method="POST",
                cookie=session_cookie,
                payload={
                    "album": "https://photos.app.goo.gl/TestAlbum123",
                    "language": "zh",
                    "landscape_mode": "classic-5",
                    "duration": 25,
                    "rotate": 270,
                    "night_mode_enabled": True,
                    "night_start": "23:00",
                    "night_end": "07:00",
                },
            )
            self.assertEqual(code, 200)
            self.assertTrue(save_res["ok"])
            app._process_web_actions()
            self.assertEqual(app.rotation, 270)
            self.assertEqual((app.canvas_w, app.canvas_h), (1080, 1920))
            self.assertEqual(app.args.language, "zh")
            self.assertEqual(app.args.landscape_mode, "classic-5")
            self.assertEqual(app.slide_duration, 25.0)

            # 8. Remote control action via POST /api/action
            code, act_res, _ = request_json(
                "/api/action",
                method="POST",
                cookie=session_cookie,
                payload={"action": "pause_toggle"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(act_res["ok"])
            app._process_web_actions()
            self.assertTrue(app.is_paused)

            # 8a. Unknown action returns HTTP 400 (never silent 200 ok)
            code, bad_act, _ = request_json(
                "/api/action",
                method="POST",
                cookie=session_cookie,
                payload={"action": "unknown_nonexistent_action"},
            )
            self.assertEqual(code, 400)
            self.assertFalse(bad_act["ok"])
            self.assertIn("Unknown action", bad_act.get("error", ""))

            # 8b. Exit photo frame action via POST /api/action -> returns 200 OK and stops app cleanly
            with unittest.mock.patch.dict(os.environ, {"INVOCATION_ID": ""}):
                code, exit_res, _ = request_json(
                    "/api/action",
                    method="POST",
                    cookie=session_cookie,
                    payload={"action": "exit_app"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(exit_res["ok"])
                app._process_web_actions()
                deadline = time.monotonic() + 2.5
                while app.is_running and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(app.is_running)
                for th in threading.enumerate():
                    if th.name == "WebExitPhotoFrame":
                        th.join(timeout=1.0)

            # 9. Change password via POST /api/password
            code, pw_res, new_set_cookie = request_json(
                "/api/password",
                method="POST",
                cookie=session_cookie,
                payload={"current_password": "admin", "new_password": "NewPassword99"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(pw_res["ok"])
            self.assertIn("frame_session=", new_set_cookie)
            new_cookie = new_set_cookie.split(";", 1)[0]

            # Old cookie must now be unauthenticated, new cookie authenticated
            _, st_old, _ = request_json("/api/status", cookie=session_cookie)
            self.assertFalse(st_old["authenticated"])
            _, st_new, _ = request_json("/api/status", cookie=new_cookie)
            self.assertTrue(st_new["authenticated"])
            self.assertFalse(st_new["is_default_password"])
        finally:
            server.shutdown()
            server.server_close()

    def test_https_tls_portal_endpoint(self):
        args = parse_args(["--album", "demo", "--rotate", "0"])
        app = SlideshowApp(args, HARDWARE_PROFILES["standard"], config_store=self.store)
        handler_cls = create_portal_handler(app, self.store, login_fail_delay=0.0)
        ssl_ctx = create_portal_ssl_context()
        server = _ThreadingHTTPServer(("127.0.0.1", 0), handler_cls, ssl_context=ssl_ctx)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        client_ctx = ssl.create_default_context()
        client_ctx.check_hostname = False
        client_ctx.verify_mode = ssl.CERT_NONE

        try:
            with urllib.request.urlopen(f"https://127.0.0.1:{port}/api/status", timeout=5, context=client_ctx) as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertFalse(data["authenticated"])
                self.assertTrue(data["is_default_password"])
        finally:
            server.shutdown()
            server.server_close()

    def test_multi_frame_fleet_mesh_and_smart_broadcast(self):
        """
        Spins up two independent photo frame instances (`server_a` and `server_b`) with different
        passwords and device names, connects `server_b` as a peer of `server_a`, and verifies:
        - `/api/fleet/ping` discovery
        - Single-login LAN Peer Trust (`X-PhotoFrame-Peer`) across different frame passwords
        - Inspecting and modifying `server_b` directly from `server_a` (`target="127.0.0.1:<port_b>"`)
        - Smart Broadcast (`target="all"`) applying shared settings to both frames while preserving
          each frame's individual `device_name`
        """
        tmp_dir_b = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir_b.cleanup)
        store_b = FrameConfigStore(path=os.path.join(tmp_dir_b.name, "frame_config_b.json"))
        store_b.change_password("DifferentSecretOnFrameB!")
        store_b.update_settings({"device_name": "bedroom-frame", "duration": 10})
        self.store.update_settings({"device_name": "living-room", "duration": 15})

        app_a = SlideshowApp(parse_args([]), hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        app_b = SlideshowApp(parse_args([]), hw_profile=HARDWARE_PROFILES["standard"], config_store=store_b)

        server_a = _ThreadingHTTPServer(("127.0.0.1", 0), create_portal_handler(app_a, self.store, login_fail_delay=0.0))
        server_b = _ThreadingHTTPServer(("127.0.0.1", 0), create_portal_handler(app_b, store_b, login_fail_delay=0.0))
        port_a = server_a.server_address[1]
        port_b = server_b.server_address[1]

        threading.Thread(target=server_a.serve_forever, daemon=True).start()
        threading.Thread(target=server_b.serve_forever, daemon=True).start()
        self.addCleanup(server_a. server_close)
        self.addCleanup(server_a.shutdown)
        self.addCleanup(server_b.server_close)
        self.addCleanup(server_b.shutdown)

        base_a = f"http://127.0.0.1:{port_a}"
        peer_b_id = f"127.0.0.1:{port_b}"

        def req_a(path: str, method: str = "GET", payload=None, cookie: str = ""):
            headers = {}
            data = None
            if payload is not None:
                data = json.dumps(payload).encode("utf-8")
                headers["Content-Type"] = "application/json"
            if cookie:
                headers["Cookie"] = cookie
            req = urllib.request.Request(f"{base_a}{path}", data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8")), resp.headers.get("Set-Cookie", "")
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8")), ""

        # 1. Verify /api/fleet/ping works without auth
        code, ping_a, _ = req_a("/api/fleet/ping")
        self.assertEqual(code, 200)
        self.assertEqual(ping_a["service"], "photoframe")
        self.assertEqual(ping_a["edition"], "gphotos")
        self.assertEqual(ping_a["device_name"], "living-room")

        # 2. Log into Frame A only (using default 'admin' password)
        code, _, set_cookie = req_a("/api/login", method="POST", payload={"password": "admin"})
        self.assertEqual(code, 200)
        cookie_a = set_cookie.split(";", 1)[0]

        # 3. Add Frame B as a peer on Frame A -> Frame B has different password so it starts Locked
        code, add_res, _ = req_a(
            "/api/fleet/add_peer",
            method="POST",
            cookie=cookie_a,
            payload={"host": peer_b_id},
        )
        self.assertEqual(code, 200)
        self.assertTrue(add_res["ok"])
        self.assertEqual(add_res["node"]["device_name"], "bedroom-frame")
        self.assertTrue(add_res["requires_password"])
        self.assertTrue(add_res["node"]["locked"])

        # 3b. While Frame B is locked: inspecting /api/status flags target_locked, direct actions return 403,
        #     and broadcast ("all") skips locked Frame B.
        code, st_locked, _ = req_a(f"/api/status?target={peer_b_id}", cookie=cookie_a)
        self.assertEqual(code, 200)
        self.assertTrue(st_locked.get("target_locked"))
        self.assertEqual(st_locked.get("locked_target"), peer_b_id)
        self.assertEqual(st_locked.get("target"), "self")

        code, act_locked, _ = req_a(
            "/api/action",
            method="POST",
            cookie=cookie_a,
            payload={"target": peer_b_id, "action": "next"},
        )
        self.assertEqual(code, 403)
        self.assertTrue(act_locked.get("locked"))

        code, bcast_skip, _ = req_a(
            "/api/settings",
            method="POST",
            cookie=cookie_a,
            payload={"target": "all", "duration": 29},
        )
        self.assertEqual(code, 200)
        app_a._process_web_actions()
        app_b._process_web_actions()
        self.assertEqual(app_a.slide_duration, 29.0)
        self.assertEqual(store_b.get_settings()["duration"], 10)

        # 3c. Unlock Frame B: wrong password -> 401; correct password -> 200 + encrypted persistence
        code, bad_unlock, _ = req_a(
            "/api/fleet/unlock_peer",
            method="POST",
            cookie=cookie_a,
            payload={"target": peer_b_id, "password": "wrong-password"},
        )
        self.assertEqual(code, 401)
        self.assertFalse(bad_unlock["ok"])

        code, unlock_res, _ = req_a(
            "/api/fleet/unlock_peer",
            method="POST",
            cookie=cookie_a,
            payload={"target": peer_b_id, "password": "DifferentSecretOnFrameB!"},
        )
        self.assertEqual(code, 200)
        self.assertTrue(unlock_res["ok"])
        self.assertFalse(unlock_res["node"]["locked"])
        with open(self.cfg_path, "r", encoding="utf-8") as cf:
            raw_cfg = cf.read()
        self.assertIn("encrypted_peer_tokens", raw_cfg)
        self.assertNotIn("DifferentSecretOnFrameB!", raw_cfg)

        # 4. Inspect Frame B's status & settings via Frame A now that it is unlocked
        code, st_b, _ = req_a(f"/api/status?target={peer_b_id}", cookie=cookie_a)
        self.assertEqual(code, 200)
        self.assertEqual(st_b["settings"]["device_name"], "bedroom-frame")
        self.assertEqual(st_b["settings"]["duration"], 10)

        # 5. Smart Broadcast settings to "all" from Frame A -> updates duration on both A and B,
        #    while preserving each frame's individual device_name, album, and rotate!
        self.store.update_settings({"album": "https://photos.app.goo.gl/FrameAAlbum", "rotate": 270})
        store_b.update_settings({"album": "https://photos.app.goo.gl/FrameBAlbum", "rotate": 0})
        code, bcast_res, _ = req_a(
            "/api/settings",
            method="POST",
            cookie=cookie_a,
            payload={
                "target": "all",
                "album": "https://photos.app.goo.gl/ShouldNotOverwriteInAllMode",
                "device_name": "should-not-overwrite-in-all-mode",
                "rotate": 90,
                "duration": 42,
                "transition": "fade",
            },
        )
        self.assertEqual(code, 200)
        self.assertTrue(bcast_res["ok"])
        app_a._process_web_actions()
        app_b._process_web_actions()
        self.assertEqual(app_a.slide_duration, 42.0)
        self.assertEqual(app_b.slide_duration, 42.0)
        self.assertEqual(self.store.get_settings()["album"], "https://photos.app.goo.gl/FrameAAlbum")
        self.assertEqual(store_b.get_settings()["album"], "https://photos.app.goo.gl/FrameBAlbum")
        self.assertEqual(self.store.get_settings()["rotate"], 270)
        self.assertEqual(store_b.get_settings()["rotate"], 0)
        self.assertEqual(self.store.get_settings()["device_name"], "living-room")
        self.assertEqual(store_b.get_settings()["device_name"], "bedroom-frame")

        # 5b. Password changes are disallowed in Broadcast Mode ("all")
        code, pw_bcast_res, _ = req_a(
            "/api/password",
            method="POST",
            cookie=cookie_a,
            payload={
                "target": "all",
                "current_password": "admin",
                "new_password": "BlockedBroadcastPw99",
            },
        )
        self.assertEqual(code, 400)
        self.assertFalse(pw_bcast_res["ok"])
        self.assertTrue(self.store.verify_password("admin"))
        self.assertTrue(store_b.verify_password("DifferentSecretOnFrameB!"))

        # 5c. Only transport/sleep/sync/demo/test-video actions are allowed in Broadcast Mode
        code, exit_bcast, _ = req_a(
            "/api/action",
            method="POST",
            cookie=cookie_a,
            payload={"target": "all", "action": "exit_app"},
        )
        self.assertEqual(code, 400)
        self.assertFalse(exit_bcast["ok"])
        self.assertTrue(app_a.is_running)
        self.assertTrue(app_b.is_running)
        code, next_bcast, _ = req_a(
            "/api/action",
            method="POST",
            cookie=cookie_a,
            payload={"target": "all", "action": "next"},
        )
        self.assertEqual(code, 200)
        self.assertTrue(next_bcast["ok"])

        # 6. Rotating Frame B's password re-locks the peer; matching Frame A's password auto-unlocks
        store_b.change_password("RotatedSecretB2!")
        code, relock_act, _ = req_a(
            "/api/action",
            method="POST",
            cookie=cookie_a,
            payload={"target": peer_b_id, "action": "next"},
        )
        self.assertEqual(code, 403)
        self.assertTrue(relock_act.get("locked"))

        store_b.change_password("admin")
        code, match_add, _ = req_a(
            "/api/fleet/add_peer",
            method="POST",
            cookie=cookie_a,
            payload={"host": peer_b_id},
        )
        self.assertEqual(code, 200)
        self.assertFalse(match_add["requires_password"])
        self.assertFalse(match_add["node"]["locked"])

        # 7. Transiently unreachable target preserves requested target with target_unreachable=True
        code, unreach_st, _ = req_a("/api/status?target=127.0.0.1:59999", cookie=cookie_a)
        self.assertEqual(code, 200)
        self.assertTrue(unreach_st.get("target_unreachable"))
        self.assertEqual(unreach_st.get("target"), "127.0.0.1:59999")

    def test_touchscreen_and_mouse_pause_toggle_with_debounce(self):
        """
        Verifies that tapping the screen (MOUSEBUTTONDOWN button=1 or FINGERDOWN) toggles
        pause/resume, wakes from Night Mode if sleeping, and debounces duplicate events within 250ms.
        """
        import types
        from unittest.mock import patch
        import photoframe.app as app_mod

        fake_pg = types.SimpleNamespace(
            QUIT=256,
            KEYDOWN=768,
            MOUSEBUTTONDOWN=1025,
            FINGERDOWN=1792,
            K_ESCAPE=27,
            K_q=113,
            K_SPACE=32,
            K_RETURN=13,
            K_RIGHT=1073741903,
            K_n=110,
            K_LEFT=1073741904,
            K_p=112,
        )

        app = SlideshowApp(parse_args([]), hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        self.assertFalse(app.is_paused)

        class FakeEvent:
            def __init__(self, ev_type, **kwargs):
                self.type = ev_type
                for k, v in kwargs.items():
                    setattr(self, k, v)

        # 1. Single MOUSEBUTTONDOWN (left click / X11 touch) pauses slideshow
        app._last_touch_toggle_time = 0.0
        fake_pg.event = types.SimpleNamespace(get=lambda: [FakeEvent(fake_pg.MOUSEBUTTONDOWN, button=1)])
        with patch.object(app_mod, "pygame", fake_pg):
            app.handle_events()
        self.assertTrue(app.is_paused)

        # 2. Immediate FINGERDOWN within 250ms is debounced (stays paused)
        fake_pg.event = types.SimpleNamespace(get=lambda: [FakeEvent(fake_pg.FINGERDOWN)])
        with patch.object(app_mod, "pygame", fake_pg):
            app.handle_events()
        self.assertTrue(app.is_paused)

        # 3. Tap after 250ms resumes slideshow
        app._last_touch_toggle_time = time.time() - 1.0
        with patch.object(app_mod, "pygame", fake_pg):
            app.handle_events()
        self.assertFalse(app.is_paused)

    def test_recent_mode_actions_and_status_snapshot(self):
        from photoframe.collage import PhotoManager
        args = parse_args(["--album", "demo", "--log-file", "none"])
        app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        app.photo_manager = PhotoManager(1920, 1080, album_url="demo", auto_refresh=False)
        app.photo_manager.photo_sources = ["/tmp/p1.jpg", "/tmp/p2.jpg"]

        st0 = app.get_status_snapshot()
        self.assertFalse(st0["recent_mode_active"])
        self.assertEqual(st0["recent_mode_remaining_sec"], 0)
        self.assertEqual(st0["recent_mode_count"], 0)
        self.assertFalse(st0["recent_mode_refreshing"])

        with unittest.mock.patch.object(app.photo_manager, "quick_refresh_recent", return_value=["/tmp/p2.jpg", "/tmp/p1.jpg"]):
            msg5 = app.queue_web_action("recent_5")
            self.assertIn("5 minutes", msg5)
            app._process_web_actions()
            time.sleep(0.1)
            app._process_web_actions()

        st1 = app.get_status_snapshot()
        self.assertTrue(st1["recent_mode_active"])
        self.assertGreater(st1["recent_mode_remaining_sec"], 250)

        msg_stop = app.queue_web_action("recent_stop")
        self.assertIn("Stopped", msg_stop)
        app._process_web_actions()
        st2 = app.get_status_snapshot()
        self.assertFalse(st2["recent_mode_active"])
        self.assertEqual(st2["recent_mode_remaining_sec"], 0)

    def test_video_audio_and_volume_settings_persistence(self):
        args = parse_args(["--album", "demo", "--log-file", "none"])
        app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        st0 = app.get_status_snapshot()
        self.assertFalse(st0["video_audio"])
        self.assertEqual(st0["video_volume"], 30)

        app.update_and_persist_settings({"video_audio": True, "video_volume": 45})
        app._process_web_actions()
        st1 = app.get_status_snapshot()
        cfg1 = app.get_current_settings_dict()
        self.assertTrue(st1["video_audio"])
        self.assertEqual(st1["video_volume"], 45)
        self.assertTrue(cfg1["video_audio"])
        self.assertEqual(cfg1["video_volume"], 45)

        app.update_and_persist_settings({"video_volume": 250})
        app._process_web_actions()
        self.assertEqual(app.get_status_snapshot()["video_volume"], 100)
        app.update_and_persist_settings({"video_volume": -10})
        app._process_web_actions()
        self.assertEqual(app.get_status_snapshot()["video_volume"], 0)

    def test_multi_album_settings_precedence_and_portal_ui(self):
        from photoframe import web_portal as wp_mod
        from photoframe.collage import PhotoManager

        html = wp_mod.WEB_PORTAL_HTML
        for marker in (
            'id="active-albums-bar"',
            'id="btn-add-album"',
            "addAlbumFromInput",
            "removeActiveAlbumChip",
            "toggleSavedAlbum",
            "buildAlbumsSettingsPayload",
        ):
            self.assertIn(marker, html)

        args = parse_args(["--album", "demo", "--log-file", "none"])
        app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        app.photo_manager = PhotoManager(1920, 1080, album_url="demo", auto_refresh=False)

        with unittest.mock.patch.object(app.photo_manager, "switch_album") as mock_switch:
            app.update_and_persist_settings({
                "albums": [
                    "https://photos.app.goo.gl/AlbumOne111",
                    "https://photos.app.goo.gl/AlbumTwo222",
                    "https://photos.app.goo.gl/AlbumOne111",
                ],
                "album": "https://photos.app.goo.gl/IgnoredLegacy",
            })
            app._process_web_actions()
            mock_switch.assert_called()
            saved = self.store.get_settings()
            self.assertEqual(
                saved["albums"],
                ["https://photos.app.goo.gl/AlbumOne111", "https://photos.app.goo.gl/AlbumTwo222"],
            )
            self.assertEqual(saved["album"], "https://photos.app.goo.gl/AlbumOne111")

            app.update_and_persist_settings({"albums": []})
            app._process_web_actions()
            saved_demo = self.store.get_settings()
            self.assertEqual(saved_demo["albums"], [])
            self.assertEqual(saved_demo["album"], "demo")

            app.update_and_persist_settings({"album": "https://photos.app.goo.gl/LegacySingle"})
            app._process_web_actions()
            saved_single = self.store.get_settings()
            self.assertEqual(saved_single["albums"], ["https://photos.app.goo.gl/LegacySingle"])

    def test_qr_pill_localization_and_cache_invalidation(self):
        args = parse_args(["--album", "demo", "--log-file", "none"])
        app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        for lang_code in ("en", "zh", "ja", "ko", "es", "de"):
            self.assertIn(lang_code, app._QR_PILL_I18N)
            self.assertEqual(len(app._QR_PILL_I18N[lang_code]), 4)
        app._cached_demo_pill = object()
        app.update_and_persist_settings({"language": "zh"})
        app._process_web_actions()
        self.assertIsNone(app._cached_demo_pill)
        self.assertEqual(app.args.language, "zh")

    def test_check_update_action_and_broadcast_allowed(self):
        from photoframe.fleet import BROADCAST_ALLOWED_ACTIONS

        self.assertIn("check_update", BROADCAST_ALLOWED_ACTIONS)
        args = parse_args(["--album", "demo", "--log-file", "none"])
        app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        st = app.get_status_snapshot()
        self.assertIn("update_status", st)
        with unittest.mock.patch.object(app, "check_for_git_update_async") as mock_upd:
            msg = app.queue_web_action("check_update")
            self.assertIn("Checking GitHub", msg)
            mock_upd.assert_called_once_with(manual=True)

    def test_mobile_css_prevents_chip_and_grid_bleeding(self):
        m = re.search(r"<style>(.*?)</style>", WEB_PORTAL_HTML, re.S)
        self.assertIsNotNone(m)
        css = m.group(1)

        for decl in re.findall(r"grid-template-columns\s*:\s*([^;]+);", css):
            stripped = re.sub(
                r"minmax\(\s*(?:0|min\(\s*\d+(?:px|rem|em|vw|%)\s*,\s*100%\s*\))\s*,\s*1fr\s*\)",
                "MM_SAFE",
                decl,
            )
            self.assertNotRegex(
                stripped,
                r"\b1fr\b",
                f"Unsafe unclamped 1fr track in grid-template-columns: {decl!r}",
            )

        required_rules = {
            r"\.saved-album-pill\s*\{[^}]*max-width:\s*100%[^}]*overflow:\s*hidden": ".saved-album-pill containment",
            r"\.saved-album-info\s*\{[^}]*min-width:\s*0[^}]*max-width:\s*100%[^}]*overflow:\s*hidden": ".saved-album-info truncation containment",
            r"\.saved-album-meta\s*\{[^}]*min-width:\s*0[^}]*max-width:\s*100%[^}]*text-overflow:\s*ellipsis": ".saved-album-meta ellipsis containment",
            r"\.active-albums-bar\s*\{[^}]*max-width:\s*100%": ".active-albums-bar containment",
            r"\.active-album-chip\s*\{[^}]*max-width:\s*100%[^}]*overflow:\s*hidden": ".active-album-chip containment",
            r"\.active-album-chip-text\s*\{[^}]*min-width:\s*0[^}]*max-width:\s*100%[^}]*text-overflow:\s*ellipsis": ".active-album-chip-text ellipsis containment",
            r"#active-album-title-badge\s*\{[^}]*max-width:\s*100%[^}]*overflow:\s*hidden": "#active-album-title-badge containment",
            r"\.active-badge-text\s*\{[^}]*overflow:\s*hidden[^}]*text-overflow:\s*ellipsis": ".active-badge-text ellipsis containment",
            r"\.fleet-pill\s*\{[^}]*min-width:\s*0[^}]*max-width:\s*100%": ".fleet-pill containment",
            r"@media\s*\(\s*max-width:\s*480px\s*\)\s*\{[^}]*\.album-input-row\s*\{\s*flex-direction:\s*column": "@media 480px .album-input-row stack",
        }
        for pat, desc in required_rules.items():
            self.assertRegex(css, pat, f"Missing CSS mobile containment rule: {desc}")

        chip_text_m = re.search(r"\.active-album-chip-text\s*\{([^}]*)\}", css, re.S)
        self.assertIsNotNone(chip_text_m)
        self.assertNotRegex(chip_text_m.group(1), r"max-width:\s*\d+px")
        self.assertIn("active-badge-inner", WEB_PORTAL_HTML)
        self.assertIn("active-badge-text", WEB_PORTAL_HTML)

    def test_headless_chrome_mobile_layout_has_zero_bleeding(self):
        import html as html_lib
        import pathlib
        import shutil
        import subprocess

        chrome = None
        for cand in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            shutil.which("google-chrome"),
            shutil.which("chromium"),
            shutil.which("chromium-browser"),
        ):
            if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
                chrome = cand
                break
        if not chrome:
            self.skipTest("Chrome/Chromium binary not available")

        probe = """
<script>
window.__runLayoutAudit = function(lang) {
  document.getElementById('login-view')?.classList.add('hidden');
  document.getElementById('app-view')?.classList.remove('hidden');
  if (lang && typeof setLanguage === 'function') setLanguage(lang, true, false);
  activeTargetEdition = 'baidupan';
  activeTargetPlatform = 'android_tv';
  if (typeof updateDynamicFormVisibility === 'function') updateDynamicFormVisibility();

  const fakeSaved = [
    { id: '1', album: 'https://pan.baidu.com/s/12u0a1hAE2RF2VSrMjsikTw', pwd: 'i5pp', name: 'GooglePhotoSync', edition: 'baidupan' },
    { id: '2', album: 'https://pan.baidu.com/s/1SuperLongShareTokenWithoutAnySpaces1234567890ABCDEF', pwd: 'ab12', name: 'UltraLongFolderNameWithoutSpaces_2026_FamilyVacationCollection', edition: 'baidupan' },
    { id: '3', album: 'https://photos.app.goo.gl/XyZ1234567890AbCdEfGhIjKlMnOpQrStUvWx', pwd: '', name: 'Summer Trip 2026', edition: 'gphotos' }
  ];
  activeAlbumsSelection = [
    { album: fakeSaved[0].album, pwd: fakeSaved[0].pwd },
    { album: fakeSaved[1].album, pwd: fakeSaved[1].pwd }
  ];
  activeAlbumTitlesMap = {
    [fakeSaved[0].album]: 'GooglePhotoSync',
    [fakeSaved[1].album]: fakeSaved[1].name
  };
  if (typeof renderActiveAlbumsBar === 'function') renderActiveAlbumsBar();
  if (typeof renderSavedAlbums === 'function') {
    renderSavedAlbums(fakeSaved, fakeSaved[0].album, 'GooglePhotoSync + UltraLongFolderNameWithoutSpaces_2026_FamilyVacationCollection', activeAlbumsSelection, activeAlbumTitlesMap);
  }
  if (typeof renderFleetBar === 'function') {
    renderFleetBar([
      { id: 'self', is_self: true, device_name: 'livingroom-frame-ultra-long-name', mdns_hostname: 'livingroom-frame-ultra-long-name.local', ip: '192.168.86.101', port: 8080, online: true, edition: 'baidupan', platform: 'android_tv' },
      { id: 'peer1', is_self: false, device_name: 'kitchen-display-secondary-long-hostname', mdns_hostname: 'kitchen-display-secondary.tail0c75f9.ts.net', ip: '100.74.85.54', port: 8080, online: true, locked: false, edition: 'gphotos', platform: 'linux' }
    ]);
  }
  if (typeof renderStatusSnapshot === 'function') {
    renderStatusSnapshot({
      is_night_mode: false, is_paused: false, is_demo_mode: false,
      album_title: 'GooglePhotoSync + UltraLongFolderNameWithoutSpaces_2026',
      photo_count: 1234, video_count: 56, landscape_mode: 'collage',
      slide_duration: 15, night_mode_enabled: true, night_start: '22:00', night_end: '06:00',
      canvas_w: 1920, canvas_h: 1080, rotation: 0,
      mdns_hostname: 'livingroom-frame-long.tail0c75f9.ts.net',
      app_version: '1.0.56', app_version_code: 56,
      recent_mode_active: true, recent_mode_remaining_sec: 295, recent_mode_count: 25
    });
  }

  const reports = {};
  for (const tab of ['control', 'display', 'system']) {
    if (tab === 'system' && typeof setManageMode === 'function') setManageMode(true);
    if (typeof switchPortalTab === 'function') switchPortalTab(tab);
    const vw = document.documentElement.clientWidth || window.innerWidth;
    const sw = document.documentElement.scrollWidth;
    const offenders = [];
    const panel = document.getElementById('panel-' + tab);
    if (panel) {
      for (const card of panel.querySelectorAll('.m3-card')) {
        const cr = card.getBoundingClientRect();
        if (cr.width <= 0 || cr.height <= 0) continue;
        if (cr.right > vw + 1.5) offenders.push({ scope: 'card', id: card.id, right: Math.round(cr.right), vw });
        for (const el of card.querySelectorAll('*')) {
          const st = getComputedStyle(el);
          if (st.display === 'none' || st.visibility === 'hidden' || st.position === 'fixed') continue;
          if (el.closest('pre.log-box') || el.closest('.heatmap-bars-track') || el.closest('.heatmap-matrix-table')) continue;
          const r = el.getBoundingClientRect();
          if (r.width <= 0 || r.height <= 0) continue;
          if (r.right > cr.right + 1.5 || r.left < cr.left - 1.5 || r.right > vw + 1.5) {
            offenders.push({ tag: el.tagName, id: el.id || '', cls: String(el.className || ''), right: Math.round(r.right), cardRight: Math.round(cr.right), vw });
          }
        }
      }
    }
    const topBar = document.querySelector('.top-app-bar');
    if (topBar && topBar.getBoundingClientRect().right > vw + 1.5) {
      offenders.push({ scope: 'top-app-bar', right: Math.round(topBar.getBoundingClientRect().right), vw });
    }
    if (tab === 'display') {
      for (const sel of ['.saved-album-pill', '.active-album-chip', '#active-album-title-badge', '#btn-add-album']) {
        const node = document.querySelector(sel);
        if (!node || node.getBoundingClientRect().width <= 0 || node.getBoundingClientRect().height <= 0) {
          offenders.push({ missing: sel });
        }
      }
    }
    reports[tab] = { vw, sw, overflowPx: sw - vw, offenderCount: offenders.length, sample: offenders.slice(0, 5) };
  }
  return reports;
};
</script>
"""
        inner_path = os.path.join(self.tmp_dir.name, "portal_inner.html")
        harness_path = os.path.join(self.tmp_dir.name, "portal_harness.html")
        pathlib.Path(inner_path).write_text(WEB_PORTAL_HTML.replace("</body>", probe + "</body>"), encoding="utf-8")
        harness = f"""<!DOCTYPE html><html><body style="margin:0">
<iframe id="f320" src="file://{inner_path}" style="width:320px;height:800px;border:0;display:block"></iframe>
<iframe id="f360" src="file://{inner_path}" style="width:360px;height:800px;border:0;display:block"></iframe>
<iframe id="f360de" src="file://{inner_path}" style="width:360px;height:800px;border:0;display:block"></iframe>
<iframe id="f390" src="file://{inner_path}" style="width:390px;height:844px;border:0;display:block"></iframe>
<iframe id="f485" src="file://{inner_path}" style="width:485px;height:844px;border:0;display:block"></iframe>
<iframe id="f820" src="file://{inner_path}" style="width:820px;height:900px;border:0;display:block"></iframe>
<pre id="__out"></pre>
<script>
window.addEventListener('load', () => {{
  const res = {{}};
  for (const [id, lang] of [['f320','en'],['f360','en'],['f360de','de'],['f390','en'],['f485','en'],['f820','en']]) {{
    res[id] = document.getElementById(id).contentWindow.__runLayoutAudit(lang);
  }}
  document.getElementById('__out').textContent = JSON.stringify(res);
}});
</script></body></html>"""
        pathlib.Path(harness_path).write_text(harness, encoding="utf-8")

        proc = subprocess.run(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--allow-file-access-from-files",
                "--window-size=1024,960",
                "--virtual-time-budget=3000",
                "--dump-dom",
                f"file://{harness_path}",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out_m = re.search(r'<pre id="__out">(.*?)</pre>', proc.stdout, re.S)
        self.assertIsNotNone(out_m, proc.stdout[:500])
        data = json.loads(html_lib.unescape(out_m.group(1)))
        for vp, tabs in data.items():
            for tab, rep in tabs.items():
                self.assertLessEqual(rep["overflowPx"], 0, f"{vp}/{tab} overflow: {rep}")
                self.assertEqual(rep["offenderCount"], 0, f"{vp}/{tab} bleeding elements: {rep}")

    def test_photo_wall_layout_option_and_six_language_i18n(self):
        from photoframe.web_portal import WEB_PORTAL_HTML

        self.assertIn('<option value="photo-wall" data-i18n="opt_layout_photo_wall">', WEB_PORTAL_HTML)
        self.assertEqual(WEB_PORTAL_HTML.count("opt_layout_photo_wall:"), 6)
        self.assertIn('id="cfg-photo-wall-bg"', WEB_PORTAL_HTML)
        self.assertEqual(WEB_PORTAL_HTML.count("lbl_photo_wall_bg:"), 6)
        self.assertEqual(WEB_PORTAL_HTML.count("opt_pw_bg_rich:"), 6)

        from photoframe.fleet import SHARED_SETTINGS_KEYS
        self.assertIn("photo_wall_bg", SHARED_SETTINGS_KEYS)

        app = SlideshowApp(parse_args([]), hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        app.update_and_persist_settings({"landscape_mode": "photo-wall", "photo_wall_bg": "rich"})
        app._process_web_actions()
        self.assertEqual(app.args.photo_wall_bg, "rich")
        self.assertEqual(app.get_current_settings_dict().get("photo_wall_bg"), "rich")
        self.assertEqual(self.store.get_settings().get("photo_wall_bg"), "rich")
        app.update_and_persist_settings({"photo_wall_bg": "invalid-mode"})
        app._process_web_actions()
        self.assertEqual(app.args.photo_wall_bg, "rich")
        from photoframe.collage import PhotoManager
        self.assertEqual(PhotoManager.normalize_photo_wall_bg("invalid-mode"), "auto")


if __name__ == "__main__":
    unittest.main()
