import random
import unittest
from typing import Optional, Tuple

from photoframe.collage import PIL_AVAILABLE, Image, PhotoManager


class FakeImage:
    """
    Lightweight, zero-dependency image double used when Pillow is not installed on the test host
    or for deterministic synthetic edge-energy & smart-crop tests.
    """

    def __init__(
        self,
        width: int,
        height: int,
        hotspot: Optional[Tuple[float, float]] = None,
        crop_box: Optional[Tuple[int, int, int, int]] = None,
    ):
        self.width = width
        self.height = height
        self.hotspot = hotspot
        self.crop_box = crop_box

    @property
    def size(self) -> Tuple[int, int]:
        return (self.width, self.height)

    def get_edge_bytes(self, thumb_sz: int = 48) -> bytes:
        buf = bytearray(thumb_sz * thumb_sz)
        if self.hotspot is not None:
            hx = int(round(self.hotspot[0] * (thumb_sz - 1)))
            hy = int(round(self.hotspot[1] * (thumb_sz - 1)))
            for dy in range(-3, 4):
                for dx in range(-3, 4):
                    px = max(0, min(thumb_sz - 1, hx + dx))
                    py = max(0, min(thumb_sz - 1, hy + dy))
                    buf[py * thumb_sz + px] = 240
        return bytes(buf)

    def crop_fit(self, size: Tuple[int, int], centering: Tuple[float, float] = (0.5, 0.5)) -> "FakeImage":
        target_w, target_h = size
        target_aspect = target_w / max(1, target_h)
        src_aspect = self.width / max(1, self.height)
        if src_aspect > target_aspect:
            crop_h = self.height
            crop_w = int(round(crop_h * target_aspect))
        else:
            crop_w = self.width
            crop_h = int(round(crop_w / target_aspect))
        left = int(round((self.width - crop_w) * centering[0]))
        top = int(round((self.height - crop_h) * centering[1]))
        return FakeImage(
            target_w,
            target_h,
            hotspot=self.hotspot,
            crop_box=(left, top, left + crop_w, top + crop_h),
        )

    def resize(self, size: Tuple[int, int], *args, **kwargs) -> "FakeImage":
        return FakeImage(size[0], size[1], hotspot=self.hotspot, crop_box=self.crop_box)

    def paste(self, other: "FakeImage", pos: Tuple[int, int], *args, **kwargs):
        pass


