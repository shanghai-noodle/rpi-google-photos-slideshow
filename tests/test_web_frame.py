import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from photoframe.app import SlideshowApp, parse_args
from photoframe.collage import PhotoManager
from photoframe.config import FrameConfigStore
from photoframe.hardware import HARDWARE_PROFILES
import photoframe.web_frame as web_frame_mod
from photoframe.web_frame import (
    DEFAULT_WEB_FRAME_PORT,
    DISABLED_WEB_FRAME_HTML,
    WEB_FRAME_HTML,
    WebFrameController,
    _MINIMAL_1X1_JPEG,
    compute_web_canvas_dimensions,
    detect_web_client_profile,
    normalize_web_frame_profile,
)
from photoframe.web_portal import _ThreadingHTTPServer, create_portal_handler


class FakeTestImage:
    """Zero-dependency PIL Image test double supporting resize, copy, paste, point, convert, and JPEG save."""

    class Resampling:
        BILINEAR = 2

    def __init__(self, width: int, height: int, mode: str = "RGB"):
        self.width = int(width)
        self.height = int(height)
        self.mode = mode
        self.pasted = []

    @property
    def size(self):
        return (self.width, self.height)

    @classmethod
    def new(cls, mode: str, size, color=None):
        return cls(size[0], size[1], mode=mode)

    @classmethod
    def open(cls, path):
        if "port" in str(path):
            return cls(900, 1400)
        return cls(1600, 1000)

    def copy(self):
        return FakeTestImage(self.width, self.height, self.mode)

    def convert(self, mode: str):
        return FakeTestImage(self.width, self.height, mode)

    def resize(self, size, resample=None):
        return FakeTestImage(size[0], size[1], self.mode)

    def point(self, fn):
        return FakeTestImage(self.width, self.height, self.mode)

    def paste(self, im, box, mask=None):
        self.pasted.append((im, box))

    def crop_fit(self, size, centering=(0.5, 0.5)):
        return FakeTestImage(size[0], size[1], self.mode)

    def save(self, buf, format="JPEG", quality=80, optimize=False, progressive=False):
        buf.write(_MINIMAL_1X1_JPEG)

    def getdraw(self, mode=None):
        return FakeTestImageDraw._Drawer()


class FakeTestImageDraw:
    class _Drawer:
        def rectangle(self, *args, **kwargs):
            pass

        def rounded_rectangle(self, *args, **kwargs):
            pass

        def ellipse(self, *args, **kwargs):
            pass

    @classmethod
    def Draw(cls, img):
        return cls._Drawer()


