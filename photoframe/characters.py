"""
Procedural 2D Character Overlay Add-On (Pi & Web Frame)
=======================================================
Renders toggleable 2D animated characters wearing circular die-cut head
stickers cropped from slideshow photos. Works across Photo Wall and Grid
Collage styles without external CV dependencies (`PIL` only).

Supports 5 toggleable character styles:
  - ``chibi``     : Pastel paper-doll hoodie, front pocket, sneakers
  - ``doodle``    : Thick-ink hand-drawn line art + colorful fluttering scarf
  - ``astronaut`` : Crisp white space suit, chest mission patch, jetpack, boots
  - ``hero``      : Superhero tunic, chest star emblem, trailing flowing cape
  - ``party``     : Striped festive sweater + polka-dot party cone hat & pom-pom
"""

from __future__ import annotations

import math
import random
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    from PIL import Image, ImageDraw, ImageFilter

    PIL_AVAILABLE = True
except Exception:  # pragma: no cover - graceful degradation
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFilter = None  # type: ignore
    PIL_AVAILABLE = False

CHARACTER_ANIM_VALID_STYLES: Tuple[str, ...] = (
    "chibi",
    "doodle",
    "astronaut",
    "hero",
    "party",
)

CHARACTER_PALETTES: Tuple[Dict[str, Tuple[int, int, int]], ...] = (
    {
        "hoodie": (86, 178, 158),
        "trim": (245, 214, 126),
        "pants": (58, 76, 102),
        "shoe": (235, 118, 96),
        "cape": (228, 78, 86),
    },
    {
        "hoodie": (234, 128, 108),
        "trim": (252, 232, 188),
        "pants": (66, 98, 134),
        "shoe": (244, 198, 92),
        "cape": (72, 134, 218),
    },
    {
        "hoodie": (118, 154, 218),
        "trim": (250, 238, 210),
        "pants": (72, 74, 92),
        "shoe": (104, 196, 176),
        "cape": (242, 154, 62),
    },
    {
        "hoodie": (168, 126, 214),
        "trim": (250, 224, 142),
        "pants": (62, 84, 104),
        "shoe": (236, 106, 146),
        "cape": (92, 192, 156),
    },
    {
        "hoodie": (238, 176, 86),
        "trim": (255, 244, 214),
        "pants": (74, 92, 126),
        "shoe": (122, 186, 226),
        "cape": (212, 86, 144),
    },
)


def normalize_character_anim_styles(raw: Any) -> List[str]:
    """
    Normalizes any list, tuple, or comma-separated string of character style IDs
    into canonical order from ``CHARACTER_ANIM_VALID_STYLES``.
    Falls back to ``["chibi"]`` if no valid styles remain.
    """
    tokens: List[str] = []
    if raw is None:
        return list(CHARACTER_ANIM_VALID_STYLES)
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return ["chibi"]
        tokens = [p.strip().lower() for p in stripped.split(",")]
    elif isinstance(raw, Iterable):
        for item in raw:
            s = str(item or "").strip().lower()
            if s:
                tokens.append(s)
    else:
        return ["chibi"]

    seen = set(tokens)
    out = [st for st in CHARACTER_ANIM_VALID_STYLES if st in seen]
    return out if out else ["chibi"]


def detect_head_focus(img: Any) -> Tuple[float, float, float]:
    """
    Estimates a circular head crop `(cx_frac, cy_frac, r_min_dim_frac)` using a pure-PIL
    48x48 detail-energy peak search weighted toward upper-central head regions.
    Works across portraits (people & pets) without requiring OpenCV.
    """
    width = max(1, int(getattr(img, "width", 100) or 100))
    height = max(1, int(getattr(img, "height", 100) or 100))
    is_port = height >= width
    prior_x = 0.50
    prior_y = 0.34 if is_port else 0.38
    default_r = 0.25 if is_port else 0.23

    if not PIL_AVAILABLE or Image is None or ImageFilter is None or not hasattr(img, "convert"):
        return (prior_x, prior_y, default_r)

    try:
        sz = 48
        gray = img.convert("L").resize((sz, sz), Image.Resampling.BILINEAR)
        edges = gray.filter(ImageFilter.FIND_EDGES)
        raw = edges.tobytes()

        # Integral image of weighted edge energy for fast 14x14 window search
        win = 14
        half = win // 2
        best_score = -1.0
        best_cx = prior_x
        best_cy = prior_y

        # Precompute row/col prefix sums of edge intensity > 16
        integ = [[0.0] * (sz + 1) for _ in range(sz + 1)]
        for y in range(sz):
            row_sum = 0.0
            off = y * sz
            for x in range(sz):
                val = raw[off + x]
                row_sum += float(val if val > 16 else 0)
                integ[y + 1][x + 1] = integ[y][x + 1] + row_sum

        x_min, x_max = int(sz * 0.20), int(sz * 0.80)
        y_min, y_max = int(sz * 0.16), int(sz * 0.60)
        span = float(sz - 1)
        for cy in range(max(half, y_min), min(sz - half, y_max) + 1):
            y0, y1 = cy - half, cy + half
            fy = cy / span
            y_prior = max(0.35, 1.0 - 1.35 * abs(fy - prior_y))
            for cx in range(max(half, x_min), min(sz - half, x_max) + 1):
                x0, x1 = cx - half, cx + half
                fx = cx / span
                x_prior = max(0.45, 1.0 - 0.85 * abs(fx - prior_x))
                energy = integ[y1][x1] - integ[y0][x1] - integ[y1][x0] + integ[y0][x0]
                score = energy * x_prior * y_prior
                if score > best_score:
                    best_score = score
                    best_cx = fx
                    best_cy = fy

        if best_score > 600.0:
            cx_out = max(0.20, min(0.80, 0.72 * best_cx + 0.28 * prior_x))
            cy_out = max(0.18, min(0.58, 0.72 * best_cy + 0.28 * prior_y))
            return (round(cx_out, 3), round(cy_out, 3), default_r)
    except Exception:
        pass
    return (prior_x, prior_y, default_r)


