"""
Native Linux Display Controller (Wayland / X11 / KMSDRM + Rotation + Video + Night Mode)
and CLI entry point.
"""

import argparse
import collections
import datetime
import fcntl
import math
import os
import platform
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple

from .characters import (
    CHARACTER_ANIM_VALID_STYLES,
    compute_grid_traveler_state,
    compute_peekaboo_position,
    compute_photo_wall_traveler_state,
    normalize_character_anim_styles,
)
from .collage import PYGAME_AVAILABLE, PhotoManager, pygame
from .config import FrameConfigStore
from .hardware import (
    DEFAULT_RAM_CACHE,
    DEFAULT_RAM_LOG,
    detect_hardware_profile,
    logger,
    setup_ram_logging,
)
from .mdns import (
    MDNS_HOSTNAME,
    get_active_mdns_hostname,
    normalize_mdns_base_name,
    set_mdns_base_name,
)
from .qrcode_gen import encode_qr_matrix
from .web_frame import (
    DEFAULT_WEB_FRAME_PORT,
    VALID_OVERLAY_SCALES,
    VALID_WEATHER_UNITS,
    VALID_WEB_FRAME_PROFILES,
    WebFrameController,
    detect_ip_timezone,
    normalize_overlay_scale,
    normalize_weather_unit,
    normalize_web_frame_profile,
)
from .web_portal import start_web_config_server


