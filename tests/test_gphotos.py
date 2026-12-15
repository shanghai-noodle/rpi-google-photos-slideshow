import json
import os
import tempfile
import time
import unittest
from unittest import mock

from photoframe.collage import PhotoManager


class TestGooglePhotosScraperAndCache(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cache_path = os.path.join(self.tmp_dir.name, "album_cache.json")
        self.pm = PhotoManager(
            1920,
            1080,
            album_url="https://photos.app.goo.gl/TestAlbum999",
            cache_file=self.cache_path,
            auto_refresh=False,
        )

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_normalize_gphotos_url(self):
        self.assertEqual(PhotoManager.normalize_gphotos_url(""), "")
        self.assertEqual(PhotoManager.normalize_gphotos_url("   "), "")
        self.assertEqual(PhotoManager.normalize_gphotos_url("demo"), "")
        self.assertEqual(PhotoManager.normalize_gphotos_url("NONE"), "")

        self.assertEqual(
            PhotoManager.normalize_gphotos_url("AbCdEfGhIjKlMnOp1"),
            "https://photos.app.goo.gl/AbCdEfGhIjKlMnOp1",
        )
        self.assertEqual(
            PhotoManager.normalize_gphotos_url("https://photos.app.goo.gl/XyZ123"),
            "https://photos.app.goo.gl/XyZ123",
        )
        self.assertEqual(
            PhotoManager.normalize_gphotos_url("share/AF1Qip"),
            "https://photos.google.com/share/AF1Qip",
        )

    def test_parse_initial_page_photos_videos_and_pagination_tokens(self):
        """
        Verifies `_parse_initial_page` extracts Google Photos `lh3.googleusercontent.com/pw/`
        base URLs, identifies video items via key `"76647426"`, and extracts `page_token`,
        `album_key`, `auth_key`, and `WIZ_global_data` for `snAcKc` RPC pagination.
        """
        url_photo_1 = "https://lh3.googleusercontent.com/pw/AP1GczPhotoOne_LongIdentifierString_1234567890"
        url_photo_2 = "https://lh3.googleusercontent.com/pw/AP1GczPhotoTwo_LongIdentifierString_0987654321"
        url_video_1 = "https://lh3.googleusercontent.com/pw/AP1GczVideoOne_LongIdentifierString_1122334455"
        album_id = "AF1QipN_SampleSharedAlbumIdentifier_123456789012345"
        next_token = "CjkKMjRfc2FtcGxlX2NvbnRpbnVhdGlvbl90b2tlbl9mb3JfcGFnaW5hdGlvbl9ycGNfY2FsbB"

        ds1_obj = [
            None,
            [
                ["item1", [url_photo_1, 4032, 3024]],
                ["item2", [url_photo_2, 1920, 1080]],
                ["item3", [url_video_1, 1920, 1080], {"76647426": [15000]}],
            ],
            next_token,
            [album_id],
        ]
        sample_html = (
            'window.WIZ_global_data = {"FdrFJe": "12345", "cfb2h": "boq_photosuiserver"};\n'
            f"AF_initDataCallback({{key: 'ds:1', data: {json.dumps(ds1_obj)}, sideChannel: {{}}}});"
        )
        resolved_url = f"https://photos.google.com/share/{album_id}?key=SampleAuthKey_987654321"

        photos, videos, page_token, album_key, auth_key, wiz_data = self.pm._parse_initial_page(
            sample_html, resolved_url
        )
        self.assertEqual(photos, [url_photo_1, url_photo_2, url_video_1])
        self.assertEqual(videos, {url_video_1})
        self.assertEqual(page_token, next_token)
        self.assertEqual(album_key, album_id)
        self.assertEqual(auth_key, "SampleAuthKey_987654321")
        self.assertEqual(wiz_data.get("FdrFJe"), "12345")

    def test_url_cache_roundtrip_with_video_metadata(self):
        """
        Verifies `_save_cached_photos` and `_load_cached_photos` preserve both photo URLs
        (formatted with CDN dimensions) and video base URLs in the RAM JSON cache.
        """
        u1 = "https://lh3.googleusercontent.com/pw/AP1GczCacheTestPhoto1_123456789012345"
        u2 = "https://lh3.googleusercontent.com/pw/AP1GczCacheTestVideo2_123456789012345"
        self.pm._save_cached_photos([u1, u2], [u2])

        pm2 = PhotoManager(
            1920,
            1080,
            album_url="https://photos.app.goo.gl/TestAlbum999",
            cache_file=self.cache_path,
            auto_refresh=False,
        )
        loaded_urls, updated_at, has_videos = pm2._load_cached_photos()
        self.assertTrue(has_videos)
        self.assertGreater(updated_at, 0.0)
        self.assertEqual(len(loaded_urls), 2)
        self.assertTrue(loaded_urls[0].startswith(u1 + "=w"))
        self.assertTrue(pm2.is_video_source(loaded_urls[1]))
        self.assertFalse(pm2.is_video_source(loaded_urls[0]))

    def test_packaged_synthetic_test_media_and_remote_demo_links(self):
        """
        Verifies that packaged synthetic test images & videos in `demo_media/` and
        remote demo links in `CURATED_DEMO_URLS` are properly discovered.
        """
        self.assertEqual(len(PhotoManager.CURATED_DEMO_URLS), 24)
        self.assertTrue(all(u.startswith("https://") for u in PhotoManager.CURATED_DEMO_URLS))

        if os.path.isdir(PhotoManager.DEFAULT_DEMO_DIR):
            pm_local = PhotoManager(
                1920,
                1080,
                album_url="demo",
                local_dir=PhotoManager.DEFAULT_DEMO_DIR,
                auto_refresh=False,
            )
            local_items = pm_local.scan_local_directory(PhotoManager.DEFAULT_DEMO_DIR)
            self.assertGreaterEqual(len(local_items), 12)
            self.assertGreaterEqual(len(pm_local.video_bases), 2)

    def test_broken_unsplash_url_falls_back_to_local_synthetic_test_photo(self):
        """
        Verifies that when an Unsplash link (portrait or landscape) is broken or unreachable,
        `_get_fallback_test_photo_path` and `_download_raw_pil` replace the dead URL in
        `photo_sources` and return a matching-orientation local synthetic test photo from `demo_media/`.
        """
        broken_portrait = "https://images.unsplash.com/photo-broken-404?auto=format&fit=crop&w=720&h=1080&q=82"
        broken_landscape = "https://images.unsplash.com/photo-broken-404?auto=format&fit=crop&w=1080&h=720&q=82"

        pm_demo = PhotoManager(1920, 1080, album_url="demo", auto_refresh=False)
        pm_demo.photo_sources = [broken_portrait, broken_landscape]

        fb_port = pm_demo._get_fallback_test_photo_path(broken_portrait)
        fb_land = pm_demo._get_fallback_test_photo_path(broken_landscape)

        self.assertIsNotNone(fb_port)
        self.assertIsNotNone(fb_land)
        self.assertTrue(os.path.exists(fb_port))
        self.assertTrue(os.path.exists(fb_land))
        self.assertTrue(os.path.basename(fb_port).startswith("p"))
        self.assertTrue(os.path.basename(fb_land).startswith("l"))
        # Broken Unsplash URLs must be replaced in photo_sources with the local fallback paths
        self.assertNotIn(broken_portrait, pm_demo.photo_sources)
        self.assertNotIn(broken_landscape, pm_demo.photo_sources)

    def test_extract_item_metadata_prefers_taken_timestamp(self):
        u_taken = "https://lh3.googleusercontent.com/pw/AP1GczTakenTsItem_1234567890"
        u_added_only = "https://lh3.googleusercontent.com/pw/AP1GczAddedOnlyItem_1234567890"
        u_none = "https://lh3.googleusercontent.com/pw/AP1GczNoTsItem_1234567890"
        # Capture timestamp it[2] wins over later album-added timestamp it[5]
        self.assertEqual(
            PhotoManager._extract_item_metadata(["id1", [u_taken, 1000, 800], 1700000000000, None, None, 1795400000000]),
            (u_taken, False, 1700000000000),
        )
        # Falls back to it[5] when it[2] is 0 or None
        self.assertEqual(
            PhotoManager._extract_item_metadata(["id2", [u_added_only, 1000, 800], 0, None, {"76647426": [1]}, 1712345000000]),
            (u_added_only, True, 1712345000000),
        )
        self.assertEqual(
            PhotoManager._extract_item_metadata(["id3", [u_none, 1000, 800]]),
            (u_none, False, 0),
        )

    def test_quick_refresh_recent_and_expiry_lifecycle(self):
        """
        Verifies quick_refresh_recent ranks by photo taken time it[2] (so newly uploaded
        old photos rank below recently taken photos), follows oldest-first RPC pages,
        ignores legacy upload-time caches without recent_ts_mode="taken", persists new
        recent_items, and reverts cleanly on stop or expiry.
        """
        u_old_newly_uploaded = "https://lh3.googleusercontent.com/pw/AP1GczOldBackfill_1234567890"
        u_mid = "https://lh3.googleusercontent.com/pw/AP1GczMidTaken_123456789012345"
        u_newest = "https://lh3.googleusercontent.com/pw/AP1GczNewestTaken_12345678901"
        album_id = "AF1QipN_RecentAlbum_123456"

        ds1_obj = [
            None,
            [
                # Old photo (taken 2020) freshly uploaded in 2026: must rank BELOW 2025/2026 shots
                ["i1", [u_old_newly_uploaded, 1000, 800], 1600000000000, None, None, 1795500000000],
                ["i2", [u_mid, 1000, 800], 1750000000000, None, None, 1750000100000],
            ],
            "PAGE_TOKEN_2",
            [album_id],
        ]
        html_page1 = (
            'window.WIZ_global_data = {"FdrFJe": "111", "cfb2h": "b1", "SNlM0e": "a1"};\n'
            f"AF_initDataCallback({{key: 'ds:1', data: {json.dumps(ds1_obj)}, sideChannel: {{}}}});"
        )
        rpc_inner = json.dumps([
            None,
            [
                ["i3", [u_newest, 1000, 800], 1795400000000, None, {"76647426": [5000]}, 1795400500000],
            ],
            None,
        ])
        rpc_body = ')]}\'\n' + json.dumps([["wrb.fr", "snAcKc", rpc_inner]])

        class _FakeResp:
            def __init__(self, payload: str, url: str = ""):
                self._data = payload.encode("utf-8")
                self._url = url
            def read(self):
                return self._data
            def geturl(self):
                return self._url
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        def fake_urlopen(req, context=None, timeout=15):
            req_url = req.full_url if hasattr(req, "full_url") else str(req)
            if "batchexecute" in req_url:
                return _FakeResp(rpc_body, req_url)
            return _FakeResp(html_page1, f"https://photos.google.com/share/{album_id}?key=AuthK")

        # Legacy cache without recent_ts_mode="taken" must not restore upload timestamps
        with open(self.cache_path, "w", encoding="utf-8") as f:
            json.dump({
                "album_url": self.pm.gphotos_url,
                "urls": [u_old_newly_uploaded, u_mid],
                "videos": [],
                "recent_items": [[u_old_newly_uploaded, 1795500000000]],
                "updated_at": time.time(),
            }, f)
        self.pm._load_cached_photos()
        self.assertEqual(self.pm._item_added_ts, {})

        cdn_suffix = f"=w{self.pm.cdn_w}-h{self.pm.cdn_h}"
        self.pm.photo_sources = [f"{u_old_newly_uploaded}{cdn_suffix}", f"{u_mid}{cdn_suffix}"]
        self.pm.prefetched_surface = object()

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            recent = self.pm.quick_refresh_recent(max_items=40)

        self.assertEqual(
            [u.split("=")[0] for u in recent],
            [u_newest, u_mid, u_old_newly_uploaded],
        )
        self.assertTrue(self.pm.is_video_source(f"{u_newest}{cdn_suffix}"))
        self.assertIn(f"{u_newest}{cdn_suffix}", self.pm.photo_sources)

        # Cache reload preserves recent_items when recent_ts_mode == "taken"
        pm_reloaded = PhotoManager(
            1920, 1080,
            album_url="https://photos.app.goo.gl/TestAlbum999",
            cache_file=self.cache_path,
            auto_refresh=False,
        )
        pm_reloaded._load_cached_photos()
        self.assertEqual(
            [u.split("=")[0] for u in pm_reloaded._recent_sources],
            [u_newest, u_mid, u_old_newly_uploaded],
        )

        # Activation -> pops newest-taken first, Stop -> reverts to full album & flushes prefetch
        with self.pm._sources_lock:
            self.pm._recent_mode_until = time.time() + 300.0
            self.pm._recent_index = 0
        self.assertEqual(self.pm._pop_next_source_url().split("=")[0], u_newest)
        self.assertEqual(self.pm._pop_next_source_url().split("=")[0], u_mid)
        self.assertTrue(self.pm.get_recent_mode_status()["recent_mode_active"])
        self.assertGreater(self.pm.get_recent_mode_status()["recent_mode_remaining_sec"], 0)

        self.pm.prefetched_surface = object()
        self.assertTrue(self.pm.stop_recent_mode())
        self.assertIsNone(self.pm.prefetched_surface)
        self.assertFalse(self.pm.is_recent_mode_active())

        # Natural expiry clears prefetched slide and reverts
        with self.pm._sources_lock:
            self.pm._recent_mode_until = time.time() - 1.0
        self.pm.prefetched_surface = object()
        self.assertTrue(self.pm.check_recent_mode_expiry())
        self.assertIsNone(self.pm.prefetched_surface)
        self.assertFalse(self.pm.get_recent_mode_status()["recent_mode_active"])
        self.assertTrue(self.pm.consume_recent_expiry_notification())
        self.assertFalse(self.pm.consume_recent_expiry_notification())

    def test_ds1_structured_title_and_quick_refresh_backfill(self):
        pic_url = "https://lh3.googleusercontent.com/pw/DS1TITLE_PIC1"
        payload = json.dumps([
            "tok",
            [[
                "id1",
                [pic_url, 1080, 1080],
                1795000000000,
                "",
                0,
                [],
                0,
                [],
                [],
                [],
                [],
                0,
            ]],
            None,
            ["key0", "美兔窝"],
        ])
        html = (
            "<title>Google Photos</title>"
            f"<script>AF_initDataCallback({{key: 'ds:1', hash: '1', data:{payload}, sideChannel: {{}}}});</script>"
        )
        self.pm._parse_initial_page_with_timestamps(html)
        self.assertEqual(self.pm.album_title, "美兔窝")

        class _FakeResp:
            def __init__(self, body_str, final_u):
                self._b = body_str.encode("utf-8")
                self._u = final_u

            def read(self):
                return self._b

            def geturl(self):
                return self._u

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        self.pm.album_title = ""
        connected = []
        self.pm.on_album_connected = lambda u, t, p="": connected.append((u, t, p))
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(html, self.pm.gphotos_url)):
            self.pm.quick_refresh_recent(max_items=10)
        self.assertTrue(connected)
        self.assertEqual(connected[-1][1], "美兔窝")

    def test_normalize_gphotos_albums_and_format_multi_title(self):
        self.assertEqual(PhotoManager.normalize_gphotos_albums(None), [])
        self.assertEqual(PhotoManager.normalize_gphotos_albums("demo"), [])
        self.assertEqual(
            PhotoManager.normalize_gphotos_albums(
                "https://photos.app.goo.gl/AlbumA1\nhttps://photos.app.goo.gl/AlbumB2, AlbumA1"
            ),
            [
                "https://photos.app.goo.gl/AlbumA1",
                "https://photos.app.goo.gl/AlbumB2",
            ],
        )
        self.assertEqual(
            PhotoManager.format_multi_album_title(
                ["https://photos.app.goo.gl/A1", "https://photos.app.goo.gl/B2"],
                {"https://photos.app.goo.gl/A1": "Family", "https://photos.app.goo.gl/B2": "Travel"},
            ),
            "Family + Travel",
        )
        self.assertEqual(
            PhotoManager.format_multi_album_title(
                ["https://photos.app.goo.gl/A1", "https://photos.app.goo.gl/B2", "https://photos.app.goo.gl/C3"],
                {"https://photos.app.goo.gl/A1": "Family", "https://photos.app.goo.gl/B2": "Travel", "https://photos.app.goo.gl/C3": "Pets"},
            ),
            "Family, Travel + 1",
        )

    def test_multi_album_fetch_combined_pool_cache_and_recent_mode(self):
        url_a = "https://photos.app.goo.gl/MultiAlbumA111"
        url_b = "https://photos.app.goo.gl/MultiAlbumB222"
        pm = PhotoManager(
            1920,
            1080,
            album_url=url_a,
            album_urls=[url_a, url_b],
            shuffle=False,
            cache_file=self.cache_path,
            auto_refresh=False,
        )

        p_a = "https://lh3.googleusercontent.com/pw/AP1GczMultiPhotoA1_1234567890"
        p_shared = "https://lh3.googleusercontent.com/pw/AP1GczMultiShared_1234567890"
        p_b = "https://lh3.googleusercontent.com/pw/AP1GczMultiPhotoB2_1234567890"

        def _make_html(title: str, items: list) -> str:
            ds1_obj = [None, items, None, [f"KEY_{title}", title]]
            return (
                f"<html><head><title>{title} - Google Photos</title></head><body>"
                'window.WIZ_global_data = {"FdrFJe": "1"};\n'
                f"AF_initDataCallback({{key: 'ds:1', data: {json.dumps(ds1_obj)}, sideChannel: {{}}}});"
                "</body></html>"
            )

        html_a = _make_html("Family", [
            ["id1", [p_a, 1920, 1080], 1780000000000, None, 1790000000000],
            ["id_s", [p_shared, 1920, 1080], 1785000000000, None, 1790000000000],
        ])
        html_b = _make_html("Travel", [
            ["id_s2", [p_shared, 1920, 1080], 1785000000000, None, 1791000000000],
            ["id2", [p_b, 1920, 1080], 1796000000000, None, 1796000000000],
        ])

        class _Resp:
            def __init__(self, body: str, final_u: str):
                self._b = body.encode("utf-8")
                self._u = final_u

            def read(self):
                return self._b

            def geturl(self):
                return self._u

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, *args, **kwargs):
            u = req.full_url if hasattr(req, "full_url") else str(req)
            if "MultiAlbumA111" in u:
                return _Resp(html_a, url_a)
            return _Resp(html_b, url_b)

        connected = []
        pm.on_album_connected = lambda u, t, p="": connected.append((u, t, p))
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            pm.refresh_sources()

        # Combined deduplicated pool: p_a, p_shared, p_b (3 unique items, not 4)
        self.assertEqual(len(pm.photo_sources), 3)
        bases = [u.split("=")[0] for u in pm.photo_sources]
        self.assertEqual(bases, [p_a, p_shared, p_b])
        self.assertEqual(pm.album_title, "Family + Travel")
        self.assertEqual(pm.album_titles.get(url_a), "Family")
        self.assertEqual(pm.album_titles.get(url_b), "Travel")
        self.assertEqual({u: t for u, t, _ in connected}, {url_a: "Family", url_b: "Travel"})

        # Cache hits with matching album_urls and invalidates when set changes
        cached_urls, _, _ = pm._load_cached_photos()
        self.assertEqual(len(cached_urls), 3)
        pm_changed = PhotoManager(
            1920, 1080, album_url=url_a, album_urls=[url_a], cache_file=self.cache_path, auto_refresh=False
        )
        invalidated_urls, _, _ = pm_changed._load_cached_photos()
        self.assertEqual(invalidated_urls, [])

        # Global newest-taken ranking in quick_refresh_recent across both albums
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            recent = pm.quick_refresh_recent(max_items=10)
        self.assertEqual([u.split("=")[0] for u in recent], [p_b, p_shared, p_a])

    def test_timeline_heatmap_aggregates_creation_dates_and_shown_counts(self):
        u_jan = "https://lh3.googleusercontent.com/pw/AP1GczJan2024_1234567890"
        u_mar = "https://lh3.googleusercontent.com/pw/AP1GczMar2024_1234567890"
        u_mar2 = "https://lh3.googleusercontent.com/pw/AP1GczMar2024B_123456789"
        cdn = f"=w{self.pm.cdn_w}-h{self.pm.cdn_h}"

        self.pm.photo_sources = [f"{u_jan}{cdn}", f"{u_mar}{cdn}", f"{u_mar2}{cdn}"]
        self.pm._item_added_ts = {
            u_jan: 1705276800000,   # 2024-01-15 UTC (ms)
            u_mar: 1710460800000,   # 2024-03-15 UTC (ms)
            u_mar2: 1711065600000,  # 2024-03-22 UTC (ms)
        }
        self.pm.record_media_shown([f"{u_jan}{cdn}", f"{u_mar}{cdn}", f"{u_mar}{cdn}"])

        hm = self.pm.get_timeline_heatmap()
        self.assertEqual(hm["granularity"], "month")
        self.assertEqual(hm["total_library"], 3)
        self.assertEqual(hm["dated_count"], 3)
        self.assertEqual(hm["shown_unique"], 2)
        self.assertEqual(hm["total_plays"], 3)
        self.assertEqual(hm["earliest_date"], "2024-01-15")
        self.assertEqual(hm["latest_date"], "2024-03-22")

        by_lbl = {b["label"]: b for b in hm["buckets"]}
        self.assertEqual(list(by_lbl.keys()), ["2024-01", "2024-02", "2024-03"])
        self.assertEqual(by_lbl["2024-01"], {"label": "2024-01", "total": 1, "shown": 1, "plays": 1})
        self.assertEqual(by_lbl["2024-02"], {"label": "2024-02", "total": 0, "shown": 0, "plays": 0})
        self.assertEqual(by_lbl["2024-03"], {"label": "2024-03", "total": 2, "shown": 1, "plays": 2})

        # Verify cache roundtrip persists full item_timestamps and shown_counts
        self.pm._save_cached_photos([u_jan, u_mar, u_mar2], [])
        pm_reloaded = PhotoManager(
            1920,
            1080,
            album_url="https://photos.app.goo.gl/TestAlbum999",
            cache_file=self.cache_path,
            auto_refresh=False,
        )
        loaded_urls, _, has_full = pm_reloaded._load_cached_photos()
        self.assertTrue(has_full)
        pm_reloaded.photo_sources = loaded_urls
        hm_reloaded = pm_reloaded.get_timeline_heatmap()
        self.assertEqual(hm_reloaded["shown_unique"], 2)
        self.assertEqual(hm_reloaded["total_plays"], 3)

    def test_fair_shuffle_coverage_wrap_boundary_and_video_skip_no_deadlock(self):
        """
        Verifies:
        1. `_fair_shuffle_urls()` orders by least-shown count tier and guards wrap boundary.
        2. Wrapping around in `video_mode='skip'` completes without re-entering `_sources_lock`
           (no deadlock) and pushes video URLs behind photos.
        """
        pm = PhotoManager(1920, 1080, album_url="demo", shuffle=True, cache_file=self.cache_path, auto_refresh=False)
        items = [f"https://lh3.googleusercontent.com/pw/AP1Fair{i:03d}=w1920-h1080" for i in range(24)]
        for i in range(12):
            pm._shown_counts[items[i].split("=")[0]] = 3
        pm.photo_sources = pm._fair_shuffle_urls(items)
        pm.current_index = 0

        first12 = [pm._pop_next_source_url() for _ in range(12)]
        self.assertEqual({int(u.split("AP1Fair")[1].split("=")[0]) for u in first12}, set(range(12, 24)))
        for u in first12:
            pm.record_media_shown([u])

        second12 = [pm._pop_next_source_url() for _ in range(12)]
        self.assertEqual({int(u.split("AP1Fair")[1].split("=")[0]) for u in second12}, set(range(0, 12)))
        last_base_cycle1 = second12[-1].split("=")[0]
        first_wrap = pm._pop_next_source_url()
        self.assertNotEqual(first_wrap.split("=")[0], last_base_cycle1)

        # video_mode='skip' wrap-around deadlock & deprioritization test
        pm_skip = PhotoManager(
            1920, 1080, album_url="demo", shuffle=True, video_mode="skip", cache_file=self.cache_path, auto_refresh=False
        )
        photos = [f"https://lh3.googleusercontent.com/pw/AP1SkipP{i}=w1920-h1080" for i in range(6)]
        videos = [f"https://lh3.googleusercontent.com/pw/AP1SkipV{i}=w1920-h1080" for i in range(4)]
        pm_skip.video_bases = {v.split("=")[0] for v in videos}
        pm_skip.photo_sources = photos + videos
        pm_skip.current_index = len(pm_skip.photo_sources)

        import threading
        holder = {}
        errs = []

        def run_wrap():
            try:
                holder["pulled"] = [pm_skip._pop_next_source_url() for _ in range(10)]
            except Exception as exc:
                errs.append(exc)

        t = threading.Thread(target=run_wrap, daemon=True)
        t.start()
        t.join(timeout=2.0)
        self.assertFalse(t.is_alive(), "Deadlock detected during video_mode='skip' wrap-around!")
        self.assertEqual(errs, [])
        pulled = holder["pulled"]
        self.assertTrue(all(not pm_skip.is_video_source(u) for u in pulled[:6]))
        self.assertTrue(all(pm_skip.is_video_source(u) for u in pulled[6:]))

    def test_background_sync_paginates_past_100_pages(self):
        """Ensures full Google Photos album pagination proceeds beyond the old 100-page limit (up to 500)."""
        self.pm.shuffle = False
        self.pm.photo_sources = ["https://lh3.googleusercontent.com/pw/AP1P0=w1920-h1080"]
        page_counter = {"n": 0}

        def fake_fetch_rpc(akey, tok, auth_key, wiz_data):
            page_counter["n"] += 1
            n = page_counter["n"]
            next_tok = f"tok_{n + 1}" if n < 120 else None
            return next_tok, [(f"https://lh3.googleusercontent.com/pw/AP1Pag_{n}", False, 0)]

        with mock.patch.object(self.pm, "_fetch_rpc_page", side_effect=fake_fetch_rpc), \
             mock.patch("time.sleep"):
            self.pm._sync_album_in_background(
                "https://photos.app.goo.gl/TestAlbum999",
                initial_token="tok_1",
                album_key="AKEY",
                auth_key="AUTH",
                wiz_data={},
                initial_photos=list(self.pm.photo_sources),
            )

        self.assertEqual(page_counter["n"], 120)
        self.assertEqual(len(self.pm.photo_sources), 121)

    def test_real_album_403_does_not_return_demo_photo_evicts_dead_url_and_resyncs(self):
        """HTTP 403 on a real Google Photos album must never return synthetic demo media, must evict dead URL, and must trigger resync after 5 hits."""
        import urllib.error
        pm = PhotoManager(
            1920,
            1080,
            album_url="https://photos.app.goo.gl/RealAlbum123",
            cache_file=self.cache_path,
            auto_refresh=False,
        )
        dead_urls = [f"https://lh3.googleusercontent.com/pw/AP1Dead{i}=w1920-h1080" for i in range(6)]
        live_url = "https://lh3.googleusercontent.com/pw/AP1Live0=w1920-h1080"
        pm.photo_sources = [dead_urls[0], live_url] + dead_urls[1:]
        pm.current_index = 2  # past dead_urls[0] and live_url

        sync_calls = []

        def fake_urlopen(req, context=None, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", hdrs=None, fp=None)

        with mock.patch("photoframe.gphotos.urllib.request.urlopen", side_effect=fake_urlopen), \
             mock.patch.object(pm, "_start_background_sync", side_effect=lambda *a, **kw: sync_calls.append(a)):
            for u in dead_urls[:5]:
                res = pm._download_raw_pil(u)
                self.assertIsNone(res)

        # dead_urls[0..4] evicted, only live_url + dead_urls[5] remain, current_index shifted cleanly
        self.assertNotIn(dead_urls[0], pm.photo_sources)
        self.assertIn(live_url, pm.photo_sources)
        self.assertEqual(pm.current_index, 1)
        self.assertEqual(len(sync_calls), 1)

    def test_full_refresh_reconciliation_prunes_stale_urls_unless_rpc_error(self):
        """Full refresh removes URLs absent from live album while preserving order/shown_counts, but never prunes after an RPC error."""
        pm = PhotoManager(
            1920,
            1080,
            album_url="https://photos.app.goo.gl/RealAlbumXYZ",
            shuffle=True,
            cache_file=self.cache_path,
            auto_refresh=False,
        )
        pm.photo_sources = [
            "https://lh3.googleusercontent.com/pw/AP1KeepA=w1920-h1080",
            "https://lh3.googleusercontent.com/pw/AP1Stale1=w1920-h1080",
            "https://lh3.googleusercontent.com/pw/AP1KeepB=w1920-h1080",
        ]
        pm.current_index = 2
        pm._shown_counts["https://lh3.googleusercontent.com/pw/AP1KeepA"] = 5

        class FakeResp:
            def __init__(self, url, body):
                self._u = url
                self._b = body.encode("utf-8")

            def geturl(self):
                return self._u

            def read(self):
                return self._b

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_parse(html, final_url, source_album_url=None):
            return (
                ["https://lh3.googleusercontent.com/pw/AP1KeepA"],
                set(),
                "tok_2",
                "AKEY",
                "AUTH",
                {},
                {},
            )

        with mock.patch("photoframe.gphotos.urllib.request.urlopen", return_value=FakeResp("https://photos.app.goo.gl/RealAlbumXYZ", "<html/>")), \
             mock.patch.object(pm, "_parse_initial_page_with_timestamps", side_effect=fake_parse), \
             mock.patch("time.sleep"):
            # Case 1: RPC error -> must NOT prune AP1Stale1
            with mock.patch.object(pm, "_fetch_rpc_page", side_effect=RuntimeError("network blip")):
                pm._sync_album_in_background("https://photos.app.goo.gl/RealAlbumXYZ")
            self.assertIn("https://lh3.googleusercontent.com/pw/AP1Stale1=w1920-h1080", pm.photo_sources)

            # Case 2: Clean RPC completion -> AP1Stale1 pruned, KeepA & KeepB order preserved, NewItem inserted, current_index shifted 2 -> 1
            def ok_rpc(akey, tok, auth_key, wiz_data):
                return None, [
                    ("https://lh3.googleusercontent.com/pw/AP1KeepB", False, 0),
                    ("https://lh3.googleusercontent.com/pw/AP1NewItem", False, 0),
                ]

            with mock.patch.object(pm, "_fetch_rpc_page", side_effect=ok_rpc):
                pm._sync_album_in_background("https://photos.app.goo.gl/RealAlbumXYZ")

        bases = [u.split("=")[0] for u in pm.photo_sources]
        self.assertNotIn("https://lh3.googleusercontent.com/pw/AP1Stale1", bases)
        self.assertIn("https://lh3.googleusercontent.com/pw/AP1KeepA", bases)
        self.assertIn("https://lh3.googleusercontent.com/pw/AP1KeepB", bases)
        self.assertIn("https://lh3.googleusercontent.com/pw/AP1NewItem", bases)
        self.assertLess(bases.index("https://lh3.googleusercontent.com/pw/AP1KeepA"), bases.index("https://lh3.googleusercontent.com/pw/AP1KeepB"))
        self.assertEqual(pm._shown_counts["https://lh3.googleusercontent.com/pw/AP1KeepA"], 5)
        self.assertEqual(pm.current_index, 1)


if __name__ == "__main__":
    unittest.main()