class TestCollageGeometryAndSmartCrop(unittest.TestCase):
    EXPECTED_TILE_COUNTS = {
        "stack-2": 2,
        "stack-3": 3,
        "bento-4": 4,
        "grid-trio": 3,
        "grid-classic-5": 5,
        "grid-mosaic-7": 7,
        "grid-sidebar-9": 9,
        "grid-mondrian-8": 8,
        "grid-3-2-3": 8,
    }

    def _assert_valid_grid_cells(self, cells, canvas_w: int, canvas_h: int, style: str):
        pad = 14
        gap = 10
        self.assertEqual(
            len(cells),
            self.EXPECTED_TILE_COUNTS[style],
            f"Style {style} expected {self.EXPECTED_TILE_COUNTS[style]} cells, got {len(cells)}",
        )

        # Bounding box and even-dimension checks
        min_x = min(x for x, y, w, h in cells)
        min_y = min(y for x, y, w, h in cells)
        max_r = max(x + w for x, y, w, h in cells)
        max_b = max(y + h for x, y, w, h in cells)

        self.assertEqual(min_x, pad, f"{style}: left margin should be {pad}px")
        self.assertEqual(min_y, pad, f"{style}: top margin should be {pad}px")
        self.assertLessEqual( abs(max_r - (canvas_w - pad)), 2, f"{style}: right margin mismatch")
        self.assertLessEqual(abs(max_b - (canvas_h - pad)), 2, f"{style}: bottom margin mismatch")

        for idx, (x, y, w, h) in enumerate(cells):
            self.assertGreater(w, 60, f"{style} tile {idx} width too small: {w}")
            self.assertGreater(h, 60, f"{style} tile {idx} height too small: {h}")
            self.assertEqual(w % 2, 0, f"{style} tile {idx} width {w} must be even for FFmpeg")
            self.assertEqual(h % 2, 0, f"{style} tile {idx} height {h} must be even for FFmpeg")

        # Pairwise non-overlap and 10px inner gap verification
        for i in range(len(cells)):
            x1, y1, w1, h1 = cells[i]
            r1, b1 = x1 + w1, y1 + h1
            for j in range(i + 1, len(cells)):
                x2, y2, w2, h2 = cells[j]
                r2, b2 = x2 + w2, y2 + h2
                overlap_x = min(r1, r2) - max(x1, x2)
                overlap_y = min(b1, b2) - max(y1, y2)
                self.assertFalse(
                    overlap_x > 0 and overlap_y > 0,
                    f"{style}: tiles {i} {(x1, y1, w1, h1)} and {j} {(x2, y2, w2, h2)} overlap!",
                )
                # If horizontally adjacent (share vertical overlap) and close, gap must be 10px
                if overlap_y > 0:
                    h_dist = max(x1, x2) - min(r1, r2)
                    if h_dist < 40:
                        self.assertEqual(h_dist, gap, f"{style}: horizontal gap between tiles {i} & {j} is {h_dist} != {gap}")
                # If vertically adjacent (share horizontal overlap) and close, gap must be 10px
                if overlap_x > 0:
                    v_dist = max(y1, y2) - min(b1, b2)
                    if v_dist < 40:
                        self.assertEqual(v_dist, gap, f"{style}: vertical gap between tiles {i} & {j} is {v_dist} != {gap}")

    def test_horizontal_1920x1080_all_templates_geometry_and_natural_aspect_ratios(self):
        """
        Verifies all 9 collage templates in Horizontal (`0°/180°`, `1920x1080`) orientation
        have exact 14px margins, 10px gaps, and natural Portrait (`~3:4`) and Landscape (`~4:3–16:9`)
        tile aspect ratios so photos never suffer extreme cropping.
        """
        random.seed(42)
        pm = PhotoManager(1920, 1080, album_url="demo", auto_refresh=False)
        for style in PhotoManager.COLLAGE_STYLES:
            for trial in range(6):
                cells = pm._get_grid_template_cells(style)
                self._assert_valid_grid_cells(cells, 1920, 1080, style)
                for idx, (x, y, w, h) in enumerate(cells):
                    aspect = w / h
                    if h > w:
                        # Portrait tile on horizontal screen: must be natural 3:4 / 4:5 range
                        self.assertGreaterEqual(
                            aspect, 0.58, f"{style} (trial {trial}) portrait tile {idx} too skinny: {w}x{h} ({aspect:.2f})"
                        )
                        self.assertLessEqual(
                            aspect, 0.92, f"{style} (trial {trial}) portrait tile {idx} too square: {w}x{h} ({aspect:.2f})"
                        )
                    else:
                        # Landscape tile on horizontal screen: full-height hero tiles (h >= 1000) are ~1.03+,
                        # while split-height landscape tiles (h < 1000) are natural 4:3 to 16:9 (1.30 to 2.05)
                        min_land_aspect = 1.02 if h >= 1000 else 1.30
                        self.assertGreaterEqual(
                            aspect, min_land_aspect, f"{style} (trial {trial}) landscape tile {idx} too boxy: {w}x{h} ({aspect:.2f})"
                        )
                        self.assertLessEqual(
                            aspect, 2.05, f"{style} (trial {trial}) landscape tile {idx} too wide: {w}x{h} ({aspect:.2f})"
                        )

    def test_portrait_1080x1920_all_templates_geometry(self):
        """
        Verifies all 9 collage templates in Portrait (`90°/270°`, `1080x1920`) orientation
        maintain exact 14px margins, 10px inner gaps, even dimensions, and zero overlaps.
        """
        random.seed(99)
        pm = PhotoManager(1080, 1920, album_url="demo", auto_refresh=False)
        for style in PhotoManager.COLLAGE_STYLES:
            for _ in range(4):
                cells = pm._get_grid_template_cells(style)
                self._assert_valid_grid_cells(cells, 1080, 1920, style)

    def test_core_content_centering_priors_and_subject_detection(self):
        """
        Verifies `_compute_core_content_centering` uses upper-middle prior `(0.50, 0.38)` for
        portrait photos (protecting heads/faces) and `(0.50, 0.46)` for landscape photos, and
        shifts toward high-contrast subject regions while clamping to safe bounds.
        """
        # 1. Flat image without edges falls back to ergonomic photographic priors
        flat_portrait = FakeImage(1200, 1600, hotspot=None)
        flat_landscape = FakeImage(1600, 1200, hotspot=None)
        self.assertEqual(PhotoManager._compute_core_content_centering(flat_portrait, 780, 1052), (0.50, 0.38))
        self.assertEqual(PhotoManager._compute_core_content_centering(flat_landscape, 1094, 520), (0.50, 0.46))

        # 2. Portrait image with subject near upper-left (0.20, 0.20) shifts crop center up and left
        subj_portrait = FakeImage(1200, 1600, hotspot=(0.20, 0.20))
        cx, cy = PhotoManager._compute_core_content_centering(subj_portrait, 780, 1052)
        self.assertLess(cx, 0.42)
        self.assertLess(cy, 0.32)
        self.assertGreaterEqual(cx, 0.20)
        self.assertGreaterEqual(cy, 0.18)

        # 3. Landscape image with subject near right-bottom (0.85, 0.75) shifts crop center right and down
        subj_landscape = FakeImage(1920, 1080, hotspot=(0.85, 0.75))
        cx2, cy2 = PhotoManager._compute_core_content_centering(subj_landscape, 840, 520)
        self.assertGreater(cx2, 0.58)
        self.assertGreater(cy2, 0.55)
        self.assertLessEqual(cx2, 0.80)
        self.assertLessEqual(cy2, 0.78)

    def test_smart_crop_fit_preserves_aspect_ratio_without_stretching(self):
        """
        Verifies `_smart_crop_fit` crops only the excess axis to match the target tile `(w, h)`
        aspect ratio and biases the crop box toward the detected subject.
        """
        # Portrait 1200x1800 (2:3) fitted into a 3:4 tile (750x1000)
        img_top = FakeImage(1200, 1800, hotspot=(0.50, 0.18))
        img_bot = FakeImage(1200, 1800, hotspot=(0.50, 0.80))
        fitted_top = PhotoManager._smart_crop_fit(img_top, 750, 1000)
        fitted_bot = PhotoManager._smart_crop_fit(img_bot, 750, 1000)

        self.assertEqual((fitted_top.width, fitted_top.height), (750, 1000))
        self.assertEqual((fitted_bot.width, fitted_bot.height), (750, 1000))
        # Crop box width should be full 1200, height should be 1600 (3:4), and top offset should be smaller for img_top
        self.assertIsNotNone(fitted_top.crop_box)
        self.assertEqual(fitted_top.crop_box[2] - fitted_top.crop_box[0], 1200)
        self.assertEqual(fitted_top.crop_box[3] - fitted_top.crop_box[1], 1600)
        self.assertLess(fitted_top.crop_box[1], fitted_bot.crop_box[1])

        if PIL_AVAILABLE and Image is not None:
            real_img = Image.new("RGB", (1600, 1200), (40, 80, 120))
            real_fitted = PhotoManager._smart_crop_fit(real_img, 800, 450)
            self.assertEqual(real_fitted.size, (800, 450))

    def test_compose_single_photo_fit_modes(self):
        """
        Verifies `_compose_single_photo` handles `cover`, `contain`, and `contain-blur`
        correctly for both matching and non-matching orientations.
        """
        pm = PhotoManager(1920, 1080, album_url="demo", photo_fit="cover", auto_refresh=False)
        land_img = FakeImage(1600, 1200)
        canvas, rects = pm._compose_single_photo(land_img)
        self.assertEqual(rects, [(0, 0, 1920, 1080)])

        # Portrait single photo on 1920x1080 horizontal screen in `contain` mode
        pm.photo_fit = "contain"
        port_img = FakeImage(1080, 1440)
        _, rects_port = pm._compose_single_photo(port_img)
        self.assertEqual(len(rects_port), 1)
        rx, ry, rw, rh = rects_port[0]
        self.assertEqual(rh, 1080)
        self.assertEqual(rw, 810)
        self.assertEqual(rx, (1920 - 810) // 2)
        self.assertEqual(ry, 0)


class TestPhotoWallLayout(unittest.TestCase):
    def _assert_photo_wall_invariants(self, slots, canvas_w: int, canvas_h: int, expected_count: int, label: str):
        self.assertEqual(len(slots), expected_count, f"{label}: unexpected card count")
        self.assertLessEqual(len(slots), PhotoManager.PHOTO_WALL_MAX_ITEMS)
        for idx, slot in enumerate(slots):
            cx, cy, cw, ch = slot["card"]
            px, py, pw, ph = slot["photo"]
            self.assertGreaterEqual(cx, 10, f"{label} card {idx} touches left edge")
            self.assertGreaterEqual(cy, 10, f"{label} card {idx} touches top edge")
            self.assertLessEqual(cx + cw, canvas_w - 10, f"{label} card {idx} exceeds right margin")
            self.assertLessEqual(cy + ch, canvas_h - 10, f"{label} card {idx} exceeds bottom margin")
            self.assertGreater(cw, 40)
            self.assertGreater(ch, 40)
            # Inner photo rect strictly inside card with thicker bottom Polaroid chin
            top_b = py - cy
            bot_b = (cy + ch) - (py + ph)
            left_b = px - cx
            right_b = (cx + cw) - (px + pw)
            self.assertGreaterEqual(top_b, 4)
            self.assertGreaterEqual(left_b, 4)
            self.assertGreaterEqual(right_b, 4)
            self.assertGreater(bot_b, top_b, f"{label} card {idx} should have a taller bottom chin")
            self.assertEqual(pw % 2, 0)
            self.assertEqual(ph % 2, 0)

        for i in range(len(slots)):
            x1, y1, w1, h1 = slots[i]["card"]
            r1, b1 = x1 + w1, y1 + h1
            a1 = max(1, w1 * h1)
            for j in range(i + 1, len(slots)):
                x2, y2, w2, h2 = slots[j]["card"]
                r2, b2 = x2 + w2, y2 + h2
                a2 = max(1, w2 * h2)
                ox = min(r1, r2) - max(x1, x2)
                oy = min(b1, b2) - max(y1, y2)
                if ox > 0 and oy > 0:
                    ratio = (ox * oy) / float(min(a1, a2))
                    self.assertLessEqual(
                        ratio,
                        PhotoManager.PHOTO_WALL_MAX_OVERLAP_RATIO,
                        f"{label}: cards {i} and {j} overlap ratio {ratio:.3f} exceeds {PhotoManager.PHOTO_WALL_MAX_OVERLAP_RATIO}",
                    )

    def test_photo_wall_geometry_all_orientations_and_counts(self):
        configs = [
            (1920, 1080),
            (1080, 1920),
            (1024, 768),
            (768, 1024),
        ]
        aspect_sets = [
            [0.75],
            [1.333],
            [0.75, 0.75],
            [1.45, 0.75],
            [1.45, 1.50],
            [0.75, 0.75, 0.75],
            [0.75, 1.45, 0.75],
            [1.45, 1.45, 0.75],
            [1.50, 1.33, 1.60],
        ]
        for cw, ch in configs:
            for aspects in aspect_sets:
                for variant in range(4):
                    slots = PhotoManager.compute_photo_wall_cards(cw, ch, aspects, variant=variant)
                    self._assert_photo_wall_invariants(
                        slots, cw, ch, len(aspects), f"{cw}x{ch} aspects={aspects} v={variant}"
                    )
        # Never exceeds max 3 photos even if >3 aspects passed
        capped = PhotoManager.compute_photo_wall_cards(1920, 1080, [0.75, 0.75, 0.75, 1.33, 1.33], variant=0)
        self._assert_photo_wall_invariants(capped, 1920, 1080, 3, "capped-3")

    def test_photo_wall_date_formatting_and_slide_dispatch_and_dedup(self):
        self.assertEqual(PhotoManager.format_photo_wall_date(0), ("", ""))
        self.assertEqual(PhotoManager.format_photo_wall_date(900000000), ("", ""))
        d_ms = PhotoManager.format_photo_wall_date(1528833600000)  # 2018-06-12 UTC
        self.assertEqual(d_ms[1], "2018")
        self.assertIn("JUN", d_ms[0])
        d_sec = PhotoManager.format_photo_wall_date(1559476800)  # 2019-06-02 UTC
        self.assertEqual(d_sec[1], "2019")
        self.assertIn("JUN", d_sec[0])

        def _mk_test_img(w: int, h: int, color=(60, 100, 145)):
            if PIL_AVAILABLE and Image is not None:
                return Image.new("RGB", (w, h), color)
            return FakeImage(w, h)

        # Landscape & portrait screens both compose photo-wall (never randomly bypass to single)
        for sw, sh in ((1920, 1080), (1080, 1920)):
            pm = PhotoManager(sw, sh, album_url="demo", landscape_mode="photo-wall", auto_refresh=False)
            pm.photo_sources = [f"https://lh3.googleusercontent.com/img{i}=w1920-h1080" for i in range(6)]
            pm._item_added_ts = {f"https://lh3.googleusercontent.com/img{i}": 1528833600000 for i in range(6)}

            def fake_download(url):
                im = _mk_test_img(900, 1200) if "1" in url or "3" in url else _mk_test_img(1200, 900)
                im._source_url = url
                mp4 = "/dev/shm/v.mp4" if "2" in url else None
                return (im, mp4)

            pm._download_media_item = fake_download
            for _ in range(3):
                canvas, vids = pm._build_next_slide()
                self.assertIsNotNone(canvas)
                if PIL_AVAILABLE and Image is not None:
                    self.assertEqual((canvas.width, canvas.height), (sw, sh))
                else:
                    self.assertLessEqual(canvas.width, sw)
                    self.assertLessEqual(canvas.height, sh)
                for v in vids:
                    self.assertEqual(v["inset"], 0)

        # When only 1 photo is shown in Photo Wall, it should render full screen without Polaroid frames
        pm1 = PhotoManager(1920, 1080, album_url="demo", landscape_mode="photo-wall", auto_refresh=False)
        pm1.photo_sources = ["https://lh3.googleusercontent.com/onlyone=w1920-h1080"]
        only_img = _mk_test_img(1200, 900)
        only_img._source_url = pm1.photo_sources[0]
        pm1._download_media_item = lambda _u: (only_img, None)
        called_counts = []
        orig_render = pm1._render_photo_wall_slide
        def spy_render(items_with_dates, w, h, *args, **kwargs):
            called_counts.append(len(items_with_dates))
            return orig_render(items_with_dates, w, h, *args, **kwargs)
        pm1._render_photo_wall_slide = spy_render
        single_canvas, _ = pm1._compose_photo_wall(first_item=(only_img, None))
        self.assertIsNotNone(single_canvas)
        if PIL_AVAILABLE and Image is not None:
            self.assertEqual((single_canvas.width, single_canvas.height), (1920, 1080))
        self.assertEqual(called_counts, [])
        self.assertIsNone(pm1.consume_photo_wall_anim())

        # Multi-photo album rolling 1 also uses full-screen unframed mode; rolling 2 uses framed Photo Wall
        pm2 = PhotoManager(1920, 1080, album_url="demo", landscape_mode="photo-wall", auto_refresh=False)
        pm2.photo_sources = [
            "https://lh3.googleusercontent.com/m1=w1920-h1080",
            "https://lh3.googleusercontent.com/m2=w1920-h1080",
            "https://lh3.googleusercontent.com/m3=w1920-h1080",
        ]
        def fake_dl_m(u):
            im = _mk_test_img(1200, 900)
            im._source_url = u
            return (im, None)
        pm2._download_media_item = fake_dl_m
        multi_counts = []
        def spy_multi(items_with_dates, w, h, *args, **kwargs):
            multi_counts.append(len(items_with_dates))
            return orig_render(items_with_dates, w, h, *args, **kwargs)
        pm2._render_photo_wall_slide = spy_multi
        with unittest.mock.patch.object(pm2, "pick_photo_wall_count", return_value=1):
            c1, _ = pm2._compose_photo_wall(first_item=(only_img, None))
            self.assertIsNotNone(c1)
        self.assertEqual(multi_counts, [])
        with unittest.mock.patch.object(pm2, "pick_photo_wall_count", return_value=2):
            c2, _ = pm2._compose_photo_wall(first_item=(only_img, None))
            self.assertIsNotNone(c2)
        self.assertEqual(multi_counts, [2])

    def test_photo_wall_speed_damper_tilts_and_localized_dates(self):
        # 1. Speed damper curve: f(0)=0, f(1)=1, clamped, monotonic, strictly decelerating
        self.assertEqual(PhotoManager.photo_wall_damped_progress(-0.2), 0.0)
        self.assertEqual(PhotoManager.photo_wall_damped_progress(0.0), 0.0)
        self.assertEqual(PhotoManager.photo_wall_damped_progress(1.0), 1.0)
        self.assertEqual(PhotoManager.photo_wall_damped_progress(1.4), 1.0)
        samples = [PhotoManager.photo_wall_damped_progress(i / 10.0) for i in range(11)]
        for i in range(10):
            self.assertLess(samples[i], samples[i + 1])
        d_early = samples[1] - samples[0]
        d_mid = samples[5] - samples[4]
        d_late = samples[10] - samples[9]
        self.assertGreater(d_early, d_mid)
        self.assertGreater(d_mid, d_late)

        # 2. Varied tilts & video 0-deg lock
        t0 = PhotoManager.pick_photo_wall_tilts(3, seed_index=0)
        t1 = PhotoManager.pick_photo_wall_tilts(3, seed_index=1)
        self.assertNotEqual(t0, t1)
        for ang in t0 + t1:
            self.assertLessEqual(abs(ang), PhotoManager.PHOTO_WALL_MAX_TILT_DEG)
            self.assertGreaterEqual(abs(ang), 0.8)
        t_vid = PhotoManager.pick_photo_wall_tilts(3, seed_index=0, fixed_zero_indices=(1,))
        self.assertEqual(t_vid[1], 0.0)
        self.assertNotEqual(t_vid[0], 0.0)
        self.assertNotEqual(t_vid[2], 0.0)

        # 3. Rotated AABBs inside canvas margins, zero overlap, strictly off-screen launch
        for cw, ch in ((1920, 1080), (1080, 1920), (1280, 720), (768, 1024)):
            for aspects in ([0.75], [1.33, 0.75], [0.75, 1.45, 0.75], [1.45, 1.50, 0.75]):
                tilts = PhotoManager.pick_photo_wall_tilts(len(aspects), seed_index=2)
                for variant in range(4):
                    slots = PhotoManager.compute_photo_wall_cards(cw, ch, aspects, variant=variant, tilts=tilts)
                    self.assertEqual(len(slots), len(aspects))
                    for i, s in enumerate(slots):
                        rx0, ry0, rx1, ry1 = s["rot_bounds"]
                        self.assertGreaterEqual(rx0, 10)
                        self.assertGreaterEqual(ry0, 10)
                        self.assertLessEqual(rx1, cw - 10)
                        self.assertLessEqual(ry1, ch - 10)
                        fdx, fdy = s["fly_offset"]
                        off_left = (rx1 + fdx) < 0
                        off_right = (rx0 + fdx) > cw
                        off_top = (ry1 + fdy) < 0
                        off_bottom = (ry0 + fdy) > ch
                        self.assertTrue(
                            off_left or off_right or off_top or off_bottom,
                            f"Card {i} did not start off-screen: rot={s['rot_bounds']} fly={s['fly_offset']}",
                        )
                    for i in range(len(slots)):
                        ax, ay, aw, ah = slots[i]["card"]
                        ax0, ay0, ax1, ay1 = slots[i]["rot_bounds"]
                        for j in range(i + 1, len(slots)):
                            bx, by, bw, bh = slots[j]["card"]
                            uox = min(ax + aw, bx + bw) - max(ax, bx)
                            uoy = min(ay + ah, by + bh) - max(ay, by)
                            if uox > 0 and uoy > 0:
                                uratio = (uox * uoy) / float(max(1, min(aw * ah, bw * bh)))
                                self.assertLessEqual(uratio, PhotoManager.PHOTO_WALL_MAX_OVERLAP_RATIO)
                            bx0, by0, bx1, by1 = slots[j]["rot_bounds"]
                            rox = min(ax1, bx1) - max(ax0, bx0)
                            roy = min(ay1, by1) - max(ay0, by0)
                            if rox > 0 and roy > 0:
                                r_area_min = max(1, min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0)))
                                self.assertLess(
                                    rox * roy / float(r_area_min),
                                    0.24,
                                    f"Rotated bounds excessive overlap for {cw}x{ch} v={variant}",
                                )

        # 4. Localized date formatting across all 6 languages
        import datetime as _dt
        ts_jan = int(_dt.datetime(2020, 1, 15, 12, 0, 0).timestamp())
        ts_mar = int(_dt.datetime(2021, 3, 8, 12, 0, 0).timestamp())
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_jan, "en"), ("15 JAN", "2020"))
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_jan, "zh"), ("1月15日", "2020年"))
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_jan, "ja"), ("1月15日", "2020年"))
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_jan, "ko"), ("1월 15일", "2020년"))
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_jan, "es"), ("15 ENE", "2020"))
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_mar, "de"), ("08. MÄR", "2021"))
        self.assertEqual(PhotoManager.format_photo_wall_date(ts_jan, "zh-CN"), ("1月15日", "2020年"))

    def test_photo_wall_pil_pixel_fidelity(self):
        if not PIL_AVAILABLE or Image is None:
            return
        imgs = [
            (Image.new("RGB", (900, 1200), (40, 90, 150)), ("6月12日", "2018年")),
            (Image.new("RGB", (900, 1200), (150, 70, 50)), ("8月24日", "2018年")),
            (Image.new("RGB", (900, 1200), (60, 130, 80)), ("6月2日", "2019年")),
        ]
        tilts = PhotoManager.pick_photo_wall_tilts(3, seed_index=0)
        canvas, rects, anim = PhotoManager._render_photo_wall_slide(
            imgs, 1920, 1080, variant=0, tilts=tilts, pattern="sunlit-bokeh", lang="zh", return_anim_bundle=True
        )
        self.assertEqual(canvas.size, (1920, 1080))
        self.assertEqual(len(rects), 3)
        self.assertIsNotNone(anim)
        self.assertEqual(anim["wall_bg"].size, (1920, 1080))
        self.assertEqual([c["delay_ms"] for c in anim["cards"]], [0, 220, 440])
        for c in anim["cards"]:
            self.assertEqual(c["sprite"].mode, "RGBA")
            self.assertTrue(c["fly_dx"] != 0 or c["fly_dy"] != 0)
        self.assertIsNotNone(PhotoManager._load_photo_wall_font(18, lang="zh"))
        self.assertIsNotNone(PhotoManager._load_photo_wall_font(18, lang="ko"))
        # Vivid sunlit pastel gallery wall in corners (15% warm-white blend preserves lively pastel hue)
        tl = canvas.getpixel((8, 8))
        tr = canvas.getpixel((1910, 8))
        self.assertGreater(sum(tl) / 3.0, 155)
        self.assertGreater(sum(tr) / 3.0, 155)
        # White mat above first inner photo rect (sample horizontally centered where tilt y-shift < 2px)
        px0, py0, pw0, _ = rects[-1]
        mat_px = canvas.getpixel((px0 + pw0 // 2, py0 - 8))
        self.assertGreater(min(mat_px), 240)

        self.assertEqual(len(PhotoManager.PHOTO_WALL_BG_PATTERNS_BRIGHT), 6)
        self.assertEqual(len(PhotoManager.PHOTO_WALL_BG_PATTERNS_RICH), 6)
        for pat in PhotoManager.PHOTO_WALL_BG_PATTERNS_BRIGHT:
            bg_pat = PhotoManager._make_photo_wall_canvas(
                640, 360, pattern=pat, seed=77, source_images=[imgs[0][0], imgs[1][0]]
            )
            self.assertEqual(bg_pat.size, (640, 360))
            self.assertGreater(sum(bg_pat.getpixel((8, 8))[:3]) / 3.0, 155)
            self.assertGreater(sum(bg_pat.getpixel((630, 8))[:3]) / 3.0, 155)
        for pat in PhotoManager.PHOTO_WALL_BG_PATTERNS_RICH:
            bg_pat = PhotoManager._make_photo_wall_canvas(
                640, 360, pattern=pat, seed=77, source_images=[imgs[0][0], imgs[1][0]]
            )
            self.assertEqual(bg_pat.size, (640, 360))
            tl_r = sum(bg_pat.getpixel((8, 8))[:3]) / 3.0
            tr_r = sum(bg_pat.getpixel((630, 8))[:3]) / 3.0
            self.assertTrue(15.0 <= tl_r <= 215.0, f"{pat} tl luma={tl_r}")
            self.assertTrue(15.0 <= tr_r <= 215.0, f"{pat} tr luma={tr_r}")

        import random as _rnd_bg
        bg_rng = _rnd_bg.Random(123)
        bright_picks = {PhotoManager.pick_photo_wall_bg_pattern("bright", bg_rng) for _ in range(40)}
        rich_picks = {PhotoManager.pick_photo_wall_bg_pattern("rich", bg_rng) for _ in range(40)}
        auto_picks = {PhotoManager.pick_photo_wall_bg_pattern("auto", bg_rng) for _ in range(120)}
        self.assertTrue(bright_picks.issubset(set(PhotoManager.PHOTO_WALL_BG_PATTERNS_BRIGHT)))
        self.assertTrue(rich_picks.issubset(set(PhotoManager.PHOTO_WALL_BG_PATTERNS_RICH)))
        self.assertTrue(auto_picks & set(PhotoManager.PHOTO_WALL_BG_PATTERNS_BRIGHT))
        self.assertTrue(auto_picks & set(PhotoManager.PHOTO_WALL_BG_PATTERNS_RICH))

    def test_photo_wall_tilted_video_and_zorder_overlays(self):
        if not PIL_AVAILABLE or Image is None:
            return
        # Deterministic overlapping slots where card 1 covers right edge of card 0 (video)
        slot0 = {
            "card": (260, 180, 620, 740),
            "photo": (284, 204, 572, 620),
            "tilt_deg": 3.5,
        }
        slot1 = {
            "card": (720, 220, 620, 740),
            "photo": (744, 244, 572, 620),
            "tilt_deg": -4.0,
        }
        img0 = Image.new("RGB", (600, 700), (40, 80, 140))
        img1 = Image.new("RGB", (600, 700), (210, 90, 60))
        spr0 = PhotoManager._render_photo_wall_card_sprite(img0, ("JUN 12", "2020"), slot0, lang="en")
        spr1 = PhotoManager._render_photo_wall_card_sprite(img1, ("AUG 24", "2020"), slot1, lang="en")
        bbox, psize, tilt_deg, frame_mask_pil, fg_overlay_pil = PhotoManager._build_photo_wall_video_overlays(
            [slot0, slot1], [spr0, spr1], 0, 1920, 1080
        )
        self.assertEqual(tilt_deg, 3.5)
        self.assertEqual(psize, (572, 620))
        bx, by, bw, bh = bbox
        self.assertIsNotNone(frame_mask_pil)
        self.assertEqual(frame_mask_pil.size, (bw, bh))
        self.assertEqual(frame_mask_pil.getpixel((bw // 2, bh // 2))[3], 0)
        self.assertEqual(frame_mask_pil.getpixel((2, 2))[3], 255)
        self.assertIsNotNone(fg_overlay_pil)
        self.assertEqual(fg_overlay_pil.size, (bw, bh))
        # Outside overlapping card 1 (left side of card 0), foreground alpha must be 0
        self.assertEqual(fg_overlay_pil.getpixel((bw // 4, bh // 2))[3], 0)
        # Inside right edge where card 1 overlaps card 0's video window, foreground alpha must be 255
        self.assertGreater(fg_overlay_pil.getpixel((bw - 48, bh // 2))[3], 200)

        # Standard profile permits tilted Photo Wall videos; lowmem keeps them at 0°
        from photoframe.hardware import HARDWARE_PROFILES

        def _run_compose(hw_key):
            pm = PhotoManager(
                1920,
                1080,
                album_url="demo",
                landscape_mode="photo-wall",
                hw_profile=HARDWARE_PROFILES[hw_key],
                auto_refresh=False,
            )
            pm.photo_sources = [f"https://lh3.googleusercontent.com/pw{i}=w1920-h1080" for i in range(4)]

            def fake_dl(url):
                im = Image.new("RGB", (900, 1200), (70, 120, 160))
                im._source_url = url
                return (im, "/dev/shm/v0.mp4" if url.endswith("pw0=w1920-h1080") else None)

            pm._download_media_item = fake_dl
            with unittest.mock.patch.object(PhotoManager, "pick_photo_wall_count", return_value=3):
                _, vids = pm._compose_photo_wall()
            return vids

        vids_std = _run_compose("standard")
        self.assertTrue(vids_std)
        self.assertNotEqual(vids_std[0].get("tilt_deg", 0.0), 0.0)
        self.assertIsNotNone(vids_std[0].get("frame_mask_pil"))

        vids_low = _run_compose("lowmem")
        self.assertTrue(vids_low)
        self.assertEqual(vids_low[0].get("tilt_deg", 0.0), 0.0)
        self.assertIsNone(vids_low[0].get("frame_mask_pil"))

    def test_photo_wall_count_distribution(self):
        import random as _rnd

        rng = _rnd.Random(42)
        for _ in range(30):
            self.assertEqual(PhotoManager.pick_photo_wall_count(1, rng), 1)
            self.assertIn(PhotoManager.pick_photo_wall_count(2, rng), (1, 2))
        counts3 = [PhotoManager.pick_photo_wall_count(3, rng) for _ in range(400)]
        self.assertEqual(set(counts3), {1, 2, 3})
        self.assertTrue(48 <= counts3.count(1) <= 115, f"unexpected count(1)={counts3.count(1)}")
        self.assertTrue(100 <= counts3.count(2) <= 185, f"unexpected count(2)={counts3.count(2)}")
        self.assertTrue(135 <= counts3.count(3) <= 225, f"unexpected count(3)={counts3.count(3)}")

    def test_oriented_queue_overflow_retains_evicted_urls_without_dropping_photos(self):
        """
        Verifies that when `_portrait_queue` / `_landscape_queue` reaches `maxlen`, evicted
        items' source URLs are saved in `_overflow_*_urls` and drained instead of lost.
        """
        from photoframe.hardware import HARDWARE_PROFILES

        low_profile = dict(HARDWARE_PROFILES["standard"], portrait_queue_max=2, landscape_queue_max=2)
        pm = PhotoManager(1920, 1080, album_url="demo", hw_profile=low_profile, landscape_mode="bento", auto_refresh=False)
        portrait_urls = [f"https://example.com/p{i}.jpg" for i in range(6)]
        landscape_urls = [f"https://example.com/l{i}.jpg" for i in range(4)]
        pm.photo_sources = portrait_urls + landscape_urls
        pm.current_index = 0

        def fake_dl(u):
            im = FakeImage(800, 1200) if "/p" in u else FakeImage(1200, 800)
            im._source_url = u
            return (im, None)

        pm._download_media_item = fake_dl
        l_items, p_items = pm._collect_oriented_items(need_l=4, need_p=0, max_attempts=20)
        self.assertEqual(len(l_items), 4)
        self.assertEqual(len(pm._portrait_queue), 2)
        self.assertEqual(len(pm._overflow_portrait_urls), 4)

        l2, p2 = pm._collect_oriented_items(need_l=0, need_p=6, max_attempts=0)
        self.assertEqual(len(p2), 6)
        self.assertEqual(len(pm._overflow_portrait_urls), 0)
        recovered_urls = {getattr(it[0], "_source_url", "") for it in p2}
        self.assertEqual(recovered_urls, set(portrait_urls))


if __name__ == "__main__":
    unittest.main()