class SlideshowApp:
    VALID_TRANSITIONS = (
        "none",
        "fade",
        "fade-black",
        "slide-left",
        "slide-right",
        "slide-up",
        "wipe",
        "random",
    )

    SPLASH_MIN_DURATION_SEC = 5.0
    STARTUP_OVERLAY_DURATION_SEC = 60.0
    _LAN_IP_TTL_SEC = 5.0
    _cached_lan_ip: str = "localhost"
    _cached_lan_ip_ts: float = 0.0
    _hw_h264_probed: bool = False
    _hw_h264_codec: Optional[str] = None

    def __init__(
        self,
        args: argparse.Namespace,
        hw_profile: Dict[str, Any],
        config_store: Optional[FrameConfigStore] = None,
    ):
        self.args = args
        self.hw_profile = hw_profile
        self.loop_hz = int(self.hw_profile.get("loop_hz", 10))
        self.is_running = True

        self.config_store = config_store if config_store is not None else FrameConfigStore()
        if not hasattr(self.args, "web_frame_enabled"):
            self.args.web_frame_enabled = False
        if not hasattr(self.args, "web_frame_port"):
            self.args.web_frame_port = DEFAULT_WEB_FRAME_PORT
        if not hasattr(self.args, "web_frame_profile"):
            self.args.web_frame_profile = "auto"
        if not hasattr(self.args, "weather_city"):
            self.args.weather_city = ""
        if not hasattr(self.args, "weather_unit"):
            self.args.weather_unit = "auto"
        if not hasattr(self.args, "web_frame_overlay_scale"):
            self.args.web_frame_overlay_scale = "medium"
        if not hasattr(self.args, "vpn_only_admin"):
            self.args.vpn_only_admin = False
        if not hasattr(self.args, "video_audio"):
            self.args.video_audio = False
        if not hasattr(self.args, "video_volume"):
            self.args.video_volume = 30
        if not hasattr(self.args, "timezone"):
            self.args.timezone = "auto"
        if not hasattr(self.args, "timezone_override"):
            self.args.timezone_override = False
        if not hasattr(self.args, "albums"):
            self.args.albums = PhotoManager.normalize_gphotos_albums(getattr(self.args, "album", "demo"))
        if not hasattr(self.args, "character_anim_enabled"):
            self.args.character_anim_enabled = False
        if not hasattr(self.args, "character_anim_styles"):
            self.args.character_anim_styles = list(CHARACTER_ANIM_VALID_STYLES)

        self._detected_ip_timezone: str = ""
        self._effective_timezone: str = self._detect_system_timezone()

        saved = self.config_store.get_settings()
        if saved:
            for k, v in saved.items():
                if hasattr(self.args, k) and v is not None:
                    setattr(self.args, k, v)
            self.args.character_anim_enabled = bool(getattr(self.args, "character_anim_enabled", False))
            self.args.character_anim_styles = normalize_character_anim_styles(
                getattr(self.args, "character_anim_styles", None)
            )
            if "albums" in saved and isinstance(saved.get("albums"), list):
                self.args.albums = PhotoManager.normalize_gphotos_albums(saved["albums"])
            else:
                self.args.albums = PhotoManager.normalize_gphotos_albums(getattr(self.args, "album", "demo"))
            self.args.album = self.args.albums[0] if self.args.albums else "demo"
            if "night_mode_enabled" in saved:
                self.args.disable_night_mode = not bool(saved["night_mode_enabled"])
            if saved.get("web_frame_port") == 8081:
                self.args.web_frame_port = DEFAULT_WEB_FRAME_PORT
            saved_tz = str(saved.get("timezone", "") or "").strip()
            has_explicit_override = bool(saved.get("timezone_override", False))
            if has_explicit_override and saved_tz and saved_tz.lower() != "auto" and self._is_valid_timezone(saved_tz):
                self.args.timezone = saved_tz
                self.args.timezone_override = True
                self._apply_timezone(saved_tz)
            else:
                self.args.timezone = "auto"
                self.args.timezone_override = False
        else:
            self.args.albums = PhotoManager.normalize_gphotos_albums(getattr(self.args, "album", "demo"))
            self.args.album = self.args.albums[0] if self.args.albums else "demo"

        set_mdns_base_name(getattr(self.args, "device_name", "") or "photoframe")
        self.web_frame = WebFrameController(
            app=self,
            config_store=self.config_store,
            port=int(getattr(self.args, "web_frame_port", DEFAULT_WEB_FRAME_PORT)),
            enabled=bool(getattr(self.args, "web_frame_enabled", False)),
            profile=normalize_web_frame_profile(getattr(self.args, "web_frame_profile", "auto")),
        )

        self.screen_w = args.width
        self.screen_h = args.height
        self.fullscreen = not args.windowed
        self.driver_preference = args.driver
        self.rotation = int(args.rotate) % 360
        if self.rotation not in (0, 90, 180, 270):
            self.rotation = 0

        self.canvas_w = self.screen_h if self.rotation in (90, 270) else self.screen_w
        self.canvas_h = self.screen_w if self.rotation in (90, 270) else self.screen_h

        self.screen: Optional[Any] = None
        self.canvas: Optional[Any] = None
        self.clock = None

        self.slide_duration = float(args.duration)
        self.max_video_seconds = float(args.max_video_seconds)
        self.video_audio = bool(getattr(self.args, "video_audio", False))
        self.video_volume = max(0, min(100, int(getattr(self.args, "video_volume", 30))))
        raw_trans = str(getattr(args, "transition", "none") or "none").strip().lower()
        self.transition = raw_trans if raw_trans in self.VALID_TRANSITIONS else "none"
        self.last_slide_switch = time.time()
        self.app_start_time = time.time()
        self._startup_overlay_expired = False
        self.is_paused = False
        self.full_redraw_needed = True

        # Active FFmpeg video playback state (streams directly from /dev/shm)
        self._video_proc: Optional[subprocess.Popen] = None
        self._video_audio_proc: Optional[subprocess.Popen] = None
        self._video_playing = False
        self._video_gen = 0
        self._video_screen_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self._video_corner_stamps: List[Tuple[Any, Tuple[int, int]]] = []
        self._video_fps = int(self.hw_profile.get("video_fps", 24))
        self._video_max_edge = int(self.hw_profile.get("video_max_edge", 1920))
        self._video_decode_size: Optional[Tuple[int, int]] = None
        self._video_raw_surf: Optional[Any] = None
        self._latest_video_frame: Optional[Tuple[int, Any]] = None
        self._last_video_frame_bytes: Optional[Any] = None
        self._last_video_canvas_rect: Optional[Tuple[int, int, int, int]] = None
        self._video_tile_surf: Optional[Any] = None
        self._video_eof = False
        self._pending_slide_videos: Deque[Dict[str, Any]] = collections.deque()
        self._base_screen_surf: Optional[Any] = None
        self._last_pill_screen_rect: Optional[Tuple[int, int, int, int]] = None
        self._active_char_anim: Optional[Dict[str, Any]] = None
        self._active_wall_card_sprites: List[Tuple[Any, int, int]] = []
        self._char_anim_start_ts: float = 0.0
        self._char_prev_dirty_rects: List[Any] = []

        # Night mode sleep schedule (black screen to save power & eliminate glare)
        self.night_mode_enabled = not args.disable_night_mode
        self.night_start_time = self._parse_time_str(args.night_start, 22, 0)
        self.night_end_time = self._parse_time_str(args.night_end, 6, 0)
        self.is_night_mode = False
        self._last_schedule_check_minute = -1
        self._last_scheduled_state = False

        self.photo_manager: Optional[PhotoManager] = None
        self.current_photo_surf: Optional[Any] = None
        self.current_video_list: List[Dict[str, Any]] = []
        self._web_action_queue: Deque[Tuple[str, Any]] = collections.deque()
        self._last_update_status: str = "Ready (checks GitHub on startup & every 6h)"
        self._update_check_lock = threading.Lock()
        self._git_commit_sha: str = self._detect_git_short_sha()

    @staticmethod
    def _repo_root_dir() -> str:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    @classmethod
    def _detect_git_short_sha(cls) -> str:
        try:
            res = subprocess.run(
                ["git", "rev-parse", "--short=8", "HEAD"],
                cwd=cls._repo_root_dir(),
                capture_output=True,
                text=True,
                timeout=3,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()[:8]
        except Exception:
            pass
        return ""

    def check_for_git_update_async(self, manual: bool = False) -> None:
        def _worker():
            if not self._update_check_lock.acquire(blocking=False):
                return
            try:
                repo_dir = self._repo_root_dir()
                if not os.path.isdir(os.path.join(repo_dir, ".git")):
                    self._last_update_status = "Git repository not found in app directory."
                    return
                self._last_update_status = "Checking GitHub for updates..."
                fetch_res = subprocess.run(
                    ["git", "fetch", "origin", "main"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=25,
                )
                if fetch_res.returncode != 0:
                    err = (fetch_res.stderr or fetch_res.stdout or "git fetch failed").strip().splitlines()[-1:]
                    err_str = err[0] if err else "network error"
                    self._last_update_status = f"Update check failed: {err_str}"
                    logger.warning("Git auto-update fetch failed: %s", err_str)
                    return

                local_head = subprocess.run(
                    ["git", "rev-parse", "HEAD"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
                remote_head = subprocess.run(
                    ["git", "rev-parse", "origin/main"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()

                from . import _load_version_info
                cur_ver, cur_build = _load_version_info()
                now_str = datetime.datetime.now().strftime("%H:%M:%S")

                if not remote_head or local_head == remote_head:
                    self._git_commit_sha = (local_head[:8] if local_head else self._git_commit_sha)
                    self._last_update_status = f"Up to date — v{cur_ver} (Build #{cur_build}, {self._git_commit_sha or 'latest'}) • Checked {now_str}"
                    if manual:
                        logger.info("✅ Git update check: already up to date (v%s, %s).", cur_ver, self._git_commit_sha)
                    return

                self._last_update_status = f"Applying update ({local_head[:7]} -> {remote_head[:7]})..."
                logger.info("📦 New Git update detected (%s -> %s); pulling fast-forward...", local_head[:7], remote_head[:7])
                pull_res = subprocess.run(
                    ["git", "pull", "--ff-only", "origin", "main"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if pull_res.returncode != 0:
                    err = (pull_res.stderr or pull_res.stdout or "git pull --ff-only failed").strip().splitlines()[-1:]
                    err_str = err[0] if err else "pull conflict"
                    self._last_update_status = f"Update pull failed: {err_str}"
                    logger.warning("Git auto-update pull failed: %s", err_str)
                    return

                self._git_commit_sha = remote_head[:8]
                new_ver, new_build = _load_version_info()
                self._last_update_status = f"Updated to v{new_ver} (Build #{new_build}, {self._git_commit_sha}) — restarting service..."
                logger.info("🚀 Updated to v%s (Build #%d, %s); restarting slideshow service...", new_ver, new_build, self._git_commit_sha)

                if not os.environ.get("GITHUB_ACTIONS"):
                    time.sleep(0.8)
                    if os.environ.get("INVOCATION_ID"):
                        try:
                            subprocess.Popen(
                                ["sudo", "-n", "systemctl", "restart", "slideshow.service"],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                start_new_session=True,
                            )
                        except Exception:
                            pass
                        time.sleep(0.4)
                        self.is_running = False
            except Exception as e:
                self._last_update_status = f"Update check error: {e}"
                logger.warning("Git auto-update error: %s", e)
            finally:
                self._update_check_lock.release()

        threading.Thread(target=_worker, name="GitAutoUpdateThread", daemon=True).start()

    def _start_auto_update_daemon(self) -> None:
        def _loop():
            time.sleep(20.0)
            if self.is_running and not os.environ.get("GITHUB_ACTIONS"):
                self.check_for_git_update_async(manual=False)
            while self.is_running:
                for _ in range(6 * 3600):
                    if not self.is_running:
                        return
                    time.sleep(1.0)
                if self.is_running and not os.environ.get("GITHUB_ACTIONS"):
                    self.check_for_git_update_async(manual=False)

        threading.Thread(target=_loop, name="GitAutoUpdateDaemon", daemon=True).start()

    @staticmethod
    def _is_valid_timezone(tz_name: str) -> bool:
        if not tz_name or not isinstance(tz_name, str):
            return False
        s = tz_name.strip()
        if not re.match(r"^[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*$", s):
            return False
        zoneinfo_root = "/usr/share/zoneinfo"
        if os.path.isdir(zoneinfo_root):
            return os.path.isfile(os.path.join(zoneinfo_root, s))
        return True

    @classmethod
    def _detect_system_timezone(cls) -> str:
        env_tz = (os.environ.get("TZ") or "").strip()
        if env_tz and cls._is_valid_timezone(env_tz):
            return env_tz
        try:
            if os.path.exists("/etc/timezone"):
                with open("/etc/timezone", "r", encoding="utf-8") as f:
                    tz = f.read().strip()
                    if tz and cls._is_valid_timezone(tz):
                        return tz
        except Exception:
            pass
        try:
            if os.path.islink("/etc/localtime"):
                target = os.path.realpath("/etc/localtime")
                marker = "/zoneinfo/"
                if marker in target:
                    tz = target.split(marker, 1)[1].strip("/")
                    if tz and cls._is_valid_timezone(tz):
                        return tz
        except Exception:
            pass
        return "UTC"

    def _apply_timezone(self, tz_name: str):
        s = (tz_name or "").strip()
        if not self._is_valid_timezone(s):
            return
        self._effective_timezone = s
        try:
            os.environ["TZ"] = s
            if hasattr(time, "tzset"):
                time.tzset()
        except Exception:
            pass
        if sys.platform.startswith("linux") and shutil.which("timedatectl"):
            def _sync_os_tz():
                try:
                    subprocess.run(
                        ["sudo", "-n", "timedatectl", "set-timezone", s],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=4,
                    )
                except Exception:
                    pass
            threading.Thread(target=_sync_os_tz, name="TimezoneSync", daemon=True).start()

    def _resolve_ip_timezone_async(self) -> None:
        def _worker():
            tz = detect_ip_timezone()
            if tz and self._is_valid_timezone(tz):
                self._detected_ip_timezone = tz
                cfg_tz = str(getattr(self.args, "timezone", "auto") or "auto").strip()
                if cfg_tz.lower() in ("auto", ""):
                    prev_tz = self._effective_timezone
                    self._apply_timezone(tz)
                    if prev_tz != tz:
                        logger.info("🌍 Auto-detected frame timezone from local IP: %s", tz)
                    self._last_schedule_check_minute = -1
                    in_sched_now = self.is_within_night_schedule()
                    self._last_scheduled_state = in_sched_now
                    if (not self.night_mode_enabled or not in_sched_now) and self.is_night_mode:
                        self.is_night_mode = False
                        self.last_slide_switch = time.time()
                        self.full_redraw_needed = True
                        logger.info("☀️ Woke display after IP timezone update (%s).", tz)

        threading.Thread(target=_worker, name="IpTimezoneDetectThread", daemon=True).start()

    @staticmethod
    def _parse_time_str(time_str: str, default_h: int, default_m: int) -> datetime.time:
        if not time_str:
            return datetime.time(default_h, default_m)
        s = time_str.strip().lower()
        try:
            if "am" in s or "pm" in s:
                return datetime.datetime.strptime(s, "%I:%M%p" if ":" in s else "%I%p").time()
            parts = [int(p) for p in s.split(":")]
            return datetime.time(parts[0], parts[1] if len(parts) > 1 else 0)
        except Exception:
            return datetime.time(default_h, default_m)

    def is_within_night_schedule(self, now_dt: Optional[datetime.datetime] = None) -> bool:
        if not self.night_mode_enabled:
            return False
        now_dt = now_dt or datetime.datetime.now()
        cur = now_dt.time()
        if self.night_start_time <= self.night_end_time:
            return self.night_start_time <= cur < self.night_end_time
        return cur >= self.night_start_time or cur < self.night_end_time

    def check_night_mode_schedule(self):
        if not self.night_mode_enabled:
            return
        now_dt = datetime.datetime.now()
        if now_dt.minute == self._last_schedule_check_minute:
            return
        in_sched = self.is_within_night_schedule(now_dt)
        if self._last_schedule_check_minute == -1:
            self._last_schedule_check_minute = now_dt.minute
            self._last_scheduled_state = in_sched
            return
        self._last_schedule_check_minute = now_dt.minute
        if in_sched != self._last_scheduled_state:
            self._last_scheduled_state = in_sched
            if hasattr(self, "web_frame") and self.web_frame is not None and hasattr(self.web_frame, "on_night_schedule_transition"):
                self.web_frame.on_night_schedule_transition(in_sched)
            if in_sched and not self.is_night_mode:
                self.stop_video_playback()
                self.is_night_mode = True
                self.full_redraw_needed = True
                logger.info("🌙 Entering Night Mode (black display).")
            elif not in_sched and self.is_night_mode:
                self.is_night_mode = False
                self.last_slide_switch = time.time()
                self.full_redraw_needed = True
                logger.info("☀️ Exiting Night Mode (resuming slideshow).")

    def _detect_local_desktop_env(self):
        """
        When launched via SSH or systemd without DISPLAY/WAYLAND_DISPLAY set,
        inspects /run/user/<uid> and /tmp/.X11-unix to detect an active local
        Wayland or X11 desktop session on the Linux host.
        """
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
        if os.path.isdir(runtime_dir):
            for wl_sock in ("wayland-0", "wayland-1"):
                if os.path.exists(os.path.join(runtime_dir, wl_sock)):
                    os.environ.setdefault("XDG_RUNTIME_DIR", runtime_dir)
                    os.environ.setdefault("WAYLAND_DISPLAY", wl_sock)
                    break
        if not os.environ.get("DISPLAY") and os.path.exists("/tmp/.X11-unix/X0"):
            os.environ["DISPLAY"] = ":0"
            xauth = os.path.expanduser("~/.Xauthority")
            if os.path.exists(xauth):
                os.environ.setdefault("XAUTHORITY", xauth)

    def init_display(self):
        if not PYGAME_AVAILABLE:
            logger.error("Pygame is not installed! Run: sudo apt-get install python3-pygame")
            sys.exit(1)

        self._detect_local_desktop_env()

        hw_flags = pygame.DOUBLEBUF | pygame.HWSURFACE
        sw_flags = 0
        if self.fullscreen:
            hw_flags |= pygame.FULLSCREEN
            sw_flags |= pygame.FULLSCREEN

        candidates = []
        if self.driver_preference not in ("auto", "default"):
            candidates.append((self.driver_preference, False, hw_flags))
            candidates.append((self.driver_preference, True, sw_flags))
        else:
            if os.environ.get("WAYLAND_DISPLAY"):
                candidates.append(("wayland", False, sw_flags))
            if os.environ.get("DISPLAY"):
                candidates.append(("x11", False, sw_flags))
            candidates.extend([
                ("kmsdrm", False, hw_flags),
                ("kmsdrm", True, sw_flags),
                ("fbcon", True, sw_flags),
                (None, True, sw_flags),
            ])

        last_err = None
        for drv, use_sw_accel, mode_flags in candidates:
            try:
                pygame.display.quit()
            except Exception:
                pass

            if drv:
                os.environ["SDL_VIDEODRIVER"] = drv
            else:
                os.environ.pop("SDL_VIDEODRIVER", None)

            if use_sw_accel:
                os.environ["SDL_FRAMEBUFFER_ACCELERATION"] = "0"
                os.environ["SDL_RENDER_DRIVER"] = "software"
            else:
                os.environ.pop("SDL_FRAMEBUFFER_ACCELERATION", None)
                os.environ.pop("SDL_RENDER_DRIVER", None)

            try:
                pygame.display.init()
                try:
                    info = pygame.display.Info()
                    if self.fullscreen and info.current_w and info.current_h:
                        self.screen_w = info.current_w
                        self.screen_h = info.current_h
                except Exception:
                    pass

                self.screen = pygame.display.set_mode((self.screen_w, self.screen_h), mode_flags)
                logger.info(
                    "Selected video driver '%s' (software_surface=%s)",
                    drv or "default",
                    use_sw_accel,
                )
                break
            except Exception as e:
                last_err = e
                logger.warning(
                    "Video driver '%s' (software_surface=%s) failed: %s",
                    drv or "default",
                    use_sw_accel,
                    e,
                )
                self.screen = None
        else:
            logger.error(
                "All SDL video drivers failed (last error: %s). "
                "Ensure Mesa EGL/DRM packages are installed ('sudo apt install -y libegl1 libgbm1 libgles2 libgl1-mesa-dri'), "
                "your user is in the 'video' and 'render' groups ('sudo usermod -aG video,render $USER'), "
                "and 'dtoverlay=vc4-kms-v3d' is enabled in /boot/firmware/config.txt.",
                last_err,
            )
            raise last_err

        pygame.mouse.set_visible(False)
        self.canvas_w = self.screen_h if self.rotation in (90, 270) else self.screen_w
        self.canvas_h = self.screen_w if self.rotation in (90, 270) else self.screen_h

        pygame.display.set_caption("Google Photos Slideshow")
        self.clock = pygame.time.Clock()

        self.canvas = self.screen if self.rotation == 0 else pygame.Surface((self.canvas_w, self.canvas_h))
        driver_name = pygame.display.get_driver() if hasattr(pygame.display, "get_driver") else "unknown"
        logger.info(
            "Display initialized: %dx%d (Canvas: %dx%d, Rotation: %d°, Driver: %s)",
            self.screen_w, self.screen_h, self.canvas_w, self.canvas_h, self.rotation, driver_name
        )

    # --------------------------------------------------------------------------
    # Hardware-Accelerated FFmpeg Video Streaming (Direct to Rotated Screen)
    # --------------------------------------------------------------------------

    def _map_canvas_rect_to_screen(
        self,
        vx: int,
        vy: int,
        vw: int,
        vh: int,
        centering: Tuple[float, float] = (0.50, 0.50),
        inset: int = 0,
        max_edge: Optional[int] = None,
    ) -> Tuple[int, int, int, int, str]:
        """
        Maps a video rectangle `(vx, vy, vw, vh)` on `self.canvas` (`canvas_w x canvas_h`)
        to the rotated physical `self.screen` (`screen_w x screen_h`), returning
        `(sx, sy, sw, sh, ffmpeg_vf_filter)`.
        Uses the same subject-aware `(cx, cy)` centering and tile border inset as
        `PhotoManager._paste_rounded_tile` so the first video frame aligns pixel-for-pixel
        with the static poster thumbnail without jumping.
        When `max_edge` (defaults to `self._video_max_edge`) is smaller than `max(vw, vh)`,
        caps FFmpeg's internal decode/transpose/pipe dimensions `(fw, fh)` to avoid
        expensive software upscaling/pipe copies on Raspberry Pi SBCs while `pygame.transform.scale`
        stretches the pre-allocated 32-bit surface cleanly at blit time.
        """
        fps = self._video_fps
        cx = max(0.0, min(1.0, float(centering[0]))) if centering and len(centering) >= 2 else 0.50
        cy = max(0.0, min(1.0, float(centering[1]))) if centering and len(centering) >= 2 else 0.50
        eff_max = self._video_max_edge if max_edge is None else int(max_edge)
        longest = max(vw, vh)
        if eff_max > 0 and longest > eff_max:
            ratio = eff_max / float(longest)
            dw = max(2, int(round(vw * ratio)) & ~1)
            dh = max(2, int(round(vh * ratio)) & ~1)
            ins = max(0, int(round(inset * ratio)))
        else:
            dw, dh = vw, vh
            ins = max(0, int(inset))

        scale_w = dw + 2 * ins
        scale_h = dh + 2 * ins
        crop_x = f"(in_w-{scale_w})*{cx:.4f}+{ins}" if ins > 0 else f"(in_w-out_w)*{cx:.4f}"
        crop_y = f"(in_h-{scale_h})*{cy:.4f}+{ins}" if ins > 0 else f"(in_h-out_h)*{cy:.4f}"
        scale_part = (
            f"fps={fps},scale={scale_w}:{scale_h}:force_original_aspect_ratio=increase:flags=fast_bilinear,"
            f"crop={dw}:{dh}:{crop_x}:{crop_y}"
        )
        if self.rotation == 270:
            # 270 deg CCW == 90 deg CW (FFmpeg transpose=1)
            sx = self.canvas_h - (vy + vh)
            sy = vx
            self._video_decode_size = (dh, dw)
            return sx, sy, vh, vw, f"{scale_part},transpose=1"
        if self.rotation == 90:
            # 90 deg CCW (FFmpeg transpose=2)
            sx = vy
            sy = self.canvas_w - (vx + vw)
            self._video_decode_size = (dh, dw)
            return sx, sy, vh, vw, f"{scale_part},transpose=2"
        if self.rotation == 180:
            sx = self.canvas_w - (vx + vw)
            sy = self.canvas_h - (vy + vh)
            self._video_decode_size = (dw, dh)
            return sx, sy, vw, vh, f"{scale_part},hflip,vflip"
        self._video_decode_size = (dw, dh)
        return vx, vy, vw, vh, scale_part

    def _build_video_corner_stamps(
        self, sx: int, sy: int, sw: int, sh: int, inset: int
    ) -> List[Tuple[Any, Tuple[int, int]]]:
        """
        Extracts the four 8x8 rounded-border corner stamps from `self._base_screen_surf`
        so blitting rectangular video frames at `(sx, sy, sw, sh)` preserves the crisp
        `radius=10` 2px white rounded tile border and outer bokeh corners.
        """
        if (
            inset <= 0
            or not PYGAME_AVAILABLE
            or self._base_screen_surf is None
            or sw < 16
            or sh < 16
        ):
            return []
        stamps: List[Tuple[Any, Tuple[int, int]]] = []
        patch_sz = 8
        r_sq = 6.8 * 6.8
        corners = [
            (sx, sy, 7.0, 7.0),
            (sx + sw - patch_sz, sy, 0.0, 7.0),
            (sx, sy + sh - patch_sz, 7.0, 0.0),
            (sx + sw - patch_sz, sy + sh - patch_sz, 0.0, 0.0),
        ]
        try:
            for cx_pos, cy_pos, arc_x, arc_y in corners:
                stamp = pygame.Surface((patch_sz, patch_sz), pygame.SRCALPHA)
                stamp.blit(self._base_screen_surf, (0, 0), (cx_pos, cy_pos, patch_sz, patch_sz))
                for py in range(patch_sz):
                    dy = py - arc_y
                    for px in range(patch_sz):
                        dx = px - arc_x
                        if (dx * dx + dy * dy) < r_sq:
                            stamp.set_at((px, py), (0, 0, 0, 0))
                stamps.append((stamp, (cx_pos, cy_pos)))
        except Exception:
            return []
        return stamps

    @classmethod
    def _detect_hw_h264_decoder(cls) -> Optional[str]:
        """
        Returns an explicit hardware H.264 decoder only when opted in via
        `PHOTOFRAME_HW_DECODE` (e.g. `PHOTOFRAME_HW_DECODE=1` or `h264_v4l2m2m`).
        On Raspberry Pi (`bcm2835-codec`), V4L2 M2M writes decoded YU12 frames into
        uncached VideoCore CMA memory; following decode with CPU `-vf` filters (`scale`,
        `crop`, `transpose`) + `rawvideo` color conversion stalls on uncached bus reads
        (~9 FPS vs ~28.5 FPS with `-threads 0` multi-core NEON decode into cached CPU RAM).
        """
        env_val = os.environ.get("PHOTOFRAME_HW_DECODE", "").strip()
        if not env_val or env_val.lower() in ("0", "false", "no", "off", "none"):
            return None
        if env_val.lower() not in ("1", "true", "yes", "on", "auto"):
            return env_val
        if cls._hw_h264_probed:
            return cls._hw_h264_codec
        cls._hw_h264_probed = True
        cls._hw_h264_codec = None
        try:
            arch = platform.machine().lower()
            if not arch.startswith(("arm", "aarch64")):
                return None
            if not os.path.exists("/dev/video10") or not shutil.which("ffmpeg"):
                return None
            out = subprocess.check_output(
                ["ffmpeg", "-hide_banner", "-decoders"],
                stderr=subprocess.DEVNULL,
                timeout=3.0,
            ).decode("utf-8", errors="ignore")
            if "h264_v4l2m2m" in out:
                cls._hw_h264_codec = "h264_v4l2m2m"
                logger.info("Detected Raspberry Pi V4L2 M2M hardware H.264 decoder (h264_v4l2m2m).")
        except Exception:
            cls._hw_h264_codec = None
        return cls._hw_h264_codec

    def _select_video_pix_fmt(self, sw: int, sh: int) -> Tuple[str, int, Optional[Any]]:
        """
        Matches FFmpeg's rawvideo output pixel format to `self.screen`'s native 32-bit
        memory layout (`bgr0` / `rgb0`) so SDL blits use pure `memcpy` instead of per-pixel
        24->32 bit conversion on CPU. Falls back cleanly to `rgb24` (3 bytes/pixel).
        """
        if (
            PYGAME_AVAILABLE
            and self.screen is not None
            and sys.byteorder == "little"
            and sw > 0
            and sh > 0
        ):
            try:
                if self.screen.get_bitsize() == 32:
                    masks = tuple(self.screen.get_masks()[:3])
                    fmt = None
                    if masks == (0xFF0000, 0x00FF00, 0x0000FF):
                        fmt = "bgr0"
                    elif masks == (0x0000FF, 0x00FF00, 0xFF0000):
                        fmt = "rgb0"
                    if fmt is not None:
                        tile_surf = pygame.Surface((sw, sh))
                        if tile_surf.get_bitsize() == 32 and tile_surf.get_pitch() == sw * 4:
                            return fmt, 4, tile_surf
            except Exception:
                pass
        return "rgb24", 3, None

    @staticmethod
    def _read_exact_into(stream: Any, buf: bytearray) -> bool:
        """Reads exactly `len(buf)` bytes from `stream` into pre-allocated `buf` with zero heap churn."""
        nbytes = len(buf)
        mv = memoryview(buf)
        got = 0
        while got < nbytes:
            n = stream.readinto(mv[got:])
            if not n:
                return False
            got += n
        return True

    def _frame_bytes_to_surface(self, frame_bytes: Any, sw: int, sh: int) -> Optional[Any]:
        """
        Converts raw `frame_bytes` (`bgr0`/`rgb0` 32-bit or `rgb24` 24-bit) into a `(sw, sh)`
        surface ready for fast blitting. Supports both native `(sw, sh)` buffers and capped
        `(fw, fh)` decode buffers scaled in-place into pre-allocated `self._video_tile_surf`.
        """
        if not frame_bytes or sw <= 0 or sh <= 0:
            return None
        nlen = len(frame_bytes)
        if nlen == sw * sh * 4:
            tile_surf = self._video_tile_surf
            if tile_surf is None or tile_surf.get_size() != (sw, sh) or tile_surf.get_pitch() != sw * 4:
                tile_surf = pygame.Surface((sw, sh))
                if tile_surf.get_bitsize() != 32 or tile_surf.get_pitch() != sw * 4:
                    return pygame.image.frombuffer(frame_bytes, (sw, sh), "BGRA")
                self._video_tile_surf = tile_surf
            v = tile_surf.get_view("0")
            mv = memoryview(v)
            mv[:] = frame_bytes
            del mv, v
            return tile_surf
        if nlen == sw * sh * 3:
            return pygame.image.frombuffer(frame_bytes, (sw, sh), "RGB")

        dec_sz = self._video_decode_size
        if dec_sz is not None:
            fw, fh = dec_sz
            if fw > 0 and fh > 0 and (fw, fh) != (sw, sh):
                if nlen == fw * fh * 4:
                    raw_surf = self._video_raw_surf
                    if raw_surf is None or raw_surf.get_size() != (fw, fh) or raw_surf.get_pitch() != fw * 4:
                        raw_surf = pygame.Surface((fw, fh))
                        if raw_surf.get_bitsize() != 32 or raw_surf.get_pitch() != fw * 4:
                            s = pygame.image.frombuffer(frame_bytes, (fw, fh), "BGRA")
                            return pygame.transform.scale(s, (sw, sh))
                        self._video_raw_surf = raw_surf
                    v = raw_surf.get_view("0")
                    mv = memoryview(v)
                    mv[:] = frame_bytes
                    del mv, v
                    tile_surf = self._video_tile_surf
                    if (
                        tile_surf is None
                        or tile_surf.get_size() != (sw, sh)
                        or tile_surf.get_bitsize() != raw_surf.get_bitsize()
                    ):
                        tile_surf = pygame.Surface((sw, sh))
                        self._video_tile_surf = tile_surf
                    pygame.transform.scale(raw_surf, (sw, sh), tile_surf)
                    return tile_surf
                if nlen == fw * fh * 3:
                    raw24 = pygame.image.frombuffer(frame_bytes, (fw, fh), "RGB")
                    return pygame.transform.scale(raw24, (sw, sh))
        return None

    def _compose_video_tile_surface(self, frame_bytes: Any) -> Optional[Any]:
        """
        Builds a screen-oriented `(sw x sh)` surface copy for the active tile from raw
        `frame_bytes`, with the rounded-border corner stamps re-applied.
        Returns None if the buffer does not match the active tile dimensions.
        """
        sx, sy, sw, sh = self._video_screen_rect
        src_surf = self._frame_bytes_to_surface(frame_bytes, sw, sh)
        if src_surf is None:
            return None
        tile = src_surf.copy()
        for stamp_surf, (px, py) in self._video_corner_stamps:
            tile.blit(stamp_surf, (px - sx, py - sy))
        return tile

    def _freeze_last_video_frame_into_slide(self):
        """
        Pastes the last displayed video frame into `self.current_photo_surf` (canvas
        orientation) so any later full redraw (overlay timeout, web action, next video tile
        on the same slide) keeps showing that frame instead of flashing back to the poster.
        """
        frame_bytes = self._last_video_frame_bytes
        canvas_rect = self._last_video_canvas_rect
        if not frame_bytes or canvas_rect is None or self.current_photo_surf is None or not PYGAME_AVAILABLE:
            return
        try:
            tile = self._compose_video_tile_surface(frame_bytes)
            if tile is None:
                return
            if self.rotation != 0:
                tile = pygame.transform.rotate(tile, -self.rotation)
            vx, vy, vw, vh = canvas_rect
            if tile.get_size() == (vw, vh):
                self.current_photo_surf.blit(tile, (vx, vy))
        except Exception as e:
            logger.debug("Freeze last video frame skipped: %s", e)

    def stop_video_playback(self, clear_queue: bool = True):
        if self._video_playing:
            self._freeze_last_video_frame_into_slide()
            # Keep hardware DOUBLEBUF backbuffer coherent with frontbuffer at the stopped tile
            if (
                PYGAME_AVAILABLE
                and self.screen is not None
                and self._base_screen_surf is not None
                and (self.screen.get_flags() & pygame.DOUBLEBUF)
            ):
                sx, sy, sw, sh = self._video_screen_rect
                if sw > 0 and sh > 0:
                    try:
                        self.screen.blit(self._base_screen_surf, (sx, sy), (sx, sy, sw, sh))
                    except Exception:
                        pass
        self._video_gen += 1
        self._video_playing = False
        if clear_queue:
            self._pending_slide_videos.clear()
        self._stop_video_audio_proc()
        proc = self._video_proc
        self._video_proc = None
        if proc is not None:
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except Exception:
                pass
        self._latest_video_frame = None
        self._last_video_frame_bytes = None
        self._last_video_canvas_rect = None
        self._video_decode_size = None
        self._video_raw_surf = None
        self._video_tile_surf = None
        self._video_eof = False
        self._video_corner_stamps = []

    @staticmethod
    def compute_video_volume_gain(volume_pct: int, audio_enabled: bool = True) -> float:
        if not audio_enabled:
            return 0.0
        vol = max(0, min(100, int(volume_pct)))
        if vol <= 0:
            return 0.0
        return round(pow(vol / 100.0, 1.8), 4)

    @staticmethod
    def _build_ffplay_audio_cmd(
        mp4_path: str,
        play_sec: float,
        volume_pct: int,
        audio_enabled: bool = True,
    ) -> Optional[List[str]]:
        gain = SlideshowApp.compute_video_volume_gain(volume_pct, audio_enabled=audio_enabled)
        if gain <= 0.0 or not shutil.which("ffplay"):
            return None
        sdl_vol = max(1, min(100, int(round(gain * 100.0))))
        return [
            "ffplay",
            "-nodisp",
            "-autoexit",
            "-loglevel", "error",
            "-vn",
            "-t", f"{play_sec:.1f}",
            "-volume", str(sdl_vol),
            "-i", mp4_path,
        ]

    def _stop_video_audio_proc(self):
        aproc = getattr(self, "_video_audio_proc", None)
        self._video_audio_proc = None
        if aproc is not None:
            try:
                aproc.kill()
                aproc.wait(timeout=1.0)
            except Exception:
                pass

    def start_slide_videos(self, video_list: Optional[List[Dict[str, Any]]]):
        self.stop_video_playback(clear_queue=True)
        if not video_list or self.is_night_mode:
            return
        self._pending_slide_videos = collections.deque(video_list)
        if not self._start_next_queued_video() and self.photo_manager:
            self.photo_manager.trigger_prefetch_next()

    @staticmethod
    def _build_ffmpeg_rawvideo_cmd(
        mp4_path: str,
        play_sec: float,
        vf_filter: str,
        pix_fmt: str,
        hw_decoder: Optional[str] = None,
    ) -> List[str]:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "error",
        ]
        if hw_decoder:
            cmd.extend(["-c:v", hw_decoder])
        else:
            cmd.extend(["-threads", "0"])
        cmd.extend([
            "-t", f"{play_sec:.1f}",
            "-i", mp4_path,
            "-an",
            "-vf", vf_filter,
            "-f", "rawvideo",
            "-pix_fmt", pix_fmt,
            "pipe:1",
        ])
        return cmd

    def _start_next_queued_video(self) -> bool:
        self.stop_video_playback(clear_queue=False)
        while self._pending_slide_videos and not self.is_night_mode:
            video_info = self._pending_slide_videos.popleft()
            mp4_path = video_info.get("mp4_path")
            if not mp4_path or not os.path.exists(mp4_path):
                continue

            vx, vy, vw, vh = video_info["rect"]
            centering = video_info.get("centering", (0.50, 0.50))
            inset = int(video_info.get("inset", 0))
            tile_idx = video_info.get("tile_index", 1)
            total_tiles = video_info.get("total_tiles", 1)
            play_sec = float(video_info.get("max_seconds", self.max_video_seconds))
            self._video_fps = int(video_info.get("fps", self._video_fps))
            sx, sy, sw, sh, vf_filter = self._map_canvas_rect_to_screen(
                vx, vy, vw, vh, centering=centering, inset=inset
            )
            fw, fh = self._video_decode_size or (sw, sh)
            self._video_screen_rect = (sx, sy, sw, sh)
            self._last_video_canvas_rect = (vx, vy, vw, vh)
            self._video_corner_stamps = self._build_video_corner_stamps(sx, sy, sw, sh, inset)

            pix_fmt, bpp, tile_surf = self._select_video_pix_fmt(sw, sh)
            self._video_tile_surf = tile_surf
            if (fw, fh) != (sw, sh) and bpp == 4 and PYGAME_AVAILABLE and self.screen is not None:
                try:
                    self._video_raw_surf = pygame.Surface((fw, fh))
                except Exception:
                    self._video_raw_surf = None
            else:
                self._video_raw_surf = None
            frame_bytes_len = fw * fh * bpp

            hw_dec = self._detect_hw_h264_decoder()
            cmd = self._build_ffmpeg_rawvideo_cmd(mp4_path, play_sec, vf_filter, pix_fmt, hw_decoder=hw_dec)

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=frame_bytes_len * 2,
                )
            except Exception as e:
                logger.warning("Failed to start ffmpeg video playback: %s", e)
                continue

            gen = self._video_gen
            self._video_proc = proc
            self._video_playing = True
            self._video_eof = False
            if not self.is_paused:
                audio_cmd = self._build_ffplay_audio_cmd(
                    mp4_path, play_sec, self.video_volume, audio_enabled=self.video_audio
                )
                if audio_cmd:
                    try:
                        self._video_audio_proc = subprocess.Popen(
                            audio_cmd,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    except Exception as ae:
                        logger.debug("Optional ffplay audio start skipped: %s", ae)
            logger.info(
                "▶️  Playing video in tile %d/%d (%dx%d -> %dx%d pipe at (%d,%d) @ %d FPS, fmt=%s, dec=%s, max %.0fs)",
                tile_idx, total_tiles, vw, vh, fw, fh, vx, vy, self._video_fps, pix_fmt, hw_dec or "sw-mt", play_sec
            )

            def reader_worker(
                initial_proc: subprocess.Popen,
                nbytes: int,
                fps: int,
                expected_gen: int,
                used_hw_dec: Optional[str],
                src_mp4: str,
                dur_sec: float,
                vf_str: str,
                pfmt: str,
            ):
                p = initial_proc
                frame_interval = 1.0 / max(1, fps)
                # 4 pre-allocated reusable buffers eliminate ~150 MB/s heap churn & GC pauses:
                # 1 on screen (_last_video_frame_bytes), 1 queued (_latest_video_frame), 2 free.
                buf_pool = [bytearray(nbytes) for _ in range(4)]
                frame_idx = 0
                next_frame_t = time.perf_counter() + frame_interval
                clip_deadline = time.perf_counter() + dur_sec + 1.5
                try:
                    while self._video_playing and self._video_gen == expected_gen and p.stdout:
                        if self.is_paused:
                            self._stop_video_audio_proc()
                            time.sleep(0.05)
                            next_frame_t = time.perf_counter() + frame_interval
                            clip_deadline += 0.05
                            continue
                        if time.perf_counter() >= clip_deadline:
                            break

                        latest_pair = self._latest_video_frame
                        busy_a = id(latest_pair[1]) if isinstance(latest_pair, tuple) and len(latest_pair) == 2 else 0
                        busy_b = id(self._last_video_frame_bytes)
                        target_buf = buf_pool[0]
                        for candidate in buf_pool:
                            cid = id(candidate)
                            if cid != busy_a and cid != busy_b:
                                target_buf = candidate
                                break

                        ok = self._read_exact_into(p.stdout, target_buf)
                        if not ok:
                            # If hardware V4L2 M2M failed on frame 0 (e.g. non-H.264 stream or
                            # unsupported profile), seamlessly fall back to multi-core software decode.
                            if frame_idx == 0 and used_hw_dec and self._video_playing and self._video_gen == expected_gen:
                                used_hw_dec = None
                                type(self)._hw_h264_codec = None
                                try:
                                    p.kill()
                                except Exception:
                                    pass
                                sw_cmd = self._build_ffmpeg_rawvideo_cmd(
                                    src_mp4, dur_sec, vf_str, pfmt, hw_decoder=None
                                )
                                p = subprocess.Popen(
                                    sw_cmd,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL,
                                    bufsize=nbytes * 2,
                                )
                                if self._video_gen == expected_gen and self._video_playing:
                                    self._video_proc = p
                                    next_frame_t = time.perf_counter() + frame_interval
                                    clip_deadline = time.perf_counter() + dur_sec + 1.5
                                    continue
                            break

                        if self._video_gen != expected_gen or not self._video_playing:
                            break

                        frame_idx += 1
                        self._latest_video_frame = (expected_gen, target_buf)
                        now = time.perf_counter()
                        sleep_s = next_frame_t - now
                        if sleep_s > 0.001:
                            time.sleep(sleep_s)
                        next_frame_t = max(now, next_frame_t) + frame_interval
                except Exception:
                    pass
                finally:
                    try:
                        if p.poll() is None:
                            p.kill()
                    except Exception:
                        pass
                    if self._video_proc is p and self._video_gen == expected_gen:
                        self._stop_video_audio_proc()
                        self._video_eof = True

            threading.Thread(
                target=reader_worker,
                args=(proc, frame_bytes_len, self._video_fps, gen, hw_dec, mp4_path, play_sec, vf_filter, pix_fmt),
                daemon=True,
            ).start()
            return True
        return False

    def handle_events(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.is_running = False
            elif event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_q):
                    self.is_running = False
                elif self.is_night_mode:
                    self.is_night_mode = False
                    self.full_redraw_needed = True
                elif event.key == pygame.K_n:
                    self.stop_video_playback()
                    self.is_night_mode = not self.is_night_mode
                    self.full_redraw_needed = True
                elif event.key == pygame.K_SPACE:
                    self.is_paused = not self.is_paused
                    if self.is_paused:
                        self._stop_video_audio_proc()
                    if not self.is_paused:
                        self._startup_overlay_expired = True
                    self.last_slide_switch = time.time()
                    self.full_redraw_needed = True
                    logger.info("Slideshow %s", "paused" if self.is_paused else "resumed")
                elif event.key == pygame.K_RIGHT:
                    self.advance_slide()
                elif event.key in (pygame.K_LEFT, pygame.K_p):
                    self.previous_slide()
                elif event.key == pygame.K_r:
                    self.stop_video_playback()
                    self.rotation = (self.rotation + 90) % 360
                    self.canvas_w = self.screen_h if self.rotation in (90, 270) else self.screen_w
                    self.canvas_h = self.screen_w if self.rotation in (90, 270) else self.screen_h
                    if self.screen is not None and PYGAME_AVAILABLE:
                        self.canvas = self.screen if self.rotation == 0 else pygame.Surface((self.canvas_w, self.canvas_h))
                    if self.photo_manager:
                        self.photo_manager.target_w = self.canvas_w
                        self.photo_manager.target_h = self.canvas_h
                    self.full_redraw_needed = True
            elif event.type == pygame.MOUSEBUTTONDOWN or (
                hasattr(pygame, "FINGERDOWN") and event.type == pygame.FINGERDOWN
            ):
                if event.type == pygame.MOUSEBUTTONDOWN and getattr(event, "button", 1) not in (1,):
                    continue
                now_ts = time.time()
                if now_ts - getattr(self, "_last_touch_toggle_time", 0.0) < 0.25:
                    continue
                self._last_touch_toggle_time = now_ts
                if self.is_night_mode:
                    self.is_night_mode = False
                    self.last_slide_switch = now_ts
                    self.full_redraw_needed = True
                else:
                    self.is_paused = not self.is_paused
                    if self.is_paused:
                        self._stop_video_audio_proc()
                    if not self.is_paused:
                        self._startup_overlay_expired = True
                    self.last_slide_switch = now_ts
                    self.full_redraw_needed = True
                    logger.info("Slideshow %s via touch/click", "paused" if self.is_paused else "resumed")

    def _compose_screen_surface(self, photo_surf: Any) -> Optional[Any]:
        """
        Renders `photo_surf` (plus the Demo Mode pill when applicable) onto a canvas-sized
        surface and rotates it to match physical screen coordinates (`self.screen_w x self.screen_h`).
        """
        if not PYGAME_AVAILABLE or photo_surf is None:
            return None
        try:
            temp_canvas = pygame.Surface((self.canvas_w, self.canvas_h))
            temp_canvas.blit(photo_surf, (0, 0))
            if self._should_show_portal_overlay():
                self._draw_demo_setup_pill(temp_canvas)
            if self.rotation != 0:
                return pygame.transform.rotate(temp_canvas, self.rotation)
            return temp_canvas
        except Exception as e:
            logger.debug("Failed to compose transition surface: %s", e)
            return None

    def _map_logical_sprite_to_screen(
        self,
        x: int,
        y: int,
        sw: int,
        sh: int,
        fly_dx: int,
        fly_dy: int,
    ) -> Tuple[int, int, int, int]:
        """
        Maps a logical-canvas sprite top-left `(x, y)` of size `(sw, sh)` and
        fly-in offset `(fly_dx, fly_dy)` into rotated physical screen coordinates
        `(dst_x, dst_y, scr_fly_dx, scr_fly_dy)`.
        """
        rot = int(getattr(self, "rotation", 0) or 0) % 360
        if rot == 270:
            return self.canvas_h - (y + sh), x, -fly_dy, fly_dx
        if rot == 90:
            return y, self.canvas_w - (x + sw), fly_dy, -fly_dx
        if rot == 180:
            return self.canvas_w - (x + sw), self.canvas_h - (y + sh), -fly_dx, -fly_dy
        return x, y, fly_dx, fly_dy

    def _run_photo_wall_fly_in(
        self,
        anim_bundle: Optional[Dict[str, Any]],
        prev_surf: Any = None,
        prev_screen_surf: Optional[Any] = None,
    ) -> bool:
        """
        Animates each Photo Wall card flying in individually from off-screen in
        staggered sequence using the decelerating speed-damper curve. Runs
        automatically whenever a Photo Wall slide is shown (even when `transition == 'none'`).
        """
        if (
            not anim_bundle
            or self.screen is None
            or not PYGAME_AVAILABLE
            or self.is_night_mode
        ):
            return False
        cards = anim_bundle.get("cards") or []
        wall_bg = anim_bundle.get("wall_bg")
        if wall_bg is None or not cards:
            return False

        try:
            wall_bg_screen = (
                pygame.transform.rotate(wall_bg, self.rotation)
                if self.rotation != 0
                else wall_bg
            )
            if pygame.display.get_surface():
                try:
                    wall_bg_screen = wall_bg_screen.convert()
                except Exception:
                    pass

            prev_s = None
            if prev_screen_surf is not None:
                prev_s = prev_screen_surf.copy()
            elif prev_surf is not None:
                built_prev = self._compose_screen_surface(prev_surf)
                if built_prev is not None:
                    prev_s = built_prev.copy()

            pre_cards = []
            max_end_ms = 0
            for card in cards:
                sp = card.get("sprite")
                if sp is None:
                    continue
                orig_w, orig_h = sp.get_size()
                rot_sp = (
                    pygame.transform.rotate(sp, self.rotation)
                    if self.rotation != 0
                    else sp
                )
                if pygame.display.get_surface():
                    try:
                        rot_sp = rot_sp.convert_alpha()
                    except Exception:
                        pass
                dst_x, dst_y, scr_dx, scr_dy = self._map_logical_sprite_to_screen(
                    int(card.get("dst_x", 0)),
                    int(card.get("dst_y", 0)),
                    orig_w,
                    orig_h,
                    int(card.get("fly_dx", 0)),
                    int(card.get("fly_dy", 0)),
                )
                delay_ms = max(0, int(card.get("delay_ms", 0)))
                dur_ms = max(120, int(card.get("duration_ms", 700)))
                max_end_ms = max(max_end_ms, delay_ms + dur_ms)
                pre_cards.append((rot_sp, dst_x, dst_y, scr_dx, scr_dy, delay_ms, dur_ms))

            if not pre_cards or max_end_ms <= 0:
                return False

            self._active_wall_card_sprites = [(c[0], c[1], c[2]) for c in pre_cards]
            fade_ms = 220.0
            start_ts = time.perf_counter()
            while True:
                frame_start = time.perf_counter()
                elapsed_ms = (frame_start - start_ts) * 1000.0
                self.screen.blit(wall_bg_screen, (0, 0))

                if prev_s is not None and elapsed_ms < fade_ms:
                    fade_alpha = max(0, min(255, int(round(255.0 * (1.0 - elapsed_ms / fade_ms)))))
                    if fade_alpha > 0:
                        prev_s.set_alpha(fade_alpha)
                        self.screen.blit(prev_s, (0, 0))

                for rot_sp, dst_x, dst_y, scr_dx, scr_dy, delay_ms, dur_ms in pre_cards:
                    raw_t = (elapsed_ms - delay_ms) / float(dur_ms)
                    if raw_t <= 0.0:
                        continue
                    if raw_t >= 1.0:
                        cur_x, cur_y = dst_x, dst_y
                    else:
                        p = PhotoManager.photo_wall_damped_progress(raw_t)
                        cur_x = int(round(dst_x + scr_dx * (1.0 - p)))
                        cur_y = int(round(dst_y + scr_dy * (1.0 - p)))
                    self.screen.blit(rot_sp, (cur_x, cur_y))

                pygame.display.flip()
                try:
                    pygame.event.pump()
                except Exception:
                    pass
                if elapsed_ms >= max_end_ms:
                    break
                frame_dt = time.perf_counter() - frame_start
                sleep_s = 0.022 - frame_dt
                if sleep_s > 0:
                    time.sleep(sleep_s)
            return True
        except Exception as e:
            logger.debug("Photo wall fly-in animation error: %s", e)
            return False

    def _render_char_overlay_tick(self, show_overlay: bool) -> None:
        """
        Incrementally composites active 2D characters onto `self.screen` using
        dirty-rectangle restoration from `self._base_screen_surf` and tile/card Z-masking.
        """
        bundle = getattr(self, "_active_char_anim", None)
        if not bundle or self._base_screen_surf is None or self.screen is None or not PYGAME_AVAILABLE:
            return

        screen_rect = self.screen.get_rect()
        dirty_rects: List[Any] = []
        for prev_r in getattr(self, "_char_prev_dirty_rects", []) or []:
            try:
                clamped = prev_r.clip(screen_rect)
                if clamped.width > 0 and clamped.height > 0:
                    self.screen.blit(self._base_screen_surf, clamped.topleft, clamped)
                    dirty_rects.append(clamped)
            except Exception:
                pass

        new_dirty_rects: List[Any] = []
        elapsed_ms = max(0.0, (time.perf_counter() - float(getattr(self, "_char_anim_start_ts", 0.0) or 0.0)) * 1000.0)
        rects = bundle.get("rects") or []
        mode = bundle.get("mode", "grid")
        cw = int(bundle.get("canvas_w", self.canvas_w))
        ch = int(bundle.get("canvas_h", self.canvas_h))
        rot_cache = bundle.setdefault("_rot_cache", {})
        rot = int(getattr(self, "rotation", 0) or 0) % 360

        def _blit_sprite_and_mask(log_sp: Any, log_cx: float, log_cy: float, occlude_from_idx: Optional[int]) -> None:
            if log_sp is None:
                return
            key = (id(log_sp), rot)
            rot_sp = rot_cache.get(key)
            if rot_sp is None:
                rot_sp = pygame.transform.rotate(log_sp, rot) if rot != 0 else log_sp
                rot_cache[key] = rot_sp

            lw, lh = log_sp.get_size()
            lx = int(round(log_cx - lw * 0.5))
            ly = int(round(log_cy - lh * 0.5))
            sx, sy, _, _ = self._map_logical_sprite_to_screen(lx, ly, lw, lh, 0, 0)
            rw, rh = rot_sp.get_size()
            sp_rect = pygame.Rect(sx, sy, rw, rh).clip(screen_rect)
            if sp_rect.width <= 0 or sp_rect.height <= 0:
                return

            self.screen.blit(rot_sp, (sx, sy))

            if occlude_from_idx is not None and 0 <= occlude_from_idx < len(rects):
                if mode == "grid":
                    rx, ry, r_w, r_h = rects[occlude_from_idx]
                    tx, ty, _, _ = self._map_logical_sprite_to_screen(rx, ry, r_w, r_h, 0, 0)
                    tw, th = (r_h, r_w) if rot in (90, 270) else (r_w, r_h)
                    occ = sp_rect.clip(pygame.Rect(tx, ty, tw, th))
                    if occ.width > 0 and occ.height > 0:
                        self.screen.blit(self._base_screen_surf, occ.topleft, occ)
                elif mode == "photo-wall" and self._active_wall_card_sprites:
                    for k in range(occlude_from_idx, len(self._active_wall_card_sprites)):
                        card_sp, cdx, cdy = self._active_wall_card_sprites[k]
                        c_rect = pygame.Rect(cdx, cdy, card_sp.get_width(), card_sp.get_height())
                        inter = sp_rect.clip(c_rect)
                        if inter.width > 0 and inter.height > 0:
                            src_sub = pygame.Rect(inter.x - cdx, inter.y - cdy, inter.width, inter.height)
                            self.screen.blit(card_sp, inter.topleft, src_sub)

            if show_overlay and self._last_pill_screen_rect:
                try:
                    pill_r = pygame.Rect(self._last_pill_screen_rect)
                    p_inter = sp_rect.clip(pill_r)
                    if p_inter.width > 0 and p_inter.height > 0:
                        self.screen.blit(self._base_screen_surf, p_inter.topleft, p_inter)
                except Exception:
                    pass

            new_dirty_rects.append(sp_rect)
            dirty_rects.append(sp_rect)

        try:
            peek = bundle.get("peek")
            if peek and peek.get("poses") and elapsed_ms >= float(peek.get("start_delay_ms", 0)):
                cyc_p = max(400, int(peek.get("cycle_ms", 3400)))
                pe = (elapsed_ms - float(peek.get("start_delay_ms", 0))) % cyc_p
                pa = max(0.0, math.sin((pe / float(cyc_p)) * math.pi))
                p_idx = int(peek.get("card_idx", 0))
                if 0 <= p_idx < len(rects):
                    px, py, _ = compute_peekaboo_position(
                        rects[p_idx],
                        pa,
                        int(peek.get("char_h", 130)),
                        edge=str(peek.get("edge", "top")),
                        edge_frac=float(peek.get("edge_frac", 0.70)),
                    )
                    poses = peek["poses"]
                    pose_i = int(elapsed_ms / 140.0) % len(poses)
                    _blit_sprite_and_mask(poses[pose_i], px, py, occlude_from_idx=p_idx)

            trav = bundle.get("traveler")
            if trav and trav.get("poses_fwd") and elapsed_ms >= float(trav.get("start_delay_ms", 0)):
                cyc_t = max(500, int(trav.get("cycle_ms", 4200)))
                cyc_u = ((elapsed_ms - float(trav.get("start_delay_ms", 0))) % cyc_t) / float(cyc_t)
                ia = int(trav.get("from_idx", 0))
                ib = int(trav.get("to_idx", 0))
                if 0 <= ia < len(rects) and 0 <= ib < len(rects) and ia != ib:
                    t_h = int(trav.get("char_h", 140))
                    if mode == "photo-wall":
                        pos, hop, _, _, _, z_layer, facing = compute_photo_wall_traveler_state(
                            {"card": rects[ia]}, {"card": rects[ib]}, cyc_u, t_h
                        )
                    else:
                        pos, hop, _, _, _, z_layer, facing = compute_grid_traveler_state(
                            rects[ia], rects[ib], cyc_u, t_h, cw, ch
                        )
                    poses = trav["poses_fwd"] if facing == int(trav.get("base_facing", 1)) else trav["poses_rev"]
                    pose_i = int(cyc_u * len(poses) * 3.0) % len(poses)
                    occ = ia if z_layer == -1 else (ib if z_layer == -2 else None)
                    _blit_sprite_and_mask(poses[pose_i], pos[0], pos[1] - hop, occlude_from_idx=occ)

            self._char_prev_dirty_rects = new_dirty_rects
            if dirty_rects:
                if self.screen.get_flags() & pygame.DOUBLEBUF:
                    pygame.display.flip()
                else:
                    pygame.display.update(dirty_rects)
        except Exception as e:
            logger.debug("Character overlay tick skipped: %s", e)

    def _run_slide_transition(
        self,
        prev_surf: Any,
        next_surf: Any,
        prev_screen_surf: Optional[Any] = None,
    ) -> bool:
        """
        Animates the transition between `prev_surf` (or `prev_screen_surf` containing the
        latest rendered video frame) and `next_surf` on `self.screen`.
        When `self.transition == 'none'` (the default) or running headlessly, returns False
        immediately so `render_frame()` performs an instant cut with zero overhead.
        """
        if (
            self.transition == "none"
            or self.screen is None
            or not PYGAME_AVAILABLE
            or self.is_night_mode
            or (prev_surf is None and prev_screen_surf is None)
            or next_surf is None
        ):
            return False

        effect = self.transition
        if effect == "random":
            effect = random.choice(("fade", "fade-black", "slide-left", "slide-right", "slide-up", "wipe"))

        prev_s = prev_screen_surf if prev_screen_surf is not None else self._compose_screen_surface(prev_surf)
        next_s = self._compose_screen_surface(next_surf)
        if prev_s is None or next_s is None:
            return False

        sw, sh = prev_s.get_size()
        steps = 12
        step_delay = 0.028  # ~35 FPS, ~0.34s total transition time

        try:
            if effect == "fade":
                overlay = next_s.copy()
                for i in range(1, steps):
                    t = i / steps
                    u = 3 * t * t - 2 * t * t * t
                    self.screen.blit(prev_s, (0, 0))
                    overlay.set_alpha(int(255 * u))
                    self.screen.blit(overlay, (0, 0))
                    pygame.display.flip()
                    time.sleep(step_delay)
            elif effect == "fade-black":
                black_surf = pygame.Surface((sw, sh))
                black_surf.fill((0, 0, 0))
                for i in range(1, steps):
                    t = i / steps
                    if t < 0.5:
                        alpha = int(255 * (t * 2.0))
                        self.screen.blit(prev_s, (0, 0))
                    else:
                        alpha = int(255 * (2.0 - t * 2.0))
                        self.screen.blit(next_s, (0, 0))
                    black_surf.set_alpha(max(0, min(255, alpha)))
                    self.screen.blit(black_surf, (0, 0))
                    pygame.display.flip()
                    time.sleep(step_delay)
            elif effect == "slide-left":
                for i in range(1, steps):
                    t = i / steps
                    u = 3 * t * t - 2 * t * t * t
                    offset = int(sw * u)
                    self.screen.blit(prev_s, (-offset, 0))
                    self.screen.blit(next_s, (sw - offset, 0))
                    pygame.display.flip()
                    time.sleep(step_delay)
            elif effect == "slide-right":
                for i in range(1, steps):
                    t = i / steps
                    u = 3 * t * t - 2 * t * t * t
                    offset = int(sw * u)
                    self.screen.blit(prev_s, (offset, 0))
                    self.screen.blit(next_s, (-sw + offset, 0))
                    pygame.display.flip()
                    time.sleep(step_delay)
            elif effect == "slide-up":
                for i in range(1, steps):
                    t = i / steps
                    u = 3 * t * t - 2 * t * t * t
                    offset = int(sh * u)
                    self.screen.blit(prev_s, (0, -offset))
                    self.screen.blit(next_s, (0, sh - offset))
                    pygame.display.flip()
                    time.sleep(step_delay)
            elif effect == "wipe":
                for i in range(1, steps):
                    t = i / steps
                    u = 3 * t * t - 2 * t * t * t
                    wipe_w = max(1, int(sw * u))
                    self.screen.blit(prev_s, (0, 0))
                    self.screen.blit(next_s, (0, 0), (0, 0, wipe_w, sh))
                    pygame.display.flip()
                    time.sleep(step_delay)
            return True
        except Exception as e:
            logger.debug("Slide transition error (%s): %s", effect, e)
            return False

    def advance_slide(self):
        self.stop_video_playback()
        self._active_char_anim = None
        self._active_wall_card_sprites = []
        self._char_prev_dirty_rects = []
        self.last_slide_switch = time.time()
        if not self.photo_manager:
            return
        prev_surf = self.current_photo_surf
        prev_screen_surf = self._base_screen_surf.copy() if self._base_screen_surf is not None else None
        next_surf, next_vids = self.photo_manager.advance_slide()
        if next_surf:
            self.current_photo_surf = next_surf
            self.current_video_list = next_vids
            wall_anim = (
                self.photo_manager.consume_photo_wall_anim()
                if hasattr(self.photo_manager, "consume_photo_wall_anim")
                else None
            )
            char_anim = (
                self.photo_manager.consume_char_anim()
                if hasattr(self.photo_manager, "consume_char_anim")
                else None
            )
            if wall_anim:
                self._run_photo_wall_fly_in(
                    wall_anim,
                    prev_surf=prev_surf,
                    prev_screen_surf=prev_screen_surf,
                )
            else:
                self._run_slide_transition(prev_surf, next_surf, prev_screen_surf=prev_screen_surf)
            self.full_redraw_needed = True
            self.render_frame()
            self.last_slide_switch = time.time()
            if char_anim and getattr(self.args, "character_anim_enabled", False) and not next_vids:
                self._active_char_anim = char_anim
                self._char_anim_start_ts = time.perf_counter()
            if next_vids:
                self.start_slide_videos(next_vids)

    def previous_slide(self):
        self.stop_video_playback()
        self._active_char_anim = None
        self._active_wall_card_sprites = []
        self._char_prev_dirty_rects = []
        self.last_slide_switch = time.time()
        if not self.photo_manager:
            return
        prev_surf = self.current_photo_surf
        prev_screen_surf = self._base_screen_surf.copy() if self._base_screen_surf is not None else None
        prev_slide_surf, prev_vids = self.photo_manager.previous_slide()
        if prev_slide_surf:
            self.current_photo_surf = prev_slide_surf
            self.current_video_list = prev_vids
            self._run_slide_transition(prev_surf, prev_slide_surf, prev_screen_surf=prev_screen_surf)
            self.full_redraw_needed = True
            self.render_frame()
            self.last_slide_switch = time.time()
            if prev_vids:
                self.start_slide_videos(prev_vids)

    @classmethod
    def _get_local_ip(cls) -> str:
        now = time.monotonic()
        if (now - cls._cached_lan_ip_ts) < cls._LAN_IP_TTL_SEC and cls._cached_lan_ip:
            return cls._cached_lan_ip
        ip = "localhost"
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                ip = s.getsockname()[0]
        except Exception:
            ip = "localhost"
        cls._cached_lan_ip = ip
        cls._cached_lan_ip_ts = now
        return ip

    @staticmethod
    def _rects_intersect(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> bool:
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        return ax < (bx + bw) and (ax + aw) > bx and ay < (by + bh) and (ay + ah) > by

    def _should_show_portal_overlay(self) -> bool:
        if self.is_night_mode:
            return False
        if self.is_paused:
            return True
        if self.photo_manager and self.photo_manager.is_demo_mode:
            return True
        if getattr(self, "_startup_overlay_expired", False):
            return False
        return (time.time() - self.app_start_time) < self.STARTUP_OVERLAY_DURATION_SEC

    @staticmethod
    def _create_qr_surface(qr_url: str, target_size_px: int = 84) -> Any:
        matrix = encode_qr_matrix(qr_url)
        n = len(matrix)
        quiet_zone = 2
        total_modules = n + quiet_zone * 2
        out_size = max(total_modules, target_size_px)
        surf = pygame.Surface((out_size, out_size))
        surf.fill((255, 255, 255))
        for r in range(n):
            for c in range(n):
                if matrix[r][c]:
                    x1 = ((c + quiet_zone) * out_size) // total_modules
                    y1 = ((r + quiet_zone) * out_size) // total_modules
                    x2 = ((c + quiet_zone + 1) * out_size) // total_modules
                    y2 = ((r + quiet_zone + 1) * out_size) // total_modules
                    pygame.draw.rect(surf, (0, 0, 0), (x1, y1, max(1, x2 - x1), max(1, y2 - y1)))
        return surf

    _PAUSE_I18N = {
        "en": ("Slideshow Paused", "Tap screen or press Space / OK to resume"),
        "zh": ("幻灯片已暂停", "轻触屏幕或按空格 / 确认键继续播放"),
        "ja": ("一時停止中", "画面をタップまたはキーを押して再開"),
        "ko": ("일시정지됨", "화면을 탭하거나 키를 눌러 다시 재생"),
        "es": ("Presentación en Pausa", "Toca la pantalla o pulsa Espacio para reanudar"),
        "de": ("Diashow Pausiert", "Bildschirm antippen oder Leertaste zum Fortsetzen"),
    }

    _QR_PILL_I18N = {
        "en": (
            "Demo Showcase Mode",
            "Admin Web Control Portal",
            "Configure at {url}",
            "Fallback IP: {ip_url}  /  Scan QR",
        ),
        "zh": (
            "演示展示模式",
            "网页管理控制后台",
            "设置网址: {url}",
            "备用 IP: {ip_url}  /  扫码管理",
        ),
        "ja": (
            "デモショーケースモード",
            "管理ウェブポータル",
            "設定URL: {url}",
            "予備 IP: {ip_url}  /  QRスキャン",
        ),
        "ko": (
            "데모 쇼케이스 모드",
            "관리자 웹 제어 포털",
            "설정 주소: {url}",
            "대체 IP: {ip_url}  /  QR 스캔",
        ),
        "es": (
            "Modo de Demostración",
            "Portal Web de Control",
            "Configurar en {url}",
            "IP alternativa: {ip_url}  /  Escanear QR",
        ),
        "de": (
            "Demo-Showcase-Modus",
            "Admin-Web-Steuerportal",
            "Konfigurieren unter {url}",
            "Fallback-IP: {ip_url}  /  QR scannen",
        ),
    }

    _LATIN_BOLD_FONT_CANDIDATES = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    )

    _LATIN_REG_FONT_CANDIDATES = (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    )

    _CJK_FONT_CANDIDATES = (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
    )

    _KO_FONT_CANDIDATES = (
        "/usr/share/fonts/truetype/unfonts-core/UnDotumBold.ttf",
        "/usr/share/fonts/truetype/unfonts-core/UnDotum.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    )

    @classmethod
    def _load_script_font(cls, script: str, size: int, bold: bool = True) -> Any:
        pygame.font.init()
        if script == "latin":
            candidates = cls._LATIN_BOLD_FONT_CANDIDATES if bold else cls._LATIN_REG_FONT_CANDIDATES
            for font_path in candidates:
                if os.path.isfile(font_path):
                    try:
                        return pygame.font.Font(font_path, size)
                    except Exception:
                        pass
            return pygame.font.SysFont("dejavusans,freesans,liberationsans,arial,sans-serif", size, bold=bold)

        candidates = cls._KO_FONT_CANDIDATES if script == "ko" else cls._CJK_FONT_CANDIDATES
        for font_path in candidates:
            if os.path.isfile(font_path):
                try:
                    f = pygame.font.Font(font_path, size)
                    if not font_path.lower().endswith("bold.ttf") and not font_path.lower().endswith("bold.ttc"):
                        f.set_bold(bold)
                    return f
                except Exception:
                    pass
        try:
            names = (
                "undotum,notosanscjkkr,notosanscjksc,malgungothic,applesdgothicneo,wenquanyimicrohei"
                if script == "ko"
                else "notosanscjksc,notosanscjktc,notosanscjkjp,wenquanyimicrohei,droidsansfallback,pingfangsc,hiraginosans"
            )
            matched = pygame.font.match_font(names, bold=False)
            if matched:
                f = pygame.font.Font(matched, size)
                f.set_bold(bold)
                return f
        except Exception:
            pass
        return pygame.font.SysFont("dejavusans,freesans,arial,sans-serif", size, bold=bold)

    @staticmethod
    def _classify_char_script(ch: str) -> str:
        cp = ord(ch)
        if cp < 0x1100:
            return "latin"
        if (0xAC00 <= cp <= 0xD7AF) or (0x1100 <= cp <= 0x11FF) or (0x3130 <= cp <= 0x318F):
            return "ko"
        return "cjk"

    @classmethod
    def _render_multilingual_text(
        cls,
        text: str,
        size: int,
        color: Tuple[int, int, int],
        bold: bool = True,
    ) -> Any:
        """
        Renders `text` across all 6 supported languages (`en`, `zh`, `ja`, `ko`, `es`, `de`)
        by splitting into script runs (`latin`, `cjk`, `ko`) so Latin/European characters and
        ASCII symbols (`/`, `OK`, `Space`) always use a full Latin font while CJK/Hangul
        characters use a dedicated CJK/Korean font — preventing missing-glyph boxes when
        switching languages.
        """
        if not text:
            f = cls._load_script_font("latin", size, bold=bold)
            return f.render("", True, color)

        runs: List[Tuple[str, str]] = []
        cur_script = cls._classify_char_script(text[0])
        cur_chars = [text[0]]
        for ch in text[1:]:
            sc = cls._classify_char_script(ch)
            if sc == cur_script:
                cur_chars.append(ch)
            else:
                runs.append((cur_script, "".join(cur_chars)))
                cur_script = sc
                cur_chars = [ch]
        runs.append((cur_script, "".join(cur_chars)))

        if len(runs) == 1:
            f = cls._load_script_font(runs[0][0], size, bold=bold)
            return f.render(runs[0][1], True, color)

        font_cache: Dict[str, Any] = {}
        surfs = []
        for sc, segment in runs:
            if sc not in font_cache:
                font_cache[sc] = cls._load_script_font(sc, size, bold=bold)
            surfs.append(font_cache[sc].render(segment, True, color))

        total_w = max(1, sum(s.get_width() for s in surfs))
        max_h = max(1, max(s.get_height() for s in surfs))
        combined = pygame.Surface((total_w, max_h), pygame.SRCALPHA)
        x = 0
        for s in surfs:
            y = (max_h - s.get_height()) // 2
            combined.blit(s, (x, y))
            x += s.get_width()
        return combined

    def _draw_pause_banner(self, target: Any):
        """
        Draws a prominent, elderly-friendly top-center Pause pill banner with a warm
        amber border and localized title/subtitle when `self.is_paused` is True.
        """
        if not PYGAME_AVAILABLE or not self.is_paused or self.is_night_mode:
            return
        try:
            lang = str(getattr(self.args, "language", "en") or "en").strip().lower()[:2]
            title_txt, sub_txt = self._PAUSE_I18N.get(lang, self._PAUSE_I18N["en"])
            cache_key = ("pause_banner", lang)
            if getattr(self, "_cached_pause_banner_key", None) != cache_key or getattr(self, "_cached_pause_banner", None) is None:
                s_title = self._render_multilingual_text(title_txt, 26, (254, 243, 199), bold=True)
                s_sub = self._render_multilingual_text(sub_txt, 17, (253, 230, 138), bold=True)

                icon_w = 24
                gap = 16
                pad_x = 30
                pad_y = 14
                text_w = max(s_title.get_width(), s_sub.get_width())
                pw = pad_x * 2 + icon_w + gap + text_w
                ph = pad_y * 2 + s_title.get_height() + 4 + s_sub.get_height()

                pill = pygame.Surface((pw, ph), pygame.SRCALPHA)
                pygame.draw.rect(pill, (15, 23, 42, 238), (0, 0, pw, ph), border_radius=ph // 2)
                pygame.draw.rect(pill, (245, 158, 11, 255), (0, 0, pw, ph), width=3, border_radius=ph // 2)

                # Crisp two-bar pause icon on the left
                ix = pad_x
                iy = (ph - 28) // 2
                pygame.draw.rect(pill, (245, 158, 11, 255), (ix, iy, 8, 28), border_radius=3)
                pygame.draw.rect(pill, (245, 158, 11, 255), (ix + 14, iy, 8, 28), border_radius=3)

                tx = pad_x + icon_w + gap
                pill.blit(s_title, (tx, pad_y))
                pill.blit(s_sub, (tx, pad_y + s_title.get_height() + 4))

                self._cached_pause_banner = pill
                self._cached_pause_banner_key = cache_key

            pill_surf = self._cached_pause_banner
            pw, ph = pill_surf.get_size()
            tw_canvas, _ = target.get_size()
            target.blit(pill_surf, ((tw_canvas - pw) // 2, 24))
        except Exception as e:
            logger.debug("Pause banner render skipped: %s", e)

    def _draw_demo_setup_pill(self, target: Any, apply_rotation: int = 0):
        """
        Draws a sleek, non-intrusive bottom-right translucent card containing the
        friendly mDNS URL (`http://photoframe.local:8080`), fallback IP, and a
        ~1x1 inch (`84x84` px) QR code. Shown for the first 60 seconds of app startup
        and at all times while in Demo Showcase Mode, always on top of photos and videos.
        """
        try:
            is_demo = bool(self.photo_manager and self.photo_manager.is_demo_mode)
            ip_str = self._get_local_ip()
            port = int(getattr(self.args, "web_port", 8080) or 8080)
            mdns_host = get_active_mdns_hostname()
            lang = str(getattr(self.args, "language", "en") or "en").strip().lower()[:2]
            if lang not in self._QR_PILL_I18N:
                lang = "en"
            cache_key = (is_demo, ip_str, port, mdns_host, lang)
            if (
                not hasattr(self, "_cached_demo_pill")
                or self._cached_demo_pill is None
                or getattr(self, "_cached_demo_pill_key", None) != cache_key
            ):
                demo_lbl, portal_lbl, cfg_fmt, ip_fmt = self._QR_PILL_I18N[lang]
                line1 = demo_lbl if is_demo else portal_lbl
                line2 = cfg_fmt.format(url=f"http://{mdns_host}:{port}")
                line3 = ip_fmt.format(ip_url=f"http://{ip_str}:{port}")

                s1 = self._render_multilingual_text(line1, 17, (56, 189, 248), bold=True)
                s2 = self._render_multilingual_text(line2, 20, (248, 250, 252), bold=True)
                s3 = self._render_multilingual_text(line3, 16, (148, 163, 184), bold=False)

                text_w = max(s1.get_width(), s2.get_width(), s3.get_width())
                qr_size = 84  # ~1x1 inch QR code
                pad_outer = 14
                gap = 18
                pw = pad_outer + text_w + gap + qr_size + pad_outer
                ph = qr_size + pad_outer * 2

                pill = pygame.Surface((pw, ph), pygame.SRCALPHA)
                pygame.draw.rect(pill, (11, 15, 25, 215), (0, 0, pw, ph), border_radius=18)
                pygame.draw.rect(pill, (255, 255, 255, 115), (0, 0, pw, ph), width=1, border_radius=18)

                tx = pad_outer + 4
                pill.blit(s1, (tx, 14))
                pill.blit(s2, (tx, 41))
                pill.blit(s3, (tx, 71))

                qr_surf = self._create_qr_surface(f"http://{ip_str}:{port}", qr_size)
                qx = pw - pad_outer - qr_size
                qy = pad_outer
                pygame.draw.rect(pill, (255, 255, 255, 255), (qx - 2, qy - 2, qr_size + 4, qr_size + 4), border_radius=6)
                pill.blit(qr_surf, (qx, qy))

                self._cached_demo_pill = pill
                self._cached_demo_pill_key = cache_key
                self._cached_rotated_pill_map = {0: pill}

            rot_map = getattr(self, "_cached_rotated_pill_map", None)
            if not isinstance(rot_map, dict) or rot_map.get(0) is not self._cached_demo_pill:
                rot_map = {0: self._cached_demo_pill}
                self._cached_rotated_pill_map = rot_map

            if apply_rotation not in rot_map:
                rot_map[apply_rotation] = pygame.transform.rotate(self._cached_demo_pill, apply_rotation)
            pill_surf = rot_map[apply_rotation]

            pw, ph = pill_surf.get_size()
            tw_canvas, th_canvas = target.get_size()
            margin = 22
            if apply_rotation == 90:
                pos = (tw_canvas - pw - margin, margin)
            elif apply_rotation == 180:
                pos = (margin, margin)
            elif apply_rotation == 270:
                pos = (margin, th_canvas - ph - margin)
            else:
                pos = (tw_canvas - pw - margin, th_canvas - ph - margin)
            target.blit(pill_surf, pos)

            # Record screen-space bounding box of the pill so live video frames only
            # redraw the pill when the video tile actually overlaps it.
            base_pw, base_ph = self._cached_demo_pill.get_size()
            sw_scr, sh_scr = self.screen.get_size() if self.screen is not None else (self.screen_w, self.screen_h)
            if self.rotation == 90:
                self._last_pill_screen_rect = (sw_scr - base_ph - margin, margin, base_ph, base_pw)
            elif self.rotation == 180:
                self._last_pill_screen_rect = (margin, margin, base_pw, base_ph)
            elif self.rotation == 270:
                self._last_pill_screen_rect = (margin, sh_scr - base_pw - margin, base_ph, base_pw)
            else:
                self._last_pill_screen_rect = (sw_scr - base_pw - margin, sh_scr - base_ph - margin, base_pw, base_ph)
        except Exception as e:
            logger.debug("Demo pill render skipped: %s", e)

    def _draw_splash_surface(self, target: Any):
        """
        Draws the startup splash screen (`#0B1220` background, centered `splash_logo.png`,
        and `v<version>` subtitle directly beneath the logo).
        """
        target.fill((11, 18, 32))
        if not PYGAME_AVAILABLE:
            return
        try:
            tw, th = target.get_size()
            cx, cy = tw // 2, th // 2
            from . import _load_version_info
            ver_str, _ = _load_version_info()
            ver_line = f"v{ver_str}"

            logo_surf = getattr(self, "_cached_splash_logo", None)
            if logo_surf is None:
                logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "splash_logo.png")
                if os.path.exists(logo_path):
                    logo_surf = pygame.image.load(logo_path).convert_alpha()
                    self._cached_splash_logo = logo_surf

            pygame.font.init()
            ver_font = pygame.font.SysFont("dejavusans,arial,sans-serif", 22, bold=True)
            ver_surf = ver_font.render(ver_line, True, (148, 163, 184))

            if logo_surf is not None:
                lw, lh = logo_surf.get_size()
                lx = cx - lw // 2
                ly = cy - lh // 2 - 14
                target.blit(logo_surf, (lx, ly))
                target.blit(ver_surf, (cx - ver_surf.get_width() // 2, ly + lh + 10))
            else:
                title_font = pygame.font.SysFont("dejavusans,arial,sans-serif", 36, bold=True)
                title_surf = title_font.render("Photo Frame", True, (248, 250, 252))
                target.blit(title_surf, (cx - title_surf.get_width() // 2, cy - 28))
                target.blit(ver_surf, (cx - ver_surf.get_width() // 2, cy + 18))
        except Exception as e:
            logger.debug("Splash screen render skipped: %s", e)

    def render_frame(self):
        if self.screen is None:
            self.full_redraw_needed = False
            return
        if not self._startup_overlay_expired and (time.time() - self.app_start_time) >= self.STARTUP_OVERLAY_DURATION_SEC:
            self._startup_overlay_expired = True
            if not (self.photo_manager and self.photo_manager.is_demo_mode):
                self.full_redraw_needed = True

        show_overlay = self._should_show_portal_overlay()
        if show_overlay:
            lang = str(getattr(self.args, "language", "en") or "en").strip().lower()[:2]
            if lang not in self._QR_PILL_I18N:
                lang = "en"
            expected_pill_key = (
                bool(self.photo_manager and self.photo_manager.is_demo_mode),
                self._get_local_ip(),
                int(getattr(self.args, "web_port", 8080) or 8080),
                get_active_mdns_hostname(),
                lang,
            )
            if getattr(self, "_cached_demo_pill_key", None) != expected_pill_key:
                self.full_redraw_needed = True

        if self.full_redraw_needed:
            target = self.canvas if self.canvas else self.screen
            if self.is_night_mode:
                target.fill((0, 0, 0))
            elif self.current_photo_surf:
                target.blit(self.current_photo_surf, (0, 0))
                # Keep the currently playing video frame in place during a full redraw
                # (e.g. overlay timeout) instead of flashing the static poster for a frame.
                if self._video_playing and self._last_video_frame_bytes and self._last_video_canvas_rect:
                    try:
                        tile = self._compose_video_tile_surface(self._last_video_frame_bytes)
                        if tile is not None:
                            if self.rotation != 0:
                                tile = pygame.transform.rotate(tile, -self.rotation)
                            target.blit(tile, self._last_video_canvas_rect[:2])
                    except Exception:
                        pass
                if show_overlay:
                    self._draw_demo_setup_pill(target)
                else:
                    self._last_pill_screen_rect = None
                if self.is_paused:
                    self._draw_pause_banner(target)
            else:
                self._draw_splash_surface(target)
                if self.is_paused and show_overlay:
                    self._draw_demo_setup_pill(target)
                    self._draw_pause_banner(target)
                else:
                    self._last_pill_screen_rect = None

            if self.rotation != 0 and self.canvas:
                rotated = pygame.transform.rotate(self.canvas, self.rotation)
                self.screen.blit(rotated, (0, 0))

            try:
                self._base_screen_surf = self.screen.copy()
            except Exception:
                self._base_screen_surf = None

            pygame.display.flip()
            if self._base_screen_surf is not None:
                try:
                    self.screen.blit(self._base_screen_surf, (0, 0))
                except Exception:
                    pass
            self.full_redraw_needed = False
            return

        # Fast-path sub-rectangle live video frame blit:
        # Copies ONLY the active video tile `(sx, sy, sw, sh)` to `self.screen` (saving
        # up to 85% RAM copy bandwidth on Raspberry Pi 3 vs. full-screen 1920x1080 blits)
        # and uses dirty-rect `pygame.display.update(tile_rect)` on software surfaces.
        if self._video_playing and not self.is_night_mode and self._latest_video_frame is not None:
            latest = self._latest_video_frame
            self._latest_video_frame = None
            sx, sy, sw, sh = self._video_screen_rect
            if not isinstance(latest, tuple) or len(latest) != 2 or sw <= 0 or sh <= 0:
                return
            frame_gen, frame_bytes = latest
            # Drop frames from a previous clip (race between reader thread and stop/start)
            # or any buffer that doesn't match this tile's screen or capped decode dimensions.
            if frame_gen != self._video_gen:
                return
            try:
                vid_surf = self._frame_bytes_to_surface(frame_bytes, sw, sh)
                if vid_surf is None:
                    return
                self._last_video_frame_bytes = frame_bytes
                tile_rect = (sx, sy, sw, sh)
                overlay_overlaps = show_overlay and (
                    self._last_pill_screen_rect is None
                    or self._rects_intersect(tile_rect, self._last_pill_screen_rect)
                )
                if self._base_screen_surf is not None:
                    self._base_screen_surf.blit(vid_surf, (sx, sy))
                    for stamp_surf, stamp_pos in self._video_corner_stamps:
                        self._base_screen_surf.blit(stamp_surf, stamp_pos)
                    if overlay_overlaps:
                        self._draw_demo_setup_pill(self._base_screen_surf, apply_rotation=self.rotation)
                    self.screen.blit(self._base_screen_surf, (sx, sy), tile_rect)
                else:
                    self.screen.blit(vid_surf, (sx, sy))
                    if overlay_overlaps:
                        self._draw_demo_setup_pill(self.screen, apply_rotation=self.rotation)

                if self.screen.get_flags() & pygame.DOUBLEBUF:
                    pygame.display.flip()
                else:
                    pygame.display.update(tile_rect)
            except Exception as e:
                logger.debug("Video frame blit error: %s", e)
            return

        if (
            getattr(self, "_active_char_anim", None) is not None
            and not self.is_night_mode
            and not self.is_paused
            and not self._video_playing
        ):
            self._render_char_overlay_tick(show_overlay)

    def _start_wifi_keepalive_daemon(self):
        """
        Keeps USB Wi-Fi dongles (e.g. Ralink RT5370 / Realtek) and router ARP tables
        awake 24/7 (including during 8-hour Night Mode sleep) by disabling wlan0
        power_save and sending a 1-packet gateway heartbeat every 45 seconds.
        """
        def _get_default_gateway() -> str:
            try:
                with open("/proc/net/route", "r", encoding="utf-8") as f:
                    for line in f.readlines()[1:]:
                        parts = line.strip().split()
                        if len(parts) >= 3 and parts[1] == "00000000":
                            gw_hex = parts[2]
                            octets = [str(int(gw_hex[i:i + 2], 16)) for i in (6, 4, 2, 0)]
                            return ".".join(octets)
            except Exception:
                pass
            return "8.8.8.8"

        def _keepalive_worker():
            if sys.platform.startswith("linux"):
                for iw_bin in ("/usr/sbin/iw", "/sbin/iw", "iw"):
                    if shutil.which(iw_bin):
                        try:
                            subprocess.run(
                                [iw_bin, "dev", "wlan0", "set", "power_save", "off"],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                timeout=3,
                            )
                        except Exception:
                            pass
                        break
            logger.info("📡 USB Wi-Fi keepalive watchdog active (45s heartbeat, power_save=off).")
            while self.is_running:
                gw = _get_default_gateway()
                try:
                    subprocess.run(
                        ["ping", "-c", "1", "-W", "2", gw],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=4,
                    )
                except Exception:
                    pass
                for _ in range(45):
                    if not self.is_running:
                        break
                    time.sleep(1.0)

        threading.Thread(target=_keepalive_worker, name="WiFiKeepAliveThread", daemon=True).start()

    def get_status_snapshot(self, include_heatmap: bool = True) -> Dict[str, Any]:
        items_count = 0
        videos_count = 0
        is_demo = True
        recent_status: Dict[str, Any] = {
            "recent_mode_active": False,
            "recent_mode_remaining_sec": 0,
            "recent_mode_count": 0,
            "recent_mode_refreshing": False,
        }
        if self.photo_manager:
            is_demo = self.photo_manager.is_demo_mode
            if hasattr(self.photo_manager, "get_recent_mode_status"):
                recent_status = self.photo_manager.get_recent_mode_status()
            with self.photo_manager._sources_lock:
                items_count = len(self.photo_manager.photo_sources)
                videos_count = len(self.photo_manager.video_bases)
        timeline_heatmap = (
            self.photo_manager.get_timeline_heatmap()
            if include_heatmap and self.photo_manager and hasattr(self.photo_manager, "get_timeline_heatmap")
            else {}
        )
        from . import _load_version_info
        ver_str, build_num = _load_version_info()
        wf_status = self.web_frame.get_status_dict() if hasattr(self, "web_frame") and self.web_frame else {
            "web_frame_enabled": False,
            "web_frame_running": False,
            "web_frame_port": DEFAULT_WEB_FRAME_PORT,
            "web_frame_profile": "auto",
            "web_frame_clients": 0,
        }
        return {
            "is_night_mode": self.is_night_mode,
            "night_mode_enabled": self.night_mode_enabled,
            "is_paused": self.is_paused,
            "video_playing": self._video_playing,
            "is_demo_mode": is_demo,
            "album_title": str(getattr(self.photo_manager, "album_title", "") or "") if self.photo_manager else "",
            "album_titles": dict(getattr(self.photo_manager, "album_titles", {}) or {}) if self.photo_manager else {},
            "active_albums": list(getattr(self.photo_manager, "gphotos_urls", []) or []) if self.photo_manager else [],
            "album_count": len(getattr(self.photo_manager, "gphotos_urls", []) or []) if self.photo_manager else 0,
            "photo_count": items_count,
            "media_count": items_count,
            "video_count": videos_count,
            "landscape_mode": self.args.landscape_mode,
            "character_anim_enabled": bool(getattr(self.args, "character_anim_enabled", False)),
            "character_anim_styles": normalize_character_anim_styles(getattr(self.args, "character_anim_styles", None)),
            "transition": self.transition,
            "slide_duration": self.slide_duration,
            "video_audio": bool(self.video_audio),
            "video_volume": int(self.video_volume),
            "night_start": self.args.night_start,
            "night_end": self.args.night_end,
            "timezone": str(getattr(self.args, "timezone", "auto") or "auto"),
            "effective_timezone": str(getattr(self, "_effective_timezone", "") or self._detect_system_timezone()),
            "detected_timezone": str(getattr(self, "_detected_ip_timezone", "") or ""),
            "canvas_w": self.canvas_w,
            "canvas_h": self.canvas_h,
            "rotation": self.rotation,
            "profile": self.hw_profile.get("name", "Auto"),
            "app_version": ver_str,
            "app_version_code": build_num,
            "app_sha256": getattr(self, "_git_commit_sha", ""),
            "update_status": getattr(self, "_last_update_status", "Ready"),
            "update_url": "origin/main (git pull --ff-only)",
            "mdns_hostname": get_active_mdns_hostname(),
            "lan_ip": self._get_local_ip(),
            "web_port": int(getattr(self.args, "web_port", 8080) or 8080),
            "edition": "gphotos",
            "platform": "linux",
            "timeline_heatmap": timeline_heatmap,
            **recent_status,
            **wf_status,
        }

    def get_current_settings_dict(self) -> Dict[str, Any]:
        wf_status = self.web_frame.get_status_dict() if hasattr(self, "web_frame") and self.web_frame else {}
        albums_list = list(getattr(self.args, "albums", []) or [])
        if not albums_list and getattr(self.args, "album", ""):
            albums_list = PhotoManager.normalize_gphotos_albums(self.args.album)
        return {
            "album": self.args.album,
            "albums": albums_list,
            "album_title": str(getattr(self.photo_manager, "album_title", "") or "") if self.photo_manager else "",
            "album_titles": dict(getattr(self.photo_manager, "album_titles", {}) or {}) if self.photo_manager else {},
            "saved_albums": self.config_store.get_album_history(),
            "device_name": getattr(self.args, "device_name", ""),
            "language": getattr(self.args, "language", "en"),
            "landscape_mode": self.args.landscape_mode,
            "character_anim_enabled": bool(getattr(self.args, "character_anim_enabled", False)),
            "character_anim_styles": normalize_character_anim_styles(getattr(self.args, "character_anim_styles", None)),
            "transition": self.transition,
            "duration": self.slide_duration,
            "videos": self.args.videos,
            "max_video_seconds": self.max_video_seconds,
            "video_audio": bool(self.video_audio),
            "video_volume": int(self.video_volume),
            "fit": self.args.fit,
            "rotate": self.rotation,
            "refresh_hours": self.args.refresh_hours,
            "shuffle": bool(self.args.shuffle),
            "night_mode_enabled": self.night_mode_enabled,
            "night_start": self.args.night_start,
            "night_end": self.args.night_end,
            "timezone": str(getattr(self.args, "timezone", "auto") or "auto"),
            "effective_timezone": str(getattr(self, "_effective_timezone", "") or self._detect_system_timezone()),
            "detected_timezone": str(getattr(self, "_detected_ip_timezone", "") or ""),
            "web_frame_enabled": bool(wf_status.get("web_frame_enabled", getattr(self.args, "web_frame_enabled", False))),
            "web_frame_port": int(wf_status.get("web_frame_port", getattr(self.args, "web_frame_port", DEFAULT_WEB_FRAME_PORT))),
            "web_frame_profile": str(wf_status.get("web_frame_profile", getattr(self.args, "web_frame_profile", "auto"))),
            "weather_city": str(getattr(self.args, "weather_city", "") or ""),
            "weather_unit": normalize_weather_unit(getattr(self.args, "weather_unit", "auto")),
            "web_frame_overlay_scale": normalize_overlay_scale(getattr(self.args, "web_frame_overlay_scale", "medium")),
            "vpn_only_admin": bool(getattr(self.args, "vpn_only_admin", False)),
        }

    def get_ram_log_tail(self, max_lines: int = 35) -> str:
        log_path = getattr(self.args, "log_file", DEFAULT_RAM_LOG)
        if not log_path or log_path == "none" or not os.path.exists(log_path):
            return "(RAM log file not available)"
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
                return "".join(lines[-max_lines:]).strip()
        except Exception as e:
            return f"Error reading RAM log: {e}"

    def update_and_persist_settings(self, data: Dict[str, Any]) -> str:
        clean: Dict[str, Any] = {}
        if "albums" in data:
            raw_albums = data.get("albums")
            norm_albums = PhotoManager.normalize_gphotos_albums(raw_albums if isinstance(raw_albums, (list, tuple, str)) else [])
            clean["albums"] = norm_albums
            clean["album"] = norm_albums[0] if norm_albums else "demo"
        elif "album" in data:
            raw_album = str(data["album"]).strip()
            norm_albums = PhotoManager.normalize_gphotos_albums(raw_album)
            clean["albums"] = norm_albums
            clean["album"] = norm_albums[0] if norm_albums else "demo"
        if "device_name" in data:
            raw_dev = str(data["device_name"]).strip()
            clean["device_name"] = normalize_mdns_base_name(raw_dev) if raw_dev else ""
        if "language" in data and str(data["language"]) in ("en", "zh", "ja", "ko", "es", "de"):
            clean["language"] = str(data["language"])
        if "landscape_mode" in data and str(data["landscape_mode"]) in (
            "collage", "photo-wall", "stack", "triple", "bento", "trio", "classic-5",
            "mosaic-7", "sidebar-9", "mondrian-8", "grid-3-2-3", "single"
        ):
            clean["landscape_mode"] = str(data["landscape_mode"])
        if "character_anim_enabled" in data:
            clean["character_anim_enabled"] = bool(data["character_anim_enabled"])
        if "character_anim_styles" in data:
            clean["character_anim_styles"] = normalize_character_anim_styles(data.get("character_anim_styles"))
        if "transition" in data and str(data["transition"]) in self.VALID_TRANSITIONS:
            clean["transition"] = str(data["transition"])
        if "duration" in data:
            try:
                clean["duration"] = max(3.0, min(3600.0, float(data["duration"])))
            except Exception:
                pass
        if "videos" in data and str(data["videos"]) in ("play", "skip", "still"):
            clean["videos"] = str(data["videos"])
        if "max_video_seconds" in data:
            try:
                clean["max_video_seconds"] = max(3.0, min(300.0, float(data["max_video_seconds"])))
            except Exception:
                pass
        if "video_audio" in data:
            clean["video_audio"] = bool(data["video_audio"])
        if "video_volume" in data:
            try:
                clean["video_volume"] = max(0, min(100, int(round(float(data["video_volume"])))))
            except Exception:
                pass
        if "fit" in data and str(data["fit"]) in ("contain-blur", "contain", "cover"):
            clean["fit"] = str(data["fit"])
        if "rotate" in data:
            try:
                rot = int(data["rotate"]) % 360
                if rot in (0, 90, 180, 270):
                    clean["rotate"] = rot
            except Exception:
                pass
        if "refresh_hours" in data:
            try:
                clean["refresh_hours"] = max(0.0, min(168.0, float(data["refresh_hours"])))
            except Exception:
                pass
        if "shuffle" in data:
            clean["shuffle"] = bool(data["shuffle"])
        if "night_mode_enabled" in data:
            clean["night_mode_enabled"] = bool(data["night_mode_enabled"])
        if "night_start" in data and str(data["night_start"]).strip():
            clean["night_start"] = str(data["night_start"]).strip()
        if "night_end" in data and str(data["night_end"]).strip():
            clean["night_end"] = str(data["night_end"]).strip()
        if "timezone" in data:
            raw_tz = str(data["timezone"] or "").strip()
            if raw_tz.lower() in ("auto", ""):
                clean["timezone"] = "auto"
                clean["timezone_override"] = False
            elif self._is_valid_timezone(raw_tz):
                clean["timezone"] = raw_tz
                clean["timezone_override"] = True
        if "web_frame_enabled" in data:
            clean["web_frame_enabled"] = bool(data["web_frame_enabled"])
        if "web_frame_profile" in data:
            clean["web_frame_profile"] = normalize_web_frame_profile(str(data["web_frame_profile"]))
        if "web_frame_port" in data:
            try:
                wfp = int(data["web_frame_port"])
                if wfp == 0 or (1024 <= wfp <= 65535):
                    clean["web_frame_port"] = wfp
            except Exception:
                pass
        if "weather_city" in data:
            clean["weather_city"] = str(data["weather_city"] or "").strip()[:80]
        if "weather_unit" in data:
            clean["weather_unit"] = normalize_weather_unit(str(data["weather_unit"]))
        if "web_frame_overlay_scale" in data:
            clean["web_frame_overlay_scale"] = normalize_overlay_scale(str(data["web_frame_overlay_scale"]))
        if "vpn_only_admin" in data:
            clean["vpn_only_admin"] = bool(data["vpn_only_admin"])

        self.config_store.save_settings(clean)
        if hasattr(self, "web_frame") and self.web_frame and (
            "web_frame_enabled" in clean or "web_frame_profile" in clean or "web_frame_port" in clean
        ):
            self.web_frame.set_enabled(
                enabled=clean.get("web_frame_enabled", self.web_frame.enabled),
                profile=clean.get("web_frame_profile", self.web_frame.profile),
                port=clean.get("web_frame_port", self.web_frame.port),
                persist=False,
            )
        self._web_action_queue.append(("apply_settings", clean))
        return "Settings saved and applied live!"

    def _on_album_connected(self, album_url: str, title: str = "", pwd: str = "") -> None:
        if not album_url or str(album_url).strip().lower() in ("demo", "none", "default"):
            return
        try:
            self.config_store.record_connected_album(
                album_url=album_url,
                name=title or "",
                pwd=pwd or "",
                edition="gphotos",
            )
        except Exception as e:
            logger.debug("Failed to record connected album: %s", e)

    def queue_web_action(self, action: str, album_arg: str = "") -> str:
        if action == "delete_saved_album":
            removed = self.config_store.remove_album_history_entry(album_arg)
            return "Removed saved album from encrypted history." if removed else "Saved album not found."
        if action.startswith("web_frame_"):
            if hasattr(self, "web_frame") and self.web_frame:
                wf_msg = self.web_frame.handle_action(action)
                if wf_msg is not None:
                    return wf_msg
            return "Web Photo Frame controller unavailable."

        valid = {
            "wake": "Screen woken from Night Mode.",
            "sleep": "Screen placed into Night Mode sleep.",
            "toggle_night": "Toggled Night Mode state.",
            "next": "Advancing to next slide...",
            "prev": "Returning to previous slide...",
            "pause_toggle": "Toggled slide pause.",
            "pause": "Slideshow paused.",
            "resume": "Slideshow resumed.",
            "resync": "Syncing Google Photos album now...",
            "demo": "Switched to built-in Demo Showcase Pack!",
            "test_videos": "Queued video tile test sequence.",
            "recent_5": "Checking latest photos and streaming recent photos for 5 minutes...",
            "recent_10": "Checking latest photos and streaming recent photos for 10 minutes...",
            "recent_stop": "Stopped recent photos stream; resuming full album.",
            "check_update": "Checking GitHub for updates in background...",
            "exit_app": "Closing Photo Frame...",
        }
        if action not in valid:
            return f"Unknown action: {action}"
        if action == "check_update":
            self.check_for_git_update_async(manual=True)
            return valid[action]
        if action == "resync" and album_arg:
            norm_albums = PhotoManager.normalize_gphotos_albums(album_arg)
            self.config_store.save_settings({
                "albums": norm_albums,
                "album": norm_albums[0] if norm_albums else "demo",
            })
        elif action == "demo":
            self.config_store.save_settings({"albums": [], "album": "demo"})
        self._web_action_queue.append((action, album_arg if action == "resync" else None))
        return valid[action]

    def _process_web_actions(self):
        while self._web_action_queue:
            action, payload = self._web_action_queue.popleft()
            logger.info("🌐 Executing web control action: %s", action)
            if action == "wake":
                self.is_night_mode = False
                self.last_slide_switch = time.time()
                self.full_redraw_needed = True
                if self.current_video_list:
                    self.start_slide_videos(self.current_video_list)
            elif action == "sleep":
                self.is_night_mode = True
                self.stop_video_playback()
                self.full_redraw_needed = True
            elif action == "toggle_night":
                self.is_night_mode = not self.is_night_mode
                self.last_slide_switch = time.time()
                self.full_redraw_needed = True
                if self.is_night_mode:
                    self.stop_video_playback()
                elif self.current_video_list:
                    self.start_slide_videos(self.current_video_list)
            elif action == "next":
                self.is_night_mode = False
                self.advance_slide()
            elif action == "prev":
                self.is_night_mode = False
                self.previous_slide()
            elif action in ("pause_toggle", "pause", "resume"):
                if action == "pause":
                    self.is_paused = True
                elif action == "resume":
                    self.is_paused = False
                else:
                    self.is_paused = not self.is_paused
                if self.is_paused:
                    self._stop_video_audio_proc()
                if not self.is_paused:
                    self._startup_overlay_expired = True
                self.last_slide_switch = time.time()
                self.full_redraw_needed = True
            elif action == "demo":
                self.is_night_mode = False
                self.args.albums = []
                self.args.album = "demo"
                if self.photo_manager:
                    threading.Thread(
                        target=self.photo_manager.switch_album,
                        args=("demo", lambda: self._web_action_queue.append(("next", None))),
                        kwargs={"new_albums": []},
                        name="WebDemoModeSwitch",
                        daemon=True,
                    ).start()
            elif action == "resync":
                if self.photo_manager:
                    if payload:
                        target_albums = PhotoManager.normalize_gphotos_albums(str(payload).strip())
                        self.args.albums = target_albums
                        self.args.album = target_albums[0] if target_albums else "demo"
                    else:
                        target_albums = list(getattr(self.args, "albums", []) or []) or PhotoManager.normalize_gphotos_albums(self.args.album)
                    threading.Thread(
                        target=self.photo_manager.switch_album,
                        args=(self.args.album, lambda: self._web_action_queue.append(("next", None))),
                        kwargs={"new_albums": target_albums},
                        name="WebManualAlbumSync",
                        daemon=True,
                    ).start()
            elif action == "test_videos":
                self.is_night_mode = False
                if self.photo_manager:
                    self.photo_manager.queue_video_positions_test()
                    self.advance_slide()
            elif action in ("recent_5", "recent_10"):
                duration_sec = 300.0 if action == "recent_5" else 600.0
                self.is_night_mode = False
                self.is_paused = False
                self._startup_overlay_expired = True
                self.full_redraw_needed = True
                if self.photo_manager and hasattr(self.photo_manager, "activate_recent_mode"):
                    self.photo_manager.activate_recent_mode(
                        duration_sec,
                        on_ready_callback=lambda: self._web_action_queue.append(("recent_ready", None)),
                    )
            elif action == "recent_ready":
                self.is_night_mode = False
                self.advance_slide()
                if hasattr(self, "web_frame") and self.web_frame and hasattr(self.web_frame, "notify_source_pool_changed"):
                    self.web_frame.notify_source_pool_changed(reset_to_start=True)
            elif action == "recent_stop":
                if self.photo_manager and hasattr(self.photo_manager, "stop_recent_mode"):
                    self.photo_manager.stop_recent_mode()
                if not self.is_night_mode:
                    self.advance_slide()
                if hasattr(self, "web_frame") and self.web_frame and hasattr(self.web_frame, "notify_source_pool_changed"):
                    self.web_frame.notify_source_pool_changed(reset_to_start=False)
            elif action == "apply_settings" and isinstance(payload, dict):
                old_albums = list(
                    getattr(self.args, "albums", None)
                    or PhotoManager.normalize_gphotos_albums(getattr(self.args, "album", ""))
                )
                old_mode = getattr(self.args, "landscape_mode", "collage")
                old_fit = getattr(self.args, "fit", "contain-blur")
                old_lang = str(getattr(self.args, "language", "en") or "en").strip().lower()
                old_char_en = bool(getattr(self.args, "character_anim_enabled", False))
                old_char_styles = normalize_character_anim_styles(getattr(self.args, "character_anim_styles", None))
                for k, v in payload.items():
                    setattr(self.args, k, v)
                self.args.character_anim_enabled = bool(getattr(self.args, "character_anim_enabled", False))
                self.args.character_anim_styles = normalize_character_anim_styles(
                    getattr(self.args, "character_anim_styles", None)
                )
                if "albums" in payload:
                    self.args.albums = PhotoManager.normalize_gphotos_albums(payload["albums"])
                    self.args.album = self.args.albums[0] if self.args.albums else "demo"
                elif "album" in payload:
                    self.args.albums = PhotoManager.normalize_gphotos_albums(payload["album"])
                    self.args.album = self.args.albums[0] if self.args.albums else "demo"
                if "device_name" in payload:
                    set_mdns_base_name(getattr(self.args, "device_name", "") or "photoframe")
                    self._cached_demo_pill = None
                    self.full_redraw_needed = True
                if "language" in payload:
                    self._cached_pause_banner = None
                    self._cached_demo_pill = None
                    self.full_redraw_needed = True
                raw_trans = str(getattr(self.args, "transition", "none") or "none").strip().lower()
                self.transition = raw_trans if raw_trans in self.VALID_TRANSITIONS else "none"
                self.slide_duration = float(self.args.duration)
                self.max_video_seconds = float(self.args.max_video_seconds)
                self.video_audio = bool(getattr(self.args, "video_audio", False))
                self.video_volume = max(0, min(100, int(getattr(self.args, "video_volume", 30))))
                if not self.video_audio or self.video_volume <= 0:
                    self._stop_video_audio_proc()
                if "timezone" in payload and payload["timezone"]:
                    tz_val = str(payload["timezone"]).strip()
                    if tz_val.lower() == "auto":
                        if getattr(self, "_detected_ip_timezone", "") and self._is_valid_timezone(self._detected_ip_timezone):
                            self._apply_timezone(self._detected_ip_timezone)
                        else:
                            self._resolve_ip_timezone_async()
                    else:
                        self._apply_timezone(tz_val)
                    self._last_schedule_check_minute = -1
                if "night_mode_enabled" in payload:
                    self.night_mode_enabled = bool(payload["night_mode_enabled"])
                self.night_start_time = self._parse_time_str(self.args.night_start, 22, 0)
                self.night_end_time = self._parse_time_str(self.args.night_end, 6, 0)
                in_sched_now = self.is_within_night_schedule()
                self._last_scheduled_state = in_sched_now
                if (not self.night_mode_enabled or not in_sched_now) and self.is_night_mode:
                    self.is_night_mode = False
                    self.last_slide_switch = time.time()
                    self.full_redraw_needed = True
                if (not self.night_mode_enabled or not in_sched_now) and hasattr(self, "web_frame") and self.web_frame is not None:
                    if getattr(self.web_frame, "night_mode_override", None) is True:
                        self.web_frame.night_mode_override = None

                new_rot = int(getattr(self.args, "rotate", 0)) % 360
                if new_rot not in (0, 90, 180, 270):
                    new_rot = 0
                rotation_changed = (new_rot != self.rotation)
                if rotation_changed:
                    self.stop_video_playback()
                    self.rotation = new_rot
                    self.canvas_w = self.screen_h if self.rotation in (90, 270) else self.screen_w
                    self.canvas_h = self.screen_w if self.rotation in (90, 270) else self.screen_h
                    if self.screen is not None and PYGAME_AVAILABLE:
                        self.canvas = self.screen if self.rotation == 0 else pygame.Surface((self.canvas_w, self.canvas_h))
                    self._cached_demo_pill = None
                    if self.photo_manager:
                        self.photo_manager.target_w = self.canvas_w
                        self.photo_manager.target_h = self.canvas_h
                        self.photo_manager._slide_history.clear()
                    logger.info(
                        "🌐 Screen rotation updated live to %d° (Canvas: %dx%d)",
                        self.rotation, self.canvas_w, self.canvas_h
                    )

                new_lang = str(getattr(self.args, "language", "en") or "en").strip().lower() or "en"
                lang_changed = new_lang != old_lang
                char_changed = (
                    bool(getattr(self.args, "character_anim_enabled", False)) != old_char_en
                    or list(getattr(self.args, "character_anim_styles", []) or []) != old_char_styles
                )
                layout_or_fit_changed = (
                    rotation_changed
                    or getattr(self.args, "landscape_mode", "collage") != old_mode
                    or getattr(self.args, "fit", "contain-blur") != old_fit
                    or (lang_changed and getattr(self.args, "landscape_mode", "collage") == "photo-wall")
                    or (char_changed and getattr(self.args, "landscape_mode", "collage") != "single")
                )

                if self.photo_manager:
                    self.photo_manager.landscape_mode = self.args.landscape_mode
                    self.photo_manager.character_anim_enabled = bool(getattr(self.args, "character_anim_enabled", False))
                    self.photo_manager.character_anim_styles = normalize_character_anim_styles(
                        getattr(self.args, "character_anim_styles", None)
                    )
                    self.photo_manager.video_mode = self.args.videos
                    self.photo_manager.max_video_seconds = self.max_video_seconds
                    self.photo_manager.photo_fit = self.args.fit
                    self.photo_manager.shuffle = bool(self.args.shuffle)
                    self.photo_manager.language = new_lang
                    self.photo_manager._resync_interval = float(self.args.refresh_hours) * 3600.0
                    new_albums = list(getattr(self.args, "albums", []) or [])
                    if new_albums != old_albums:
                        logger.info("🌐 Album source changed via Web Portal -> switching slide deck...")
                        threading.Thread(
                            target=self.photo_manager.switch_album,
                            args=(new_albums[0] if new_albums else "demo", lambda: self._web_action_queue.append(("next", None))),
                            kwargs={"new_albums": new_albums},
                            name="WebAlbumChangeSync",
                            daemon=True,
                        ).start()
                    else:
                        if layout_or_fit_changed or lang_changed or char_changed or "videos" in payload or "shuffle" in payload:
                            with self.photo_manager._prefetch_lock:
                                self.photo_manager.prefetched_surface = None
                                self.photo_manager.prefetched_video_list = []
                                if hasattr(self.photo_manager, "prefetched_photo_wall_anim"):
                                    self.photo_manager.prefetched_photo_wall_anim = None
                                if hasattr(self.photo_manager, "prefetched_char_anim"):
                                    self.photo_manager.prefetched_char_anim = None
                        if char_changed and not getattr(self.args, "character_anim_enabled", False):
                            self._active_char_anim = None
                            self._active_wall_card_sprites = []
                            self._char_prev_dirty_rects = []
                            self.full_redraw_needed = True
                        if layout_or_fit_changed:
                            self.advance_slide()
                        else:
                            self.photo_manager.trigger_prefetch_next()
            elif action == "exit_app":
                logger.warning("🌐 Exit requested via Web Portal — closing Photo Frame...")

                def _deferred_exit():
                    time.sleep(0.5)
                    self.is_running = False
                    if os.environ.get("INVOCATION_ID") and not os.environ.get("GITHUB_ACTIONS"):
                        try:
                            subprocess.Popen(
                                ["sudo", "-n", "systemctl", "stop", "slideshow.service"],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                start_new_session=True,
                            )
                        except Exception:
                            pass

                threading.Thread(target=_deferred_exit, name="WebExitPhotoFrame", daemon=True).start()

    def run(self):
        self.init_display()
        self.is_night_mode = False
        self._last_scheduled_state = self.is_within_night_schedule()
        self.full_redraw_needed = True
        self.render_frame()
        splash_shown_at = time.time()
        self._resolve_ip_timezone_async()
        self._start_wifi_keepalive_daemon()
        self._start_auto_update_daemon()
        if getattr(self.args, "web_port", 8080) > 0:
            start_web_config_server(self, self.config_store, port=int(self.args.web_port))
        if hasattr(self, "web_frame") and self.web_frame and self.web_frame.enabled and self.web_frame.port > 0:
            self.web_frame.start_dedicated_server()

        self.photo_manager = PhotoManager(
            target_w=self.canvas_w,
            target_h=self.canvas_h,
            album_url=self.args.album,
            album_urls=getattr(self.args, "albums", None),
            local_dir=self.args.local_dir,
            shuffle=self.args.shuffle,
            photo_fit=self.args.fit,
            landscape_mode=self.args.landscape_mode,
            video_mode=self.args.videos,
            max_video_seconds=self.args.max_video_seconds,
            resync_hours=self.args.refresh_hours,
            cache_file=self.args.cache_file,
            hw_profile=self.hw_profile,
            on_album_connected=self._on_album_connected,
            language=getattr(self.args, "language", "en"),
            character_anim_enabled=bool(getattr(self.args, "character_anim_enabled", False)),
            character_anim_styles=getattr(self.args, "character_anim_styles", None),
        )
        initial_surf, initial_videos = self.photo_manager.get_initial_slide()

        # Keep the splash screen visible for at least SPLASH_MIN_DURATION_SEC (5.0s)
        while self.is_running and (time.time() - splash_shown_at) < self.SPLASH_MIN_DURATION_SEC:
            self.handle_events()
            if self.clock:
                self.clock.tick(self.loop_hz)
            else:
                time.sleep(0.05)

        self.current_photo_surf, self.current_video_list = initial_surf, initial_videos
        self.app_start_time = time.time()
        self.last_slide_switch = time.time()
        self.full_redraw_needed = True

        # Always boot up with the display ON so the startup overlay and photos
        # are visible on power-up/restart; Night Mode will engage on the next
        # scheduled night_start boundary (or via manual toggle).
        self.is_night_mode = False
        self._last_scheduled_state = self.is_within_night_schedule()

        init_wall_anim = (
            self.photo_manager.consume_photo_wall_anim()
            if (self.photo_manager and hasattr(self.photo_manager, "consume_photo_wall_anim"))
            else None
        )
        init_char_anim = (
            self.photo_manager.consume_char_anim()
            if (self.photo_manager and hasattr(self.photo_manager, "consume_char_anim"))
            else None
        )
        if init_wall_anim:
            prev_splash = self.screen.copy() if (self.screen is not None and PYGAME_AVAILABLE) else None
            self._run_photo_wall_fly_in(init_wall_anim, prev_screen_surf=prev_splash)
        self.render_frame()
        if init_char_anim and getattr(self.args, "character_anim_enabled", False) and not self.current_video_list:
            self._active_char_anim = init_char_anim
            self._char_anim_start_ts = time.perf_counter()
        if self.current_video_list and not self.is_night_mode:
            self.start_slide_videos(self.current_video_list)

        while self.is_running:
            self.handle_events()
            self._process_web_actions()
            self.check_night_mode_schedule()
            if self.photo_manager and hasattr(self.photo_manager, "consume_recent_expiry_notification"):
                if self.photo_manager.consume_recent_expiry_notification():
                    if hasattr(self, "web_frame") and self.web_frame and hasattr(self.web_frame, "notify_source_pool_changed"):
                        self.web_frame.notify_source_pool_changed(reset_to_start=False)

            if self.is_night_mode:
                self.render_frame()
                self.clock.tick(2)
                continue

            if self._video_playing:
                self.render_frame()
                if self._video_eof and not self.is_paused:
                    if not self._start_next_queued_video():
                        self.stop_video_playback(clear_queue=True)
                        if self.photo_manager:
                            self.photo_manager.trigger_prefetch_next()
                        if (time.time() - self.last_slide_switch) >= self.slide_duration:
                            self.advance_slide()
                # Poll at >=60 Hz so decoded frames from `reader_worker` are presented
                # within <8ms without beat-frequency drops between two equal-rate clocks.
                # Idle polls (`_latest_video_frame is None`) return immediately in <5us.
                self.clock.tick(max(60, self._video_fps * 2))
                continue

            if not self.is_paused and (time.time() - self.last_slide_switch >= self.slide_duration):
                self.advance_slide()

            self.render_frame()
            char_live = getattr(self, "_active_char_anim", None) is not None and not self.is_paused
            self.clock.tick(max(18, self.loop_hz) if char_live else self.loop_hz)

        self.stop_video_playback()
        if hasattr(self, "web_frame") and self.web_frame:
            self.web_frame.stop_dedicated_server()
        pygame.quit()
        logger.info("Slideshow terminated cleanly.")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Linux Native Google Photos Slideshow (100% RAM logging & caching, zero disk/flash wear)"
    )
    parser.add_argument(
        "-p", "--profile",
        choices=["auto", "standard", "lowmem"],
        default="auto",
        help=(
            "Hardware optimization profile: "
            "'auto' (detects standard vs low-memory system via CPU arch & RAM), "
            "'standard' (multi-core / 1GB+ RAM, full 1080x1920 CDN fetch), "
            "or 'lowmem' (single-core / <=600MB RAM / low-power Wi-Fi optimization)"
        ),
    )
    parser.add_argument(
        "-a", "--album", "--album-id",
        dest="album",
        default="demo",
        help="Google Photos shared album URL or ID (default: 'demo' built-in showcase pack until configured via Web Portal)"
    )
    parser.add_argument(
        "-d", "--duration",
        type=float,
        default=15.0,
        help="Slide display duration in seconds (default: 15)"
    )
    parser.add_argument(
        "-l", "--landscape-mode",
        choices=[
            "collage",
            "photo-wall",
            "stack",
            "triple",
            "bento",
            "trio",
            "classic-5",
            "mosaic-7",
            "sidebar-9",
            "mondrian-8",
            "grid-3-2-3",
            "single",
        ],
        default="collage",
        help=(
            "How photos are presented on screen: "
            "'collage' (weighted mix of full-screen single portrait/landscape slides + all 9 even-gap grid templates), "
            "'photo-wall' (Google Photo Wall: up to 3 staggered framed prints on a light gallery wall), "
            "'stack' (2-tile stack), "
            "'triple' (3-tile stack), "
            "'bento' (4-tile Bento grid), "
            "'trio' (3-tile: 1 Landscape + 2 Portraits), "
            "'classic-5' (5-tile: 1 Hero + 2 Portraits + 2 Landscapes), "
            "'mosaic-7' (7-tile alternating splits + corner feature), "
            "'sidebar-9' (9-tile stacked left column + right feature), "
            "'mondrian-8' (8-tile symmetrical Mondrian mosaic), "
            "'grid-3-2-3' (8-tile: 3 Portraits + 2 Landscapes + 3 Portraits), "
            "or 'single' (1 photo/video per slide)"
        ),
    )
    parser.add_argument(
        "-t", "--transition",
        choices=list(SlideshowApp.VALID_TRANSITIONS),
        default="none",
        help=(
            "Slide transition effect: "
            "'none' (default instant cut), 'fade' (crossfade), 'fade-black' (fade through black), "
            "'slide-left', 'slide-right', 'slide-up', 'wipe', or 'random'"
        ),
    )
    parser.add_argument(
        "-v", "--videos",
        choices=["play", "skip", "still"],
        default="play",
        help="How album videos are handled: 'play' (stream video in RAM via FFmpeg), 'skip' (ignore videos), or 'still' (show static thumbnail)"
    )
    parser.add_argument(
        "--max-video-seconds",
        type=float,
        default=20.0,
        help="Maximum seconds to play a video clip before advancing (default: 20)"
    )
    parser.add_argument(
        "--video-audio",
        action="store_true",
        default=False,
        help="Enable video audio playback via companion ffplay (muted by default)"
    )
    parser.add_argument(
        "--video-volume",
        type=int,
        default=30,
        help="Video playback volume percentage 0-100 when audio is enabled (default: 30)"
    )
    parser.add_argument(
        "--fit",
        choices=["contain-blur", "contain", "cover"],
        default="contain-blur",
        help="Single-photo fit mode: 'contain-blur' (bokeh blur backdrop), 'contain' (black bars), or 'cover' (crop to fill)"
    )
    parser.add_argument(
        "--rotate", "--rotation",
        dest="rotate",
        type=int,
        choices=[0, 90, 180, 270],
        default=0,
        help="Screen rotation in degrees: 0, 90, 180, or 270 (default: 0 horizontal)"
    )
    parser.add_argument(
        "--no-shuffle",
        dest="shuffle",
        action="store_false",
        default=True,
        help="Disable random photo shuffling"
    )
    parser.add_argument(
        "--refresh-hours",
        type=float,
        default=12.0,
        help="Interval in hours to re-sync Google Photos album in background (default: 12.0)"
    )
    parser.add_argument(
        "--local-dir",
        default=None,
        help="Optional fallback folder of local photos/videos"
    )
    parser.add_argument(
        "--night-start",
        default="22:00",
        help="Night mode blank screen start time (default: 22:00)"
    )
    parser.add_argument(
        "--night-end",
        default="06:00",
        help="Night mode blank screen end time (default: 06:00)"
    )
    parser.add_argument(
        "--disable-night-mode",
        action="store_true",
        help="Keep display on 24/7 (disable night mode sleep schedule)"
    )
    parser.add_argument(
        "--web-port",
        type=int,
        default=8080,
        help="Port for password-protected local web configuration portal (default: 8080, 0 to disable)"
    )
    parser.add_argument(
        "--web-frame",
        dest="web_frame_enabled",
        action="store_true",
        default=False,
        help="Enable the Web Slideshow Viewer (/frame) on startup (default: disabled until turned on in Admin Portal)"
    )
    parser.add_argument(
        "--web-frame-port",
        type=int,
        default=DEFAULT_WEB_FRAME_PORT,
        help="Optional secondary HTTP port for the Web Slideshow Viewer (default: 0 = served on :8080/frame only)"
    )
    parser.add_argument(
        "--web-frame-profile",
        choices=list(VALID_WEB_FRAME_PROFILES),
        default="auto",
        help="Picture Quality & Device Profile for Web Slideshow Viewer: 'auto' (Smart Match), 'hd' (1080p HD), or 'legacy' (768p Standard for older tablets)"
    )
    parser.add_argument(
        "--weather-city",
        default="",
        help="Default Weather City for Web Slideshow Viewer (/frame) overlay (default: auto IP location)"
    )
    parser.add_argument(
        "--weather-unit",
        choices=list(VALID_WEATHER_UNITS),
        default="auto",
        help="Default Temperature Unit for Web Slideshow Viewer (/frame): 'auto', 'C', or 'F'"
    )
    parser.add_argument(
        "--web-frame-overlay-scale",
        dest="web_frame_overlay_scale",
        choices=list(VALID_OVERLAY_SCALES),
        default="medium",
        help="Clock & Weather Overlay Size for Web Slideshow Viewer (/frame): 'small' (0.75x), 'medium' (1.0x), or 'large' (1.35x)"
    )
    parser.add_argument(
        "--vpn-only-admin",
        dest="vpn_only_admin",
        action="store_true",
        default=False,
        help="Restrict Admin Control Portal (:8080/) to VPN (Tailscale/EasyTier/WireGuard) and localhost, redirecting Wi-Fi LAN clients to /frame"
    )
    parser.add_argument(
        "--device-name", "--hostname",
        dest="device_name",
        default="",
        help="Optional custom mDNS base hostname (default: 'photoframe' -> photoframe.local, auto-numbers on LAN conflict)"
    )
    parser.add_argument(
        "--language",
        default="en",
        choices=["en", "zh", "ja", "ko", "es", "de"],
        help="Default Web Portal UI language: en, zh, ja, ko, es, de (default: en)"
    )
    parser.add_argument(
        "--driver",
        default="auto",
        help="SDL video driver: 'auto' (kmsdrm on console, x11 on desktop), 'kmsdrm', or 'x11'"
    )
    parser.add_argument(
        "--width",
        type=int,
        default=1920,
        help="Display width (default: 1920)"
    )
    parser.add_argument(
        "--height",
        type=int,
        default=1080,
        help="Display height (default: 1080)"
    )
    parser.add_argument(
        "-w", "--windowed", "--no-fullscreen",
        dest="windowed",
        action="store_true",
        help="Run in a window instead of fullscreen"
    )
    parser.add_argument(
        "--log-file",
        default=DEFAULT_RAM_LOG,
        help=f"Log file path in RAM tmpfs (default: {DEFAULT_RAM_LOG}, or 'none')"
    )
    parser.add_argument(
        "--cache-file",
        default=DEFAULT_RAM_CACHE,
        help=f"Album URL cache path in RAM tmpfs (default: {DEFAULT_RAM_CACHE})"
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Suppress stdout console output (log only to RAM tmpfs file)"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable verbose DEBUG logging"
    )
    return parser.parse_args(argv)


def main():
    args = parse_args()
    profile_key, hw_profile = detect_hardware_profile(args.profile)

    is_NonInteractive = not sys.stdout.isatty() or bool(os.environ.get("INVOCATION_ID"))
    quiet_mode = args.quiet or is_NonInteractive
    setup_ram_logging(
        log_path=args.log_file,
        max_mb=int(hw_profile.get("ram_log_max_mb", 2)),
        debug=args.debug,
        quiet=quiet_mode,
        profile_key=profile_key,
        profile_info=hw_profile,
    )

    lock_file = None
    try:
        lock_file = open("/tmp/slideshow.lock", "a+")
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (IOError, BlockingIOError, OSError):
        logger.critical("Another slideshow instance is already running (holding /tmp/slideshow.lock). Exiting.")
        sys.exit(1)

    app = SlideshowApp(args, hw_profile=hw_profile)

    def _sig_handler(signum, frame):
        logger.info("Signal %s received; shutting down...", signum)
        app.is_running = False

    def _wake_handler(signum, frame):
        app.is_night_mode = not app.is_night_mode
        app.last_slide_switch = time.time()
        app.full_redraw_needed = True
        if app.is_night_mode:
            app.stop_video_playback()
            logger.info("🌙 Night Mode enabled via SIGUSR1.")
        else:
            logger.info("☀️ Screen woken from Night Mode via SIGUSR1.")
            if app.current_video_list:
                app.start_slide_videos(app.current_video_list)

    def _test_videos_handler(signum, frame):
        app.is_night_mode = False
        if app.photo_manager:
            app.photo_manager.queue_video_positions_test()
            app.stop_video_playback()
            app.last_slide_switch = 0.0

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)
    if hasattr(signal, "SIGUSR1"):
        signal.signal(signal.SIGUSR1, _wake_handler)
    if hasattr(signal, "SIGUSR2"):
        signal.signal(signal.SIGUSR2, _test_videos_handler)

    try:
        app.run()
    finally:
        if lock_file:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
                lock_file.close()
            except Exception:
                pass