def make_head_sticker(
    photo_img: Any,
    out_px: int,
    focus: Optional[Tuple[float, float, float]] = None,
) -> Optional[Any]:
    """
    Crops a circular die-cut sticker portrait (`RGBA` PIL Image) framed by a
    crisp white vinyl border.
    """
    if not PIL_AVAILABLE or Image is None or ImageDraw is None or ImageFilter is None:
        return None
    if not hasattr(photo_img, "crop"):
        return None

    cx_f, cy_f, r_f = focus if focus is not None else detect_head_focus(photo_img)
    w = max(8, int(photo_img.width))
    h = max(8, int(photo_img.height))
    radius = max(12.0, min(w, h) * float(r_f))
    cx = w * float(cx_f)
    cy = h * float(cy_f)

    x0 = max(0, int(round(cx - radius * 1.15)))
    y0 = max(0, int(round(cy - radius * 1.15)))
    x1 = min(w, int(round(cx + radius * 1.15)))
    y1 = min(h, int(round(cy + radius * 1.15)))
    patch = photo_img.crop((x0, y0, max(x0 + 4, x1), max(y0 + 4, y1))).convert("RGBA")

    ss = max(56, int(out_px) * 2)
    head_rgba = patch.resize((ss, ss), Image.Resampling.LANCZOS)

    pad = max(6, ss // 12)
    rim_px = max(4, ss // 18)
    full_s = ss + 2 * pad
    sticker = Image.new("RGBA", (full_s, full_s), (0, 0, 0, 0))

    head_mask = Image.new("L", (ss, ss), 0)
    md = ImageDraw.Draw(head_mask)
    m_in = max(2, rim_px // 2)
    md.ellipse((m_in, m_in, ss - m_in - 1, ss - m_in - 1), fill=255)
    head_mask = head_mask.filter(ImageFilter.GaussianBlur(radius=0.8))

    rim_img = Image.new("RGBA", (full_s, full_s), (255, 255, 255, 0))
    rim_draw = ImageDraw.Draw(rim_img, "RGBA")
    rim_box = (
        pad - rim_px + m_in,
        pad - rim_px + m_in,
        pad + ss + rim_px - m_in - 1,
        pad + ss + rim_px - m_in - 1,
    )
    rim_draw.ellipse(rim_box, fill=(252, 253, 255, 255))
    rim_draw.ellipse(rim_box, outline=(210, 216, 226, 255), width=2)
    sticker.alpha_composite(rim_img)

    head_clipped = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    head_clipped.paste(head_rgba, (0, 0), head_mask)
    sticker.alpha_composite(head_clipped, (pad, pad))

    target = max(28, int(round(int(out_px) + pad * 0.5)))
    return sticker.resize((target, target), Image.Resampling.LANCZOS)


def _draw_capsule(
    draw: Any,
    p0: Tuple[float, float],
    p1: Tuple[float, float],
    width: float,
    fill: Tuple[int, int, int, int],
) -> None:
    draw.line([p0, p1], fill=fill, width=max(2, int(round(width))))
    r = width * 0.5
    for px, py in (p0, p1):
        draw.ellipse((px - r, py - r, px + r, py + r), fill=fill)


def render_character_sprite(
    head_sticker: Any,
    height_px: int = 160,
    walk_phase: float = 0.0,
    wave_amount: float = 0.0,
    head_tilt_deg: float = 0.0,
    facing: int = 1,
    palette: Optional[Dict[str, Tuple[int, int, int]]] = None,
    style: str = "chibi",
) -> Tuple[Optional[Any], Tuple[int, int]]:
    """
    Renders a single supersampled RGBA 2D character sprite wearing `head_sticker`.
    Returns `(sprite_rgba, anchor_center_in_sprite)`.
    """
    if not PIL_AVAILABLE or Image is None or ImageDraw is None:
        return (None, (0, 0))

    st = str(style or "chibi").strip().lower()
    if st not in CHARACTER_ANIM_VALID_STYLES:
        st = "chibi"
    fdir = 1 if int(facing) >= 0 else -1
    pal = palette or CHARACTER_PALETTES[0]

    ss = 2
    H = max(84, int(height_px)) * ss
    W = int(round(H * 1.18))
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas, "RGBA")

    cx = W * 0.50
    hip_y = H * 0.69 if st == "party" else H * 0.67
    shoulder_y = H * 0.46 if st == "party" else H * 0.44
    stride = math.sin(walk_phase)
    opp_stride = math.sin(walk_phase + math.pi)
    bounce_y = -abs(math.cos(walk_phase)) * (H * 0.032)

    hood = pal["hoodie"] + (255,)
    trim = pal["trim"] + (255,)
    pants = pal["pants"] + (255,)
    shoe = pal["shoe"] + (255,)
    cape_col = pal.get("cape", pal["hoodie"]) + (245,)

    if st == "doodle":
        ink = (40, 48, 62, 255)
        lw = max(4, int(round(H * 0.032)))
        l_foot = (cx - H * 0.085 * stride - H * 0.04, H * 0.90 - max(0.0, stride) * H * 0.05)
        r_foot = (cx - H * 0.085 * opp_stride + H * 0.04, H * 0.90 - max(0.0, opp_stride) * H * 0.05)
        _draw_capsule(draw, (cx - H * 0.03, hip_y + bounce_y), l_foot, lw, ink)
        _draw_capsule(draw, (cx + H * 0.03, hip_y + bounce_y), r_foot, lw, ink)
        # Fluttering scarf tail
        scarf_tail = [
            (cx - fdir * H * 0.03, shoulder_y + bounce_y),
            (cx - fdir * H * (0.14 + 0.03 * math.sin(walk_phase)), shoulder_y + H * 0.08 + bounce_y),
            (cx - fdir * H * (0.11 + 0.02 * math.cos(walk_phase)), shoulder_y + H * 0.14 + bounce_y),
        ]
        draw.polygon(scarf_tail, fill=hood)
        _draw_capsule(draw, (cx, shoulder_y + bounce_y), (cx, hip_y + bounce_y), lw * 1.35, ink)
        _draw_capsule(draw, (cx - H * 0.095, shoulder_y + bounce_y), (cx + H * 0.095, shoulder_y + bounce_y), lw * 1.25, hood)
        arm_l_end = (cx - fdir * H * 0.14, shoulder_y + H * 0.14 + bounce_y + stride * H * 0.06)
        if wave_amount > 0.1:
            wa = math.sin(walk_phase * 2.2) * 0.35
            arm_r_end = (cx + fdir * H * (0.14 + 0.04 * math.sin(wa)), shoulder_y - H * 0.14 * wave_amount + bounce_y)
        else:
            arm_r_end = (cx + fdir * H * 0.14, shoulder_y + H * 0.14 + bounce_y + opp_stride * H * 0.06)
        _draw_capsule(draw, (cx - fdir * H * 0.04, shoulder_y + bounce_y), arm_l_end, lw, ink)
        _draw_capsule(draw, (cx + fdir * H * 0.04, shoulder_y + bounce_y), arm_r_end, lw, ink)

    else:
        # Styles with full body silhouette: chibi, astronaut, hero, party
        if st == "astronaut":
            suit_main = (242, 246, 252, 255)
            suit_trim = (78, 128, 214, 255)
            suit_accent = (244, 158, 66, 255)
            boot_col = (196, 204, 218, 255)
            # Jetpack tank drawn behind torso
            jp_x = cx - fdir * H * 0.115
            jp_w = H * 0.085
            jp_top = shoulder_y + H * 0.01 + bounce_y
            draw.rounded_rectangle(
                (jp_x - jp_w * 0.65, jp_top, jp_x + jp_w * 0.65, hip_y + H * 0.01 + bounce_y),
                radius=int(jp_w * 0.45),
                fill=(92, 110, 138, 255),
                outline=(226, 232, 242, 240),
                width=max(2, int(H * 0.01)),
            )
            body_fill, body_trim, leg_fill, foot_fill = suit_main, suit_trim, suit_main, boot_col
        elif st == "hero":
            t_cy = (shoulder_y + hip_y) * 0.50 + bounce_y
            # Billowing trailing cape behind torso & legs
            sway = math.sin(walk_phase * 1.4) * (H * 0.03)
            cape_pts = [
                (cx - fdir * H * 0.04, shoulder_y + H * 0.02 + bounce_y),
                (cx + fdir * H * 0.05, shoulder_y + H * 0.02 + bounce_y),
                (cx - fdir * (H * 0.25 + sway), hip_y + H * 0.12 + bounce_y),
                (cx - fdir * (H * 0.14 + sway * 0.5), hip_y + H * 0.16 + bounce_y),
            ]
            draw.polygon(cape_pts, fill=cape_col)
            body_fill, body_trim, leg_fill, foot_fill = hood, trim, pants, cape_col
        elif st == "party":
            body_fill, body_trim, leg_fill, foot_fill = hood, trim, pants, shoe
        else:
            body_fill, body_trim, leg_fill, foot_fill = hood, trim, pants, shoe

        # Legs
        leg_w = H * 0.068
        l_hip = (cx - H * 0.055, hip_y + bounce_y)
        r_hip = (cx + H * 0.055, hip_y + bounce_y)
        l_knee_x = l_hip[0] + fdir * stride * H * 0.095
        l_knee_y = H * 0.86 - max(0.0, stride) * H * 0.055
        r_knee_x = r_hip[0] + fdir * opp_stride * H * 0.095
        r_knee_y = H * 0.86 - max(0.0, opp_stride) * H * 0.055
        _draw_capsule(draw, l_hip, (l_knee_x, l_knee_y), leg_w, leg_fill)
        _draw_capsule(draw, r_hip, (r_knee_x, r_knee_y), leg_w, leg_fill)

        # Shoes / Boots
        srx, sry = H * 0.047, H * 0.029
        for fx, fy in (
            (l_knee_x + fdir * H * 0.014, l_knee_y + H * 0.01),
            (r_knee_x + fdir * H * 0.014, r_knee_y + H * 0.01),
        ):
            draw.ellipse((fx - srx, fy - sry, fx + srx, fy + sry), fill=foot_fill)
            draw.line(
                [(fx - srx * 0.7, fy + sry * 0.45), (fx + srx * 0.7, fy + sry * 0.45)],
                fill=(252, 252, 255, 255),
                width=max(2, int(H * 0.012)),
            )

        # Back arm
        arm_w = H * 0.056
        back_shoulder = (cx - fdir * H * 0.095, shoulder_y + H * 0.045 + bounce_y)
        back_hand = (
            back_shoulder[0] - fdir * H * 0.075 - fdir * stride * H * 0.055,
            shoulder_y + H * 0.18 + bounce_y,
        )
        _draw_capsule(draw, back_shoulder, back_hand, arm_w, body_fill)
        draw.ellipse(
            (back_hand[0] - arm_w * 0.44, back_hand[1] - arm_w * 0.44, back_hand[0] + arm_w * 0.44, back_hand[1] + arm_w * 0.44),
            fill=body_trim,
        )

        # Rounded Torso
        tw, th_b = H * 0.125, H * 0.145
        t_cy = (shoulder_y + hip_y) * 0.50 + bounce_y
        draw.rounded_rectangle(
            (cx - tw, t_cy - th_b, cx + tw, t_cy + th_b),
            radius=int(tw * 0.76),
            fill=body_fill,
            outline=(210, 218, 230, 230) if st == "astronaut" else (252, 253, 255, 220),
            width=max(2, int(H * 0.012)),
        )

        # Style-specific torso chest details
        if st == "astronaut":
            draw.rounded_rectangle(
                (cx - tw * 0.52, t_cy - th_b * 0.42, cx + tw * 0.52, t_cy + th_b * 0.18),
                radius=max(3, int(tw * 0.18)),
                fill=(66, 118, 206, 255),
            )
            draw.ellipse(
                (cx + tw * 0.08, t_cy - th_b * 0.28, cx + tw * 0.38, t_cy + th_b * 0.02),
                fill=(244, 158, 66, 255),
            )
            draw.line(
                [(cx - tw * 0.85, t_cy + th_b * 0.45), (cx + tw * 0.85, t_cy + th_b * 0.45)],
                fill=(244, 158, 66, 255),
                width=max(2, int(H * 0.015)),
            )
        elif st == "hero":
            # Golden chest star / diamond emblem
            em_r = tw * 0.44
            pts = [
                (cx, t_cy - em_r),
                (cx + em_r * 0.85, t_cy),
                (cx, t_cy + em_r),
                (cx - em_r * 0.85, t_cy),
            ]
            draw.polygon(pts, fill=(252, 214, 72, 255), outline=(255, 250, 220, 240))
            draw.line(
                [(cx - tw * 0.88, t_cy + th_b * 0.60), (cx + tw * 0.88, t_cy + th_b * 0.60)],
                fill=(252, 214, 72, 255),
                width=max(2, int(H * 0.016)),
            )
        elif st == "party":
            # Festive diagonal sweater stripes
            draw.line(
                [(cx - tw * 0.72, t_cy - th_b * 0.18), (cx + tw * 0.72, t_cy - th_b * 0.18)],
                fill=trim,
                width=max(2, int(H * 0.022)),
            )
            draw.line(
                [(cx - tw * 0.76, t_cy + th_b * 0.34), (cx + tw * 0.76, t_cy + th_b * 0.34)],
                fill=cape_col,
                width=max(2, int(H * 0.022)),
            )
        else:
            # Chibi front pocket
            draw.rounded_rectangle(
                (cx - tw * 0.55, t_cy + th_b * 0.10, cx + tw * 0.55, t_cy + th_b * 0.72),
                radius=int(tw * 0.28),
                fill=trim,
            )

        # Front arm (waves high when wave_amount > 0)
        front_shoulder = (cx + fdir * H * 0.095, shoulder_y + H * 0.045 + bounce_y)
        if wave_amount > 0.05:
            wave_wag = math.sin(walk_phase * 2.4) * (H * 0.045)
            front_hand = (
                front_shoulder[0] + fdir * (H * 0.13) + wave_wag,
                shoulder_y - H * (0.14 * wave_amount) + bounce_y,
            )
        else:
            front_hand = (
                front_shoulder[0] + fdir * H * 0.075 + fdir * opp_stride * H * 0.055,
                shoulder_y + H * 0.18 + bounce_y,
            )
        _draw_capsule(draw, front_shoulder, front_hand, arm_w, body_fill)
        draw.ellipse(
            (front_hand[0] - arm_w * 0.46, front_hand[1] - arm_w * 0.46, front_hand[0] + arm_w * 0.46, front_hand[1] + arm_w * 0.46),
            fill=body_trim,
        )

    # Cropped photo head sticker centered over shoulders
    head_sz = int(round(H * (0.45 if st == "party" else 0.47)))
    if head_sticker is not None:
        hs = head_sticker.resize((head_sz, head_sz), Image.Resampling.LANCZOS)
        if abs(head_tilt_deg) > 0.2:
            hs = hs.rotate(-head_tilt_deg, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
        head_cy = H * (0.31 if st == "party" else 0.26) + bounce_y * 1.15
        hx = int(round(cx - hs.width * 0.5))
        hy = int(round(head_cy - hs.height * 0.5))
        canvas.alpha_composite(hs, (hx, hy))
    else:
        head_cy = H * 0.26 + bounce_y * 1.15

    # Party cone hat perched atop the cropped photo head
    if st == "party":
        hat_w = head_sz * 0.52
        hat_base_y = head_cy - head_sz * 0.34
        hat_tip_y = max(4.0, hat_base_y - head_sz * 0.46)
        hat_tip_x = cx + fdir * head_sz * 0.06
        hat_pts = [
            (hat_tip_x, hat_tip_y),
            (cx - hat_w * 0.52, hat_base_y),
            (cx + hat_w * 0.52, hat_base_y),
        ]
        draw.polygon(hat_pts, fill=hood, outline=(252, 253, 255, 240))
        # Pom-pom & colorful dots
        pom_r = max(3, int(round(head_sz * 0.085)))
        draw.ellipse((hat_tip_x - pom_r, hat_tip_y - pom_r, hat_tip_x + pom_r, hat_tip_y + pom_r), fill=trim)
        dot_r = max(2, int(round(head_sz * 0.04)))
        for dx_f, dy_f in ((-0.16, 0.58), (0.14, 0.66), (0.0, 0.38)):
            px_d = cx + dx_f * hat_w
            py_d = hat_tip_y + dy_f * (hat_base_y - hat_tip_y)
            draw.ellipse((px_d - dot_r, py_d - dot_r, px_d + dot_r, py_d + dot_r), fill=cape_col)

    out = canvas.resize((max(24, W // ss), max(24, H // ss)), Image.Resampling.LANCZOS)
    return out, (out.width // 2, int(round(out.height * 0.55)))


def compute_photo_wall_traveler_state(
    card_a: Dict[str, Any],
    card_b: Dict[str, Any],
    progress_u: float,
    char_h: int,
) -> Tuple[Tuple[float, float], float, float, float, float, int, int]:
    """
    Routes a 2D traveler character from `card_a` to `card_b` around exposed Polaroid edges.
    Returns `(center_xy, hop_px, walk_phase, wave_amt, tilt_deg, z_layer, facing)`:
      z_layer == -1 -> behind Card A (emerging out)
      z_layer == +1 -> foreground over open gallery wall
      z_layer == -2 -> behind Card B (slipping in)
    """
    u = max(0.0, min(1.0, float(progress_u)))
    acx, acy, acw, ach = card_a["card"]
    bcx, bcy, bcw, bch = card_b["card"]
    a_mid_x, a_mid_y = acx + acw * 0.5, acy + ach * 0.5
    b_mid_x, b_mid_y = bcx + bcw * 0.5, bcy + bch * 0.5

    h_overlap = min(acx + acw, bcx + bcw) - max(acx, bcx)
    vertical_stack = (abs(b_mid_y - a_mid_y) > abs(b_mid_x - a_mid_x) * 1.15) and (
        h_overlap > min(acw, bcw) * 0.25
    )

    if vertical_stack:
        start_in = (acx + acw - char_h * 0.14, acy + ach * 0.64)
        door_a = (acx + acw + char_h * 0.18, acy + ach * 0.66)
        door_b = (bcx + bcw + char_h * 0.18, bcy + bch * 0.28)
        end_in = (bcx + bcw - char_h * 0.14, bcy + bch * 0.28)
        if u < 0.22:
            t = u / 0.22
            e = t * t * (3.0 - 2.0 * t)
            x = start_in[0] + (door_a[0] - start_in[0]) * e
            y = start_in[1] + (door_a[1] - start_in[1]) * e
            return ((x, y), 4.0 * math.sin(t * math.pi), u * 16.0, 0.85, 6.0, -1, 1)
        if u <= 0.78:
            t = (u - 0.22) / 0.56
            ctrl_x = max(door_a[0], door_b[0]) + char_h * 0.42
            ctrl_y = (door_a[1] + door_b[1]) * 0.5
            om = 1.0 - t
            x = om * om * door_a[0] + 2 * om * t * ctrl_x + t * t * door_b[0]
            y = om * om * door_a[1] + 2 * om * t * ctrl_y + t * t * door_b[1]
            hop = abs(math.sin(t * math.pi * 2.0)) * (char_h * 0.16)
            wave = max(0.0, math.sin(t * math.pi)) * 0.95
            dir_x = 1 if t < 0.5 else -1
            return ((x, y), hop, u * 22.0, wave, math.sin(u * 12.0) * 7.0, 1, dir_x)
        t = (u - 0.78) / 0.22
        e = t * t * (3.0 - 2.0 * t)
        x = door_b[0] + (end_in[0] - door_b[0]) * e
        y = door_b[1] + (end_in[1] - door_b[1]) * e
        return ((x, y), 4.0 * math.sin(t * math.pi), u * 16.0, 0.75, -7.0, -2, -1)

    facing = 1 if b_mid_x >= a_mid_x else -1
    gap = (bcx - (acx + acw)) if facing == 1 else (acx - (bcx + bcw))

    if gap > char_h * 0.22:
        y_a = max(acy + char_h * 0.45, acy + ach * 0.16)
        y_b = max(bcy + char_h * 0.45, bcy + bch * 0.16)
        edge_a_x = (acx + acw) if facing == 1 else acx
        edge_b_x = bcx if facing == 1 else (bcx + bcw)
        start_in = (edge_a_x - facing * char_h * 0.10, y_a)
        door_a = (edge_a_x + facing * char_h * 0.24, y_a)
        door_b = (edge_b_x - facing * char_h * 0.24, y_b)
        end_in = (edge_b_x + facing * char_h * 0.10, y_b)
        ctrl_arc = max(door_a[1], door_b[1]) + char_h * 0.14
    elif abs(bcy - acy) > char_h * 0.35:
        edge_a_x = (acx + acw) if facing == 1 else acx
        top_edge_y = min(acy, bcy)
        if bcy > acy:
            y_a = max(acy + char_h * 0.44, min(bcy - char_h * 0.30, acy + ach * 0.20))
            start_in = (edge_a_x - facing * char_h * 0.08, y_a)
            door_a = (edge_a_x + facing * char_h * 0.24, y_a)
            door_b = (bcx + bcw * 0.38, bcy - char_h * 0.18)
            end_in = (bcx + bcw * 0.38, bcy + char_h * 0.12)
        else:
            y_b = max(bcy + char_h * 0.44, min(acy - char_h * 0.30, bcy + bch * 0.20))
            start_in = (acx + acw * 0.62, acy + char_h * 0.12)
            door_a = (acx + acw * 0.62, acy - char_h * 0.18)
            edge_b_x = bcx if facing == 1 else (bcx + bcw)
            door_b = (edge_b_x - facing * char_h * 0.24, y_b)
            end_in = (edge_b_x + facing * char_h * 0.08, y_b)
        ctrl_arc = min(door_a[1], door_b[1]) - char_h * 0.08 if top_edge_y > char_h * 0.4 else max(door_a[1], door_b[1]) + char_h * 0.10
    else:
        top_x = max(acx + char_h * 0.40, min(acx + acw * 0.65, bcx - char_h * 0.36))
        start_in = (top_x, acy + char_h * 0.14)
        door_a = (top_x + facing * char_h * 0.06, acy - char_h * 0.16)
        edge_b_x = bcx if facing == 1 else (bcx + bcw)
        door_b = (edge_b_x - facing * char_h * 0.24, bcy + bch * 0.28)
        end_in = (edge_b_x + facing * char_h * 0.10, bcy + bch * 0.28)
        ctrl_arc = min(door_a[1], door_b[1]) + char_h * 0.10

    if u < 0.22:
        t = u / 0.22
        e = t * t * (3.0 - 2.0 * t)
        x = start_in[0] + (door_a[0] - start_in[0]) * e
        y = start_in[1] + (door_a[1] - start_in[1]) * e
        return ((x, y), 4.0 * math.sin(t * math.pi), u * 16.0, 0.85, facing * 6.0, -1, facing)
    if u <= 0.78:
        t = (u - 0.22) / 0.56
        ctrl_x = (door_a[0] + door_b[0]) * 0.5
        ctrl_y = ctrl_arc
        om = 1.0 - t
        x = om * om * door_a[0] + 2 * om * t * ctrl_x + t * t * door_b[0]
        y = om * om * door_a[1] + 2 * om * t * ctrl_y + t * t * door_b[1]
        hop = abs(math.sin(t * math.pi * 2.0)) * (char_h * 0.18)
        wave = max(0.0, math.sin(t * math.pi)) * 0.95
        return ((x, y), hop, u * 22.0, wave, math.sin(u * 12.0) * 7.0, 1, facing)
    t = (u - 0.78) / 0.22
    e = t * t * (3.0 - 2.0 * t)
    x = door_b[0] + (end_in[0] - door_b[0]) * e
    y = door_b[1] + (end_in[1] - door_b[1]) * e
    return ((x, y), 4.0 * math.sin(t * math.pi), u * 16.0, 0.75, facing * 7.0, -2, facing)


def compute_grid_traveler_state(
    cell_a: Tuple[int, int, int, int],
    cell_b: Tuple[int, int, int, int],
    progress_u: float,
    char_h: int,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
) -> Tuple[Tuple[float, float], float, float, float, float, int, int]:
    """
    Routes a 2D traveler character between two non-overlapping Grid Collage tiles
    `(ax, ay, aw, ah)` and `(bx, by, bw, bh)` so it pops out of Tile A's border (`z=-1`),
    hops/waves along the seam corridor (`z=+1`), and slips inside Tile B's border (`z=-2`).
    """
    u = max(0.0, min(1.0, float(progress_u)))
    ax, ay, aw, ah = cell_a
    bx, by, bw, bh = cell_b
    a_mid_x, a_mid_y = ax + aw * 0.5, ay + ah * 0.5
    b_mid_x, b_mid_y = bx + bw * 0.5, by + bh * 0.5
    dx = b_mid_x - a_mid_x
    dy = b_mid_y - a_mid_y

    if abs(dx) >= abs(dy):
        facing = 1 if dx >= 0 else -1
        # Horizontal jump across the vertical gutter along a shared upper/lower band
        shared_top = max(ay, by)
        shared_bot = min(ay + ah, by + bh)
        if shared_bot - shared_top > char_h * 0.8:
            base_y = max(shared_top + char_h * 0.52, min(canvas_h - char_h * 0.52, shared_top + (shared_bot - shared_top) * 0.30))
        else:
            base_y = max(char_h * 0.55, min(canvas_h - char_h * 0.55, (a_mid_y + b_mid_y) * 0.5))
        edge_a = (ax + aw) if facing == 1 else ax
        edge_b = bx if facing == 1 else (bx + bw)
        start_in = (edge_a - facing * char_h * 0.16, base_y)
        door_a = (edge_a + facing * char_h * 0.18, base_y)
        door_b = (edge_b - facing * char_h * 0.18, base_y)
        end_in = (edge_b + facing * char_h * 0.16, base_y)
        ctrl_x = (door_a[0] + door_b[0]) * 0.5
        ctrl_y = max(char_h * 0.45, base_y - char_h * 0.18)
    else:
        facing = 1 if b_mid_x >= a_mid_x else -1
        shared_left = max(ax, bx)
        shared_right = min(ax + aw, bx + bw)
        seam_x = (shared_left + shared_right) * 0.5 if shared_right > shared_left else (a_mid_x + b_mid_x) * 0.5
        seam_x = max(char_h * 0.48, min(canvas_w - char_h * 0.48, seam_x))
        going_down = dy >= 0
        edge_a_y = (ay + ah) if going_down else ay
        edge_b_y = by if going_down else (by + bh)
        start_in = (seam_x, edge_a_y - (1 if going_down else -1) * char_h * 0.14)
        door_a = (seam_x, edge_a_y + (1 if going_down else -1) * char_h * 0.22)
        door_b = (seam_x, edge_b_y - (1 if going_down else -1) * char_h * 0.22)
        end_in = (seam_x, edge_b_y + (1 if going_down else -1) * char_h * 0.14)
        ctrl_x = seam_x + (char_h * 0.22 if seam_x < canvas_w * 0.72 else -char_h * 0.22)
        ctrl_y = (door_a[1] + door_b[1]) * 0.5

    if u < 0.22:
        t = u / 0.22
        e = t * t * (3.0 - 2.0 * t)
        x = start_in[0] + (door_a[0] - start_in[0]) * e
        y = start_in[1] + (door_a[1] - start_in[1]) * e
        return ((x, y), 4.0 * math.sin(t * math.pi), u * 16.0, 0.85, facing * 6.0, -1, facing)
    if u <= 0.78:
        t = (u - 0.22) / 0.56
        om = 1.0 - t
        x = om * om * door_a[0] + 2 * om * t * ctrl_x + t * t * door_b[0]
        y = om * om * door_a[1] + 2 * om * t * ctrl_y + t * t * door_b[1]
        hop = abs(math.sin(t * math.pi * 2.0)) * (char_h * 0.17)
        wave = max(0.0, math.sin(t * math.pi)) * 0.95
        return ((x, y), hop, u * 22.0, wave, math.sin(u * 12.0) * 7.0, 1, facing)
    t = (u - 0.78) / 0.22
    e = t * t * (3.0 - 2.0 * t)
    x = door_b[0] + (end_in[0] - door_b[0]) * e
    y = door_b[1] + (end_in[1] - door_b[1]) * e
    return ((x, y), 4.0 * math.sin(t * math.pi), u * 16.0, 0.75, facing * 7.0, -2, facing)


def compute_peekaboo_position(
    card_rect: Tuple[int, int, int, int],
    peek_amt: float,
    char_h: int,
    edge: str = "top",
    edge_frac: float = 0.70,
) -> Tuple[float, float, int]:
    """Returns `(center_x, center_y, facing)` for a buddy peeking out behind `card_rect`."""
    cx, cy, cw, ch = card_rect
    pa = max(0.0, min(1.0, float(peek_amt)))
    if edge == "right":
        px = cx + cw + char_h * (0.28 * pa - 0.14)
        py = cy + ch * edge_frac
        return (px, py, 1)
    if edge == "left":
        px = cx - char_h * (0.28 * pa - 0.14)
        py = cy + ch * edge_frac
        return (px, py, -1)
    if edge == "bottom":
        px = cx + cw * edge_frac
        py = cy + ch + char_h * (0.30 * pa - 0.16)
        return (px, py, 1)
    # Default top edge
    px = cx + cw * edge_frac
    py = cy + char_h * (0.16 - 0.30 * pa)
    return (px, py, -1)


def select_grid_character_roles(
    cells: Sequence[Tuple[int, int, int, int]],
    canvas_w: int,
    canvas_h: int,
    exclude_indices: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    """
    Chooses safe traveler `(from_idx, to_idx)` and/or peekaboo `(peek_idx, edge, edge_frac)`
    for any grid collage layout, avoiding active video tile indices.
    """
    excluded = set(int(i) for i in (exclude_indices or ()))
    valid = [i for i in range(len(cells)) if i not in excluded]
    if not valid:
        return {}

    res: Dict[str, Any] = {}
    if len(valid) >= 2:
        # Pick the closest pair among valid tiles (excluding huge diagonally distant ones if neighbors exist)
        best_pair = None
        best_dist = 1e18
        for idx_i in range(len(valid)):
            i = valid[idx_i]
            ax, ay, aw, ah = cells[i]
            acx, acy = ax + aw * 0.5, ay + ah * 0.5
            for idx_j in range(idx_i + 1, len(valid)):
                j = valid[idx_j]
                bx, by, bw, bh = cells[j]
                bcx, bcy = bx + bw * 0.5, by + bh * 0.5
                dist = math.hypot(bcx - acx, bcy - acy)
                if dist < best_dist:
                    best_dist = dist
                    best_pair = (i, j)
        if best_pair:
            res["from_idx"], res["to_idx"] = best_pair

    # Pick peekaboo tile with best clearance to canvas perimeter or top border
    best_peek = None
    for i in valid:
        if res.get("from_idx") == i and len(valid) >= 3:
            continue
        x, y, w, h = cells[i]
        if y >= max(42, int(canvas_h * 0.06)):
            best_peek = (i, "top", 0.72)
            break
        if (canvas_w - (x + w)) >= max(48, int(canvas_w * 0.06)):
            best_peek = (i, "right", 0.38)
            break
        if x >= max(48, int(canvas_w * 0.06)):
            best_peek = (i, "left", 0.38)
            break
    if best_peek is None:
        i = valid[0]
        x, y, w, h = cells[i]
        # Peek at the inner seam edge above/beside tile bottom
        edge = "bottom" if (canvas_h - (y + h)) >= 40 else "top"
        best_peek = (i, edge, 0.72)
    res["peek_idx"], res["peek_edge"], res["peek_frac"] = best_peek
    return res


def _draw_shadow_and_sprite(
    canvas_rgb: Any,
    sprite: Any,
    center_xy: Tuple[float, float],
    hop_px: float = 0.0,
) -> None:
    if sprite is None or not PIL_AVAILABLE or Image is None or ImageDraw is None or ImageFilter is None:
        return
    cx, cy = center_xy
    sx = int(round(cx - sprite.width * 0.5))
    sy = int(round(cy - sprite.height * 0.5 - hop_px))

    foot_y = int(round(cy + sprite.height * 0.39))
    sh_scale = max(0.55, 1.0 - hop_px / 95.0)
    sw = max(14, int(round(sprite.width * 0.36 * sh_scale)))
    sh = max(5, int(round(sw * 0.28)))
    sh_box = Image.new("RGBA", (sw + 14, sh + 14), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_box, "RGBA")
    sd.ellipse((7, 7, 7 + sw, 7 + sh), fill=(22, 30, 44, int(round(64 * sh_scale))))
    sh_box = sh_box.filter(ImageFilter.GaussianBlur(radius=3))
    canvas_rgb.paste(sh_box, (int(round(cx - sh_box.width * 0.5)), foot_y - sh_box.height // 2), sh_box)
    canvas_rgb.paste(sprite, (sx, sy), sprite)


def build_slide_character_bundle(
    mode: str,
    rects: Sequence[Tuple[int, int, int, int]],
    images: Sequence[Any],
    enabled_styles: Any,
    canvas_w: int,
    canvas_h: int,
    exclude_indices: Optional[Sequence[int]] = None,
    seed: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Pre-renders compact head-cropped sprite pose cycles for a slide (`photo-wall` or `grid`)
    so the Pi slideshow loop can animate at ~18 FPS with negligible memory and CPU load.
    Returns `None` if fewer than 1 usable image or PIL is unavailable.
    """
    if not PIL_AVAILABLE or Image is None or not rects or not images:
        return None
    if not any(hasattr(im, "crop") for im in images):
        return None

    styles = normalize_character_anim_styles(enabled_styles)
    rng = random.Random(seed)
    excluded = set(int(i) for i in (exclude_indices or ()))
    valid_indices = [i for i in range(min(len(rects), len(images))) if i not in excluded and hasattr(images[i], "crop")]
    if not valid_indices:
        return None

    m_norm = "photo-wall" if mode == "photo-wall" else "grid"
    min_dim = min(max(240, int(canvas_w)), max(240, int(canvas_h)))
    char_h = max(76, int(round(min_dim * (0.185 if m_norm == "photo-wall" else 0.145))))
    head_px = max(36, int(round(char_h * 0.50)))

    trav_info: Optional[Dict[str, Any]] = None
    peek_info: Optional[Dict[str, Any]] = None

    if m_norm == "photo-wall":
        if len(valid_indices) >= 2:
            ia = valid_indices[0]
            ib = valid_indices[-1]
            t_style = rng.choice(styles)
            t_pal_idx = rng.randrange(len(CHARACTER_PALETTES))
            t_sticker = make_head_sticker(images[ia], head_px)
            if t_sticker is not None:
                # Sample direction phases for smooth cycle
                sa_dict = {"card": rects[ia]}
                sb_dict = {"card": rects[ib]}
                st0 = compute_photo_wall_traveler_state(sa_dict, sb_dict, 0.35, char_h)
                base_facing = st0[6]
                pose_count = 8
                poses_fwd: List[Any] = []
                poses_rev: List[Any] = []
                for pi in range(pose_count):
                    ph = (pi / float(pose_count)) * math.tau
                    sp_f, _ = render_character_sprite(
                        t_sticker,
                        height_px=char_h,
                        walk_phase=ph,
                        wave_amount=0.85,
                        head_tilt_deg=math.sin(ph) * 6.0,
                        facing=base_facing,
                        palette=CHARACTER_PALETTES[t_pal_idx],
                        style=t_style,
                    )
                    sp_r, _ = render_character_sprite(
                        t_sticker,
                        height_px=char_h,
                        walk_phase=ph,
                        wave_amount=0.85,
                        head_tilt_deg=math.sin(ph) * 6.0,
                        facing=-base_facing,
                        palette=CHARACTER_PALETTES[t_pal_idx],
                        style=t_style,
                    )
                    if sp_f is not None:
                        poses_fwd.append(sp_f)
                    if sp_r is not None:
                        poses_rev.append(sp_r)
                if poses_fwd:
                    trav_info = {
                        "from_idx": ia,
                        "to_idx": ib,
                        "style": t_style,
                        "char_h": char_h,
                        "base_facing": base_facing,
                        "poses_fwd": poses_fwd,
                        "poses_rev": poses_rev if poses_rev else poses_fwd,
                        "cycle_ms": 4200,
                        "start_delay_ms": 900,
                    }

        # Peekaboo buddy for single-card or >=3-card wall
        if len(valid_indices) == 1 or len(valid_indices) >= 3:
            p_idx = valid_indices[1] if len(valid_indices) >= 3 else valid_indices[0]
            px_c, py_c, pw_c, ph_c = rects[p_idx]
            if len(valid_indices) == 1:
                p_edge = "right" if (canvas_w - (px_c + pw_c)) >= char_h * 0.55 else "left"
                p_frac = 0.36
            else:
                p_edge = "top" if py_c >= char_h * 0.45 else "right"
                p_frac = 0.74 if p_edge == "top" else 0.38
            p_styles = [s for s in styles if not trav_info or s != trav_info["style"]] or styles
            p_style = rng.choice(p_styles)
            p_pal_idx = (rng.randrange(len(CHARACTER_PALETTES)) + 1) % len(CHARACTER_PALETTES)
            p_head_idx = valid_indices[-1] if (len(valid_indices) >= 3 and p_idx != valid_indices[-1]) else p_idx
            p_sticker = make_head_sticker(images[p_head_idx], max(34, int(round(char_h * 0.48))))
            if p_sticker is not None:
                p_facing = compute_peekaboo_position(rects[p_idx], 0.9, char_h, edge=p_edge, edge_frac=p_frac)[2]
                p_poses: List[Any] = []
                for pi in range(6):
                    ph = (pi / 6.0) * math.tau
                    sp, _ = render_character_sprite(
                        p_sticker,
                        height_px=max(72, int(round(char_h * 0.92))),
                        walk_phase=ph,
                        wave_amount=0.95,
                        head_tilt_deg=math.sin(ph) * 6.5,
                        facing=p_facing,
                        palette=CHARACTER_PALETTES[p_pal_idx],
                        style=p_style,
                    )
                    if sp is not None:
                        p_poses.append(sp)
                if p_poses:
                    peek_info = {
                        "card_idx": p_idx,
                        "edge": p_edge,
                        "edge_frac": p_frac,
                        "style": p_style,
                        "char_h": max(72, int(round(char_h * 0.92))),
                        "poses": p_poses,
                        "cycle_ms": 3400,
                        "start_delay_ms": 1000,
                    }
    else:
        roles = select_grid_character_roles(rects, canvas_w, canvas_h, exclude_indices=excluded)
        if "from_idx" in roles and "to_idx" in roles:
            ia, ib = roles["from_idx"], roles["to_idx"]
            t_style = rng.choice(styles)
            t_pal_idx = rng.randrange(len(CHARACTER_PALETTES))
            t_sticker = make_head_sticker(images[ia], head_px)
            if t_sticker is not None:
                st0 = compute_grid_traveler_state(rects[ia], rects[ib], 0.5, char_h, canvas_w, canvas_h)
                base_facing = st0[6]
                pose_count = 8
                poses_fwd = []
                for pi in range(pose_count):
                    ph = (pi / float(pose_count)) * math.tau
                    sp_f, _ = render_character_sprite(
                        t_sticker,
                        height_px=char_h,
                        walk_phase=ph,
                        wave_amount=0.90,
                        head_tilt_deg=math.sin(ph) * 6.5,
                        facing=base_facing,
                        palette=CHARACTER_PALETTES[t_pal_idx],
                        style=t_style,
                    )
                    if sp_f is not None:
                        poses_fwd.append(sp_f)
                if poses_fwd:
                    trav_info = {
                        "from_idx": ia,
                        "to_idx": ib,
                        "style": t_style,
                        "char_h": char_h,
                        "base_facing": base_facing,
                        "poses_fwd": poses_fwd,
                        "poses_rev": poses_fwd,
                        "cycle_ms": 4000,
                        "start_delay_ms": 450,
                    }
        elif "peek_idx" in roles:
            p_idx = roles["peek_idx"]
            p_edge = roles["peek_edge"]
            p_frac = roles["peek_frac"]
            p_style = rng.choice(styles)
            p_pal_idx = rng.randrange(len(CHARACTER_PALETTES))
            p_sticker = make_head_sticker(images[p_idx], head_px)
            if p_sticker is not None:
                p_facing = compute_peekaboo_position(rects[p_idx], 0.9, char_h, edge=p_edge, edge_frac=p_frac)[2]
                p_poses = []
                for pi in range(6):
                    ph = (pi / 6.0) * math.tau
                    sp, _ = render_character_sprite(
                        p_sticker,
                        height_px=char_h,
                        walk_phase=ph,
                        wave_amount=0.95,
                        head_tilt_deg=math.sin(ph) * 6.5,
                        facing=p_facing,
                        palette=CHARACTER_PALETTES[p_pal_idx],
                        style=p_style,
                    )
                    if sp is not None:
                        p_poses.append(sp)
                if p_poses:
                    peek_info = {
                        "card_idx": p_idx,
                        "edge": p_edge,
                        "edge_frac": p_frac,
                        "style": p_style,
                        "char_h": char_h,
                        "poses": p_poses,
                        "cycle_ms": 3400,
                        "start_delay_ms": 300,
                    }

    if trav_info is None and peek_info is None:
        return None

    return {
        "mode": m_norm,
        "canvas_w": int(canvas_w),
        "canvas_h": int(canvas_h),
        "rects": [tuple(int(v) for v in r) for r in rects],
        "traveler": trav_info,
        "peek": peek_info,
    }


def stamp_static_character_on_pil(
    canvas_rgb: Any,
    mode: str,
    rects: Sequence[Tuple[int, int, int, int]],
    images: Sequence[Any],
    enabled_styles: Any,
    exclude_indices: Optional[Sequence[int]] = None,
    seed: Optional[int] = None,
    wall_card_sprites: Optional[Sequence[Tuple[Any, int, int]]] = None,
) -> Any:
    """
    Composites a representative frame of enabled 2D character(s) onto a static PIL
    slide (used by Web Frame `/api/webframe/slide.jpg`).
    """
    if canvas_rgb is None or not PIL_AVAILABLE or not rects or not images:
        return canvas_rgb
    cw, ch = canvas_rgb.size
    bundle = build_slide_character_bundle(
        mode=mode,
        rects=rects,
        images=images,
        enabled_styles=enabled_styles,
        canvas_w=cw,
        canvas_h=ch,
        exclude_indices=exclude_indices,
        seed=seed,
    )
    if not bundle:
        return canvas_rgb

    peek = bundle.get("peek")
    if peek and peek.get("poses"):
        c_idx = int(peek["card_idx"])
        p_rect = bundle["rects"][c_idx]
        px, py, _ = compute_peekaboo_position(
            p_rect, 0.92, peek["char_h"], edge=peek["edge"], edge_frac=peek["edge_frac"]
        )
        tile_patch = None
        if bundle["mode"] == "grid":
            rx, ry, rw, rh = p_rect
            tile_patch = (rx, ry, canvas_rgb.crop((rx, ry, rx + rw, ry + rh)))
        _draw_shadow_and_sprite(canvas_rgb, peek["poses"][0], (px, py), hop_px=0.0)
        if tile_patch is not None:
            canvas_rgb.paste(tile_patch[2], (tile_patch[0], tile_patch[1]))
        elif wall_card_sprites and c_idx < len(wall_card_sprites):
            for k in range(c_idx, len(wall_card_sprites)):
                sp, dx, dy = wall_card_sprites[k]
                if sp is not None:
                    canvas_rgb.paste(sp, (int(dx), int(dy)), sp)

    trav = bundle.get("traveler")
    if trav and trav.get("poses_fwd"):
        ra = bundle["rects"][trav["from_idx"]]
        rb = bundle["rects"][trav["to_idx"]]
        if bundle["mode"] == "photo-wall":
            pos, hop, _, _, _, _, facing = compute_photo_wall_traveler_state(
                {"card": ra}, {"card": rb}, 0.42, trav["char_h"]
            )
        else:
            pos, hop, _, _, _, _, facing = compute_grid_traveler_state(
                ra, rb, 0.48, trav["char_h"], cw, ch
            )
        poses = trav["poses_fwd"] if facing == trav["base_facing"] else trav["poses_rev"]
        _draw_shadow_and_sprite(canvas_rgb, poses[2 % len(poses)], pos, hop_px=hop)

    return canvas_rgb