class TestWebFrameUnit(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cfg_path = os.path.join(self.tmp_dir.name, "frame_config.json")
        self.store = FrameConfigStore(self.cfg_path)

        self.land_paths = []
        self.port_paths = []
        for i in range(5):
            lp = os.path.join(self.tmp_dir.name, f"land_{i}.jpg")
            with open(lp, "wb") as f:
                f.write(_MINIMAL_1X1_JPEG)
            self.land_paths.append(lp)

            pp = os.path.join(self.tmp_dir.name, f"port_{i}.jpg")
            with open(pp, "wb") as f:
                f.write(_MINIMAL_1X1_JPEG)
            self.port_paths.append(pp)

        args = parse_args([
            "--album", "demo",
            "--local-dir", self.tmp_dir.name,
            "--web-port", "0",
            "--web-frame-port", "0",
            "--log-file", "none",
        ])
        self.app = SlideshowApp(args, hw_profile=HARDWARE_PROFILES["standard"], config_store=self.store)
        self.app.photo_manager = PhotoManager(
            target_w=1920,
            target_h=1080,
            album_url="demo",
            local_dir=self.tmp_dir.name,
            auto_refresh=False,
        )
        self.app.photo_manager.photo_sources = self.land_paths + self.port_paths
        self.app.photo_manager._download_raw_pil = lambda src: (
            FakeTestImage(900, 1400) if "port_" in str(src) else FakeTestImage(1600, 1000)
        )

    def tearDown(self):
        if hasattr(self, "app") and hasattr(self.app, "web_frame") and self.app.web_frame:
            self.app.web_frame.stop_dedicated_server()
        self.tmp_dir.cleanup()

    def test_normalize_and_detect_profiles(self):
        self.assertEqual(normalize_web_frame_profile(None), "auto")
        self.assertEqual(normalize_web_frame_profile(""), "auto")
        self.assertEqual(normalize_web_frame_profile("  LEGACY "), "legacy")
        self.assertEqual(normalize_web_frame_profile("HD"), "hd")
        self.assertEqual(normalize_web_frame_profile("unknown"), "auto")

        self.assertEqual(
            detect_web_client_profile("Mozilla/5.0 (Macintosh)", configured_profile="hd", query_profile="legacy"),
            "legacy",
        )
        self.assertEqual(
            detect_web_client_profile("iPad; CPU OS 9_3_5", configured_profile="legacy", query_profile="hd"),
            "hd",
        )
        self.assertEqual(
            detect_web_client_profile("Mozilla/5.0 (Macintosh)", configured_profile="legacy", query_profile="auto"),
            "legacy",
        )
        self.assertEqual(
            detect_web_client_profile("iPad; CPU OS 9_3_5", configured_profile="hd", query_profile=None),
            "hd",
        )

        ipad2_ua = "Mozilla/5.0 (iPad; CPU OS 9_3_5 like Mac OS X) AppleWebKit/601.1.46 (KHTML, like Gecko) Version/9.0 Mobile/13G36 Safari/601.1"
        self.assertEqual(detect_web_client_profile(ipad2_ua, "auto"), "legacy")
        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (iPhone; CPU iPhone OS 12_5_7 like Mac OS X)", "auto"), "legacy")
        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (Linux; Android 4.4.2; Nexus 7 Build/KOT49H)", "auto"), "legacy")
        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (Linux; Android 7; SM-T580)", "auto"), "legacy")
        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (Linux; U; en-us; KFAPWI Build/JDQ39) Silk/3.68", "auto"), "legacy")
        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (compatible; MSIE 9.0; Windows NT 6.1; Trident/5.0)", "auto"), "legacy")

        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (iPad; CPU OS 16_5 like Mac OS X)", "auto"), "hd")
        self.assertEqual(detect_web_client_profile("Mozilla/5.0 (Linux; Android 13; Pixel 7)", "auto"), "hd")
        self.assertEqual(detect_web_client_profile("", "auto"), "hd")
        self.assertEqual(detect_web_client_profile(None, "auto"), "hd")

    def test_compute_web_canvas_dimensions_edge_cases(self):
        self.assertEqual(compute_web_canvas_dimensions(1920, 1080, "legacy"), (1024, 576))
        self.assertEqual(compute_web_canvas_dimensions(1536, 2048, "legacy"), (768, 1024))
        self.assertEqual(compute_web_canvas_dimensions(1024, 768, "legacy"), (1024, 768))

        self.assertEqual(compute_web_canvas_dimensions(3840, 2160, "hd"), (1920, 1080))
        self.assertEqual(compute_web_canvas_dimensions(2160, 3840, "hd"), (1080, 1920))

        self.assertEqual(compute_web_canvas_dimensions("bad", None, "legacy"), (1024, 768))
        self.assertEqual(compute_web_canvas_dimensions(-100, 0, "hd"), (1024, 768))
        self.assertEqual(compute_web_canvas_dimensions(101, 99, "legacy"), (240, 240))

    def test_slide_composition_styles_and_sessions(self):
        with mock.patch.object(web_frame_mod, "PIL_AVAILABLE", True), \
             mock.patch.object(web_frame_mod, "Image", FakeTestImage), \
             mock.patch.object(web_frame_mod, "ImageDraw", FakeTestImageDraw):
            wf = self.app.web_frame
            wf.max_sessions = 3
            wf.max_raw_cache = 4

            initial_native_idx = self.app.photo_manager.current_index

            for mode in ("single", "collage", "stack", "triple", "bento", "trio", "classic-5", "mosaic-7", "sidebar-9", "mondrian-8", "grid-3-2-3"):
                self.app.args.landscape_mode = mode
                for fit in ("contain-blur", "contain", "cover"):
                    self.app.args.fit = fit
                    jpeg_l, prof_l, tw, th = wf.compose_client_slide_jpeg(
                        client_id="c1",
                        req_w=1024,
                        req_h=768,
                        query_profile="legacy",
                    )
                    self.assertTrue(jpeg_l.startswith(b"\xff\xd8"))
                    self.assertEqual(prof_l, "legacy")
                    self.assertEqual((tw, th), (1024, 768))

                jpeg_p, prof_p, ptw, pth = wf.compose_client_slide_jpeg(
                    client_id="c2",
                    req_w=1080,
                    req_h=1920,
                    query_profile="hd",
                )
                self.assertTrue(jpeg_p.startswith(b"\xff\xd8"))
                self.assertEqual(prof_p, "hd")
                self.assertEqual((ptw, pth), (1080, 1920))

            self.assertEqual(self.app.photo_manager.current_index, initial_native_idx)

            prev_bytes, _, _, _ = wf.compose_client_slide_jpeg(client_id="c1", req_w=1024, req_h=768, direction="prev")
            self.assertTrue(prev_bytes.startswith(b"\xff\xd8"))

            wf._touch_session("c3")
            wf._touch_session("c4")
            self.assertLessEqual(len(wf._sessions), 3)
            for s in wf._sessions.values():
                s.last_seen = time.time() - 200.0
            self.assertEqual(wf.get_active_client_count(), 0)
            wf._touch_session("c5")
            self.assertEqual(wf.get_active_client_count(), 1)

    def test_fallback_when_sources_empty_or_corrupt_or_video_skipped(self):
        with mock.patch.object(web_frame_mod, "PIL_AVAILABLE", True), \
             mock.patch.object(web_frame_mod, "Image", FakeTestImage), \
             mock.patch.object(web_frame_mod, "ImageDraw", FakeTestImageDraw):
            wf = self.app.web_frame
            vid_path = os.path.join(self.tmp_dir.name, "clip.mp4")
            with open(vid_path, "wb") as f:
                f.write(b"0000")
            self.app.photo_manager.video_bases.add(vid_path)
            self.app.photo_manager.photo_sources = [vid_path, self.land_paths[0]]
            self.app.args.videos = "skip"
            wf._raw_pil_cache.clear()
            jpeg_bytes, _, _, _ = wf.compose_client_slide_jpeg(client_id="vid_test", req_w=800, req_h=600)
            self.assertTrue(jpeg_bytes.startswith(b"\xff\xd8"))

            # Only 2 portraits in collage mode -> triggers 2-tile stack fallback
            self.app.photo_manager.photo_sources = [self.port_paths[0], self.port_paths[1]]
            self.app.args.landscape_mode = "classic-5"
            jpeg_two, _, _, _ = wf.compose_client_slide_jpeg(client_id="two_photo", req_w=1024, req_h=768)
            self.assertTrue(jpeg_two.startswith(b"\xff\xd8"))

            # Direct file fallback when _download_raw_pil returns None
            self.app.photo_manager._download_raw_pil = lambda src: None
            wf._raw_pil_cache.clear()
            jpeg_file_fb, _, _, _ = wf.compose_client_slide_jpeg(client_id="file_fb", req_w=1024, req_h=768)
            self.assertTrue(jpeg_file_fb.startswith(b"\xff\xd8"))

            # All sources fail to load -> placeholder JPEG
            self.app.photo_manager.photo_sources = ["/nonexistent/missing_1.jpg"]
            wf._raw_pil_cache.clear()
            jpeg_ph, _, _, _ = wf.compose_client_slide_jpeg(client_id="broken", req_w=640, req_h=480)
            self.assertTrue(jpeg_ph.startswith(b"\xff\xd8"))

            # Empty sources list -> placeholder JPEG
            self.app.photo_manager.photo_sources = []
            jpeg_empty, _, _, _ = wf.compose_client_slide_jpeg(client_id="empty", req_w=640, req_h=480)
            self.assertTrue(jpeg_empty.startswith(b"\xff\xd8"))

            # _encode_pil_to_jpeg edge cases
            self.assertEqual(wf._encode_pil_to_jpeg(None), _MINIMAL_1X1_JPEG)
            bad_img = FakeTestImage(10, 10, mode="RGB")
            bad_img.save = mock.Mock(side_effect=RuntimeError("encode error"))
            self.assertEqual(wf._encode_pil_to_jpeg(bad_img), _MINIMAL_1X1_JPEG)

            # Single-item collage fallback & HD auto collage style branches
            self.app.photo_manager.photo_sources = [self.port_paths[0]]
            self.app.photo_manager._download_raw_pil = lambda src: FakeTestImage(900, 1400)
            self.app.args.landscape_mode = "collage"
            wf._raw_pil_cache.clear()
            with mock.patch("random.random", return_value=0.99):
                # Only 1 photo when pop_more_fn returns None -> hits L1063 and L1083 and L1133-1135
                call_count = {"n": 0}
                def _one_shot_dl(src):
                    call_count["n"] += 1
                    return FakeTestImage(900, 1400) if call_count["n"] == 1 else None
                self.app.photo_manager._download_raw_pil = _one_shot_dl
                wf.compose_client_slide_jpeg(client_id="hd_port", req_w=1920, req_h=1080, query_profile="hd")
                call_count["n"] = 0
                self.app.photo_manager._download_raw_pil = lambda src: (
                    FakeTestImage(1600, 1000) if call_count.setdefault("m", 0) == 0 and not call_count.update(m=1) else None
                )
                wf._raw_pil_cache.clear()
                wf.compose_client_slide_jpeg(client_id="hd_land", req_w=1920, req_h=1080, query_profile="hd")

            # Edge cases for _load_pil_image, _get_source_snapshot, _make_bokeh_for_size, _build_placeholder_pil
            self.assertIsNone(wf._load_pil_image(""))
            self.app.photo_manager._download_raw_pil = mock.Mock(side_effect=RuntimeError("dl err"))
            FakeTestImage.open = classmethod(lambda cls, p: (_ for _ in ()).throw(RuntimeError("open err")))
            self.assertIsNone(wf._load_pil_image(self.land_paths[0]))
            FakeTestImage.open = classmethod(lambda cls, p: cls(900, 1400) if "port" in str(p) else cls(1600, 1000))

            # Resize exception in _load_pil_image returns raw img
            bad_resize_img = FakeTestImage(2000, 1500)
            bad_resize_img.resize = mock.Mock(side_effect=RuntimeError("resize err"))
            self.app.photo_manager._download_raw_pil = lambda src: bad_resize_img
            self.assertIs(wf._load_pil_image("custom_src", max_edge=800), bad_resize_img)

            # _make_bokeh_for_size exception fallback (both with and without PIL)
            self.assertIsNotNone(wf._make_bokeh_for_size(bad_resize_img, 640, 480))
        with mock.patch.object(web_frame_mod, "PIL_AVAILABLE", False), \
             mock.patch.object(web_frame_mod, "Image", None):
            self.assertIsNone(wf._build_placeholder_pil(640, 480))
            self.assertIs(wf._make_bokeh_for_size(bad_resize_img, 640, 480), bad_resize_img)
            plain_img = FakeTestImage(1600, 1000)
            wf._raw_pil_cache.clear()
            self.app.photo_manager._download_raw_pil = lambda src: plain_img
            self.assertIsNotNone(wf._load_pil_image("no_pil_src", max_edge=800))
            self.assertIsNotNone(wf._make_bokeh_for_size(plain_img, 640, 480))
            self.assertIsNotNone(wf._compose_single_for_size(self.app.photo_manager, plain_img, 800, 600, "contain-blur"))
            self.assertIsNotNone(wf._compose_single_for_size(self.app.photo_manager, FakeTestImage(800, 600), 800, 600, "contain"))

        # _get_source_snapshot when photo_manager is None or has no _sources_lock
        saved_pm = self.app.photo_manager
        self.app.photo_manager = None
        self.assertEqual(wf._get_source_snapshot(), [])
        class _UnlockedPM:
            photo_sources = ["a.jpg"]
        self.app.photo_manager = _UnlockedPM()
        self.assertEqual(wf._get_source_snapshot(), ["a.jpg"])
        self.app.photo_manager = saved_pm

        # notify_source_pool_changed resets client cursors to 0 and increments remote_cmd_seq
        wf.enabled = True
        wf.is_paused = False
        wf.night_mode_override = False
        sess = wf._touch_session("recent_viewer")
        sess.cursor = 7
        sess.history.append(b"old")
        prev_seq = wf.remote_cmd_seq
        wf.notify_source_pool_changed(reset_to_start=True)
        self.assertEqual(sess.cursor, 0)
        self.assertEqual(len(sess.history), 0)
        self.assertEqual(wf.remote_cmd_seq, prev_seq + 1)
        self.assertEqual(wf.remote_cmd_action, "next")

        # set_enabled edge cases: port < 0, port change while running, config_store save error, bind error
        wf.set_enabled(False)
        wf.port = -1
        self.assertFalse(wf.start_dedicated_server())
        ok_msg = wf.set_enabled(True, profile="legacy", port=-1)
        self.assertTrue(ok_msg[0])
        self.assertIn("/frame", ok_msg[1])

        with mock.patch.object(self.store, "save_settings", side_effect=RuntimeError("disk full")):
            wf.set_enabled(False, persist=True)

        wf.port = 0
        with mock.patch("http.server.HTTPServer.__init__", side_effect=OSError("port in use")):
            wf.enabled = True
            self.assertFalse(wf.start_dedicated_server())

        # Direct in-thread handle_http_get test for non-matching path
        class _DummyHandler:
            path = "/api/other"
            headers = {"User-Agent": "Mozilla/5.0"}
        self.assertFalse(wf.handle_http_get(_DummyHandler(), is_dedicated_port=True))

    def test_http_endpoints_and_dedicated_server_on_off_lifecycle(self):
        handler_cls = create_portal_handler(self.app, self.store, login_fail_delay=0.0, port=0)
        portal_srv = _ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        portal_port = portal_srv.server_address[1]
        t = threading.Thread(target=portal_srv.serve_forever, daemon=True)
        t.start()

        try:
            self.assertFalse(self.app.web_frame.enabled)
            self.assertFalse(self.app.web_frame.is_running)

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{portal_port}/frame", timeout=3)
            self.assertEqual(ctx.exception.code, 403)
            err_html = ctx.exception.read().decode("utf-8")
            self.assertIn("Web Slideshow Viewer is Off", err_html)

            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(f"http://127.0.0.1:{portal_port}/api/webframe/state", timeout=3)
            self.assertEqual(ctx2.exception.code, 403)

            with self.assertRaises(urllib.error.HTTPError) as ctx3:
                urllib.request.urlopen(f"http://127.0.0.1:{portal_port}/api/webframe/slide.jpg", timeout=3)
            self.assertEqual(ctx3.exception.code, 403)

            # Default port is 0 (/frame on :8080 only, no extra port opened)
            self.assertEqual(DEFAULT_WEB_FRAME_PORT, 0)
            msg_on = self.app.queue_web_action("web_frame_on")
            self.assertIn("enabled", msg_on)
            self.assertTrue(self.app.web_frame.enabled)
            self.assertFalse(self.app.web_frame.is_running)

            # Also test dedicated listener with an ephemeral OS port (port=0 directly)
            self.app.web_frame.port = 0
            self.assertTrue(self.app.web_frame.start_dedicated_server())
            self.assertTrue(self.app.web_frame.is_running)
            ded_port = self.app.web_frame.bound_port
            self.assertGreater(ded_port, 0)

            # Calling start_dedicated_server again when already running returns True
            self.assertTrue(self.app.web_frame.start_dedicated_server())

            with urllib.request.urlopen(f"http://127.0.0.1:{portal_port}/frame", timeout=3) as r1:
                self.assertEqual(r1.status, 200)
                html1 = r1.read().decode("utf-8")
                self.assertIn("Web Slideshow Viewer", html1)

            with urllib.request.urlopen(f"http://127.0.0.1:{ded_port}/", timeout=3) as r2:
                self.assertEqual(r2.status, 200)
                html2 = r2.read().decode("utf-8")
                self.assertIn("Web Slideshow Viewer", html2)

            req_state = urllib.request.Request(
                f"http://127.0.0.1:{ded_port}/api/webframe/state?cid=ipad2&w=1024&h=768",
                headers={"User-Agent": "Mozilla/5.0 (iPad; CPU OS 9_3_5 like Mac OS X)"},
            )
            with urllib.request.urlopen(req_state, timeout=3) as r_st:
                st_data = json.loads(r_st.read().decode("utf-8"))
                self.assertTrue(st_data["enabled"])
                self.assertEqual(st_data["effective_profile"], "legacy")
                self.assertEqual(st_data["target_w"], 1024)
                self.assertEqual(st_data["target_h"], 768)

            req_slide = urllib.request.Request(
                f"http://127.0.0.1:{ded_port}/api/webframe/slide.jpg?cid=ipad2&w=1024&h=768",
                headers={"User-Agent": "Mozilla/5.0 (iPad; CPU OS 9_3_5 like Mac OS X)"},
            )
            with urllib.request.urlopen(req_slide, timeout=3) as r_sl:
                self.assertEqual(r_sl.status, 200)
                self.assertEqual(r_sl.headers.get("Content-Type"), "image/jpeg")
                self.assertEqual(r_sl.headers.get("X-WebFrame-Profile"), "legacy")
                jpg_data = r_sl.read()
                self.assertTrue(jpg_data.startswith(b"\xff\xd8"))

            self.app.update_and_persist_settings({
                "web_frame_enabled": True,
                "web_frame_profile": "legacy",
            })
            self.assertEqual(self.app.web_frame.profile, "legacy")

            # Change port live and verify stop of old dedicated listener when port=0, plus port>0 branch
            self.app.web_frame.port = 9999
            self.app.web_frame.set_enabled(True, profile="hd", port=0)
            self.assertFalse(self.app.web_frame.is_running)
            with mock.patch.object(self.app.web_frame, "start_dedicated_server", return_value=True) as mock_start:
                self.app.web_frame.set_enabled(True, profile="hd", port=18081)
                mock_start.assert_called_once()
                self.app.web_frame.port = 0

            # Turn OFF via queue_web_action("web_frame_toggle")
            msg_off = self.app.queue_web_action("web_frame_toggle")
            self.assertIn("disabled", msg_off)
            self.assertFalse(self.app.web_frame.enabled)
            self.assertFalse(self.app.web_frame.is_running)

        finally:
            portal_srv.shutdown()
            portal_srv.server_close()

    def test_encrypted_album_history_vault_and_only_connected_links(self):
        # 1. Verify Google Photos album title extraction
        html_og = '<meta property="og:title" content="M3 · Friday, Nov 21, 2025 📸"><title>Google Photos</title>'
        self.assertEqual(PhotoManager.extract_gphotos_album_title(html_og), "M3")

        html_title = "<title>Family Vacation &amp; 2025 - Google Photos</title>"
        self.assertEqual(PhotoManager.extract_gphotos_album_title(html_title), "Family Vacation & 2025")

        self.assertEqual(PhotoManager.extract_gphotos_album_title("<title>Google Photos</title>"), "")
        self.assertEqual(PhotoManager.extract_gphotos_album_title("<title>Sign in - Google Accounts</title>"), "")
        self.assertEqual(PhotoManager.extract_gphotos_album_title(""), "")

        # 2. Verify encrypted storage at rest in .frame_config.json
        secret_url = "https://photos.app.goo.gl/SecretAlbumToken999"
        secret_title = "Hawaii Sunset Collection"
        self.assertFalse(self.store.record_connected_album("demo", "Ignored"))
        self.assertFalse(self.store.record_connected_album("", "Ignored"))
        self.assertTrue(
            self.store.record_connected_album(
                secret_url,
                name=secret_title,
                edition="gphotos",
            )
        )

        with open(self.cfg_path, "r", encoding="utf-8") as f:
            raw_disk = f.read()
        self.assertNotIn("SecretAlbumToken999", raw_disk)
        self.assertNotIn("Hawaii Sunset Collection", raw_disk)
        disk_json = json.loads(raw_disk)
        self.assertTrue(len(disk_json.get("vault_secret", "")) >= 32)
        self.assertEqual(len(disk_json.get("encrypted_album_history", [])), 1)
        self.assertTrue(disk_json["encrypted_album_history"][0].startswith("v1."))

        # 3. Verify decryption, deduplication, and name preservation
        history = self.store.get_album_history()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["album"], secret_url)
        self.assertEqual(history[0]["name"], secret_title)
        entry_id = history[0]["id"]

        # Re-recording with empty name preserves existing title
        self.store.record_connected_album(secret_url, name="")
        history2 = self.store.get_album_history()
        self.assertEqual(len(history2), 1)
        self.assertEqual(history2[0]["name"], secret_title)

        # Tampered token in encrypted_album_history is rejected by HMAC verification
        disk_json["encrypted_album_history"].append("v1.00112233445566778899aabbccddeeff.YWJj.deadbeef")
        disk_json["encrypted_album_history"].append("malformed_token")
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump(disk_json, f)
        reloaded_store = FrameConfigStore(self.cfg_path)
        self.assertEqual(len(reloaded_store.get_album_history()), 1)

        # 4. Verify PhotoManager ONLY calls on_album_connected when >0 remote items are discovered
        connected_calls = []
        self.app.photo_manager.on_album_connected = lambda u, t, p="": connected_calls.append((u, t, p))

        with mock.patch.object(self.app.photo_manager, "fetch_google_photos", return_value=[]):
            self.app.photo_manager.gphotos_url = "https://photos.app.goo.gl/InvalidOrEmptyLink"
            self.app.photo_manager.refresh_sources()
        self.assertEqual(connected_calls, [])

        def _fake_fetch(url):
            self.app.photo_manager.album_title = "M3"
            return ["https://lh3.googleusercontent.com/pw/img1=w1080-h1080"]

        with mock.patch.object(self.app.photo_manager, "fetch_google_photos", side_effect=_fake_fetch):
            self.app.photo_manager.gphotos_url = "https://photos.app.goo.gl/ValidAlbumLink"
            self.app.photo_manager.refresh_sources()
        self.assertEqual(len(connected_calls), 1)
        self.assertEqual(connected_calls[0][0], "https://photos.app.goo.gl/ValidAlbumLink")
        self.assertEqual(connected_calls[0][1], "M3")

        # 5. Verify deletion via queue_web_action and remove_album_history_entry
        del_msg = self.app.queue_web_action("delete_saved_album", entry_id)
        self.assertIn("Removed", del_msg)
        self.assertFalse(self.store.remove_album_history_entry("nonexistent_id"))

    def test_web_frame_html_clears_onload_and_avoids_double_fetch(self):
        html = web_frame_mod.WEB_FRAME_HTML
        self.assertNotIn("new Image()", html)
        self.assertIn("targetImg.onload = null;", html)
        self.assertIn("currentImg.onload = null;", html)
        self.assertIn("cleanupTimer", html)
        self.assertIn("abortSlideFetch", html)
        self.assertIn("fetchTimeoutTimer", html)
        self.assertIn("SLIDE_FETCH_TIMEOUT_MS", html)
        self.assertIn("fetchSeq", html)
        self.assertNotIn("wasNightOrDisabled && slideCount > 0", html)
        self.assertIn('id="clock-widget"', html)
        self.assertIn('id="digital-clock"', html)
        self.assertIn('id="analog-clock"', html)
        self.assertIn('id="weather-widget"', html)
        self.assertIn("pos-bottom-banner", html)

    def test_weather_localization_and_endpoint(self):
        self.assertEqual(web_frame_mod.normalize_weather_unit("c"), "C")
        self.assertEqual(web_frame_mod.normalize_weather_unit("Fahrenheit"), "F")
        self.assertEqual(web_frame_mod.normalize_weather_unit("unknown"), "auto")

        desc_zh, icon_zh = web_frame_mod.localize_wmo_weather(0, is_day=True, lang="zh")
        self.assertEqual(desc_zh, "晴")
        self.assertEqual(icon_zh, "☀️")

        desc_en, icon_en = web_frame_mod.localize_zh_weather_desc("多云", lang="en")
        self.assertEqual(desc_en, "Partly Cloudy")
        self.assertEqual(icon_en, "⛅")

        cn_info = web_frame_mod.match_china_city("上海 闵行")
        self.assertIsNotNone(cn_info)
        self.assertEqual(cn_info[3], "上海 闵行")

        self.app.update_and_persist_settings({
            "weather_city": "San Francisco",
            "weather_unit": "F",
            "language": "en",
        })
        self.app._process_web_actions()
        cfg = self.app.get_current_settings_dict()
        self.assertEqual(cfg["weather_city"], "San Francisco")
        self.assertEqual(cfg["weather_unit"], "F")

        state_payload = self.app.web_frame.build_state_payload()
        self.assertEqual(state_payload["weather_city"], "San Francisco")
        self.assertEqual(state_payload["weather_unit"], "F")
        self.assertEqual(state_payload["language"], "en")

    def test_vpn_only_admin_mode_redirects_wifi_to_frame_and_blocks_admin_apis(self):
        from photoframe.fleet import is_vpn_or_localhost_ip

        self.assertTrue(is_vpn_or_localhost_ip("127.0.0.1"))
        self.assertTrue(is_vpn_or_localhost_ip("::1"))
        self.assertTrue(is_vpn_or_localhost_ip("100.74.85.54"))
        self.assertTrue(is_vpn_or_localhost_ip("10.144.144.44"))
        self.assertTrue(is_vpn_or_localhost_ip("10.14.14.2"))
        self.assertFalse(is_vpn_or_localhost_ip("192.168.86.45"))
        self.assertFalse(is_vpn_or_localhost_ip("172.16.0.10"))

        self.app.update_and_persist_settings({
            "web_frame_enabled": True,
            "vpn_only_admin": True,
        })
        self.app._process_web_actions()
        self.assertTrue(self.app.args.vpn_only_admin)
        self.assertTrue(self.app.get_current_settings_dict()["vpn_only_admin"])

        handler_cls = create_portal_handler(self.app, self.store, login_fail_delay=0.0, port=0)
        portal_srv = _ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        srv_port = portal_srv.server_address[1]
        t = threading.Thread(target=portal_srv.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{srv_port}/api/status", timeout=3) as r:
                self.assertEqual(r.status, 200)

            with mock.patch("photoframe.web_portal.is_vpn_or_localhost_ip", return_value=False):
                with urllib.request.urlopen(f"http://127.0.0.1:{srv_port}/frame", timeout=3) as rf:
                    self.assertEqual(rf.status, 200)
                with urllib.request.urlopen(f"http://127.0.0.1:{srv_port}/", timeout=3) as rr:
                    self.assertEqual(rr.status, 200)
                    self.assertTrue(rr.geturl().endswith("/frame"))

                with self.assertRaises(urllib.error.HTTPError) as ctx_get:
                    urllib.request.urlopen(f"http://127.0.0.1:{srv_port}/api/status", timeout=3)
                self.assertEqual(ctx_get.exception.code, 403)
        finally:
            portal_srv.shutdown()
            portal_srv.server_close()

    def test_independent_pause_and_remote_webframe_actions(self):
        # 1. Pausing main app does NOT pause web frame
        self.app.is_paused = True
        self.assertFalse(self.app.web_frame.is_paused)
        self.assertFalse(self.app.web_frame.build_state_payload()["is_paused"])

        # 2. Pausing web frame does NOT change main app pause state
        self.app.is_paused = False
        msg = self.app.queue_web_action("web_frame_pause_toggle")
        self.assertIn("paused", msg)
        self.assertTrue(self.app.web_frame.is_paused)
        self.assertFalse(self.app.is_paused)
        self.assertTrue(self.app.web_frame.build_state_payload()["is_paused"])

        self.app.queue_web_action("web_frame_pause_toggle")
        self.assertFalse(self.app.web_frame.is_paused)

        # 3. Remote next/prev commands increment remote_cmd_seq
        self.assertEqual(self.app.web_frame.remote_cmd_seq, 0)
        self.app.queue_web_action("web_frame_next")
        st1 = self.app.web_frame.build_state_payload()
        self.assertEqual(st1["remote_cmd_seq"], 1)
        self.assertEqual(st1["remote_cmd_action"], "next")

        self.app.queue_web_action("web_frame_prev")
        st2 = self.app.web_frame.build_state_payload()
        self.assertEqual(st2["remote_cmd_seq"], 2)
        self.assertEqual(st2["remote_cmd_action"], "prev")

        # 4. Web frame night mode override is independent of main app is_night_mode
        self.app.is_night_mode = False
        self.app.queue_web_action("web_frame_sleep")
        self.assertTrue(self.app.web_frame.build_state_payload()["is_night_mode"])
        self.assertFalse(self.app.is_night_mode)
        self.app.queue_web_action("web_frame_wake")
        self.assertFalse(self.app.web_frame.build_state_payload()["is_night_mode"])

        # 5. Elderly-friendly pause banner & tap-to-resume endpoint (/api/webframe/resume)
        self.assertIn('id="pause-banner"', WEB_FRAME_HTML)
        self.assertIn("resumeFromTap()", WEB_FRAME_HTML)
        self.assertIn("pause_title", WEB_FRAME_HTML)
        self.assertIn("pause_sub", WEB_FRAME_HTML)
        self.assertIn("/api/webframe/resume", WEB_FRAME_HTML)

        from photoframe import app as app_mod
        if app_mod.PYGAME_AVAILABLE:
            for lg, (t_str, s_str) in self.app._PAUSE_I18N.items():
                surf_t = self.app._render_multilingual_text(t_str, 26, (254, 243, 199), bold=True)
                surf_s = self.app._render_multilingual_text(s_str, 17, (253, 230, 138), bold=True)
                self.assertGreater(surf_t.get_width(), 10, f"Title width too small for {lg}")
                self.assertGreater(surf_s.get_width(), 10, f"Subtitle width too small for {lg}")
        self.assertEqual(self.app._classify_char_script("A"), "latin")
        self.assertEqual(self.app._classify_char_script("ó"), "latin")
        self.assertEqual(self.app._classify_char_script("ü"), "latin")
        self.assertEqual(self.app._classify_char_script("幻"), "cjk")
        self.assertEqual(self.app._classify_char_script("あ"), "cjk")
        self.assertEqual(self.app._classify_char_script("일"), "ko")

        # 6. Guarantee full slide_duration interval even if photo_manager.advance_slide() takes time
        def slow_advance():
            # Simulate a 5s download/composition delay by rewinding last_slide_switch inside advance_slide()
            self.app.last_slide_switch -= 5.0
            return ("dummy_surf", [])

        with mock.patch.object(self.app.photo_manager, "advance_slide", side_effect=slow_advance):
            self.app.advance_slide()
            self.assertLess(time.time() - self.app.last_slide_switch, 1.0)

        self.app.update_and_persist_settings({"web_frame_enabled": True, "vpn_only_admin": True})
        self.app._process_web_actions()
        self.app.queue_web_action("web_frame_pause")
        self.assertTrue(self.app.web_frame.is_paused)

        handler_cls = create_portal_handler(self.app, self.store, login_fail_delay=0.0, port=0)
        portal_srv = _ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        srv_port = portal_srv.server_address[1]
        t = threading.Thread(target=portal_srv.serve_forever, daemon=True)
        t.start()
        try:
            with mock.patch("photoframe.web_portal.is_vpn_or_localhost_ip", return_value=False):
                with urllib.request.urlopen(f"http://127.0.0.1:{srv_port}/api/webframe/resume", timeout=3) as r_res:
                    self.assertEqual(r_res.status, 200)
                    data = json.loads(r_res.read().decode("utf-8"))
                    self.assertTrue(data["ok"])
                    self.assertFalse(data["is_paused"])
            self.assertFalse(self.app.web_frame.is_paused)
        finally:
            portal_srv.shutdown()
            portal_srv.server_close()

    def test_album_chip_icons_placeholder_guard_and_video_audio_i18n(self):
        from photoframe.collage import PhotoManager
        from photoframe import web_portal as wp_mod

        html_generic_og = (
            '<meta property="og:title" content="Shared album · Nov 24">'
            '<title>美兔窝 - Google Photos</title>'
        )
        self.assertEqual(PhotoManager.extract_gphotos_album_title(html_generic_og), "美兔窝")

        url = "https://photos.app.goo.gl/PreserveTitleTest123"
        self.store.record_connected_album(url, name="Hawaii Sunset")
        for bad_name in ("Google Photos", "Shared album", url, ""):
            self.store.record_connected_album(url, name=bad_name)
        hist = self.store.get_album_history()
        matched = [x for x in hist if x.get("album") == url]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["name"], "Hawaii Sunset")

        anon_url = "https://photos.app.goo.gl/NoTitleYet456"
        entry = self.store.record_connected_album(anon_url, name="Google Photos")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["name"], "")

        html = wp_mod.WEB_PORTAL_HTML
        self.assertIn("googlePhotosSvg", html)
        self.assertIn("baiduPanSvg", html)
        self.assertIn("formatSavedAlbumTitle", html)
        self.assertIn('id="cfg-video-audio"', html)
        self.assertIn('id="cfg-video-volume"', html)
        self.assertEqual(html.count("lbl_video_audio:"), 6)
        self.assertEqual(html.count("lbl_video_volume:"), 6)

    def test_hot_polls_skip_heatmap_es5_polling_and_night_schedule_override_reset(self):
        import datetime as _dt
        import re
        from photoframe.fleet import FleetManager

        with mock.patch.object(self.app.photo_manager, "get_timeline_heatmap", return_value={"total_library": 5}) as mock_hm:
            wf_state = self.app.web_frame.build_state_payload()
            mock_hm.assert_not_called()
            self.assertIn("is_night_mode", wf_state)

            fleet_mgr = FleetManager(app=self.app, config_store=self.store, port=8080, enable_background_scan=False)
            ping = fleet_mgr.build_ping_payload()
            mock_hm.assert_not_called()
            self.assertTrue(ping["photoframe"])

            snap_full = self.app.get_status_snapshot()
            mock_hm.assert_called_once()
            self.assertEqual(snap_full["timeline_heatmap"], {"total_library": 5})

        html = web_frame_mod.WEB_FRAME_HTML
        for token in (
            "isPollingState",
            "abortStatePoll",
            "scheduleNextStatePoll",
            "POLL_STATE_TIMEOUT_MS",
            "triggerRecoveryPoll",
            "visibilitychange",
            "weatherInFlight",
        ):
            self.assertIn(token, html)
        self.assertNotIn("setInterval(function() { pollState(null); }, 3000)", html)
        m_script = re.search(r"<script[^>]*>(.*?)</script>", html, re.DOTALL | re.IGNORECASE)
        self.assertIsNotNone(m_script)
        script_body = m_script.group(1)
        self.assertNotRegex(script_body, r"\b(?:const|let)\s+[A-Za-z_$]")
        self.assertNotIn("=>", script_body)

        self.app.night_mode_enabled = True
        self.app.night_start_time = _dt.time(22, 0)
        self.app.night_end_time = _dt.time(6, 0)
        self.app._last_schedule_check_minute = -1

        class _FakeDt(_dt.datetime):
            current = _dt.datetime(2026, 11, 27, 21, 59, 0)

            @classmethod
            def now(cls, tz=None):
                return cls.current

        with mock.patch("photoframe.app.datetime.datetime", _FakeDt):
            self.app.check_night_mode_schedule()
            self.app.web_frame.night_mode_override = False
            _FakeDt.current = _dt.datetime(2026, 11, 27, 22, 0, 0)
            self.app.check_night_mode_schedule()
            self.assertIsNone(self.app.web_frame.night_mode_override)
            self.assertTrue(self.app.web_frame.is_effective_night_mode())

            self.app.web_frame.night_mode_override = True
            _FakeDt.current = _dt.datetime(2026, 11, 28, 5, 59, 0)
            self.app.check_night_mode_schedule()
            self.assertTrue(self.app.web_frame.night_mode_override)
            _FakeDt.current = _dt.datetime(2026, 11, 28, 6, 0, 0)
            self.app.check_night_mode_schedule()
            self.assertIsNone(self.app.web_frame.night_mode_override)
            self.assertFalse(self.app.web_frame.is_effective_night_mode())

        self.app.web_frame.night_mode_override = True
        self.app.update_and_persist_settings({"night_mode_enabled": False})
        self.app._process_web_actions()
        self.assertIsNone(self.app.web_frame.night_mode_override)

    def test_photo_wall_web_frame_hd_and_legacy_rendering(self):
        self.app.args.landscape_mode = "photo-wall"
        self.app.photo_manager.landscape_mode = "photo-wall"
        with mock.patch("photoframe.collage.PhotoManager.pick_photo_wall_count", return_value=3):
            with mock.patch("photoframe.collage.PhotoManager._render_photo_wall_slide", return_value=(FakeTestImage(1024, 768), [])) as spy_pw:
                jpg_hd, eff_hd, w_hd, h_hd = self.app.web_frame.compose_client_slide_jpeg(
                    client_id="pw_hd", req_w=1920, req_h=1080, query_profile="hd"
                )
                self.assertEqual(eff_hd, "hd")
                self.assertEqual((w_hd, h_hd), (1920, 1080))
                self.assertTrue(jpg_hd.startswith(b"\xff\xd8"))
                self.assertEqual(spy_pw.call_count, 1)
                self.assertLessEqual(len(spy_pw.call_args[0][0]), 3)

                jpg_leg, eff_leg, w_leg, h_leg = self.app.web_frame.compose_client_slide_jpeg(
                    client_id="pw_leg", req_w=1024, req_h=768, query_profile="legacy", lang_override="zh"
                )
                self.assertEqual(eff_leg, "legacy")
                self.assertEqual((w_leg, h_leg), (1024, 768))
                self.assertTrue(jpg_leg.startswith(b"\xff\xd8"))
                self.assertEqual(spy_pw.call_count, 2)
                self.assertEqual(spy_pw.call_args[1].get("lang"), "zh")
                self.assertIsNotNone(spy_pw.call_args[1].get("tilts"))

        with mock.patch("photoframe.collage.PhotoManager.pick_photo_wall_count", return_value=1):
            with mock.patch("photoframe.collage.PhotoManager._render_photo_wall_slide", return_value=(FakeTestImage(1024, 768), [])) as spy_pw1:
                with mock.patch.object(self.app.web_frame, "_compose_single_for_size", return_value=FakeTestImage(1920, 1080)) as spy_single:
                    jpg_s, _, _, _ = self.app.web_frame.compose_client_slide_jpeg(
                        client_id="pw_single", req_w=1920, req_h=1080, query_profile="hd"
                    )
                    self.assertTrue(jpg_s.startswith(b"\xff\xd8"))
                    self.assertEqual(spy_pw1.call_count, 0)
                    self.assertEqual(spy_single.call_count, 1)

        from photoframe.web_frame import WEB_FRAME_HTML
        self.assertIn('&lang=" + encodeURIComponent(frameLang || "en")', WEB_FRAME_HTML)

    def test_web_frame_retains_spare_orientation_urls_across_slides(self):
        with mock.patch.object(web_frame_mod, "PIL_AVAILABLE", True), \
             mock.patch.object(web_frame_mod, "Image", FakeTestImage), \
             mock.patch.object(web_frame_mod, "ImageDraw", FakeTestImageDraw):
            wf = self.app.web_frame
            p_urls = [os.path.join(self.tmp_dir.name, f"port_sp_{i}.jpg") for i in range(4)]
            l_urls = [os.path.join(self.tmp_dir.name, f"land_sp_{i}.jpg") for i in range(4)]
            self.app.photo_manager.photo_sources = p_urls + l_urls
            self.app.photo_manager.shuffle = False
            self.app.args.landscape_mode = "bento"

            def fake_dl(src):
                if "port_" in src or "port" in src:
                    return FakeTestImage(900, 1400)
                return FakeTestImage(1600, 1000)

            self.app.photo_manager._download_raw_pil = fake_dl
            wf._raw_pil_cache.clear()
            wf._touch_session("spare_test")
            sess = wf._sessions["spare_test"]
            sess.cursor = 0
            wf.compose_client_slide_jpeg(client_id="spare_test", req_w=1920, req_h=1080, style_override="bento-4")
            self.assertGreaterEqual(len(sess.spare_portrait_urls), 3)


if __name__ == "__main__":
    unittest.main()
