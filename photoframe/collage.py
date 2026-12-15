"""
Even-Gap Collage Composer, Orientation Matcher & Subject-Aware Smart Cropper
============================================================================
Composes 9 even-gap grid templates across both Horizontal (`0°/180°`, `target_w >= target_h`)
and Portrait (`90°/270°`, `target_h > target_w`) screen orientations over a dark bokeh
background with thin `2px` white borders and live FFmpeg video playback in any tile.
"""

from __future__ import annotations

import collections
import datetime
import gc
import math
import os
import random
import shutil
import ssl
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

try:
    import pygame
    PYGAME_AVAILABLE = True
except ImportError:
    pygame = None
    PYGAME_AVAILABLE = False

try:
    from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
    PIL_AVAILABLE = True
except ImportError:
    Image = ImageChops = ImageDraw = ImageEnhance = ImageFilter = ImageFont = ImageOps = None
    PIL_AVAILABLE = False

from .gphotos import GooglePhotosMixin
from .hardware import DEFAULT_RAM_CACHE, HARDWARE_PROFILES, logger


class PhotoManager(GooglePhotosMixin):
    """
    Manages Google Photos shared album scraping, full pagination, video detection,
    RAM prefetching, and orientation-matched multi-photo collage generation.
    """

    COLLAGE_STYLES = (
        "stack-2",
        "stack-3",
        "bento-4",
        "grid-trio",
        "grid-classic-5",
        "grid-mosaic-7",
        "grid-sidebar-9",
        "grid-mondrian-8",
        "grid-3-2-3",
    )

    PHOTO_WALL_MAX_ITEMS = 3
    PHOTO_WALL_MAX_OVERLAP_RATIO = 0.125
    PHOTO_WALL_CARD_STAGGER_MS = 220
    PHOTO_WALL_CARD_DURATION_MS = 700
    PHOTO_WALL_MAX_TILT_DEG = 5.5
    PHOTO_WALL_BG_MODES = ("auto", "bright", "rich")
    PHOTO_WALL_BG_PATTERNS_BRIGHT = (
        "sunlit-bokeh",
        "leaf-dapple",
        "pastel-terrazzo",
        "watercolor-bloom",
        "nordic-waves",
        "photo-aura",
    )
    PHOTO_WALL_BG_PATTERNS_RICH = (
        "warm-oak",
        "woven-linen",
        "terracotta-sunset",
        "twilight-bokeh",
        "forest-canopy",
        "deep-photo-aura",
    )
    PHOTO_WALL_BG_PATTERNS = PHOTO_WALL_BG_PATTERNS_BRIGHT + PHOTO_WALL_BG_PATTERNS_RICH
    PHOTO_WALL_TILT_PRESETS_3 = (
        (-3.6, 1.4, -2.8),
        (2.8, -3.2, 2.2),
        (-2.2, 3.8, -1.6),
        (3.4, -1.8, -3.5),
        (-4.0, 2.4, 3.1),
        (1.9, -3.9, 2.6),
    )
    PHOTO_WALL_TILT_PRESETS_2 = (
        (-3.2, 2.8),
        (2.9, -3.4),
        (-2.4, -3.1),
        (3.3, 2.1),
    )
    PHOTO_WALL_TILT_PRESETS_1 = (
        (-2.4,),
        (2.2,),
    )
    _PHOTO_WALL_MONTHS_EN = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    _PHOTO_WALL_MONTHS_ES = ("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC")
    _PHOTO_WALL_MONTHS_DE = ("JAN", "FEB", "MÄR", "APR", "MAI", "JUN", "JUL", "AUG", "SEP", "OKT", "NOV", "DEZ")
    _PHOTO_WALL_FONT_CACHE: Dict[Tuple[int, str], Any] = {}

    def __init__(
        self,
        target_w: int,
        target_h: int,
        album_url: str,
        local_dir: Optional[str] = None,
        shuffle: bool = True,
        photo_fit: str = "contain-blur",
        landscape_mode: str = "collage",
        video_mode: str = "play",
        max_video_seconds: float = 20.0,
        resync_hours: float = 12.0,
        cache_file: str = DEFAULT_RAM_CACHE,
        hw_profile: Optional[Dict[str, Any]] = None,
        auto_refresh: bool = True,
        on_album_connected: Optional[Any] = None,
        album_urls: Optional[List[str]] = None,
        language: str = "en",
        photo_wall_bg: str = "auto",
    ):
        self.target_w = target_w
        self.target_h = target_h
        self.on_album_connected = on_album_connected
        self.hw_profile = hw_profile or HARDWARE_PROFILES["standard"]
        self.cdn_scale = float(self.hw_profile.get("cdn_scale", 1.0))
        cdn_max = max(320, int(round(max(self.target_w, self.target_h) * self.cdn_scale)))
        self.cdn_w = cdn_max
        self.cdn_h = cdn_max
        self.http_timeout = float(self.hw_profile.get("http_timeout", 8.0))
        self.sync_sleep_sec = float(self.hw_profile.get("sync_sleep_sec", 0.05))
        self.video_fps = int(self.hw_profile.get("video_fps", 18))

        self.gphotos_urls: List[str] = self.normalize_gphotos_albums(
            album_urls if album_urls is not None else album_url
        )
        self.album_titles: Dict[str, str] = {}
        self.album_title = ""
        self.local_dir = os.path.abspath(local_dir) if local_dir else None
        self.shuffle = shuffle
        self.photo_fit = photo_fit
        self.landscape_mode = landscape_mode
        self.language = str(language or "en").strip().lower() or "en"
        self.photo_wall_bg = self.normalize_photo_wall_bg(photo_wall_bg)
        self.video_mode = video_mode if shutil.which("ffmpeg") else ("skip" if video_mode == "play" else video_mode)
        self.max_video_seconds = max(3.0, float(max_video_seconds))
        self._resync_interval = max(0.0, resync_hours * 3600.0)
        self.cache_file = cache_file

        self.photo_sources: List[str] = []
        self.video_bases: Set[str] = set()
        self.current_index = 0
        self.ssl_ctx = ssl._create_unverified_context()

        # Stream Recent Uploads mode state (user-activated 5m/10m priority playback)
        self._item_added_ts: Dict[str, int] = {}
        self._shown_counts: Dict[str, int] = {}
        self._total_play_events: int = 0
        self._last_shown_save_ts: float = 0.0
        self._recent_sources: List[str] = []
        self._recent_index = 0
        self._recent_mode_until = 0.0
        self._recent_refreshing = False
        self._recent_activation_seq = 0
        self._recent_expiry_notify_pending = False

        self._sources_lock = threading.Lock()
        self._is_syncing_album = False
        self._album_generation = 0
        self._last_resync_time = time.time()
        self._consecutive_403s = 0
        self._last_403_resync_ts = 0.0

        p_max = int(self.hw_profile.get("portrait_queue_max", 8))
        l_max = int(self.hw_profile.get("landscape_queue_max", 8))
        h_max = int(self.hw_profile.get("slide_history_max", 3))
        self._portrait_queue: Deque[Tuple[Any, Optional[str]]] = collections.deque(maxlen=p_max)
        self._landscape_queue: Deque[Tuple[Any, Optional[str]]] = collections.deque(maxlen=l_max)
        self._overflow_portrait_urls: Deque[str] = collections.deque()
        self._overflow_landscape_urls: Deque[str] = collections.deque()
        self._recent_popped_window: Deque[str] = collections.deque(maxlen=12)
        self._last_popped_keys: Set[str] = set()
        self._video_url_queue: Deque[str] = collections.deque(maxlen=4)
        self._slide_history: Deque[Tuple[Any, List[Dict[str, Any]]]] = collections.deque(maxlen=h_max)

        self._video_ram_slot = 0
        self._test_styles_queue: Deque[str] = collections.deque()
        self._cached_test_videos: List[Tuple[Any, str]] = []

        self.current_surface: Optional[Any] = None
        self.current_video_list: List[Dict[str, Any]] = []
        self.current_photo_wall_anim: Optional[Dict[str, Any]] = None
        self.prefetched_surface: Optional[Any] = None
        self.prefetched_video_list: List[Dict[str, Any]] = []
        self.prefetched_photo_wall_anim: Optional[Dict[str, Any]] = None
        self._last_built_photo_wall_anim: Optional[Dict[str, Any]] = None
        self._photo_wall_tilt_seq: int = 0
        self._is_prefetching = False
        self._prefetch_lock = threading.Lock()

        if auto_refresh:
            self.refresh_sources()

    @staticmethod
    def _is_landscape(img: Any) -> bool:
        return img.width >= img.height

    def _enqueue_oriented_item(
        self,
        queue: Deque[Tuple[Any, Optional[str]]],
        overflow_urls: Deque[str],
        item: Tuple[Any, Optional[str]],
        front: bool = False,
    ) -> None:
        """
        Enqueues an already-decoded oriented item into `queue` while preserving any evicted
        item's source URL in `overflow_urls` (zero bitmap RAM overhead, zero silent drops).
        """
        if queue.maxlen is not None and len(queue) >= queue.maxlen:
            if queue.maxlen <= 0:
                src = str(getattr(item[0], "_source_url", "") or "")
                if src and src not in overflow_urls:
                    overflow_urls.append(src)
                return
            evicted = queue.pop() if front else queue.popleft()
            src = str(getattr(evicted[0], "_source_url", "") or "")
            if src and src not in overflow_urls:
                overflow_urls.append(src)
        if front:
            queue.appendleft(item)
        else:
            queue.append(item)

    def _download_media_item(self, url: str) -> Optional[Tuple[Any, Optional[str]]]:
        """
        Downloads a media item (photo or video) from `url`, returning `(pil_img, mp4_path_or_None)`.
        Returns `None` if skipped or download failed.
        """
        if self.is_video_source(url):
            if self.video_mode == "skip":
                logger.info("Skipping video item per --videos skip.")
                return None
            if self.video_mode == "play":
                poster = self._download_raw_pil(url)
                mp4_path = self._download_video_to_ram(url)
                if poster and mp4_path:
                    try:
                        setattr(poster, "_source_url", url)
                    except Exception:
                        pass
                    return (poster, mp4_path)
                return None
        img = self._download_raw_pil(url)
        if not img:
            return None
        try:
            setattr(img, "_source_url", url)
        except Exception:
            pass
        return (img, None)

    def _collect_oriented_items(
        self,
        need_l: int,
        need_p: int,
        first_item: Optional[Tuple[Any, Optional[str]]] = None,
        max_videos_per_collage: int = 2,
        max_attempts: int = 26,
    ) -> Tuple[List[Tuple[Any, Optional[str]]], List[Tuple[Any, Optional[str]]]]:
        """
        Strictly collects `need_l` Landscape items and `need_p` Portrait items.
        Never mixes landscape items into portrait lists or portrait items into landscape lists.
        """
        l_items: List[Tuple[Any, Optional[str]]] = []
        p_items: List[Tuple[Any, Optional[str]]] = []
        vid_count = 0

        if first_item is not None:
            f_img, f_mp4 = first_item
            if f_mp4 is not None:
                vid_count += 1
            if self._is_landscape(f_img):
                if need_l > 0:
                    l_items.append(first_item)
                else:
                    self._enqueue_oriented_item(
                        self._landscape_queue, self._overflow_landscape_urls, first_item, front=True
                    )
            else:
                if need_p > 0:
                    p_items.append(first_item)
                else:
                    self._enqueue_oriented_item(
                        self._portrait_queue, self._overflow_portrait_urls, first_item, front=True
                    )

        if len(l_items) < need_l and self._landscape_queue:
            skipped_l: List[Tuple[Any, Optional[str]]] = []
            while len(l_items) < need_l and self._landscape_queue:
                it = self._landscape_queue.popleft()
                if it[1] is not None and vid_count >= max_videos_per_collage:
                    skipped_l.append(it)
                    continue
                if it[1] is not None:
                    vid_count += 1
                l_items.append(it)
            for it in reversed(skipped_l):
                self._enqueue_oriented_item(
                    self._landscape_queue, self._overflow_landscape_urls, it, front=True
                )

        if len(p_items) < need_p and self._portrait_queue:
            skipped_p: List[Tuple[Any, Optional[str]]] = []
            while len(p_items) < need_p and self._portrait_queue:
                it = self._portrait_queue.popleft()
                if it[1] is not None and vid_count >= max_videos_per_collage:
                    skipped_p.append(it)
                    continue
                if it[1] is not None:
                    vid_count += 1
                p_items.append(it)
            for it in reversed(skipped_p):
                self._enqueue_oriented_item(
                    self._portrait_queue, self._overflow_portrait_urls, it, front=True
                )

        def _drain_overflow(overflow_urls: Deque[str], need_count: int, target_list: List[Tuple[Any, Optional[str]]]) -> None:
            nonlocal vid_count
            deferred: List[str] = []
            while len(target_list) < need_count and overflow_urls:
                u = overflow_urls.popleft()
                if self.is_video_source(u) and self.video_mode == "skip":
                    continue
                if self.is_video_source(u) and self.video_mode == "play" and vid_count >= max_videos_per_collage:
                    deferred.append(u)
                    continue
                ov_item = self._download_media_item(u)
                if not ov_item:
                    continue
                ov_img, ov_mp4 = ov_item
                if self._is_landscape(ov_img):
                    if len(l_items) < need_l:
                        if ov_mp4 is not None:
                            vid_count += 1
                        l_items.append(ov_item)
                    else:
                        self._enqueue_oriented_item(
                            self._landscape_queue, self._overflow_landscape_urls, ov_item, front=False
                        )
                else:
                    if len(p_items) < need_p:
                        if ov_mp4 is not None:
                            vid_count += 1
                        p_items.append(ov_item)
                    else:
                        self._enqueue_oriented_item(
                            self._portrait_queue, self._overflow_portrait_urls, ov_item, front=False
                        )
            for u in reversed(deferred):
                overflow_urls.appendleft(u)

        if len(l_items) < need_l and getattr(self, "_overflow_landscape_urls", None):
            _drain_overflow(self._overflow_landscape_urls, need_l, l_items)

        if len(p_items) < need_p and getattr(self, "_overflow_portrait_urls", None):
            _drain_overflow(self._overflow_portrait_urls, need_p, p_items)

        attempts = 0
        while (len(l_items) < need_l or len(p_items) < need_p) and attempts < max_attempts:
            attempts += 1
            url = self._pop_next_source_url()
            if not url:
                break
            if self.is_video_source(url) and self.video_mode == "play" and vid_count >= max_videos_per_collage:
                if len(self._video_url_queue) < self._video_url_queue.maxlen:
                    self._video_url_queue.append(url)
                continue

            item = self._download_media_item(url)
            if not item:
                continue
            img, mp4_path = item
            if self._is_landscape(img):
                if len(l_items) < need_l:
                    if mp4_path is not None:
                        vid_count += 1
                    l_items.append(item)
                else:
                    self._enqueue_oriented_item(
                        self._landscape_queue, self._overflow_landscape_urls, item, front=False
                    )
            else:
                if len(p_items) < need_p:
                    if mp4_path is not None:
                        vid_count += 1
                    p_items.append(item)
                else:
                    self._enqueue_oriented_item(
                        self._portrait_queue, self._overflow_portrait_urls, item, front=False
                    )

        return l_items, p_items

    # --------------------------------------------------------------------------
    # Frame, Even-Gap Grid Collage & Any-Tile Video Slide Composers
    # --------------------------------------------------------------------------

    def _make_bokeh_canvas(self, img: Any, brightness: float = 0.50) -> Any:
        """Fast 64x36 BoxBlur bokeh backdrop (<15ms on Pi Zero / Pi 2)."""
        try:
            thumb_w = 64
            thumb_h = max(1, int(round(thumb_w * (self.target_h / self.target_w))))
            bg_scale = max(thumb_w / img.width, thumb_h / img.height)
            bw = max(thumb_w, int(round(img.width * bg_scale)))
            bh = max(thumb_h, int(round(img.height * bg_scale)))

            bg_thumb = img.resize((bw, bh), Image.Resampling.BILINEAR)
            cx = (bw - thumb_w) // 2
            cy = (bh - thumb_h) // 2
            bg_thumb = bg_thumb.crop((cx, cy, cx + thumb_w, cy + thumb_h))

            if ImageFilter:
                bg_thumb = bg_thumb.filter(ImageFilter.BoxBlur(2))
            if ImageEnhance:
                bg_thumb = ImageEnhance.Brightness(bg_thumb).enhance(brightness)
            else:
                bg_thumb = bg_thumb.point(lambda p: int(p * brightness))

            return bg_thumb.resize((self.target_w, self.target_h), Image.Resampling.BILINEAR)
        except Exception:
            if Image:
                return Image.new("RGB", (self.target_w, self.target_h), (12, 16, 24))
            return None

    @staticmethod
    def _compute_core_content_centering(img: Any, target_w: int, target_h: int) -> Tuple[float, float]:
        """
        Computes a subject-aware `(cx, cy)` centering point in `[0.0, 1.0]` for `ImageOps.fit`
        by combining a fast 48x48 edge/detail energy centroid with an ergonomic photographic
        prior (protecting upper-middle faces/heads in portraits and foreground/horizon detail
        in landscapes). Runs in <0.4ms on embedded Linux systems.
        """
        is_port = img.height > img.width
        prior_x = 0.50
        prior_y = 0.38 if is_port else 0.46
        try:
            thumb_sz = 48
            if hasattr(img, "get_edge_bytes"):
                raw = img.get_edge_bytes(thumb_sz)
            elif ImageFilter and Image and hasattr(img, "convert"):
                gray = img.convert("L").resize((thumb_sz, thumb_sz), Image.Resampling.BILINEAR)
                edges = gray.filter(ImageFilter.FIND_EDGES)
                raw = edges.tobytes()
            else:
                return (prior_x, prior_y)
            sum_w = 0.0
            sum_wx = 0.0
            sum_wy = 0.0
            margin = 3
            span = thumb_sz - 1
            for py in range(margin, thumb_sz - margin):
                row_off = py * thumb_sz
                wy_bias = 1.0 - 0.35 * abs((py / span) - prior_y)
                for px in range(margin, thumb_sz - margin):
                    val = raw[row_off + px]
                    if val > 18:
                        w = float(val) * wy_bias
                        sum_w += w
                        sum_wx += w * (px / span)
                        sum_wy += w * (py / span)
            if sum_w > 100.0:
                det_x = sum_wx / sum_w
                det_y = sum_wy / sum_w
                cx = max(0.20, min(0.80, 0.55 * det_x + 0.45 * prior_x))
                cy = max(0.18, min(0.78, 0.55 * det_y + 0.45 * prior_y))
                return (cx, cy)
        except Exception:
            pass
        return (prior_x, prior_y)

    @classmethod
    def _smart_crop_fit(cls, img: Any, w: int, h: int) -> Any:
        """
        Fits `img` into `(w, h)` without distortion, using subject-aware center cropping
        whenever the aspect ratio of `img` differs from `(w, h)`.
        """
        w = max(2, int(w))
        h = max(2, int(h))
        if img.width == w and img.height == h:
            return img
        centering = cls._compute_core_content_centering(img, w, h)
        if hasattr(img, "crop_fit"):
            return img.crop_fit((w, h), centering=centering)
        if ImageOps and Image and hasattr(ImageOps, "fit"):
            return ImageOps.fit(img, (w, h), method=Image.Resampling.BILINEAR, centering=centering)
        return img.resize((w, h))

    def _compose_single_photo(self, img: Any) -> Tuple[Any, List[Tuple[int, int, int, int]]]:
        """Renders a single photo/video and returns `(canvas, [(x, y, w, h)])`."""
        if self.photo_fit == "cover":
            fitted = self._smart_crop_fit(img, self.target_w, self.target_h)
            return fitted, [(0, 0, self.target_w, self.target_h)]

        img_aspect = img.width / max(1, img.height)
        canvas_aspect = self.target_w / max(1, self.target_h)
        same_orientation = (img.width >= img.height) == (self.target_w >= self.target_h)
        if self.photo_fit == "contain-blur" and same_orientation and (0.82 <= (img_aspect / canvas_aspect) <= 1.22):
            fitted = self._smart_crop_fit(img, self.target_w, self.target_h)
            return fitted, [(0, 0, self.target_w, self.target_h)]

        scale = min(self.target_w / img.width, self.target_h / img.height)
        fit_w = min(self.target_w, max(2, (int(round(img.width * scale)) // 2) * 2))
        fit_h = min(self.target_h, max(2, (int(round(img.height * scale)) // 2) * 2))
        if (img.width, img.height) != (fit_w, fit_h):
            fit_img = img.resize((fit_w, fit_h), Image.Resampling.BILINEAR) if Image else img.resize((fit_w, fit_h))
        else:
            fit_img = img

        if fit_w == self.target_w and fit_h == self.target_h:
            return fit_img, [(0, 0, fit_w, fit_h)]

        is_pil_img = bool(Image and hasattr(img, "im"))
        if self.photo_fit == "contain":
            canvas = Image.new("RGB", (self.target_w, self.target_h), (0, 0, 0)) if is_pil_img else fit_img
        else:
            canvas = (self._make_bokeh_canvas(img, brightness=0.55) if is_pil_img else None) or fit_img

        fx = (self.target_w - fit_w) // 2
        fy = (self.target_h - fit_h) // 2
        if hasattr(canvas, "paste") and (not is_pil_img or hasattr(fit_img, "im")):
            canvas.paste(fit_img, (fx, fy))
        return canvas, [(fx, fy, fit_w, fit_h)]

    @classmethod
    def _paste_rounded_tile(cls, canvas: Any, tile_img: Any, x: int, y: int, w: int, h: int, radius: int = 10, border: bool = True):
        """
        Renders `tile_img` into the fixed grid cell `(x, y, w, h)` using subject-aware
        center-crop (`_smart_crop_fit`) so the photo fills 100% of the tile cleanly with
        rounded corners and a crisp 2px white border while preserving core content.
        """
        w = max(2, int(w))
        h = max(2, int(h))
        fitted = cls._smart_crop_fit(tile_img, w, h)

        if not ImageDraw or radius <= 0 or not Image:
            if hasattr(canvas, "paste"):
                canvas.paste(fitted, (x, y))
            return

        mask = Image.new("L", (w, h), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
        canvas.paste(fitted, (x, y), mask)

        if border:
            canvas_draw = ImageDraw.Draw(canvas)
            canvas_draw.rounded_rectangle(
                (x, y, x + w - 1, y + h - 1),
                radius=radius,
                outline=(255, 255, 255),
                width=2,
            )

    def _get_grid_template_cells(self, style: str) -> List[Tuple[int, int, int, int]]:
        """
        Returns mathematically aligned `(x, y, w, h)` grid cells with a constant 14px outer
        frame and constant 10px inner dividers across the entire `target_w x target_h` canvas.
        Automatically optimizes tile geometry for both Horizontal (`target_w >= target_h`, e.g. 0°/180°
        1920x1080) and Portrait (`target_h > target_w`, e.g. 90°/270° 1080x1920) orientations so every
        Landscape cell (`w >= h`) has a natural 4:3 / 3:2 / 16:9 aspect ratio and every Portrait cell
        (`h > w`) has a natural 3:4 / 4:5 aspect ratio.
        """
        pad = 14
        gap = 10
        x0 = pad
        y0 = pad
        W = ((self.target_w - 2 * pad) // 2) * 2
        H = ((self.target_h - 2 * pad) // 2) * 2
        w_half = (((W - gap) // 2) // 2) * 2
        w_right_half = ((W - w_half - gap) // 2) * 2
        h_half = (((H - gap) // 2) // 2) * 2
        h_bot_half = ((H - h_half - gap) // 2) * 2

        # ======================================================================
        # A. HORIZONTAL SCREEN ORIENTATION (0° / 180°, e.g. 1920x1080, W >= H)
        # ======================================================================
        if self.target_w >= self.target_h:
            if style == "horiz-2p":
                return [
                    (x0, y0, w_half, H),
                    (x0 + w_half + gap, y0, w_right_half, H),
                ]

            if style == "stack-2":
                w_port = ((int(H * 0.74)) // 2) * 2
                w_land = ((W - w_port - gap) // 2) * 2
                if random.choice([True, False]):
                    return [
                        (x0, y0, w_land, H),
                        (x0 + w_land + gap, y0, w_port, H),
                    ]
                return [
                    (x0, y0, w_port, H),
                    (x0 + w_port + gap, y0, w_land, H),
                ]

            if style == "stack-3":
                w_hero = ((int(W * 0.578)) // 2) * 2
                w_side = ((W - w_hero - gap) // 2) * 2
                if random.choice([True, False]):
                    return [
                        (x0, y0, w_hero, H),
                        (x0 + w_hero + gap, y0, w_side, h_half),
                        (x0 + w_hero + gap, y0 + h_half + gap, w_side, h_bot_half),
                    ]
                return [
                    (x0, y0, w_side, h_half),
                    (x0, y0 + h_half + gap, w_side, h_bot_half),
                    (x0 + w_side + gap, y0, w_hero, H),
                ]

            if style in ("bento-4", "collage-bento"):
                w_wide = ((int(W * 0.545)) // 2) * 2
                w_narrow = ((W - w_wide - gap) // 2) * 2
                variant = random.choice(["even", "alt_a", "alt_b"])
                if variant == "alt_a":
                    return [
                        (x0, y0, w_wide, h_half),
                        (x0 + w_wide + gap, y0, w_narrow, h_half),
                        (x0, y0 + h_half + gap, w_narrow, h_bot_half),
                        (x0 + w_narrow + gap, y0 + h_half + gap, w_wide, h_bot_half),
                    ]
                if variant == "alt_b":
                    return [
                        (x0, y0, w_narrow, h_half),
                        (x0 + w_narrow + gap, y0, w_wide, h_half),
                        (x0, y0 + h_half + gap, w_wide, h_bot_half),
                        (x0 + w_wide + gap, y0 + h_half + gap, w_narrow, h_bot_half),
                    ]
                return [
                    (x0, y0, w_half, h_half),
                    (x0 + w_half + gap, y0, w_right_half, h_half),
                    (x0, y0 + h_half + gap, w_half, h_bot_half),
                    (x0 + w_half + gap, y0 + h_half + gap, w_right_half, h_bot_half),
                ]

            if style == "grid-trio":
                w_port = ((int(H * 0.80)) // 2) * 2
                w_land = ((W - w_port - gap) // 2) * 2
                if random.choice([True, False]):
                    return [
                        (x0, y0, w_port, H),
                        (x0 + w_port + gap, y0, w_land, h_half),
                        (x0 + w_port + gap, y0 + h_half + gap, w_land, h_bot_half),
                    ]
                return [
                    (x0, y0, w_land, h_half),
                    (x0, y0 + h_half + gap, w_land, h_bot_half),
                    (x0 + w_land + gap, y0, w_port, H),
                ]

            if style == "grid-classic-5":
                w_p = ((int(H * 0.386)) // 2) * 2
                w_l_mid = ((W - 2 * w_p - 2 * gap) // 2) * 2
                if random.choice([True, False]):
                    return [
                        (x0, y0, w_half, h_half),
                        (x0 + w_half + gap, y0, w_right_half, h_half),
                        (x0, y0 + h_half + gap, w_p, h_bot_half),
                        (x0 + w_p + gap, y0 + h_half + gap, w_l_mid, h_bot_half),
                        (x0 + w_p + gap + w_l_mid + gap, y0 + h_half + gap, w_p, h_bot_half),
                    ]
                return [
                    (x0, y0, w_p, h_half),
                    (x0 + w_p + gap, y0, w_l_mid, h_half),
                    (x0 + w_p + gap + w_l_mid + gap, y0, w_p, h_half),
                    (x0, y0 + h_half + gap, w_half, h_bot_half),
                    (x0 + w_half + gap, y0 + h_half + gap, w_right_half, h_bot_half),
                ]

            if style == "grid-mosaic-7":
                w_left = ((int(W * 0.286)) // 2) * 2
                w_right = ((W - w_left - gap) // 2) * 2
                r_h1 = (((H - 2 * gap) // 3) // 2) * 2
                r_h2 = r_h1
                r_h3 = ((H - r_h1 - r_h2 - 2 * gap) // 2) * 2
                w_p = ((int(h_half * 0.75)) // 2) * 2
                w_l = ((w_right - w_p - gap) // 2) * 2
                x_r = x0 + w_left + gap
                y_r2 = y0 + h_half + gap
                return [
                    (x0, y0, w_left, r_h1),
                    (x0, y0 + r_h1 + gap, w_left, r_h2),
                    (x0, y0 + r_h1 + gap + r_h2 + gap, w_left, r_h3),
                    (x_r, y0, w_p, h_half),
                    (x_r + w_p + gap, y0, w_l, h_half),
                    (x_r, y_r2, w_l, h_bot_half),
                    (x_r + w_l + gap, y_r2, w_p, h_bot_half),
                ]

            if style == "grid-sidebar-9":
                w_col = ((int(W * 0.286)) // 2) * 2
                w_feat = ((W - 2 * w_col - 2 * gap) // 2) * 2
                r_h1 = (((H - 2 * gap) // 3) // 2) * 2
                r_h2 = r_h1
                r_h3 = ((H - r_h1 - r_h2 - 2 * gap) // 2) * 2
                w_fp1 = (((w_feat - gap) // 2) // 2) * 2
                w_fp2 = ((w_feat - w_fp1 - gap) // 2) * 2
                x_c2 = x0 + w_col + gap
                x_c3 = x_c2 + w_col + gap
                return [
                    (x0, y0, w_col, r_h1),
                    (x0, y0 + r_h1 + gap, w_col, r_h2),
                    (x0, y0 + r_h1 + gap + r_h2 + gap, w_col, r_h3),
                    (x_c2, y0, w_col, r_h1),
                    (x_c2, y0 + r_h1 + gap, w_col, r_h2),
                    (x_c2, y0 + r_h1 + gap + r_h2 + gap, w_col, r_h3),
                    (x_c3, y0, w_fp1, h_half),
                    (x_c3 + w_fp1 + gap, y0, w_fp2, h_half),
                    (x_c3, y0 + h_half + gap, w_feat, h_bot_half),
                ]

            if style == "grid-mondrian-8":
                w_p_out = ((int(H * 0.37)) // 2) * 2
                w_p_in = ((int(H * 0.356)) // 2) * 2
                w_hero_l = ((W - w_p_out - 2 * w_p_in - 3 * gap) // 2) * 2
                y_r2 = y0 + h_half + gap
                return [
                    (x0, y0, w_p_out, h_half),
                    (x0 + w_p_out + gap, y0, w_hero_l, h_half),
                    (x0 + w_p_out + gap + w_hero_l + gap, y0, w_p_in, h_half),
                    (x0 + w_p_out + gap + w_hero_l + gap + w_p_in + gap, y0, w_p_in, h_half),
                    (x0, y_r2, w_p_in, h_bot_half),
                    (x0 + w_p_in + gap, y_r2, w_p_in, h_bot_half),
                    (x0 + 2 * (w_p_in + gap), y_r2, w_hero_l, h_bot_half),
                    (x0 + 2 * (w_p_in + gap) + w_hero_l + gap, y_r2, w_p_out, h_bot_half),
                ]

            if style == "grid-3-2-3":
                w_side = ((int(W * 0.29)) // 2) * 2
                w_mid = ((W - 2 * w_side - 2 * gap) // 2) * 2
                r_h1 = (((H - 2 * gap) // 3) // 2) * 2
                r_h2 = r_h1
                r_h3 = ((H - r_h1 - r_h2 - 2 * gap) // 2) * 2
                x_mid = x0 + w_side + gap
                x_right = x_mid + w_mid + gap
                return [
                    (x0, y0, w_side, r_h1),
                    (x0, y0 + r_h1 + gap, w_side, r_h2),
                    (x0, y0 + r_h1 + gap + r_h2 + gap, w_side, r_h3),
                    (x_mid, y0, w_mid, h_half),
                    (x_mid, y0 + h_half + gap, w_mid, h_bot_half),
                    (x_right, y0, w_side, r_h1),
                    (x_right, y0 + r_h1 + gap, w_side, r_h2),
                    (x_right, y0 + r_h1 + gap + r_h2 + gap, w_side, r_h3),
                ]

            return self._get_grid_template_cells("bento-4")

        # ======================================================================
        # B. PORTRAIT SCREEN ORIENTATION (90° / 270°, e.g. 1080x1920, H > W)
        # ======================================================================
        if style == "stack-2":
            h_top = (((H - gap) // 2) // 2) * 2
            h_bot = ((H - h_top - gap) // 2) * 2
            return [
                (x0, y0, W, h_top),
                (x0, y0 + h_top + gap, W, h_bot),
            ]

        if style == "stack-3":
            h1 = (((H - 2 * gap) // 3) // 2) * 2
            h2 = h1
            h3 = ((H - h1 - h2 - 2 * gap) // 2) * 2
            return [
                (x0, y0, W, h1),
                (x0, y0 + h1 + gap, W, h2),
                (x0, y0 + h1 + gap + h2 + gap, W, h3),
            ]

        if style in ("bento-4", "collage-bento"):
            h_hero = ((int(H * 0.38)) // 2) * 2
            h_pair = ((H - 2 * h_hero - 2 * gap) // 2) * 2
            variant = random.choice(["sandwich", "pair_top", "pair_bottom"])
            if variant == "pair_top":
                y1 = y0 + h_pair + gap
                y2 = y1 + h_hero + gap
                return [
                    (x0, y0, w_half, h_pair),
                    (x0 + w_half + gap, y0, w_right_half, h_pair),
                    (x0, y1, W, h_hero),
                    (x0, y2, W, h_hero),
                ]
            if variant == "pair_bottom":
                y1 = y0 + h_hero + gap
                y2 = y1 + h_hero + gap
                return [
                    (x0, y0, W, h_hero),
                    (x0, y1, W, h_hero),
                    (x0, y2, w_half, h_pair),
                    (x0 + w_half + gap, y2, w_right_half, h_pair),
                ]
            y1 = y0 + h_hero + gap
            y2 = y1 + h_pair + gap
            return [
                (x0, y0, W, h_hero),
                (x0, y1, w_half, h_pair),
                (x0 + w_half + gap, y1, w_right_half, h_pair),
                (x0, y2, W, h_hero),
            ]

        if style == "grid-trio":
            h_land = ((int(H * 0.455)) // 2) * 2
            h_port = ((H - h_land - gap) // 2) * 2
            if random.choice([True, False]):
                return [
                    (x0, y0, W, h_land),
                    (x0, y0 + h_land + gap, w_half, h_port),
                    (x0 + w_half + gap, y0 + h_land + gap, w_right_half, h_port),
                ]
            return [
                (x0, y0, w_half, h_port),
                (x0 + w_half + gap, y0, w_right_half, h_port),
                (x0, y0 + h_port + gap, W, h_land),
            ]

        if style == "grid-classic-5":
            h1 = ((int(H * 0.415)) // 2) * 2
            h2 = ((int(H * 0.368)) // 2) * 2
            h3 = ((H - h1 - h2 - 2 * gap) // 2) * 2
            y1 = y0 + h1 + gap
            y2 = y1 + h2 + gap
            return [
                (x0, y0, W, h1),
                (x0, y1, w_half, h2),
                (x0 + w_half + gap, y1, w_right_half, h2),
                (x0, y2, w_half, h3),
                (x0 + w_half + gap, y2, w_right_half, h3),
            ]

        if style == "grid-mosaic-7":
            r1_h = ((int(H * 0.264)) // 2) * 2
            r2_h = r1_h
            r3_h = ((H - r1_h - r2_h - 2 * gap) // 2) * 2
            w_sm = ((int(W * 0.38)) // 2) * 2
            w_lg = ((W - w_sm - gap) // 2) * 2
            w_r3_left = ((int(W * 0.438)) // 2) * 2
            w_r3_right = ((W - w_r3_left - gap) // 2) * 2
            r3_sub1 = (((r3_h - gap) // 2) // 2) * 2
            r3_sub2 = ((r3_h - r3_sub1 - gap) // 2) * 2
            y_r2 = y0 + r1_h + gap
            y_r3 = y_r2 + r2_h + gap
            return [
                (x0, y0, w_sm, r1_h),
                (x0 + w_sm + gap, y0, w_lg, r1_h),
                (x0, y_r2, w_lg, r2_h),
                (x0 + w_lg + gap, y_r2, w_sm, r2_h),
                (x0, y_r3, w_r3_left, r3_sub1),
                (x0, y_r3 + r3_sub1 + gap, w_r3_left, r3_sub2),
                (x0 + w_r3_left + gap, y_r3, w_r3_right, r3_h),
            ]

        if style == "grid-sidebar-9":
            band_h = (((H - 2 * gap) // 3) // 2) * 2
            w_left = ((int(W * 0.365)) // 2) * 2
            w_right = ((W - w_left - gap) // 2) * 2
            cells: List[Tuple[int, int, int, int]] = []
            cur_y = y0
            for b in range(3):
                bh = band_h if b < 2 else ((H - 2 * (band_h + gap)) // 2) * 2
                sh1 = (((bh - gap) // 2) // 2) * 2
                sh2 = ((bh - sh1 - gap) // 2) * 2
                cells.append((x0, cur_y, w_left, sh1))
                cells.append((x0, cur_y + sh1 + gap, w_left, sh2))
                cells.append((x0 + w_left + gap, cur_y, w_right, bh))
                cur_y += bh + gap
            return cells

        if style == "grid-mondrian-8":
            m_top_h = ((int(H * 0.232)) // 2) * 2
            m_bot_h = m_top_h
            m_mid_h = ((H - m_top_h - m_bot_h - 2 * gap) // 2) * 2
            c_side = (((W - 2 * gap) // 3) // 2) * 2
            c_mid = ((W - 2 * c_side - 2 * gap) // 2) * 2
            w_wide = ((W - c_side - gap) // 2) * 2
            y_mid = y0 + m_top_h + gap
            y_bot = y_mid + m_mid_h + gap
            m_sub1 = (((m_mid_h - gap) // 2) // 2) * 2
            m_sub2 = ((m_mid_h - m_sub1 - gap) // 2) * 2
            return [
                (x0, y0, c_side, m_top_h),
                (x0 + c_side + gap, y0, w_wide, m_top_h),
                (x0, y_mid, c_side, m_mid_h),
                (x0 + c_side + gap, y_mid, c_mid, m_sub1),
                (x0 + c_side + gap, y_mid + m_sub1 + gap, c_mid, m_sub2),
                (x0 + c_side + gap + c_mid + gap, y_mid, c_side, m_mid_h),
                (x0, y_bot, w_wide, m_bot_h),
                (x0 + w_wide + gap, y_bot, c_side, m_bot_h),
            ]

        if style == "grid-3-2-3":
            g_top_h = ((int(H * 0.365)) // 2) * 2
            g_bot_h = g_top_h
            g_mid_h = ((H - g_top_h - g_bot_h - 2 * gap) // 2) * 2
            w_third = (((W - 2 * gap) // 3) // 2) * 2
            w_mid_third = ((W - 2 * w_third - 2 * gap) // 2) * 2
            y_gm = y0 + g_top_h + gap
            y_gb = y_gm + g_mid_h + gap
            return [
                (x0, y0, w_third, g_top_h),
                (x0 + w_third + gap, y0, w_mid_third, g_top_h),
                (x0 + w_third + gap + w_mid_third + gap, y0, w_third, g_top_h),
                (x0, y_gm, w_half, g_mid_h),
                (x0 + w_half + gap, y_gm, w_right_half, g_mid_h),
                (x0, y_gb, w_third, g_bot_h),
                (x0 + w_third + gap, y_gb, w_mid_third, g_bot_h),
                (x0 + w_third + gap + w_mid_third + gap, y_gb, w_third, g_bot_h),
            ]

        return self._get_grid_template_cells("stack-2")

    def _compose_grid_collage(
        self,
        style: str,
        first_item: Optional[Tuple[Any, Optional[str]]] = None,
    ) -> Tuple[Optional[Any], List[Dict[str, Any]]]:
        """
        Composes an even-spaced grid collage for `style` over a dark bokeh background
        with thin 2px white tile borders. Strictly aligns photo orientation with tile
        orientation (Landscape photo in Landscape tile, Portrait photo in Portrait tile).
        """
        cells = self._get_grid_template_cells(style)
        need_l = sum(1 for (_, _, w, h) in cells if w >= h)
        need_p = len(cells) - need_l

        l_items, p_items = self._collect_oriented_items(need_l, need_p, first_item=first_item)

        if len(l_items) < need_l or len(p_items) < need_p:
            if self.target_w >= self.target_h:
                fallback_order = [
                    "grid-classic-5",
                    "bento-4",
                    "grid-trio",
                    "stack-3",
                    "stack-2",
                    "horiz-2p",
                ]
            else:
                fallback_order = [
                    "grid-classic-5",
                    "grid-trio",
                    "bento-4",
                    "stack-3",
                    "stack-2",
                ]
            chosen_fallback = None
            for fb_style in fallback_order:
                fb_cells = self._get_grid_template_cells(fb_style)
                fb_l = sum(1 for (_, _, w, h) in fb_cells if w >= h)
                fb_p = len(fb_cells) - fb_l
                if len(l_items) >= fb_l and len(p_items) >= fb_p:
                    chosen_fallback = (fb_style, fb_cells, fb_l, fb_p)
                    break

            if chosen_fallback is None:
                all_collected = l_items + p_items
                if not all_collected:
                    return None, []
                single_item = all_collected[0]
                for it in reversed(l_items[1:] if l_items and single_item == l_items[0] else l_items):
                    self._enqueue_oriented_item(
                        self._landscape_queue, self._overflow_landscape_urls, it, front=True
                    )
                for it in reversed(p_items[1:] if p_items and single_item == p_items[0] else p_items):
                    self._enqueue_oriented_item(
                        self._portrait_queue, self._overflow_portrait_urls, it, front=True
                    )
                s_img, s_mp4 = single_item
                out, rects = self._compose_single_photo(s_img)
                vids = self._extract_video_list_from_tiles([single_item], rects, inset_border=False)
                return out, vids

            style, cells, need_l, need_p = chosen_fallback
            while len(l_items) > need_l:
                self._enqueue_oriented_item(
                    self._landscape_queue, self._overflow_landscape_urls, l_items.pop(), front=True
                )
            while len(p_items) > need_p:
                self._enqueue_oriented_item(
                    self._portrait_queue, self._overflow_portrait_urls, p_items.pop(), front=True
                )

        if len(l_items) > 1:
            random.shuffle(l_items)
        if len(p_items) > 1:
            random.shuffle(p_items)

        group: List[Tuple[Any, Optional[str]]] = []
        li = 0
        pi = 0
        for (_, _, w, h) in cells:
            if w >= h:
                group.append(l_items[li])
                li += 1
            else:
                group.append(p_items[pi])
                pi += 1

        canvas = self._make_bokeh_canvas(group[0][0], brightness=0.32)
        for idx, (x, y, w, h) in enumerate(cells):
            img = group[idx][0]
            self._paste_rounded_tile(canvas, img, x, y, w, h, radius=10, border=True)

        vid_slots = [idx + 1 for idx, it in enumerate(group) if it[1] is not None]
        if vid_slots:
            logger.info("Rendering %s layout (%d tiles, video in tile %s).", style, len(cells), vid_slots)
        else:
            logger.info("Rendering %s layout with %d tiles.", style, len(cells))

        vids = self._extract_video_list_from_tiles(group, cells, inset_border=True)
        del group
        gc.collect()
        return canvas, vids

    # --------------------------------------------------------------------------
    # Google Photo Wall Style Composer (Max 3 Staggered Framed Prints)
    # --------------------------------------------------------------------------

    @staticmethod
    def photo_wall_damped_progress(t: float) -> float:
        """
        Decelerating speed-damper easing curve on `[0.0, 1.0]`:
        `f(t) = 1.0 - ((1.0 - t) ** 2.5) * exp(-2.0 * t)`.
        Starts fast (`f'(0) = 4.5`) and asymptotically damps to zero velocity
        at rest (`f'(1) = 0.0`) with strictly monotonic progress and zero overshoot.
        """
        clamped = max(0.0, min(1.0, float(t)))
        if clamped <= 0.0:
            return 0.0
        if clamped >= 1.0:
            return 1.0
        return 1.0 - ((1.0 - clamped) ** 2.5) * math.exp(-2.0 * clamped)

    @staticmethod
    def _compute_rotated_aabb(cw: int, ch: int, tilt_deg: float) -> Tuple[int, int]:
        """Returns `(rot_w, rot_h)` integer axis-aligned bounding box for `(cw, ch)` tilted by `tilt_deg`."""
        rad = abs(math.radians(float(tilt_deg)))
        cos_a = abs(math.cos(rad))
        sin_a = abs(math.sin(rad))
        rot_w = int(math.ceil(cw * cos_a + ch * sin_a))
        rot_h = int(math.ceil(cw * sin_a + ch * cos_a))
        return max(1, rot_w), max(1, rot_h)

    @classmethod
    def pick_photo_wall_tilts(
        cls,
        count: int,
        seed_index: int = 0,
        fixed_zero_indices: Optional[Any] = None,
        jitter_deg: float = 0.0,
    ) -> Tuple[float, ...]:
        """
        Selects varied per-card tilt angles (degrees) for a `photo-wall` print
        combination. Card indices in `fixed_zero_indices` (e.g., active videos)
        remain at `0.0` degrees so unrotated video overlays stay aligned.
        """
        n = max(1, min(cls.PHOTO_WALL_MAX_ITEMS, int(count)))
        if n == 1:
            presets = cls.PHOTO_WALL_TILT_PRESETS_1
        elif n == 2:
            presets = cls.PHOTO_WALL_TILT_PRESETS_2
        else:
            presets = cls.PHOTO_WALL_TILT_PRESETS_3
        base = presets[int(seed_index) % len(presets)]
        fixed = set(fixed_zero_indices or ())
        max_tilt = float(cls.PHOTO_WALL_MAX_TILT_DEG)
        result: List[float] = []
        for i in range(n):
            if i in fixed:
                result.append(0.0)
                continue
            angle = float(base[i])
            if jitter_deg > 0.0:
                angle += random.uniform(-float(jitter_deg), float(jitter_deg))
                if abs(angle) < 0.8:
                    angle = 0.8 if base[i] >= 0 else -0.8
            angle = max(-max_tilt, min(max_tilt, angle))
            result.append(round(angle, 2))
        return tuple(result)

    @classmethod
    def format_photo_wall_date(cls, ts_val: Any, lang: str = "en") -> Tuple[str, str]:
        """
        Formats a media timestamp (seconds or milliseconds since epoch) into a
        localized `(DATE_LEFT, DATE_RIGHT)` pair aligned with the frame's
        `language` setting (`en`, `zh`, `ja`, `ko`, `es`, `de`), or `("", "")`
        if undated.
        """
        try:
            raw = int(ts_val or 0)
        except Exception:
            return ("", "")
        ts_sec = raw // 1000 if raw > 100000000000 else raw
        if ts_sec <= 946684800:  # Before 2000-01-01 UTC
            return ("", "")
        try:
            dt = datetime.datetime.fromtimestamp(ts_sec)
        except Exception:
            return ("", "")
        lang_norm = str(lang or "en").strip().lower().split("-")[0].split("_")[0]
        m_idx = dt.month - 1
        if lang_norm in ("zh", "ja"):
            return (f"{dt.month}月{dt.day}日", f"{dt.year}年")
        if lang_norm == "ko":
            return (f"{dt.month}월 {dt.day}일", f"{dt.year}년")
        if lang_norm == "es":
            return (f"{dt.day:02d} {cls._PHOTO_WALL_MONTHS_ES[m_idx]}", f"{dt.year}")
        if lang_norm == "de":
            return (f"{dt.day:02d}. {cls._PHOTO_WALL_MONTHS_DE[m_idx]}", f"{dt.year}")
        return (f"{dt.day:02d} {cls._PHOTO_WALL_MONTHS_EN[m_idx]}", f"{dt.year}")

    def _lookup_item_timestamp(self, source_url: str) -> int:
        if not source_url:
            return 0
        key = self._normalize_media_key(source_url)
        if not key:
            return 0
        with self._sources_lock:
            return int((getattr(self, "_item_added_ts", {}) or {}).get(key, 0) or 0)

    @staticmethod
    def _make_photo_wall_card_slot(cx: int, cy: int, cw: int, ch: int) -> Dict[str, Tuple[int, int, int, int]]:
        cw = max(24, int(round(cw)))
        ch = max(28, int(round(ch)))
        min_dim = min(cw, ch)
        b_side = max(4, min(cw // 6, int(round(min_dim * 0.036))))
        b_top = b_side
        b_bot = max(b_side + 8, min(ch // 4, int(round(min_dim * 0.088))))
        avail_pw = max(2, cw - 2 * b_side)
        avail_ph = max(2, ch - b_top - b_bot)
        pw = max(2, (avail_pw // 2) * 2)
        ph = max(2, (avail_ph // 2) * 2)
        px = int(cx) + (cw - pw) // 2
        py = int(cy) + b_top
        return {
            "card": (int(cx), int(cy), int(cw), int(ch)),
            "photo": (int(px), int(py), int(pw), int(ph)),
        }

    @staticmethod
    def pick_photo_wall_count(max_available: int, rng: Optional[Any] = None) -> int:
        """
        Picks a varied Photo Wall print count up to 3:
          - 1 available -> 1
          - 2 available -> 1 (35%) or 2 (65%)
          - 3+ available -> 1 (20%), 2 (35%), or 3 (45%)
        """
        m = max(1, min(3, int(max_available)))
        if m == 1:
            return 1
        r_fn = rng.random if rng is not None else random.random
        roll = float(r_fn())
        if m == 2:
            return 1 if roll < 0.35 else 2
        if roll < 0.20:
            return 1
        if roll < 0.55:
            return 2
        return 3

    @classmethod
    def compute_photo_wall_cards(
        cls,
        target_w: int,
        target_h: int,
        photo_aspects: List[float],
        variant: int = 0,
        tilts: Optional[Any] = None,
    ) -> List[Dict[str, Any]]:
        """
        Computes 1 to 3 enlarged (~+25% over v1) tilted Polaroid print slots over
        a lively blurred gallery wall with controlled 6%-10% overlap (`<= 12.5%`
        of the smaller card area) across both landscape and portrait screens.
        """
        W = max(120, int(target_w))
        H = max(120, int(target_h))
        aspects = [
            max(0.45, min(2.2, float(a if a and a > 0 else 1.333)))
            for a in (photo_aspects[: cls.PHOTO_WALL_MAX_ITEMS] or [1.333])
        ]
        n = len(aspects)
        v = int(variant) % 4
        slots: List[Optional[Dict[str, Any]]] = [None] * n

        def card_ar_for_photo(a: float, lo: float, hi: float) -> float:
            ca = max(lo, min(hi, a))
            return 1.0 / (1.0 / ca + 0.048)

        if W >= H:
            mx = max(14, int(round(W * 0.026)))
            my = max(14, int(round(H * 0.036)))
            inner_w = max(80, W - 2 * mx)
            inner_h = max(80, H - 2 * my)

            if n == 1:
                car = card_ar_for_photo(aspects[0], 0.55, 1.75)
                ch_f = min(inner_h * 0.93, (inner_w * 0.90) / car)
                cw_f = ch_f * car
                cx = int(round((W - cw_f) * (0.48 if v % 2 == 0 else 0.52)))
                cy = int(round((H - ch_f) * 0.50))
                slots[0] = cls._make_photo_wall_card_slot(cx, cy, cw_f, ch_f)
            elif n == 2:
                cars = [card_ar_for_photo(a, 0.64, 1.55) for a in aspects]
                scales = [0.92, 0.85] if v % 2 == 0 else [0.85, 0.92]
                y_fracs = [0.22, 0.82] if v in (0, 2) else [0.82, 0.22]
                span_factor = sum(scales[i] * cars[i] for i in range(2)) - 0.085 * min(
                    scales[0] * cars[0], scales[1] * cars[1]
                )
                u = min((inner_w * 0.94) / max(0.2, span_factor), (inner_h * 0.92) / max(scales))
                cws = [max(32, int(round(scales[i] * cars[i] * u))) for i in range(2)]
                chs = [max(36, int(round(scales[i] * u))) for i in range(2)]
                ov_x = int(round(min(cws) * 0.085))
                total_w = cws[0] + cws[1] - ov_x
                cur_x = mx + max(0, (inner_w - total_w) // 2)
                for i in range(2):
                    slack_y = max(0, inner_h - chs[i])
                    cy = my + int(round(y_fracs[i] * slack_y))
                    slots[i] = cls._make_photo_wall_card_slot(cur_x, cy, cws[i], chs[i])
                    cur_x += cws[i] - ov_x
            else:
                land_count = sum(1 for a in aspects if a >= 1.05)
                if land_count <= 1:
                    cars = [card_ar_for_photo(a, 0.66, 1.38) for a in aspects]
                    if v == 0:
                        base_scales, y_fracs = [0.84, 0.78, 0.92], [0.22, 0.86, 0.14]
                    elif v == 1:
                        base_scales, y_fracs = [0.92, 0.78, 0.84], [0.14, 0.86, 0.22]
                    elif v == 2:
                        base_scales, y_fracs = [0.80, 0.92, 0.82], [0.82, 0.12, 0.72]
                    else:
                        base_scales, y_fracs = [0.78, 0.88, 0.92], [0.84, 0.36, 0.10]
                    scales = [
                        base_scales[i] * (min(1.0, math.pow(0.96 / cars[i], 0.42)) if cars[i] > 1.0 else 1.0)
                        for i in range(3)
                    ]
                    w_units = [scales[i] * cars[i] for i in range(3)]
                    ov_u = 0.085 * min(w_units)
                    span_u = sum(w_units) - 2.0 * ov_u
                    u = min((inner_w * 0.97) / max(0.2, span_u), (inner_h * 0.91) / max(scales))
                    cws = [max(30, int(round(w_units[i] * u))) for i in range(3)]
                    chs = [max(34, int(round(scales[i] * u))) for i in range(3)]
                    ov_x = int(round(min(cws) * 0.085))
                    total_w = sum(cws) - 2 * ov_x
                    cur_x = mx + max(0, (inner_w - total_w) // 2)
                    for i in range(3):
                        slack_y = max(0, inner_h - chs[i])
                        cy = my + int(round(y_fracs[i] * slack_y))
                        slots[i] = cls._make_photo_wall_card_slot(cur_x, cy, cws[i], chs[i])
                        cur_x += cws[i] - ov_x
                else:
                    port_indices = [idx for idx, a in enumerate(aspects) if a < 1.05]
                    hero_idx = port_indices[0] if port_indices else (2 if v in (0, 3) else 0)
                    stack_indices = [idx for idx in range(3) if idx != hero_idx]
                    hero_on_right = v in (0, 2)

                    hero_car = card_ar_for_photo(aspects[hero_idx], 0.65, 1.55)
                    hero_col_w = int(round(inner_w * (0.45 if hero_car < 1.0 else 0.50)))
                    ov_col = int(round(hero_col_w * 0.08))
                    stack_col_w = max(48, inner_w - hero_col_w + ov_col)
                    if hero_on_right:
                        stack_col_x = mx
                        hero_col_x = mx + stack_col_w - ov_col
                    else:
                        hero_col_x = mx
                        stack_col_x = mx + hero_col_w - ov_col

                    h_ch = min(inner_h * 0.92, (hero_col_w * 0.98) / hero_car)
                    h_cw = h_ch * hero_car
                    h_cx = hero_col_x + int(round((hero_col_w - h_cw) * (0.62 if hero_on_right else 0.38)))
                    h_cy = my + int(round((inner_h - h_ch) * (0.30 if v % 2 == 0 else 0.68)))
                    slots[hero_idx] = cls._make_photo_wall_card_slot(h_cx, h_cy, h_cw, h_ch)

                    s_scales = [1.02, 0.95] if v % 2 == 0 else [0.95, 1.02]
                    s_x_fracs = [0.06, 0.88] if hero_on_right else [0.94, 0.12]
                    band_h = max(40, int(round(inner_h * 0.54)))
                    s_cws: List[int] = []
                    s_chs: List[int] = []
                    for j, s_idx in enumerate(stack_indices):
                        scar = card_ar_for_photo(aspects[s_idx], 0.85, 1.65)
                        ch_j = min(band_h * 0.96, (stack_col_w * 0.82 * s_scales[j]) / scar)
                        cw_j = ch_j * scar
                        s_cws.append(max(30, int(round(cw_j))))
                        s_chs.append(max(34, int(round(ch_j))))
                    ov_y = int(round(min(s_chs) * 0.085))
                    total_sh = s_chs[0] + s_chs[1] - ov_y
                    cur_sy = my + max(0, (inner_h - total_sh) // 2)
                    for j, s_idx in enumerate(stack_indices):
                        slack_x = max(0, stack_col_w - s_cws[j])
                        sx = stack_col_x + int(round(s_x_fracs[j] * slack_x))
                        slots[s_idx] = cls._make_photo_wall_card_slot(sx, cur_sy, s_cws[j], s_chs[j])
                        cur_sy += s_chs[j] - ov_y
        else:
            mx = max(14, int(round(W * 0.036)))
            my = max(14, int(round(H * 0.028)))
            inner_w = max(80, W - 2 * mx)
            inner_h = max(80, H - 2 * my)

            if n == 1:
                car = card_ar_for_photo(aspects[0], 0.55, 1.75)
                ch_f = min(inner_h * 0.88, (inner_w * 0.94) / car)
                cw_f = ch_f * car
                cx = int(round((W - cw_f) / 2.0))
                cy = int(round((H - ch_f) / 2.0))
                slots[0] = cls._make_photo_wall_card_slot(cx, cy, cw_f, ch_f)
            elif n == 2:
                cars = [card_ar_for_photo(a, 0.62, 1.55) for a in aspects]
                scales = [0.96, 0.88] if v % 2 == 0 else [0.88, 0.96]
                x_fracs = [0.14, 0.86] if v in (0, 3) else [0.86, 0.14]
                cws, chs = [], []
                band_h = max(40, int(round(inner_h * 0.54)))
                for i in range(2):
                    ch_i = min(band_h * 0.96, (inner_w * 0.90 * scales[i]) / cars[i])
                    cws.append(max(30, int(round(ch_i * cars[i]))))
                    chs.append(max(34, int(round(ch_i))))
                ov_y = int(round(min(chs) * 0.085))
                total_h = chs[0] + chs[1] - ov_y
                cur_y = my + max(0, (inner_h - total_h) // 2)
                for i in range(2):
                    cx = mx + int(round(x_fracs[i] * max(0, inner_w - cws[i])))
                    slots[i] = cls._make_photo_wall_card_slot(cx, cur_y, cws[i], chs[i])
                    cur_y += chs[i] - ov_y
            else:
                land_count_p = sum(1 for a in aspects if a >= 1.05)
                if land_count_p >= 2:
                    x_fracs = [0.10, 0.90, 0.22] if v % 2 == 0 else [0.90, 0.10, 0.78]
                    scales = [0.92, 0.84, 0.90]
                    cws, chs = [], []
                    band_h = max(36, int(round(inner_h * 0.38)))
                    for i in range(3):
                        car = card_ar_for_photo(aspects[i], 0.65, 1.72)
                        ch_i = min(band_h * 0.96, (inner_w * 0.90 * scales[i]) / car)
                        cws.append(max(30, int(round(ch_i * car))))
                        chs.append(max(34, int(round(ch_i))))
                    ov_y = int(round(min(chs) * 0.08))
                    total_h = sum(chs) - 2 * ov_y
                    cur_y = my + max(0, (inner_h - total_h) // 2)
                    for i in range(3):
                        cx = mx + int(round(x_fracs[i] * max(0, inner_w - cws[i])))
                        slots[i] = cls._make_photo_wall_card_slot(cx, cur_y, cws[i], chs[i])
                        cur_y += chs[i] - ov_y
                else:
                    land_indices = [idx for idx, a in enumerate(aspects) if a >= 1.05]
                    hero_idx = land_indices[0] if land_indices else (0 if v % 2 == 0 else 2)
                    pair_indices = [idx for idx in range(3) if idx != hero_idx]
                    hero_on_top = v in (0, 2)
                    hero_band_h = max(44, int(round(inner_h * 0.48)))
                    ov_y = int(round(inner_h * 0.036))
                    pair_band_h = max(44, inner_h - hero_band_h + ov_y)
                    hero_band_y = my if hero_on_top else (my + pair_band_h - ov_y)
                    pair_band_y = (my + hero_band_h - ov_y) if hero_on_top else my

                    hero_car = card_ar_for_photo(aspects[hero_idx], 0.65, 1.65)
                    h_ch = min(hero_band_h * 0.95, (inner_w * 0.92) / hero_car)
                    h_cw = h_ch * hero_car
                    h_cx = mx + int(round(max(0.0, inner_w - h_cw) * (0.28 if v % 2 == 0 else 0.72)))
                    h_cy = hero_band_y + int(round(max(0.0, hero_band_h - h_ch) * (0.45 if hero_on_top else 0.55)))
                    slots[hero_idx] = cls._make_photo_wall_card_slot(h_cx, h_cy, h_cw, h_ch)

                    p_cars = [card_ar_for_photo(aspects[idx], 0.60, 1.35) for idx in pair_indices]
                    p_scales = [0.96, 0.88] if v % 2 == 0 else [0.88, 0.96]
                    p_y_fracs = [0.18, 0.84] if v in (0, 3) else [0.84, 0.18]
                    pw_units = [p_scales[j] * p_cars[j] for j in range(2)]
                    ov_pu = 0.08 * min(pw_units)
                    u = min((inner_w * 0.98) / max(0.2, sum(pw_units) - ov_pu), (pair_band_h * 0.92) / max(p_scales))
                    p_cws = [max(28, int(round(pw_units[j] * u))) for j in range(2)]
                    p_chs = [max(32, int(round(p_scales[j] * u))) for j in range(2)]
                    ov_px = int(round(min(p_cws) * 0.08))
                    cur_px = mx + max(0, (inner_w - (sum(p_cws) - ov_px)) // 2)
                    for j, p_idx in enumerate(pair_indices):
                        py_slot = pair_band_y + int(round(p_y_fracs[j] * max(0, pair_band_h - p_chs[j])))
                        slots[p_idx] = cls._make_photo_wall_card_slot(cur_px, py_slot, p_cws[j], p_chs[j])
                        cur_px += p_cws[j] - ov_px

        resolved: List[Dict[str, Any]] = [s for s in slots if s is not None]

        # Enforce max pairwise overlap ratio <= 12.0% of smaller card area across all aspect mixes
        for _ in range(5):
            adjusted = False
            for i in range(len(resolved)):
                axi, ayi, awi, ahi = resolved[i]["card"]
                for j in range(i + 1, len(resolved)):
                    bxj, byj, bwj, bhj = resolved[j]["card"]
                    ox = max(0, min(axi + awi, bxj + bwj) - max(axi, bxj))
                    oy = max(0, min(ayi + ahi, byj + bhj) - max(ayi, byj))
                    if ox > 0 and oy > 0:
                        ratio = (ox * oy) / float(max(1, min(awi * ahi, bwj * bhj)))
                        if ratio > 0.118:
                            sc = 0.93
                            for k in (i, j):
                                ckx, cky, ckw, ckh = resolved[k]["card"]
                                nw = max(24, int(math.floor(ckw * sc)))
                                nh = max(28, int(math.floor(ckh * sc)))
                                nx = int(round(ckx + (ckw - nw) * 0.5))
                                ny = int(round(cky + (ckh - nh) * 0.5))
                                resolved[k] = cls._make_photo_wall_card_slot(nx, ny, nw, nh)
                            axi, ayi, awi, ahi = resolved[i]["card"]
                            adjusted = True
            if not adjusted:
                break

        raw_tilts = list(tilts) if tilts is not None else [0.0] * len(resolved)
        safe_margin = max(10, min(14, mx, my))
        max_allow_w = max(40, W - 2 * safe_margin)
        max_allow_h = max(40, H - 2 * safe_margin)

        for idx, slot in enumerate(resolved):
            tilt_deg = float(raw_tilts[idx]) if idx < len(raw_tilts) else 0.0
            tilt_deg = max(-float(cls.PHOTO_WALL_MAX_TILT_DEG), min(float(cls.PHOTO_WALL_MAX_TILT_DEG), tilt_deg))
            cx, cy, cw, ch = slot["card"]
            center_x = cx + cw / 2.0
            center_y = cy + ch / 2.0

            if abs(tilt_deg) > 1e-4:
                rot_w, rot_h = cls._compute_rotated_aabb(cw, ch, tilt_deg)
                if rot_w > max_allow_w or rot_h > max_allow_h:
                    scale_f = min(max_allow_w / float(rot_w), max_allow_h / float(rot_h)) * 0.98
                    new_cw = max(24, int(math.floor(cw * scale_f)))
                    new_ch = max(28, int(math.floor(ch * scale_f)))
                    new_cx = int(round(center_x - new_cw / 2.0))
                    new_cy = int(round(center_y - new_ch / 2.0))
                    slot = cls._make_photo_wall_card_slot(new_cx, new_cy, new_cw, new_ch)
                    cx, cy, cw, ch = slot["card"]
                    center_x = cx + cw / 2.0
                    center_y = cy + ch / 2.0
                    rot_w, rot_h = cls._compute_rotated_aabb(cw, ch, tilt_deg)
            else:
                rot_w, rot_h = cw, ch

            rx0 = int(round(center_x - rot_w / 2.0))
            ry0 = int(round(center_y - rot_h / 2.0))
            rx1 = rx0 + rot_w
            ry1 = ry0 + rot_h

            shift_x = 0
            if rx0 < safe_margin:
                shift_x = safe_margin - rx0
            elif rx1 > W - safe_margin:
                shift_x = (W - safe_margin) - rx1
            shift_y = 0
            if ry0 < safe_margin:
                shift_y = safe_margin - ry0
            elif ry1 > H - safe_margin:
                shift_y = (H - safe_margin) - ry1

            if shift_x or shift_y:
                cx += shift_x
                cy += shift_y
                px, py, pw, ph = slot["photo"]
                slot = {
                    "card": (cx, cy, cw, ch),
                    "photo": (px + shift_x, py + shift_y, pw, ph),
                }
                rx0 += shift_x
                rx1 += shift_x
                ry0 += shift_y
                ry1 += shift_y

            slot["tilt_deg"] = round(tilt_deg, 2)
            slot["rot_bounds"] = (int(rx0), int(ry0), int(rx1), int(ry1))
            resolved[idx] = slot

        # Assign distinct, strictly off-screen fly-in vectors for each card
        m = len(resolved)
        dirs: List[str] = ["bottom"] * m
        if m == 1:
            dirs[0] = ("bottom", "left", "right", "top")[v % 4]
        elif m == 2:
            if W >= H:
                dirs = ["left", "right"] if v % 2 == 0 else ["top", "bottom"]
            else:
                dirs = ["top", "bottom"] if v % 2 == 0 else ["left", "right"]
        else:
            centers = [
                ((s["rot_bounds"][0] + s["rot_bounds"][2]) * 0.5, (s["rot_bounds"][1] + s["rot_bounds"][3]) * 0.5)
                for s in resolved
            ]
            if W >= H:
                order_x = sorted(range(m), key=lambda k: centers[k][0])
                dirs[order_x[0]] = "left"
                dirs[order_x[-1]] = "right"
                mid_idx = order_x[1]
                dirs[mid_idx] = "top" if centers[mid_idx][1] < H * 0.45 else "bottom"
            else:
                order_y = sorted(range(m), key=lambda k: centers[k][1])
                dirs[order_y[0]] = "top"
                dirs[order_y[-1]] = "bottom"
                mid_idx = order_y[1]
                dirs[mid_idx] = "left" if centers[mid_idx][0] < W * 0.5 else "right"

        for idx, slot in enumerate(resolved):
            cx, cy, cw, ch = slot["card"]
            rx0, ry0, rx1, ry1 = slot["rot_bounds"]
            min_dim = min(cw, ch)
            shadow_margin = max(24, int(round(min(W, H) * 0.04))) + max(12, int(round(min_dim * 0.09)))
            ccx = (rx0 + rx1) * 0.5
            ccy = (ry0 + ry1) * 0.5
            direction = dirs[idx]
            if direction == "left":
                fly_dx = -(rx1 + shadow_margin)
                fly_dy = int(round((ccy - H * 0.5) * 0.14))
            elif direction == "right":
                fly_dx = (W + shadow_margin) - rx0
                fly_dy = int(round((ccy - H * 0.5) * 0.14))
            elif direction == "top":
                fly_dx = int(round((ccx - W * 0.5) * 0.14))
                fly_dy = -(ry1 + shadow_margin)
            else:  # bottom
                fly_dx = int(round((ccx - W * 0.5) * 0.14))
                fly_dy = (H + shadow_margin) - ry0
            slot["fly_offset"] = (int(fly_dx), int(fly_dy))

        return resolved

    @classmethod
    def normalize_photo_wall_bg(cls, mode: Any) -> str:
        s = str(mode or "auto").strip().lower()
        return s if s in cls.PHOTO_WALL_BG_MODES else "auto"

    @classmethod
    def pick_photo_wall_bg_pattern(cls, bg_mode: str = "auto", rng: Optional[Any] = None) -> str:
        mode = cls.normalize_photo_wall_bg(bg_mode)
        if mode == "bright":
            pool = cls.PHOTO_WALL_BG_PATTERNS_BRIGHT
        elif mode == "rich":
            pool = cls.PHOTO_WALL_BG_PATTERNS_RICH
        else:
            pool = cls.PHOTO_WALL_BG_PATTERNS
        chooser = rng.choice if rng is not None else random.choice
        return chooser(pool)

    @staticmethod
    def _extract_photo_wall_aura_colors(images: List[Any], rich: bool = False) -> List[Tuple[int, int, int]]:
        palette: List[Tuple[int, int, int]] = []
        if PIL_AVAILABLE and Image:
            for im in (images or [])[:3]:
                if not hasattr(im, "convert"):
                    continue
                try:
                    tiny = im.convert("RGB").resize((12, 12), Image.Resampling.BILINEAR)
                    pxs = list(tiny.getdata())
                    best = max(pxs, key=lambda c: max(c) - min(c) + (sum(c) // 18))
                    if rich:
                        toned = tuple(int(round(42 + (ch / 255.0) * 118)) for ch in best)
                    else:
                        toned = tuple(int(round(145 + (ch / 255.0) * 95)) for ch in best)
                    palette.append(toned)  # type: ignore[arg-type]
                except Exception:
                    pass
        defaults = (
            [(138, 82, 98), (58, 102, 132), (148, 102, 62), (72, 114, 88)]
            if rich
            else [(246, 196, 174), (168, 212, 232), (192, 224, 178), (222, 188, 232)]
        )
        while len(palette) < 4:
            palette.append(defaults[len(palette) % len(defaults)])
        return palette[:4]

    @classmethod
    def _make_photo_wall_canvas(
        cls,
        target_w: int,
        target_h: int,
        pattern: Optional[str] = None,
        seed: Optional[int] = None,
        source_images: Optional[List[Any]] = None,
        bg_mode: str = "auto",
    ) -> Any:
        """
        Generates an unfocused (Gaussian-blurred) gallery wall backdrop from 12 procedural
        patterns (6 vivid bright gallery tones and 6 rich/moody warm/dark textures) so
        crisp white Polaroids stand out cleanly.
        """
        if not PIL_AVAILABLE or not Image:
            return None
        try:
            rng = random.Random(seed if seed is not None else random.randint(1, 999999))
            chosen = pattern if pattern in cls.PHOTO_WALL_BG_PATTERNS else cls.pick_photo_wall_bg_pattern(bg_mode, rng)
            scale_base = 320
            if target_w >= target_h:
                tw = scale_base
                th = max(80, int(round(scale_base * (target_h / float(max(1, target_w))))))
            else:
                th = scale_base
                tw = max(80, int(round(scale_base * (target_w / float(max(1, target_h))))))

            bg = Image.new("RGBA", (tw, th), (244, 240, 234, 255))
            draw = ImageDraw.Draw(bg, "RGBA")
            is_rich = chosen in cls.PHOTO_WALL_BG_PATTERNS_RICH

            if chosen == "sunlit-bokeh":
                for y in range(th):
                    t = y / float(max(1, th - 1))
                    draw.line([(0, y), (tw, y)], fill=(int(248 - 16 * t), int(238 - 16 * t), int(222 - 14 * t), 255))
                colors = [
                    (255, 200, 128, 165),
                    (246, 172, 158, 155),
                    (148, 206, 224, 160),
                    (198, 222, 156, 155),
                    (255, 232, 168, 175),
                ]
                draw.polygon([(int(tw * 0.08), 0), (int(tw * 0.56), 0), (int(tw * 0.92), th), (int(tw * 0.42), th)], fill=(255, 244, 210, 125))
                for i in range(20):
                    rad = rng.randint(18, 56)
                    cx, cy = rng.randint(-15, tw + 15), rng.randint(-15, th + 15)
                    draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=colors[i % len(colors)])
                blur_r = 9
            elif chosen == "leaf-dapple":
                for y in range(th):
                    t = y / float(max(1, th - 1))
                    draw.line([(0, y), (tw, y)], fill=(int(238 - 14 * t), int(246 - 14 * t), int(230 - 14 * t), 255))
                draw.polygon([(0, 0), (int(tw * 0.48), 0), (int(tw * 0.85), th), (int(tw * 0.25), th)], fill=(252, 244, 204, 145))
                leaf_cols = [(152, 204, 162, 150), (184, 216, 154, 150), (144, 198, 174, 150), (242, 220, 156, 155)]
                for i in range(22):
                    cx, cy = rng.randint(-20, tw + 20), rng.randint(-20, th + 20)
                    rx = rng.randint(20, 52)
                    ry = int(rx * rng.uniform(0.45, 0.72))
                    draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=leaf_cols[i % len(leaf_cols)])
                blur_r = 9
            elif chosen == "pastel-terrazzo":
                draw.rectangle((0, 0, tw, th), fill=(244, 238, 228, 255))
                chip_cols = [
                    (226, 138, 114, 175),
                    (234, 192, 106, 170),
                    (132, 190, 166, 170),
                    (138, 174, 218, 170),
                    (218, 154, 182, 170),
                ]
                for i in range(34):
                    cx, cy = rng.randint(0, tw), rng.randint(0, th)
                    rad = rng.randint(12, 32)
                    verts = rng.randint(4, 6)
                    base_a = rng.uniform(0, math.tau)
                    pts = []
                    for k in range(verts):
                        a = base_a + (k / float(verts)) * math.tau + rng.uniform(-0.25, 0.25)
                        rr = rad * rng.uniform(0.7, 1.15)
                        pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
                    draw.polygon(pts, fill=chip_cols[i % len(chip_cols)])
                blur_r = 8
            elif chosen == "watercolor-bloom":
                draw.rectangle((0, 0, tw, th), fill=(240, 242, 248, 255))
                washes = [
                    (244, 178, 166, 170),
                    (176, 194, 238, 170),
                    (166, 222, 198, 170),
                    (246, 218, 156, 165),
                    (216, 176, 232, 165),
                ]
                for i in range(14):
                    cx, cy = rng.randint(-30, tw + 30), rng.randint(-30, th + 30)
                    rx, ry = rng.randint(48, 108), rng.randint(42, 92)
                    draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=washes[i % len(washes)])
                blur_r = 11
            elif chosen == "nordic-waves":
                draw.rectangle((0, 0, tw, th), fill=(244, 238, 230, 255))
                band_cols = [
                    (234, 162, 134, 165),
                    (144, 196, 194, 165),
                    (238, 202, 132, 165),
                    (168, 180, 224, 160),
                ]
                for idx_b, col in enumerate(band_cols):
                    base_y = int(th * (0.14 + idx_b * 0.22))
                    pts = [(x, base_y + int(math.sin(x * 0.032 + idx_b * 1.4) * 26)) for x in range(-10, tw + 21, 16)]
                    bh = rng.randint(30, 48)
                    draw.polygon(pts + [(x, y + bh) for (x, y) in reversed(pts)], fill=col)
                blur_r = 9
            elif chosen == "photo-aura":
                aura = cls._extract_photo_wall_aura_colors(source_images or [], rich=False)
                draw.rectangle((0, 0, tw, th), fill=(236, 238, 244, 255))
                centers = [(0.18, 0.24), (0.82, 0.26), (0.28, 0.78), (0.78, 0.75)]
                for i, (fx, fy) in enumerate(centers):
                    r, g, b = aura[i % len(aura)]
                    cx, cy = int(tw * fx), int(th * fy)
                    rad = int(max(tw, th) * 0.36)
                    draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(r, g, b, 195))
                blur_r = 13
            elif chosen == "warm-oak":
                for y in range(th):
                    t = y / float(max(1, th - 1))
                    draw.line([(0, y), (tw, y)], fill=(int(138 - 34 * t), int(94 - 26 * t), int(60 - 18 * t), 255))
                for i in range(10):
                    gy = int(th * (i / 9.5))
                    col = (178, 130, 86, 145) if (i % 2 == 0) else (72, 44, 24, 135)
                    pts = [(x, gy + int(math.sin(x * 0.025 + i * 1.1) * 10)) for x in range(-10, tw + 21, 16)]
                    bh = rng.randint(12, 22)
                    draw.polygon(pts + [(x, y + bh) for (x, y) in reversed(pts)], fill=col)
                draw.polygon([(0, 0), (int(tw * 0.55), 0), (int(tw * 0.90), th), (int(tw * 0.25), th)], fill=(255, 226, 172, 68))
                blur_r = 7
            elif chosen == "woven-linen":
                draw.rectangle((0, 0, tw, th), fill=(168, 152, 134, 255))
                for idx_r, y in enumerate(range(0, th, 12)):
                    col = (198, 184, 166, 115) if (idx_r % 2 == 0) else (122, 106, 90, 115)
                    draw.rectangle((0, y, tw, y + 6), fill=col)
                for idx_c, x in enumerate(range(0, tw, 12)):
                    col = (198, 184, 166, 105) if (idx_c % 2 == 0) else (122, 106, 90, 105)
                    draw.rectangle((x, 0, x + 6, th), fill=col)
                draw.ellipse((int(tw * 0.12), int(th * 0.12), int(tw * 0.88), int(th * 0.88)), fill=(224, 210, 192, 55))
                blur_r = 5
            elif chosen == "terracotta-sunset":
                for y in range(th):
                    t = y / float(max(1, th - 1))
                    draw.line([(0, y), (tw, y)], fill=(int(184 - 56 * t), int(104 - 36 * t), int(76 - 10 * t), 255))
                tcols = [(216, 126, 82, 160), (238, 182, 104, 145), (122, 72, 98, 145), (228, 150, 138, 130)]
                for idx_b, col in enumerate(tcols):
                    base_y = int(th * (0.18 + idx_b * 0.20))
                    pts = [(x, base_y + int(math.sin(x * 0.028 + idx_b * 1.7) * 24)) for x in range(-10, tw + 21, 16)]
                    draw.polygon(pts + [(x, y + 34) for (x, y) in reversed(pts)], fill=col)
                for i in range(10):
                    rad = rng.randint(24, 58)
                    cx, cy = rng.randint(-20, tw + 20), rng.randint(-20, th + 20)
                    draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=tcols[i % len(tcols)])
                blur_r = 10
            elif chosen == "twilight-bokeh":
                for y in range(th):
                    t = y / float(max(1, th - 1))
                    draw.line([(0, y), (tw, y)], fill=(int(28 + 26 * t), int(38 + 4 * t), int(68 + 10 * t), 255))
                bcols = [(255, 198, 110, 150), (88, 196, 214, 130), (178, 144, 236, 130), (238, 128, 148, 115)]
                for i in range(20):
                    rad = rng.randint(16, 48)
                    cx, cy = rng.randint(-15, tw + 15), rng.randint(-15, th + 15)
                    draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=bcols[i % len(bcols)])
                blur_r = 9
            elif chosen == "forest-canopy":
                for y in range(th):
                    t = y / float(max(1, th - 1))
                    draw.line([(0, y), (tw, y)], fill=(int(40 - 14 * t), int(74 - 22 * t), int(56 - 14 * t), 255))
                fcols = [(88, 138, 96, 155), (58, 106, 76, 145), (118, 156, 102, 135), (248, 224, 148, 135)]
                for i in range(22):
                    cx, cy = rng.randint(-20, tw + 20), rng.randint(-20, th + 20)
                    rx = rng.randint(20, 50)
                    ry = int(rx * rng.uniform(0.48, 0.78))
                    draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=fcols[i % len(fcols)])
                blur_r = 9
            else:  # deep-photo-aura
                aura = cls._extract_photo_wall_aura_colors(source_images or [], rich=True)
                draw.rectangle((0, 0, tw, th), fill=(36, 42, 54, 255))
                centers = [(0.18, 0.24), (0.82, 0.26), (0.28, 0.78), (0.78, 0.75)]
                for i, (fx, fy) in enumerate(centers):
                    r, g, b = aura[i % len(aura)]
                    cx, cy = int(tw * fx), int(th * fy)
                    rad = int(max(tw, th) * 0.36)
                    draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(r, g, b, 195))
                blur_r = 14

            blurred = bg.convert("RGB").filter(ImageFilter.GaussianBlur(radius=blur_r))
            if not is_rich:
                # Subtle 15% warm gallery lift so vivid patterns shine clearly while Polaroids still pop
                blurred = Image.blend(Image.new("RGB", blurred.size, (248, 246, 242)), blurred, 0.85)
            resample = Image.Resampling.BILINEAR if hasattr(Image, "Resampling") else Image.BILINEAR
            return blurred.resize((target_w, target_h), resample)
        except Exception:
            return Image.new("RGB", (target_w, target_h), (236, 234, 228))

    @classmethod
    def _load_photo_wall_font(cls, font_px: int, lang: str = "en") -> Any:
        if not PIL_AVAILABLE or not ImageFont:
            return None
        size = max(10, int(font_px))
        lang_norm = str(lang or "en").strip().lower().split("-")[0].split("_")[0]
        script = "ko" if lang_norm == "ko" else ("cjk" if lang_norm in ("zh", "ja") else "latin")
        cache_key = (size, script)
        cached = cls._PHOTO_WALL_FONT_CACHE.get(cache_key)
        if cached is not None:
            return cached
        if script == "ko":
            candidates = (
                "/usr/share/fonts/truetype/unfonts-core/UnDotum.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansKR-Regular.otf",
                "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
                "/System/Library/Fonts/AppleSDGothicNeo.ttc",
                "/Library/Fonts/Arial Unicode.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            )
        elif script == "cjk":
            candidates = (
                "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
                "/System/Library/Fonts/PingFang.ttc",
                "/System/Library/Fonts/STHeiti Medium.ttc",
                "/Library/Fonts/Arial Unicode.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            )
        else:
            candidates = (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
                "/System/Library/Fonts/Helvetica.ttc",
                "/System/Library/Fonts/SFNS.ttf",
                "/Library/Fonts/Arial.ttf",
            )
        font_obj = None
        for path in candidates:
            if os.path.exists(path):
                try:
                    font_obj = ImageFont.truetype(path, size=size)
                    break
                except Exception:
                    continue
        if font_obj is None:
            try:
                font_obj = ImageFont.load_default()
            except Exception:
                font_obj = None
        if font_obj is not None:
            cls._PHOTO_WALL_FONT_CACHE[cache_key] = font_obj
        return font_obj

    @staticmethod
    def _photo_wall_sprite_metrics(slot: Dict[str, Any]) -> Tuple[int, int, int, int, int]:
        cx, cy, cw, ch = slot["card"]
        px, py, _, _ = slot["photo"]
        rel_px = px - cx
        rel_py = py - cy
        min_dim = min(cw, ch)
        dx = max(4, int(round(min_dim * 0.015)))
        dy = max(6, int(round(min_dim * 0.024)))
        blur_r = max(4, int(round(min_dim * 0.026)))
        pad_s = blur_r * 2 + max(dx, dy) + 6
        return pad_s, cw + 2 * pad_s, ch + 2 * pad_s, rel_px, rel_py

    def _supports_tilted_video(self) -> bool:
        return (
            int(self.hw_profile.get("video_max_edge", 1920)) >= 600
            and "low-memory" not in str(self.hw_profile.get("name", "")).lower()
        )

    @classmethod
    def compute_photo_wall_video_geometry(
        cls,
        slot: Dict[str, Any],
        canvas_w: int,
        canvas_h: int,
    ) -> Dict[str, Any]:
        """
        Computes the screen-aligned canvas bounding box `(bx, by, bw, bh)` of a
        Photo Wall card's rotated inner photo window, rotating around card center
        (which differs from photo center due to the bottom Polaroid chin).
        """
        cx, cy, cw, ch = slot["card"]
        px, py, pw, ph = slot["photo"]
        tilt_deg = float(slot.get("tilt_deg", 0.0) or 0.0)
        card_cx = cx + cw / 2.0
        card_cy = cy + ch / 2.0
        dx = (px + pw / 2.0) - card_cx
        dy = (py + ph / 2.0) - card_cy
        rad = math.radians(tilt_deg)
        rot_cx = card_cx + dx * math.cos(rad) - dy * math.sin(rad)
        rot_cy = card_cy + dx * math.sin(rad) + dy * math.cos(rad)
        epw = max(2, (int(pw) // 2) * 2)
        eph = max(2, (int(ph) // 2) * 2)
        if abs(tilt_deg) <= 1e-4:
            bx = max(0, min(canvas_w - epw, int(px)))
            by = max(0, min(canvas_h - eph, int(py)))
            bbox = (bx, by, epw, eph)
        else:
            rot_w, rot_h = cls._compute_rotated_aabb(pw, ph, tilt_deg)
            max_cw = max(2, (int(canvas_w) // 2) * 2)
            max_ch = max(2, (int(canvas_h) // 2) * 2)
            bw = min(max_cw, max(2, ((rot_w + 3) // 2) * 2))
            bh = min(max_ch, max(2, ((rot_h + 3) // 2) * 2))
            bx = max(0, min(int(canvas_w) - bw, int(round(rot_cx - bw / 2.0))))
            by = max(0, min(int(canvas_h) - bh, int(round(rot_cy - bh / 2.0))))
            bbox = (bx, by, bw, bh)
        return {
            "bbox": bbox,
            "photo_size": (epw, eph),
            "rot_center": (rot_cx, rot_cy),
            "tilt_deg": tilt_deg,
        }

    @classmethod
    def _build_photo_wall_video_overlays(
        cls,
        slots: List[Dict[str, Any]],
        card_sprites_meta: List[Tuple[Any, int, int]],
        idx: int,
        canvas_w: int,
        canvas_h: int,
    ) -> Tuple[Tuple[int, int, int, int], Tuple[int, int], float, Optional[Any], Optional[Any]]:
        slot = slots[idx]
        geom = cls.compute_photo_wall_video_geometry(slot, canvas_w, canvas_h)
        bx, by, bw, bh = geom["bbox"]
        pw, ph = geom["photo_size"]
        tilt_deg = geom["tilt_deg"]
        if not PIL_AVAILABLE or not Image or not ImageDraw or not card_sprites_meta:
            return geom["bbox"], (pw, ph), tilt_deg, None, None

        pad_s, patch_w, patch_h, rel_px, rel_py = cls._photo_wall_sprite_metrics(slot)
        _, dst_x, dst_y = card_sprites_meta[idx]
        if abs(tilt_deg) > 1e-4:
            bicubic = Image.Resampling.BICUBIC if hasattr(Image, "Resampling") else (
                Image.BICUBIC if hasattr(Image, "BICUBIC") else 2
            )
            m = Image.new("L", (patch_w, patch_h), 255)
            md = ImageDraw.Draw(m)
            # Shrink inner cutout by 1px so rotated AA sits inside the card mat border without seams
            md.rectangle(
                (pad_s + rel_px + 1, pad_s + rel_py + 1, pad_s + rel_px + pw - 2, pad_s + rel_py + ph - 2),
                fill=0,
            )
            rot_m = m.rotate(-tilt_deg, resample=bicubic, expand=True, fillcolor=255)
            window_alpha = Image.new("L", (bw, bh), 255)
            window_alpha.paste(rot_m, (dst_x - bx, dst_y - by))
            frame_mask_pil: Optional[Any] = Image.new("RGBA", (bw, bh), (255, 255, 255, 255))
            frame_mask_pil.putalpha(window_alpha)
        else:
            window_alpha = Image.new("L", (bw, bh), 0)
            frame_mask_pil = None

        fg: Optional[Any] = None
        for j in range(idx + 1, len(card_sprites_meta)):
            spr_j, jdx, jdy = card_sprites_meta[j]
            if spr_j is None:
                continue
            ix0 = max(bx, jdx)
            iy0 = max(by, jdy)
            ix1 = min(bx + bw, jdx + spr_j.width)
            iy1 = min(by + bh, jdy + spr_j.height)
            if ix1 <= ix0 or iy1 <= iy0:
                continue
            if fg is None:
                fg = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
            crop_j = spr_j.crop((ix0 - jdx, iy0 - jdy, ix1 - jdx, iy1 - jdy))
            patch_bg = fg.crop((ix0 - bx, iy0 - by, ix1 - bx, iy1 - by))
            fg.paste(Image.alpha_composite(patch_bg, crop_j), (ix0 - bx, iy0 - by))

        if fg is not None:
            if abs(tilt_deg) > 1e-4 and ImageChops is not None:
                inner_alpha = window_alpha.point(lambda a: 255 - a)
                clipped_a = ImageChops.multiply(fg.getchannel("A"), inner_alpha)
                fg.putalpha(clipped_a)
            if fg.getbbox() is None:
                fg = None

        return geom["bbox"], (pw, ph), tilt_deg, frame_mask_pil, fg

    @classmethod
    def _render_photo_wall_card_sprite(
        cls,
        img: Any,
        date_pair: Tuple[str, str],
        slot: Dict[str, Any],
        lang: str = "en",
    ) -> Tuple[Any, int, int]:
        """
        Renders a single white-framed Polaroid/gallery print with soft drop
        shadow and localized bottom-chin date into an RGBA sprite rotated by
        `slot["tilt_deg"]`. Returns `(rot_sprite, dst_x, dst_y)`.
        """
        cx, cy, cw, ch = slot["card"]
        _, _, pw, ph = slot["photo"]
        tilt_deg = float(slot.get("tilt_deg", 0.0) or 0.0)
        date_left, date_right = date_pair
        pad_s, patch_w, patch_h, rel_px, rel_py = cls._photo_wall_sprite_metrics(slot)

        min_dim = min(cw, ch)
        dx = max(4, int(round(min_dim * 0.015)))
        dy = max(6, int(round(min_dim * 0.024)))
        blur_r = max(4, int(round(min_dim * 0.026)))
        resample = Image.Resampling.BILINEAR if (PIL_AVAILABLE and Image and hasattr(Image, "Resampling")) else 2
        bicubic = Image.Resampling.BICUBIC if (PIL_AVAILABLE and Image and hasattr(Image, "Resampling")) else (
            Image.BICUBIC if (PIL_AVAILABLE and Image and hasattr(Image, "BICUBIC")) else resample
        )

        # Build upright RGBA sprite seeded with shadow RGB so edges anti-alias cleanly
        sprite = Image.new("RGBA", (patch_w, patch_h), (24, 32, 44, 0))
        half_w = max(8, patch_w // 2)
        half_h = max(8, patch_h // 2)
        sh_x0 = max(1, (pad_s + dx) // 2)
        sh_y0 = max(1, (pad_s + dy) // 2)
        sh_x1 = min(half_w - 2, max(sh_x0 + 1, (pad_s + dx + cw) // 2))
        sh_y1 = min(half_h - 2, max(sh_y0 + 1, (pad_s + dy + ch) // 2))

        sh_mask = Image.new("L", (half_w, half_h), 0)
        sh_draw = ImageDraw.Draw(sh_mask)
        sh_draw.rectangle((sh_x0, sh_y0, sh_x1, sh_y1), fill=116)
        sh_mask = sh_mask.filter(ImageFilter.GaussianBlur(max(2, blur_r // 2)))
        sh_mask = sh_mask.resize((patch_w, patch_h), resample)
        sprite.putalpha(sh_mask)

        sdraw = ImageDraw.Draw(sprite)
        # Crisp white gallery/Polaroid paper mat with delicate edge bevel
        sdraw.rectangle(
            (pad_s, pad_s, pad_s + cw - 1, pad_s + ch - 1),
            fill=(252, 253, 255, 255),
            outline=(212, 218, 226, 255),
            width=1,
        )

        fitted = cls._smart_crop_fit(img, pw, ph)
        if fitted.mode != "RGBA":
            fitted = fitted.convert("RGBA")
        sprite.paste(fitted, (pad_s + rel_px, pad_s + rel_py))

        sdraw.rectangle(
            (pad_s + rel_px, pad_s + rel_py, pad_s + rel_px + pw - 1, pad_s + rel_py + ph - 1),
            outline=(224, 228, 234, 255),
            width=1,
        )

        if date_left or date_right:
            chin_top = pad_s + rel_py + ph
            chin_bot = pad_s + ch
            chin_h = max(12, chin_bot - chin_top)
            font_px = max(10, min(28, int(round(chin_h * 0.44))))
            font = cls._load_photo_wall_font(font_px, lang=lang)
            text_color = (104, 114, 126, 255)
            inset_pad = max(1, int(round(font_px * 0.1)))

            def _measure(txt: str) -> Tuple[int, int, int]:
                if not txt:
                    return (0, 0, 0)
                try:
                    bb = sdraw.textbbox((0, 0), txt, font=font)
                    return (bb[2] - bb[0], bb[3] - bb[1], bb[1])
                except Exception:
                    return (len(txt) * max(6, font_px // 2), font_px, 0)

            lw, lh, ltop = _measure(date_left)
            rw, rh, rtop = _measure(date_right)
            if date_left:
                ly = chin_top + (chin_h - lh) // 2 - ltop
                sdraw.text((pad_s + rel_px + inset_pad, ly), date_left, fill=text_color, font=font)
            if date_right and (lw + rw + inset_pad * 2 + 6 <= pw):
                ry = chin_top + (chin_h - rh) // 2 - rtop
                sdraw.text((pad_s + rel_px + pw - rw - inset_pad, ry), date_right, fill=text_color, font=font)

        if abs(tilt_deg) > 1e-4:
            # PIL rotate is CCW for positive angles; negate so +tilt_deg matches clockwise screen tilt
            rot_sprite = sprite.rotate(-tilt_deg, resample=bicubic, expand=True, fillcolor=(0, 0, 0, 0))
            del sprite
        else:
            rot_sprite = sprite

        card_center_x = cx + cw / 2.0
        card_center_y = cy + ch / 2.0
        dst_x = int(round(card_center_x - rot_sprite.width / 2.0))
        dst_y = int(round(card_center_y - rot_sprite.height / 2.0))
        return rot_sprite, dst_x, dst_y

    @classmethod
    def _render_photo_wall_slide(
        cls,
        items_with_dates: List[Tuple[Any, Tuple[str, str]]],
        target_w: int,
        target_h: int,
        variant: Optional[int] = None,
        tilts: Optional[Any] = None,
        lang: str = "en",
        return_anim_bundle: bool = False,
        pattern: Optional[str] = None,
        bg_mode: str = "auto",
        video_indices: Optional[Set[int]] = None,
    ) -> Any:
        """
        Renders up to 3 tilted physical white-framed prints with soft drop shadows
        and localized bottom-chin date stamps onto a lively unfocused blurred wall.
        Returns `(canvas, photo_rects)` by default, or
        `(canvas, photo_rects, anim_bundle)` when `return_anim_bundle=True`.
        """
        trimmed = items_with_dates[: cls.PHOTO_WALL_MAX_ITEMS]
        aspects = [img.width / float(max(1, img.height)) for img, _ in trimmed]
        chosen_variant = random.randint(0, 3) if variant is None else (int(variant) % 4)
        chosen_tilts = (
            tilts
            if tilts is not None
            else cls.pick_photo_wall_tilts(len(trimmed), seed_index=chosen_variant)
        )
        slots = cls.compute_photo_wall_cards(
            target_w, target_h, aspects, variant=chosen_variant, tilts=chosen_tilts
        )

        is_pil = bool(PIL_AVAILABLE and Image and hasattr(trimmed[0][0], "im"))
        canvas = (
            cls._make_photo_wall_canvas(
                target_w,
                target_h,
                pattern=pattern,
                source_images=[im for im, _ in trimmed],
                bg_mode=bg_mode,
            )
            if is_pil
            else trimmed[0][0].resize((target_w, target_h))
        )
        wall_bg_copy = canvas.copy() if (return_anim_bundle and is_pil and canvas is not None) else None
        photo_rects: List[Tuple[int, int, int, int]] = []
        anim_cards: List[Dict[str, Any]] = []
        card_sprites_meta: List[Tuple[Any, int, int]] = []

        for idx, slot in enumerate(slots):
            img, date_pair = trimmed[idx]
            px, py, pw, ph = slot["photo"]
            photo_rects.append((px, py, pw, ph))

            if is_pil and Image and ImageDraw and ImageFilter and canvas is not None:
                rot_sprite, dst_x, dst_y = cls._render_photo_wall_card_sprite(
                    img, date_pair, slot, lang=lang
                )
                canvas.paste(rot_sprite, (dst_x, dst_y), rot_sprite)
                card_sprites_meta.append((rot_sprite, dst_x, dst_y))
                if return_anim_bundle:
                    fly_dx, fly_dy = slot.get("fly_offset", (0, 0))
                    anim_cards.append(
                        {
                            "sprite": rot_sprite,
                            "card_rect": tuple(int(v) for v in slot["card"]),
                            "dst_x": int(dst_x),
                            "dst_y": int(dst_y),
                            "fly_dx": int(fly_dx),
                            "fly_dy": int(fly_dy),
                            "delay_ms": int(idx * cls.PHOTO_WALL_CARD_STAGGER_MS),
                            "duration_ms": int(cls.PHOTO_WALL_CARD_DURATION_MS),
                            "tilt_deg": float(slot.get("tilt_deg", 0.0)),
                        }
                    )
            else:
                fitted = cls._smart_crop_fit(img, pw, ph)
                if hasattr(canvas, "paste"):
                    canvas.paste(fitted, (px, py))

        video_overlays: Dict[int, Any] = {}
        if video_indices:
            for v_idx in sorted(video_indices):
                if 0 <= v_idx < len(slots):
                    video_overlays[v_idx] = cls._build_photo_wall_video_overlays(
                        slots, card_sprites_meta, v_idx, target_w, target_h
                    )

        if not return_anim_bundle:
            card_sprites_meta.clear()

        if return_anim_bundle:
            anim_bundle: Optional[Dict[str, Any]] = None
            if wall_bg_copy is not None and anim_cards:
                anim_bundle = {
                    "wall_bg": wall_bg_copy,
                    "canvas_w": int(target_w),
                    "canvas_h": int(target_h),
                    "stagger_ms": int(cls.PHOTO_WALL_CARD_STAGGER_MS),
                    "duration_ms": int(cls.PHOTO_WALL_CARD_DURATION_MS),
                    "cards": anim_cards,
                }
            elif video_overlays:
                anim_bundle = {"wall_bg": None, "cards": []}
            if anim_bundle is not None and video_overlays:
                anim_bundle["video_overlays"] = video_overlays
            return canvas, photo_rects, anim_bundle

        return canvas, photo_rects

    def _compose_photo_wall(
        self,
        first_item: Optional[Tuple[Any, Optional[str]]] = None,
    ) -> Tuple[Optional[Any], List[Dict[str, Any]]]:
        """
        Composes a "Google Photo Wall" v2 slide containing randomly 1 to 3 enlarged,
        gently overlapping tilted white-framed prints with localized dates over an
        unfocused blurred pattern backdrop, stashing fly-in sprites. When only 1
        photo is chosen, renders full screen without Polaroid frames.
        """
        group: List[Tuple[Any, Optional[str]]] = []
        seen_keys: Set[str] = set()
        vid_count = 0

        with self._sources_lock:
            distinct_sources = (
                len(set(self._normalize_media_key(u) for u in self.photo_sources))
                if self.photo_sources
                else 0
            )
        max_avail = min(self.PHOTO_WALL_MAX_ITEMS, distinct_sources) if distinct_sources > 0 else self.PHOTO_WALL_MAX_ITEMS
        target_count = self.pick_photo_wall_count(max_avail)

        def _try_add(item: Optional[Tuple[Any, Optional[str]]]) -> bool:
            nonlocal vid_count
            if not item:
                return False
            img, mp4_path = item
            k = self._normalize_media_key(str(getattr(img, "_source_url", "") or ""))
            if k and k in seen_keys:
                return False
            if mp4_path is not None:
                if vid_count >= 2:
                    return False
                vid_count += 1
            if k:
                seen_keys.add(k)
            group.append(item)
            return True

        if first_item is not None:
            _try_add(first_item)

        # Pull up to target_count slots from pre-decoded queues first
        skipped_port: List[Tuple[Any, Optional[str]]] = []
        skipped_land: List[Tuple[Any, Optional[str]]] = []
        alt_port = True
        while len(group) < target_count and (self._portrait_queue or self._landscape_queue):
            q = self._portrait_queue if (alt_port and self._portrait_queue) else (
                self._landscape_queue if self._landscape_queue else self._portrait_queue
            )
            alt_port = not alt_port
            cand = q.popleft()
            if not _try_add(cand):
                if q is self._portrait_queue:
                    skipped_port.append(cand)
                else:
                    skipped_land.append(cand)
        for it in reversed(skipped_port):
            self._enqueue_oriented_item(
                self._portrait_queue, self._overflow_portrait_urls, it, front=True
            )
        for it in reversed(skipped_land):
            self._enqueue_oriented_item(
                self._landscape_queue, self._overflow_landscape_urls, it, front=True
            )

        while len(group) < target_count and (
            getattr(self, "_overflow_portrait_urls", None) or getattr(self, "_overflow_landscape_urls", None)
        ):
            ov_q = self._overflow_portrait_urls if (alt_port and self._overflow_portrait_urls) else (
                self._overflow_landscape_urls if self._overflow_landscape_urls else self._overflow_portrait_urls
            )
            alt_port = not alt_port
            if not ov_q:
                break
            ov_url = ov_q.popleft()
            if self.is_video_source(ov_url) and self.video_mode == "skip":
                continue
            ov_item = self._download_media_item(ov_url)
            if ov_item:
                _try_add(ov_item)

        max_attempts = 12
        attempts = 0
        while len(group) < target_count and attempts < max_attempts:
            if distinct_sources > 0 and len(seen_keys) >= distinct_sources:
                break
            attempts += 1
            url = self._pop_next_source_url()
            if not url:
                break
            k = self._normalize_media_key(url)
            if k and k in seen_keys:
                continue
            if self.is_video_source(url) and self.video_mode == "play" and vid_count >= 2:
                if len(self._video_url_queue) < self._video_url_queue.maxlen:
                    self._video_url_queue.append(url)
                continue
            item = self._download_media_item(url)
            if item:
                _try_add(item)

        if not group:
            return None, []
        if len(group) == 1:
            self._last_built_photo_wall_anim = None
            img, _ = group[0]
            canvas, rects = self._compose_single_photo(img)
            vids = self._extract_video_list_from_tiles(group, rects, inset_border=False)
            return canvas, vids

        lang = str(getattr(self, "language", "en") or "en")
        bg_mode = self.normalize_photo_wall_bg(getattr(self, "photo_wall_bg", "auto"))
        self._photo_wall_tilt_seq = getattr(self, "_photo_wall_tilt_seq", 0) + 1
        video_indices = {i for i, (_, mp4) in enumerate(group) if mp4 is not None}
        fixed_zero = () if self._supports_tilted_video() else tuple(sorted(video_indices))
        tilts = self.pick_photo_wall_tilts(
            len(group),
            seed_index=self._photo_wall_tilt_seq,
            fixed_zero_indices=fixed_zero,
            jitter_deg=0.6,
        )
        items_with_dates = [
            (
                img,
                self.format_photo_wall_date(
                    self._lookup_item_timestamp(str(getattr(img, "_source_url", "") or "")),
                    lang=lang,
                ),
            )
            for (img, _) in group
        ]
        canvas, photo_rects, anim_bundle = self._render_photo_wall_slide(
            items_with_dates,
            self.target_w,
            self.target_h,
            tilts=tilts,
            lang=lang,
            return_anim_bundle=True,
            bg_mode=bg_mode,
            video_indices=video_indices if video_indices else None,
        )
        video_overlays = anim_bundle.pop("video_overlays", {}) if isinstance(anim_bundle, dict) else {}
        if isinstance(anim_bundle, dict) and not anim_bundle.get("cards"):
            anim_bundle = None
        self._last_built_photo_wall_anim = anim_bundle
        logger.info(
            "Rendering photo-wall layout with %d framed prints (tilts=%s, lang=%s, bg=%s).",
            len(group),
            tilts,
            lang,
            bg_mode,
        )
        vids = self._extract_video_list_from_tiles(group, photo_rects, inset_border=False)
        for v in vids:
            v_idx = int(v.get("tile_index", 1)) - 1
            if v_idx in video_overlays:
                bbox, photo_sz, tdeg, fmask_pil, fg_pil = video_overlays[v_idx]
                v["rect"] = bbox
                v["photo_size"] = photo_sz
                v["tilt_deg"] = tdeg
                if fmask_pil is not None:
                    v["frame_mask_pil"] = fmask_pil
                if fg_pil is not None:
                    v["fg_overlay_pil"] = fg_pil
        del group
        gc.collect()
        return canvas, vids

    def _normalize_media_key(self, source: str) -> str:
        if not source or not isinstance(source, str):
            return ""
        if source.startswith("http"):
            return source.split("=")[0]
        return source

    def record_media_shown(self, sources: List[str]) -> None:
        if not sources:
            return
        should_save = False
        all_urls: List[str] = []
        all_vids: List[str] = []
        now = time.time()
        with self._sources_lock:
            if not hasattr(self, "_shown_counts"):
                self._shown_counts = {}
            if not hasattr(self, "_total_play_events"):
                self._total_play_events = 0
            for src in sources:
                k = self._normalize_media_key(src)
                if not k:
                    continue
                self._shown_counts[k] = self._shown_counts.get(k, 0) + 1
                self._total_play_events += 1
            last_save = getattr(self, "_last_shown_save_ts", 0.0)
            if not self.is_demo_mode and self.photo_sources and (now - last_save >= 45.0):
                self._last_shown_save_ts = now
                should_save = True
                all_urls = list(self.photo_sources)
                all_vids = list(self.video_bases)
        if should_save and all_urls:
            self._save_cached_photos(all_urls, all_vids)

    def get_timeline_heatmap(self) -> Dict[str, Any]:
        """
        Aggregates the full photo library and displayed slideshow items across their
        creation-date timeline into chronological buckets (`YYYY-MM` or `YYYY`) so the
        Admin Portal can render a full-spectrum Creation-Date Timeline Heat Map.
        """
        import datetime as _dt

        with self._sources_lock:
            sources = list(self.photo_sources)
            ts_map = dict(getattr(self, "_item_added_ts", {}) or {})
            shown_map = dict(getattr(self, "_shown_counts", {}) or {})

        seen_keys: Set[str] = set()
        dated_items: List[Tuple[str, int, int]] = []
        undated_total = 0
        undated_shown_unique = 0
        undated_plays = 0

        for u in sources:
            k = self._normalize_media_key(u)
            if not k or k in seen_keys:
                continue
            seen_keys.add(k)
            raw_ts = int(ts_map.get(k, 0) or 0)
            if raw_ts > 100000000000:
                ts_sec = raw_ts // 1000
            else:
                ts_sec = raw_ts
            plays = int(shown_map.get(k, 0) or 0)
            if ts_sec > 946684800:  # >= 2000-01-01 UTC
                dated_items.append((k, ts_sec, plays))
            else:
                undated_total += 1
                if plays > 0:
                    undated_shown_unique += 1
                    undated_plays += plays

        total_library = len(seen_keys)
        dated_count = len(dated_items)
        shown_unique = sum(1 for _, _, p in dated_items if p > 0) + undated_shown_unique
        total_plays = sum(p for _, _, p in dated_items) + undated_plays

        if not dated_items:
            return {
                "granularity": "month",
                "total_library": total_library,
                "dated_count": 0,
                "undated_count": undated_total,
                "shown_unique": shown_unique,
                "total_plays": total_plays,
                "earliest_date": "",
                "latest_date": "",
                "buckets": [],
            }

        min_ts = min(ts for _, ts, _ in dated_items)
        max_ts = max(ts for _, ts, _ in dated_items)
        min_dt = _dt.datetime.fromtimestamp(min_ts, tz=_dt.timezone.utc)
        max_dt = _dt.datetime.fromtimestamp(max_ts, tz=_dt.timezone.utc)
        earliest_date = min_dt.strftime("%Y-%m-%d")
        latest_date = max_dt.strftime("%Y-%m-%d")

        total_months = (max_dt.year - min_dt.year) * 12 + (max_dt.month - min_dt.month) + 1
        granularity = "year" if total_months > 360 else "month"

        bucket_totals: Dict[str, int] = {}
        bucket_shown: Dict[str, int] = {}
        bucket_plays: Dict[str, int] = {}

        if granularity == "year":
            for y in range(min_dt.year, max_dt.year + 1):
                lbl = f"{y:04d}"
                bucket_totals[lbl] = 0
                bucket_shown[lbl] = 0
                bucket_plays[lbl] = 0
            for _, ts_sec, plays in dated_items:
                dt = _dt.datetime.fromtimestamp(ts_sec, tz=_dt.timezone.utc)
                lbl = f"{dt.year:04d}"
                bucket_totals[lbl] = bucket_totals.get(lbl, 0) + 1
                if plays > 0:
                    bucket_shown[lbl] = bucket_shown.get(lbl, 0) + 1
                    bucket_plays[lbl] = bucket_plays.get(lbl, 0) + plays
        else:
            cy, cm = min_dt.year, min_dt.month
            while (cy, cm) <= (max_dt.year, max_dt.month):
                lbl = f"{cy:04d}-{cm:02d}"
                bucket_totals[lbl] = 0
                bucket_shown[lbl] = 0
                bucket_plays[lbl] = 0
                cm += 1
                if cm > 12:
                    cm = 1
                    cy += 1
            for _, ts_sec, plays in dated_items:
                dt = _dt.datetime.fromtimestamp(ts_sec, tz=_dt.timezone.utc)
                lbl = f"{dt.year:04d}-{dt.month:02d}"
                bucket_totals[lbl] = bucket_totals.get(lbl, 0) + 1
                if plays > 0:
                    bucket_shown[lbl] = bucket_shown.get(lbl, 0) + 1
                    bucket_plays[lbl] = bucket_plays.get(lbl, 0) + plays

        buckets = [
            {
                "label": lbl,
                "total": bucket_totals[lbl],
                "shown": bucket_shown[lbl],
                "plays": bucket_plays[lbl],
            }
            for lbl in bucket_totals
        ]

        return {
            "granularity": granularity,
            "total_library": total_library,
            "dated_count": dated_count,
            "undated_count": undated_total,
            "shown_unique": shown_unique,
            "total_plays": total_plays,
            "earliest_date": earliest_date,
            "latest_date": latest_date,
            "buckets": buckets,
        }

    def _extract_video_list_from_tiles(
        self,
        group: List[Tuple[Any, Optional[str]]],
        tile_rects: List[Tuple[int, int, int, int]],
        inset_border: bool = True,
        max_seconds_override: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Builds the list of video playback descriptors for any collage tiles that hold videos."""
        shown_urls = [
            str(getattr(pil_img, "_source_url", "") or "")
            for (pil_img, _) in group
            if pil_img is not None and getattr(pil_img, "_source_url", None)
        ]
        if shown_urls:
            self.record_media_shown(shown_urls)
        video_list: List[Dict[str, Any]] = []
        total_tiles = len(group)
        for idx, (pil_img, mp4_path) in enumerate(group):
            if not mp4_path or idx >= len(tile_rects):
                continue
            tx, ty, tw, th = tile_rects[idx]
            inset = 2 if (inset_border and tw > 8 and th > 8) else 0
            if inset > 0:
                vx = tx + inset
                vy = ty + inset
                vw = max(2, ((tw - 2 * inset) // 2) * 2)
                vh = max(2, ((th - 2 * inset) // 2) * 2)
            else:
                vx = tx
                vy = ty
                vw = max(2, (tw // 2) * 2)
                vh = max(2, (th // 2) * 2)
            centering = (
                self._compute_core_content_centering(pil_img, tw, th)
                if pil_img is not None
                else (0.50, 0.50)
            )
            info: Dict[str, Any] = {
                "mp4_path": mp4_path,
                "rect": (vx, vy, vw, vh),
                "centering": centering,
                "inset": inset,
                "fps": self.video_fps,
                "tile_index": idx + 1,
                "total_tiles": total_tiles,
            }
            if max_seconds_override is not None:
                info["max_seconds"] = max_seconds_override
            video_list.append(info)
        return video_list

    def queue_video_positions_test(self):
        """Queues all 9 even-gap collage templates to test video streaming across all layouts."""
        self._test_styles_queue.clear()
        self._test_styles_queue.extend([
            "grid-trio",
            "grid-classic-5",
            "grid-mosaic-7",
            "grid-sidebar-9",
            "grid-mondrian-8",
            "grid-3-2-3",
            "stack-2",
            "stack-3",
            "bento-4",
        ])
        self.prefetched_surface = None
        self.prefetched_video_list = []
        logger.info("🧪 Queued video position test across all 9 even-gap collage templates.")

    def _build_test_video_slide(self, style: str) -> Optional[Tuple[Any, List[Dict[str, Any]]]]:
        """Builds a test collage where every tile is a live video (4s per tile)."""
        cells = self._get_grid_template_cells(style)
        if not self._cached_test_videos:
            with self._sources_lock:
                vid_candidates = list(self.video_bases)
            random.shuffle(vid_candidates)
            cdn_params = f"=w{self.cdn_w}-h{self.cdn_h}"
            for base in vid_candidates:
                if len(self._cached_test_videos) >= 2:
                    break
                target = base if os.path.exists(base) else f"{base}{cdn_params}"
                item = self._download_media_item(target)
                if item and item[1]:
                    self._cached_test_videos.append((item[0], item[1]))

        if not self._cached_test_videos:
            return None

        group: List[Tuple[Any, Optional[str]]] = [
            self._cached_test_videos[i % len(self._cached_test_videos)] for i in range(len(cells))
        ]
        canvas = self._make_bokeh_canvas(group[0][0], brightness=0.32)
        for idx, (x, y, w, h) in enumerate(cells):
            self._paste_rounded_tile(canvas, group[idx][0], x, y, w, h, radius=10, border=True)

        logger.info("🧪 [TEST] Rendering %s with videos in ALL %d tiles.", style, len(cells))
        vids = self._extract_video_list_from_tiles(group, cells, inset_border=True, max_seconds_override=4.0)
        if not self._test_styles_queue:
            self._cached_test_videos.clear()
        return canvas, vids

    def _build_next_slide(self) -> Tuple[Optional[Any], List[Dict[str, Any]]]:
        """Returns `(composed_pil_image, list_of_video_infos)`."""
        self._last_built_photo_wall_anim = None
        while self._test_styles_queue:
            test_style = self._test_styles_queue.popleft()
            res = self._build_test_video_slide(test_style)
            if res:
                return res

        is_horizontal_canvas = self.target_w >= self.target_h

        if not is_horizontal_canvas and self.landscape_mode != "photo-wall":
            if self._portrait_queue and (len(self._portrait_queue) >= 3 or random.random() < 0.35):
                p_img, p_mp4 = self._portrait_queue.popleft()
                logger.info("Rendering full-screen portrait %s (%dx%d).", "video" if p_mp4 else "photo", p_img.width, p_img.height)
                out, rects = self._compose_single_photo(p_img)
                vids = self._extract_video_list_from_tiles([(p_img, p_mp4)], rects, inset_border=False)
                return out, vids

        first_item: Optional[Tuple[Any, Optional[str]]] = None
        if self._video_url_queue and self.video_mode == "play":
            vid_url = self._video_url_queue.popleft()
            first_item = self._download_media_item(vid_url)

        if not first_item and is_horizontal_canvas and len(self._portrait_queue) >= 3:
            first_item = self._portrait_queue.popleft()

        if not first_item and self._landscape_queue and random.random() < 0.50:
            first_item = self._landscape_queue.popleft()

        if not first_item:
            for _ in range(6):
                url = self._pop_next_source_url()
                if not url:
                    break
                first_item = self._download_media_item(url)
                if first_item:
                    break

        if not first_item:
            if self._portrait_queue:
                first_item = self._portrait_queue.popleft()
            elif self._landscape_queue:
                first_item = self._landscape_queue.popleft()
            elif getattr(self, "_overflow_portrait_urls", None):
                first_item = self._download_media_item(self._overflow_portrait_urls.popleft())
            elif getattr(self, "_overflow_landscape_urls", None):
                first_item = self._download_media_item(self._overflow_landscape_urls.popleft())
            if not first_item:
                return None, []

        first_img, first_mp4 = first_item
        is_land = self._is_landscape(first_img)

        if self.landscape_mode == "single":
            logger.info("Rendering single %s (%dx%d).", "video" if first_mp4 else "photo", first_img.width, first_img.height)
            out, rects = self._compose_single_photo(first_img)
            vids = self._extract_video_list_from_tiles([first_item], rects, inset_border=False)
            return out, vids

        if self.landscape_mode == "photo-wall":
            return self._compose_photo_wall(first_item=first_item)

        if is_horizontal_canvas:
            if is_land:
                single_prob = 0.45 if first_mp4 is not None else 0.24
                if random.random() < single_prob:
                    logger.info("Rendering full-screen single landscape %s (%dx%d).", "video" if first_mp4 else "photo", first_img.width, first_img.height)
                    out, rects = self._compose_single_photo(first_img)
                    vids = self._extract_video_list_from_tiles([first_item], rects, inset_border=False)
                    return out, vids
            else:
                if random.random() < 0.08:
                    logger.info("Rendering full-screen portrait %s (%dx%d).", "video" if first_mp4 else "photo", first_img.width, first_img.height)
                    out, rects = self._compose_single_photo(first_img)
                    vids = self._extract_video_list_from_tiles([first_item], rects, inset_border=False)
                    return out, vids
        else:
            if not is_land:
                if first_mp4 is not None or random.random() < 0.70:
                    logger.info("Rendering full-screen portrait %s (%dx%d).", "video" if first_mp4 else "photo", first_img.width, first_img.height)
                    out, rects = self._compose_single_photo(first_img)
                    vids = self._extract_video_list_from_tiles([first_item], rects, inset_border=False)
                    return out, vids
            elif random.random() < 0.12:
                logger.info("Rendering full-screen single landscape %s (%dx%d).", "video" if first_mp4 else "photo", first_img.width, first_img.height)
                out, rects = self._compose_single_photo(first_img)
                vids = self._extract_video_list_from_tiles([first_item], rects, inset_border=False)
                return out, vids

        mode = self.landscape_mode
        if mode in ("collage", "random", "auto"):
            if not is_land:
                if is_horizontal_canvas:
                    style = random.choices(
                        [
                            "grid-trio",
                            "stack-2",
                            "grid-classic-5",
                            "grid-mosaic-7",
                            "grid-mondrian-8",
                            "grid-sidebar-9",
                        ],
                        weights=[26, 22, 22, 14, 10, 6],
                        k=1,
                    )[0]
                else:
                    style = random.choices(
                        [
                            "grid-trio",
                            "grid-classic-5",
                            "grid-mosaic-7",
                            "grid-mondrian-8",
                            "grid-3-2-3",
                        ],
                        weights=[32, 26, 16, 13, 13],
                        k=1,
                    )[0]
            else:
                style = random.choices(
                    [
                        "bento-4",
                        "grid-trio",
                        "stack-3",
                        "grid-classic-5",
                        "stack-2",
                        "grid-mosaic-7",
                        "grid-sidebar-9",
                        "grid-3-2-3",
                        "grid-mondrian-8",
                    ],
                    weights=[18, 16, 15, 14, 12, 9, 6, 5, 5],
                    k=1,
                )[0]
        elif mode == "stack":
            style = "stack-2"
        elif mode == "triple":
            style = "stack-3"
        elif mode == "bento":
            style = "bento-4"
        elif mode == "trio":
            style = "grid-trio"
        elif mode == "classic-5":
            style = "grid-classic-5"
        elif mode == "mosaic-7":
            style = "grid-mosaic-7"
        elif mode == "sidebar-9":
            style = "grid-sidebar-9"
        elif mode == "mondrian-8":
            style = "grid-mondrian-8"
        elif mode == "grid-3-2-3":
            style = "grid-3-2-3"
        else:
            style = "stack-2"

        return self._compose_grid_collage(style, first_item=first_item)

    def _create_pygame_surface(self, pil_img: Any) -> Optional[Any]:
        if not PYGAME_AVAILABLE or not pil_img:
            return None
        try:
            surf = pygame.image.fromstring(pil_img.tobytes(), pil_img.size, pil_img.mode)
            if pygame.display.get_surface() and threading.current_thread() is threading.main_thread():
                return surf.convert()
            return surf
        except Exception as e:
            logger.error("Surface creation error: %s", e)
            return None

    def _create_pygame_rgba_surface(self, pil_img: Any) -> Optional[Any]:
        if not PYGAME_AVAILABLE or not pil_img:
            return None
        try:
            rgba = pil_img if getattr(pil_img, "mode", None) == "RGBA" else pil_img.convert("RGBA")
            surf = pygame.image.fromstring(rgba.tobytes(), rgba.size, "RGBA")
            if pygame.display.get_surface() and threading.current_thread() is threading.main_thread():
                return surf.convert_alpha()
            return surf
        except Exception as e:
            logger.error("RGBA surface creation error: %s", e)
            return None

    def _convert_photo_wall_anim_to_pygame(self, bundle: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not bundle or not PYGAME_AVAILABLE:
            return None
        try:
            wall_bg = self._create_pygame_surface(bundle.get("wall_bg"))
            if wall_bg is None:
                return None
            pg_cards: List[Dict[str, Any]] = []
            for card in bundle.get("cards") or []:
                sp = self._create_pygame_rgba_surface(card.get("sprite"))
                if sp is None:
                    return None
                pg_cards.append(
                    {
                        "sprite": sp,
                        "card_rect": card.get("card_rect"),
                        "dst_x": int(card.get("dst_x", 0)),
                        "dst_y": int(card.get("dst_y", 0)),
                        "fly_dx": int(card.get("fly_dx", 0)),
                        "fly_dy": int(card.get("fly_dy", 0)),
                        "delay_ms": int(card.get("delay_ms", 0)),
                        "duration_ms": int(card.get("duration_ms", self.PHOTO_WALL_CARD_DURATION_MS)),
                        "tilt_deg": float(card.get("tilt_deg", 0.0)),
                    }
                )
            return {
                "wall_bg": wall_bg,
                "canvas_w": int(bundle.get("canvas_w", self.target_w)),
                "canvas_h": int(bundle.get("canvas_h", self.target_h)),
                "stagger_ms": int(bundle.get("stagger_ms", self.PHOTO_WALL_CARD_STAGGER_MS)),
                "duration_ms": int(bundle.get("duration_ms", self.PHOTO_WALL_CARD_DURATION_MS)),
                "cards": pg_cards,
            }
        except Exception as e:
            logger.debug("Photo wall animation conversion skipped: %s", e)
            return None

    def _convert_video_overlays_to_pygame(self, vid_list: List[Dict[str, Any]]) -> None:
        if not vid_list:
            return
        for v in vid_list:
            fmask_pil = v.pop("frame_mask_pil", None)
            fg_pil = v.pop("fg_overlay_pil", None)
            if not PYGAME_AVAILABLE:
                continue
            if fmask_pil is not None:
                surf = self._create_pygame_rgba_surface(fmask_pil)
                if surf is not None:
                    v["frame_mask_surf"] = surf
            if fg_pil is not None:
                surf = self._create_pygame_rgba_surface(fg_pil)
                if surf is not None:
                    v["fg_overlay_surf"] = surf

    def consume_photo_wall_anim(self) -> Optional[Dict[str, Any]]:
        """Returns and clears the pending staggered fly-in animation payload."""
        anim = getattr(self, "current_photo_wall_anim", None)
        self.current_photo_wall_anim = None
        return anim

    def trigger_prefetch_next(self):
        if self._is_prefetching or self.prefetched_surface is not None:
            return

        def prefetch_worker():
            with self._prefetch_lock:
                if self.prefetched_surface is not None:
                    return
                self._is_prefetching = True
                try:
                    pil_img, vid_list = self._build_next_slide()
                    raw_anim = self._last_built_photo_wall_anim
                    self._last_built_photo_wall_anim = None
                    if pil_img:
                        surf = self._create_pygame_surface(pil_img)
                        del pil_img
                        if surf:
                            self._convert_video_overlays_to_pygame(vid_list)
                            self.prefetched_video_list = vid_list
                            self.prefetched_surface = surf
                            self.prefetched_photo_wall_anim = self._convert_photo_wall_anim_to_pygame(raw_anim)
                    del raw_anim
                    gc.collect()
                finally:
                    self._is_prefetching = False

        threading.Thread(target=prefetch_worker, daemon=True).start()

    def get_initial_slide(self) -> Tuple[Optional[Any], List[Dict[str, Any]]]:
        pil_img, vid_list = self._build_next_slide()
        raw_anim = self._last_built_photo_wall_anim
        self._last_built_photo_wall_anim = None
        if pil_img:
            surf = self._create_pygame_surface(pil_img)
            del pil_img
            self._convert_video_overlays_to_pygame(vid_list)
            self.current_surface = surf
            self.current_video_list = vid_list
            self.current_photo_wall_anim = self._convert_photo_wall_anim_to_pygame(raw_anim)
            del raw_anim
            # Defer background multi-photo download/Pillow/GC work while a video slide plays
            # so 100% of CPU, GIL, and RAM bandwidth go to smooth video playback.
            if not (self.video_mode == "play" and vid_list):
                self.trigger_prefetch_next()
            return self.current_surface, self.current_video_list
        del raw_anim
        return None, []

    def advance_slide(self) -> Tuple[Optional[Any], List[Dict[str, Any]]]:
        if hasattr(self, "check_recent_mode_expiry"):
            self.check_recent_mode_expiry()

        if self.gphotos_url and self._resync_interval > 0:
            if time.time() - self._last_resync_time > self._resync_interval and not self._is_syncing_album:
                self._start_background_sync(self.gphotos_url)

        new_surf = None
        new_vids: List[Dict[str, Any]] = []
        new_anim: Optional[Dict[str, Any]] = None
        with self._prefetch_lock:
            if self.prefetched_surface is not None and not self._test_styles_queue:
                new_surf = self.prefetched_surface
                new_vids = self.prefetched_video_list
                new_anim = self.prefetched_photo_wall_anim
                self.prefetched_surface = None
                self.prefetched_video_list = []
                self.prefetched_photo_wall_anim = None
            else:
                self.prefetched_surface = None
                self.prefetched_video_list = []
                self.prefetched_photo_wall_anim = None
                pil_img, new_vids = self._build_next_slide()
                raw_anim = self._last_built_photo_wall_anim
                self._last_built_photo_wall_anim = None
                new_surf = self._create_pygame_surface(pil_img)
                del pil_img
                self._convert_video_overlays_to_pygame(new_vids)
                new_anim = self._convert_photo_wall_anim_to_pygame(raw_anim)
                del raw_anim

        if new_surf:
            if PYGAME_AVAILABLE and pygame.display.get_surface() and threading.current_thread() is threading.main_thread():
                try:
                    new_surf = new_surf.convert()
                except Exception:
                    pass
                for v in new_vids:
                    for sk in ("frame_mask_surf", "fg_overlay_surf"):
                        if v.get(sk) is not None:
                            try:
                                v[sk] = v[sk].convert_alpha()
                            except Exception:
                                pass
                if new_anim:
                    try:
                        new_anim["wall_bg"] = new_anim["wall_bg"].convert()
                        for card in new_anim.get("cards") or []:
                            card["sprite"] = card["sprite"].convert_alpha()
                    except Exception:
                        pass
            if self.current_surface is not None:
                self._slide_history.append((self.current_surface, self.current_video_list))
            self.current_surface = new_surf
            self.current_video_list = new_vids
            self.current_photo_wall_anim = new_anim
            gc.collect()
            if not (self.video_mode == "play" and new_vids):
                self.trigger_prefetch_next()
            return self.current_surface, self.current_video_list

        self.trigger_prefetch_next()
        return self.current_surface, self.current_video_list

    def previous_slide(self) -> Tuple[Optional[Any], List[Dict[str, Any]]]:
        if self._slide_history:
            prev_surf, prev_vids = self._slide_history.pop()
            self.current_surface = prev_surf
            self.current_video_list = prev_vids
            self.current_photo_wall_anim = None
            return self.current_surface, self.current_video_list
        return self.current_surface, self.current_video_list
