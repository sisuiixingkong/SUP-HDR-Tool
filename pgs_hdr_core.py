"""Core Blu-ray PGS (.sup) parser, analyzer, preview renderer, and lossless HDR/SDR converter.

Pure Python (no external dependencies required). All non-PDS segments are copied
byte-for-byte during conversion, keeping bitmap shapes, positions, timestamps,
animations, and alpha transparency 100% intact.
"""

from __future__ import annotations

import collections
import dataclasses
import math
import os
import struct
from typing import Callable, Dict, List, Optional, Tuple

# PGS segment types
SEG_PDS = 0x14  # Palette Definition Segment
SEG_ODS = 0x15  # Object Definition Segment
SEG_PCS = 0x16  # Presentation Composition Segment
SEG_WDS = 0x17  # Window Definition Segment
SEG_END = 0x80  # End of Display Set Segment

# ST.2084 PQ constants
_PQ_M1 = 0.1593017578125      # 2610 / 16384
_PQ_M2 = 78.84375             # 2523 / 32
_PQ_C1 = 0.8359375            # 3424 / 4096
_PQ_C2 = 18.8515625           # 2413 / 128
_PQ_C3 = 18.6875              # 2392 / 128

# YCbCr luma/chroma coefficients (Kr, Kb)
_MATRICES = {
    "bt709": (0.2126, 0.0722),
    "bt601": (0.2990, 0.1140),
    "bt2020": (0.2627, 0.0593),
}


# Standard Blu-ray PGS frame-rate codes: code -> (num, den, label)
FPS_MAP: Dict[int, Tuple[int, int, str]] = {
    0x10: (24000, 1001, "23.976"),
    0x20: (24, 1, "24"),
    0x30: (25, 1, "25"),
    0x40: (30000, 1001, "29.97"),
    0x60: (50, 1, "50"),
    0x70: (60000, 1001, "59.94"),
}


DEFAULT_TARGET_NITS = 203.0  # ITU-R BT.2408 reference white


@dataclasses.dataclass
class ConvertConfig:
    """User-configurable conversion parameters."""

    mode: str = "sdr_to_hdr"        # "sdr_to_hdr" | "hdr_adjust" | "hdr_to_sdr"
    # SDR -> HDR
    peak_nits: float = 584.0
    input_gamma: float = 2.4
    input_matrix: str = "bt709"     # "bt709" | "bt601"
    convert_to_bt2020: bool = True
    # HDR adjust
    hdr_gain: float = 2.97
    # HDR -> SDR
    sdr_ref_nits: float = 203.0
    output_gamma: float = 2.4
    convert_to_bt709: bool = True
    # Shared
    neutral_snap_tol: int = 0       # 0 = off; 5 = snap near-neutral grays to pure neutral (Cr=Cb=128)
    fix_frame_timing: bool = False  # Snap drifted PTS/DTS to exact frame grid minus pad to prevent MKV 1ms stutter
    timing_pad_ms: float = 1.0
    saturation_boost: float = 1.0   # Luminance-preserving chroma multiplier (e.g. 1.05 HDR10 / 1.15 DV)
    midtone_gamma_scale: float = 1.0  # Midtone gamma factor (e.g. 0.96 HDR10 / 0.92 DV)
    output_tag: str = ""            # Optional filename tag e.g. "HDR10" or "DV"


@dataclasses.dataclass
class SampleFrame:
    """A decoded representative subtitle frame for real-time GUI preview."""

    pts_sec: float
    canvas_w: int
    canvas_h: int
    crop_w: int
    crop_h: int
    indexed: bytes                  # crop_w * crop_h palette indices (0..255)
    palette: Dict[int, Tuple[int, int, int, int]]  # id -> (Y, Cr, Cb, A)
    main_y: int
    max_y: int
    label: str = ""


@dataclasses.dataclass
class SupAnalysis:
    """Summary metrics and sample frames from analyzing a .sup file."""

    path: str
    size_bytes: int
    resolution: Tuple[int, int]
    fps_code: int
    duration_sec: float
    pcs_count: int
    pds_count: int
    ods_count: int
    max_y_overall: int
    typical_y: int
    is_likely_hdr: bool
    diagnosis: str
    recommended_mode: str
    recommended_peak_nits: float
    recommended_hdr_gain: float
    sample_frames: List[SampleFrame] = dataclasses.field(default_factory=list)
    white_share: float = 0.0
    probe_method: str = ""
    fps_label: str = "23.976"
    motion_frames: int = 0
    late_frames: int = 0
    late_pct: float = 0.0
    avg_offset_ms: float = 0.0
    max_offset_ms: float = 0.0
    recommend_fix_timing: bool = False
    timing_summary: str = ""


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _clamp_int(v: float, lo: int, hi: int) -> int:
    iv = int(round(v))
    return lo if iv < lo else (hi if iv > hi else iv)


def ycbcr_to_rgb(y: int, cr: int, cb: int, matrix: str = "bt709") -> Tuple[float, float, float]:
    """Limited-range 8-bit YCbCr -> normalized R'G'B' in [0, 1]."""
    kr, kb = _MATRICES.get(matrix, _MATRICES["bt709"])
    kg = 1.0 - kr - kb
    yn = (y - 16.0) / 219.0
    cbn = (cb - 128.0) / 224.0
    crn = (cr - 128.0) / 224.0
    r = yn + 2.0 * (1.0 - kr) * crn
    b = yn + 2.0 * (1.0 - kb) * cbn
    g = yn - (2.0 * kr * (1.0 - kr) / kg) * crn - (2.0 * kb * (1.0 - kb) / kg) * cbn
    return (_clamp(r, 0.0, 1.0), _clamp(g, 0.0, 1.0), _clamp(b, 0.0, 1.0))


def rgb_to_ycbcr(r: float, g: float, b: float, matrix: str = "bt2020") -> Tuple[int, int, int]:
    """Normalized R'G'B' in [0, 1] -> limited-range 8-bit (Y, Cr, Cb)."""
    kr, kb = _MATRICES.get(matrix, _MATRICES["bt2020"])
    kg = 1.0 - kr - kb
    r = _clamp(r, 0.0, 1.0)
    g = _clamp(g, 0.0, 1.0)
    b = _clamp(b, 0.0, 1.0)
    yn = kr * r + kg * g + kb * b
    cbn = (b - yn) / (2.0 * (1.0 - kb))
    crn = (r - yn) / (2.0 * (1.0 - kr))
    y = _clamp_int(16.0 + 219.0 * yn, 16, 235)
    cb = _clamp_int(128.0 + 224.0 * cbn, 16, 240)
    cr = _clamp_int(128.0 + 224.0 * crn, 16, 240)
    return (y, cr, cb)


def pq_eotf_nits(v: float) -> float:
    """ST.2084 PQ signal [0, 1] -> absolute luminance in nits [0, 10000]."""
    v = _clamp(v, 0.0, 1.0)
    if v <= 0.0:
        return 0.0
    vp = v ** (1.0 / _PQ_M2)
    num = vp - _PQ_C1
    if num <= 0.0:
        return 0.0
    den = _PQ_C2 - _PQ_C3 * vp
    if den <= 0.0:
        return 10000.0
    return 10000.0 * ((num / den) ** (1.0 / _PQ_M1))


def pq_oetf_from_nits(nits: float) -> float:
    """Absolute luminance in nits [0, 10000] -> ST.2084 PQ signal [0, 1]."""
    l_val = _clamp(nits / 10000.0, 0.0, 1.0)
    if l_val <= 0.0:
        return 0.0
    lp = l_val ** _PQ_M1
    return _clamp(((_PQ_C1 + _PQ_C2 * lp) / (1.0 + _PQ_C3 * lp)) ** _PQ_M2, 0.0, 1.0)


def bt709_to_bt2020_linear(r: float, g: float, b: float) -> Tuple[float, float, float]:
    """ITU-R BT.2087 linear gamut conversion BT.709 -> BT.2020."""
    r2 = 0.6274039 * r + 0.3292830 * g + 0.0433131 * b
    g2 = 0.0690973 * r + 0.9195404 * g + 0.0113623 * b
    b2 = 0.0163914 * r + 0.0880133 * g + 0.8955953 * b
    return (max(0.0, r2), max(0.0, g2), max(0.0, b2))


def bt2020_to_bt709_linear(r: float, g: float, b: float) -> Tuple[float, float, float]:
    """ITU-R BT.2087 linear gamut conversion BT.2020 -> BT.709."""
    r7 = 1.6604910 * r - 0.5876411 * g - 0.0728499 * b
    g7 = -0.1245505 * r + 1.1328999 * g - 0.0083494 * b
    b7 = -0.0181508 * r - 0.1005789 * g + 1.1187297 * b
    return (max(0.0, r7), max(0.0, g7), max(0.0, b7))


def _signed_cbrt(x: float) -> float:
    return math.copysign(abs(x) ** (1.0 / 3.0), x) if x != 0.0 else 0.0


def oklab_from_linear_709(r: float, g: float, b: float) -> Tuple[float, float, float]:
    """Linear BT.709 RGB (white = 1) -> Oklab (L, a, b)."""
    l = _signed_cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m = _signed_cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s = _signed_cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (
        0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s,
    )


def linear_709_from_oklab(ll: float, a: float, b: float) -> Tuple[float, float, float]:
    """Oklab (L, a, b) -> linear BT.709 RGB."""
    l = (ll + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (ll - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (ll - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def clip_to_709_oklab(r: float, g: float, b: float) -> Tuple[float, float, float]:
    """Hue-preserving gamut mapping into BT.709 [0, 1]^3 via Oklab.

    Step 1: If any component < 0 (out of BT.709 gamut), preserve lightness L and hue,
            bisect saturation S = C/L down to the exact BT.709 boundary.
    Step 2: If any component > 1 (brighter than white), divide all 3 components by
            max(r, g, b) — strictly preserving hue and saturation C/L.
    """
    eps = 1e-9
    if -eps <= r <= 1.0 + eps and -eps <= g <= 1.0 + eps and -eps <= b <= 1.0 + eps:
        return (_clamp(r, 0.0, 1.0), _clamp(g, 0.0, 1.0), _clamp(b, 0.0, 1.0))

    ll, a, ob = oklab_from_linear_709(r, g, b)
    if ll <= 0.0:
        return (0.0, 0.0, 0.0)

    rc, gc, bc = r, g, b
    if rc < -eps or gc < -eps or bc < -eps:
        chroma = math.hypot(a, ob)
        if chroma > 1e-9:
            u0 = a / chroma
            u1 = ob / chroma
            # Bisect max saturation along L=1 ray where all linear RGB >= 0
            def _ok(sat: float) -> bool:
                rr, gg, bb = linear_709_from_oklab(1.0, sat * u0, sat * u1)
                return rr >= 0.0 and gg >= 0.0 and bb >= 0.0

            hi = 0.05
            while _ok(hi) and hi < 2.0:
                hi *= 1.25
            lo = hi / 1.25
            for _ in range(48):
                mid = 0.5 * (lo + hi)
                if _ok(mid):
                    lo = mid
                else:
                    hi = mid
            sat = min(chroma / ll, lo)
            rc, gc, bc = linear_709_from_oklab(ll, ll * sat * u0, ll * sat * u1)
            rc = max(0.0, rc)
            gc = max(0.0, gc)
            bc = max(0.0, bc)
        else:
            avg = max(0.0, (rc + gc + bc) / 3.0)
            rc = gc = bc = avg

    mx = max(rc, gc, bc)
    if mx > 1.0:
        inv = 1.0 / mx
        rc *= inv
        gc *= inv
        bc *= inv
    return (_clamp(rc, 0.0, 1.0), _clamp(gc, 0.0, 1.0), _clamp(bc, 0.0, 1.0))


def y_to_hdr_nits(y: int) -> float:
    """Estimate luminance (nits) of an 8-bit limited-range PQ Y code."""
    return pq_eotf_nits(_clamp((y - 16.0) / 219.0, 0.0, 1.0))


def sdr_y_to_linear_fraction(y: int, gamma: float = 2.4) -> float:
    """Fraction of peak white represented by an 8-bit limited-range SDR Y code."""
    return _clamp((y - 16.0) / 219.0, 0.0, 1.0) ** gamma


def peak_for_target_dialogue(typical_y: int, target_nits: float, gamma: float = 2.4) -> float:
    """Compute SDR->HDR peak nits so `typical_y` lands at `target_nits`."""
    frac = max(0.02, sdr_y_to_linear_fraction(typical_y, gamma))
    return _clamp(target_nits / frac, 100.0, 1500.0)


def target_dialogue_for_peak(typical_y: int, peak_nits: float, gamma: float = 2.4) -> float:
    """Compute resulting dialogue nits for a given SDR->HDR peak nits."""
    return sdr_y_to_linear_fraction(typical_y, gamma) * peak_nits


def nits_to_pq_and_y(nits: float) -> Tuple[int, int]:
    """Return (pq_full_0_255, y_limited_16_235) for an absolute luminance in nits."""
    sig = pq_oetf_from_nits(nits)
    return (_clamp_int(sig * 255.0, 0, 255), _clamp_int(16.0 + 219.0 * sig, 16, 235))


def _apply_sat_boost(rl: float, gl: float, bl: float, sat: float, kr: float, kb: float) -> Tuple[float, float, float]:
    """Luminance-preserving linear chroma scaling. Neutral grays remain strictly invariant."""
    if abs(sat - 1.0) <= 1e-6:
        return (rl, gl, bl)
    kg = 1.0 - kr - kb
    y_lin = kr * rl + kg * gl + kb * bl
    return (
        max(0.0, y_lin + (rl - y_lin) * sat),
        max(0.0, y_lin + (gl - y_lin) * sat),
        max(0.0, y_lin + (bl - y_lin) * sat),
    )


def convert_color_entry(y: int, cr: int, cb: int, cfg: ConvertConfig) -> Tuple[int, int, int]:
    """Convert a single (Y, Cr, Cb) palette color according to `cfg`."""
    tol = cfg.neutral_snap_tol
    if tol > 0 and abs(cr - 128) <= tol and abs(cb - 128) <= tol:
        cr = 128
        cb = 128

    if cfg.mode == "sdr_to_hdr":
        r, g, b = ycbcr_to_rgb(y, cr, cb, cfg.input_matrix)
        eff_g = _clamp(cfg.input_gamma * cfg.midtone_gamma_scale, 1.0, 4.0)
        peak = _clamp(cfg.peak_nits, 10.0, 10000.0)
        rl = r ** eff_g
        gl = g ** eff_g
        bl = b ** eff_g
        kr, kb = _MATRICES.get(cfg.input_matrix, _MATRICES["bt709"])
        rl, gl, bl = _apply_sat_boost(rl, gl, bl, cfg.saturation_boost, kr, kb)
        rl *= peak
        gl *= peak
        bl *= peak
        if cfg.convert_to_bt2020:
            rl, gl, bl = bt709_to_bt2020_linear(rl, gl, bl)
        rp = pq_oetf_from_nits(rl)
        gp = pq_oetf_from_nits(gl)
        bp = pq_oetf_from_nits(bl)
        return rgb_to_ycbcr(rp, gp, bp, "bt2020" if cfg.convert_to_bt2020 else cfg.input_matrix)

    if cfg.mode == "hdr_adjust":
        r, g, b = ycbcr_to_rgb(y, cr, cb, "bt2020")
        gain = _clamp(cfg.hdr_gain, 0.05, 10.0)
        rl = _clamp(pq_eotf_nits(r) * gain, 0.0, 10000.0)
        gl = _clamp(pq_eotf_nits(g) * gain, 0.0, 10000.0)
        bl = _clamp(pq_eotf_nits(b) * gain, 0.0, 10000.0)
        mid_g = cfg.midtone_gamma_scale
        if abs(mid_g - 1.0) > 1e-6:
            ref = 203.0
            rl = _clamp(ref * ((rl / ref) ** mid_g), 0.0, 10000.0) if rl > 0.0 else 0.0
            gl = _clamp(ref * ((gl / ref) ** mid_g), 0.0, 10000.0) if gl > 0.0 else 0.0
            bl = _clamp(ref * ((bl / ref) ** mid_g), 0.0, 10000.0) if bl > 0.0 else 0.0
        rl, gl, bl = _apply_sat_boost(rl, gl, bl, cfg.saturation_boost, 0.2627, 0.0593)
        return rgb_to_ycbcr(
            pq_oetf_from_nits(rl),
            pq_oetf_from_nits(gl),
            pq_oetf_from_nits(bl),
            "bt2020",
        )

    if cfg.mode == "hdr_to_sdr":
        r, g, b = ycbcr_to_rgb(y, cr, cb, "bt2020")
        ref = _clamp(cfg.sdr_ref_nits, 10.0, 2000.0)
        rl = pq_eotf_nits(r) / ref
        gl = pq_eotf_nits(g) / ref
        bl = pq_eotf_nits(b) / ref
        if cfg.convert_to_bt709:
            rl, gl, bl = bt2020_to_bt709_linear(rl, gl, bl)
            rl, gl, bl = clip_to_709_oklab(rl, gl, bl)
        else:
            rl, gl, bl = clip_to_709_oklab(rl, gl, bl)
        inv_g = 1.0 / max(1.0, cfg.output_gamma)
        rs = rl ** inv_g
        gs = gl ** inv_g
        bs = bl ** inv_g
        return rgb_to_ycbcr(rs, gs, bs, "bt709")

    raise ValueError(f"Unknown mode: {cfg.mode}")


def compute_calibration_swatches(
    cfg: ConvertConfig,
    typical_y: int = 235,
    preview_white_nits: float = 203.0,
) -> Tuple[List[Tuple[Tuple[int, int, int], Tuple[int, int, int]]], int, int]:
    """Compute 4 split-pill swatches (White, Yellow, Blue, Gray) for live calibration UI.

    Returns ([(conv_rgb8, orig_rgb8), ...], white_pq_full, white_y_limited).
    """
    wy = max(120, min(235, int(typical_y)))
    gy = max(60, min(140, int(round(16 + (wy - 16) * 0.42))))
    samples = [
        (wy, 128, 128),   # White (dialogue body white)
        (200, 140, 85),   # Warm yellow highlight
        (130, 102, 200),  # Sky blue
        (gy, 128, 128),   # Soft gray
    ]
    out: List[Tuple[Tuple[int, int, int], Tuple[int, int, int]]] = []
    white_y_lim = 141
    white_pq_full = 145
    is_hdr_out = output_is_hdr(cfg)

    for idx, (y, cr, cb) in enumerate(samples):
        # Original SDR swatch color
        ro, go, bo = ycbcr_to_rgb(y, cr, cb, cfg.input_matrix if cfg.mode == "sdr_to_hdr" else "bt709")
        orig_rgb = (_clamp_int(ro * 255.0, 0, 255), _clamp_int(go * 255.0, 0, 255), _clamp_int(bo * 255.0, 0, 255))

        ny, ncr, ncb = convert_color_entry(y, cr, cb, cfg)
        if idx == 0:
            white_y_lim = ny
            white_pq_full = _clamp_int(((ny - 16.0) / 219.0) * 255.0, 0, 255)
        if is_hdr_out:
            rp, gp, bp = ycbcr_to_rgb(ny, ncr, ncb, "bt2020" if cfg.convert_to_bt2020 else cfg.input_matrix)
            rl, gl, bl = pq_eotf_nits(rp), pq_eotf_nits(gp), pq_eotf_nits(bp)
            r7, g7, b7 = bt2020_to_bt709_linear(rl, gl, bl)
            rd = _display_tonemap_linear(r7 / preview_white_nits) ** (1.0 / 2.2)
            gd = _display_tonemap_linear(g7 / preview_white_nits) ** (1.0 / 2.2)
            bd = _display_tonemap_linear(b7 / preview_white_nits) ** (1.0 / 2.2)
        else:
            rd, gd, bd = ycbcr_to_rgb(ny, ncr, ncb, "bt709")
        conv_rgb = (_clamp_int(rd * 255.0, 0, 255), _clamp_int(gd * 255.0, 0, 255), _clamp_int(bd * 255.0, 0, 255))
        out.append((conv_rgb, orig_rgb))
    return (out, white_pq_full, white_y_lim)


def convert_palette(
    palette: Dict[int, Tuple[int, int, int, int]],
    cfg: ConvertConfig,
) -> Dict[int, Tuple[int, int, int, int]]:
    """Return a converted copy of a palette dictionary (id -> (Y, Cr, Cb, A))."""
    out: Dict[int, Tuple[int, int, int, int]] = {}
    cache: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
    for cid, (y, cr, cb, a) in palette.items():
        if a == 0:
            out[cid] = (y, cr, cb, 0)
            continue
        key = (y, cr, cb)
        mapped = cache.get(key)
        if mapped is None:
            mapped = convert_color_entry(y, cr, cb, cfg)
            cache[key] = mapped
        out[cid] = (mapped[0], mapped[1], mapped[2], a)
    return out


def output_is_hdr(cfg: ConvertConfig, source_is_hdr: bool = False) -> bool:
    """Whether the converted output represents HDR PQ colors."""
    if cfg.mode == "sdr_to_hdr":
        return True
    if cfg.mode == "hdr_adjust":
        return True
    if cfg.mode == "hdr_to_sdr":
        return False
    return source_is_hdr


def suggest_suffix(cfg: ConvertConfig) -> str:
    """Generate a clear, descriptive output filename suffix."""
    timing_only = (
        cfg.mode == "hdr_adjust"
        and abs(cfg.hdr_gain - 1.0) < 1e-6
        and abs(cfg.saturation_boost - 1.0) < 1e-6
        and abs(cfg.midtone_gamma_scale - 1.0) < 1e-6
        and cfg.neutral_snap_tol == 0
        and cfg.fix_frame_timing
    )
    if timing_only:
        return ".sync"
    tag = cfg.output_tag.strip()
    if cfg.mode == "sdr_to_hdr":
        prefix = tag if tag else "HDR"
        parts = [f"{prefix}_{int(round(cfg.peak_nits))}nit"]
    elif cfg.mode == "hdr_adjust":
        prefix = tag if tag else "HDR"
        parts = [f"{prefix}_x{cfg.hdr_gain:.2f}"]
    else:
        parts = [f"SDR_{int(round(cfg.sdr_ref_nits))}nit"]
    if cfg.neutral_snap_tol > 0:
        parts.append("pureW")
    if cfg.fix_frame_timing:
        parts.append("sync")
    return "." + "_".join(parts)


def snap_pts_to_grid(
    pts_ticks: int,
    num: int,
    den: int,
    pad_ms: float = 1.0,
    max_snap_ms: float = 15.0,
) -> int:
    """Snap a 90 kHz PGS PTS tick onto the exact video frame grid minus `pad_ms`."""
    if pts_ticks <= 0:
        return pts_ticks
    t = pts_ticks / 90000.0
    k = round(t * num / den)
    grid_t = k * den / num
    if abs((t - grid_t) * 1000.0) <= max_snap_ms:
        return max(0, int(round((grid_t - pad_ms / 1000.0) * 90000.0)))
    return pts_ticks


def format_timestamp(sec: float) -> str:
    """Format seconds as MM:SS.ss or H:MM:SS.ss."""
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    if h > 0:
        return f"{h}:{m:02d}:{s:05.2f}"
    return f"{m:02d}:{s:05.2f}"


def count_rle_pixels(rle: bytes) -> Dict[int, int]:
    """Zero-allocation Blu-ray PGS RLE pixel histogram counter (color_id -> count)."""
    counts: Dict[int, int] = {}
    i = 0
    n = len(rle)
    while i < n:
        b = rle[i]
        i += 1
        if b != 0:
            counts[b] = counts.get(b, 0) + 1
            continue
        if i >= n:
            break
        b2 = rle[i]
        i += 1
        if b2 == 0:
            continue
        flag = b2 >> 6
        if flag == 0:
            continue  # run of transparent/index 0
        if flag == 1:
            if i >= n:
                break
            i += 1
            continue  # run of transparent/index 0
        if flag == 2:
            if i >= n:
                break
            run_len = b2 & 0x3F
            color = rle[i]
            i += 1
            if color != 0 and run_len > 0:
                counts[color] = counts.get(color, 0) + run_len
        else:
            if i + 1 >= n:
                break
            run_len = ((b2 & 0x3F) << 8) | rle[i]
            color = rle[i + 1]
            i += 2
            if color != 0 and run_len > 0:
                counts[color] = counts.get(color, 0) + run_len
    return counts


class WhiteProbe:
    """Area-weighted neutral body-white detector (inspired by SubVox's white.rs)."""

    def __init__(self) -> None:
        self.bins = [0] * 256
        self.total_neutral = 0

    def add_ycbcr(self, y: int, cr: int, cb: int, alpha: int, weight: int) -> None:
        if weight <= 0 or alpha < 200:
            return
        if abs(cr - 128) <= 2 and abs(cb - 128) <= 2:
            self.bins[y] += weight
            self.total_neutral += weight

    def body_white(self) -> Optional[Tuple[int, float]]:
        """Return (body_white_y, share_of_neutral) or None if unreliable."""
        if self.total_neutral <= 0:
            return None
        floor = max(1, int(math.ceil(self.total_neutral * 0.001)))
        top_y = -1
        for y in range(255, 15, -1):
            if self.bins[y] >= floor:
                top_y = y
                break
        if top_y < 16:
            return None
        lo_y = (top_y + 16) // 2
        best_y = -1
        best_w = -1
        for y in range(lo_y, top_y + 1):
            w = self.bins[y]
            # Break ties toward brighter Y
            if w >= best_w:
                best_w = w
                best_y = y
        if best_y < 0 or (best_y - 16.0) / 219.0 < 0.30:
            return None
        return (best_y, best_w / float(self.total_neutral))


def _probe_display_set(data: bytes, start_pos: int, probe: WhiteProbe) -> None:
    """Accumulate area-weighted opaque neutral pixels from one display set into `probe`."""
    n = len(data)
    pos = start_pos
    palettes: Dict[int, Dict[int, Tuple[int, int, int, int]]] = {}
    ods_chunks: Dict[int, bytearray] = {}
    target_pal_id: Optional[int] = None
    target_obj_ids: List[int] = []

    while pos + 13 <= n:
        if data[pos:pos + 2] != b"PG":
            break
        _, _, stype, ssize = struct.unpack_from(">IIBH", data, pos + 2)
        pay_start = pos + 13
        pay_end = pay_start + ssize
        if pay_end > n:
            break
        if stype == SEG_PCS:
            if target_pal_id is not None:
                break
            if ssize >= 11:
                target_pal_id = data[pay_start + 9]
                num_objs = data[pay_start + 10]
                for oi in range(num_objs):
                    off = pay_start + 11 + oi * 8
                    if off + 2 <= pay_end:
                        target_obj_ids.append(struct.unpack_from(">H", data, off)[0])
        elif stype == SEG_PDS and ssize >= 2:
            pid = data[pay_start]
            entries: Dict[int, Tuple[int, int, int, int]] = {}
            for i in range(pay_start + 2, pay_end - 4, 5):
                cid, y, cr, cb, a = data[i:i + 5]
                entries[cid] = (y, cr, cb, a)
            palettes[pid] = entries
        elif stype == SEG_ODS and ssize >= 4:
            oid = struct.unpack_from(">H", data, pay_start)[0]
            seq_flag = data[pay_start + 3]
            if seq_flag & 0x80:
                if ssize >= 11:
                    ods_chunks[oid] = bytearray(data[pay_start + 11:pay_end])
            else:
                buf = ods_chunks.get(oid)
                if buf is not None:
                    buf.extend(data[pay_start + 4:pay_end])
        elif stype == SEG_END:
            break
        pos = pay_end

    if not palettes or not ods_chunks:
        return
    pal = palettes.get(target_pal_id) if target_pal_id is not None else None
    if not pal:
        pal = next(iter(palettes.values()))
    oids = [oid for oid in target_obj_ids if oid in ods_chunks] or list(ods_chunks.keys())
    for oid in oids:
        hist = count_rle_pixels(bytes(ods_chunks[oid]))
        for cid, cnt in hist.items():
            entry = pal.get(cid)
            if entry is not None:
                probe.add_ycbcr(entry[0], entry[1], entry[2], entry[3], cnt)


def decode_pgs_rle(rle: bytes, width: int, height: int) -> bytes:
    """Decode Blu-ray PGS RLE bitmap data into `width * height` palette indices."""
    total = width * height
    if total <= 0:
        return b""
    out = bytearray(total)
    pos = 0
    i = 0
    n = len(rle)
    row_start = 0

    while i < n and pos < total:
        b = rle[i]
        i += 1
        if b != 0:
            out[pos] = b
            pos += 1
            continue
        if i >= n:
            break
        b2 = rle[i]
        i += 1
        if b2 == 0:
            # End of line
            row_start += width
            if row_start > pos:
                pos = row_start
            else:
                # In case line already reached/exceeded width
                rem = pos % width
                if rem:
                    pos += width - rem
                row_start = pos
            continue
        flag = b2 >> 6
        if flag == 0:
            run_len = b2 & 0x3F
            pos += run_len
        elif flag == 1:
            if i >= n:
                break
            run_len = ((b2 & 0x3F) << 8) | rle[i]
            i += 1
            pos += run_len
        elif flag == 2:
            if i >= n:
                break
            run_len = b2 & 0x3F
            color = rle[i]
            i += 1
            end = min(total, pos + run_len)
            if end > pos:
                out[pos:end] = bytes([color]) * (end - pos)
            pos = end
        else:
            if i + 1 >= n:
                break
            run_len = ((b2 & 0x3F) << 8) | rle[i]
            color = rle[i + 1]
            i += 2
            end = min(total, pos + run_len)
            if end > pos:
                out[pos:end] = bytes([color]) * (end - pos)
            pos = end
    return bytes(out)


def _crop_indexed(
    indexed: bytes,
    w: int,
    h: int,
    palette: Dict[int, Tuple[int, int, int, int]],
    pad: int = 12,
) -> Optional[Tuple[int, int, bytes, int, int]]:
    """Crop an indexed bitmap tightly around visible pixels (alpha >= 16).

    Returns (crop_w, crop_h, cropped_bytes, main_y, max_y), or None if blank.
    """
    if not indexed or w <= 0 or h <= 0:
        return None
    visible_ids = {cid for cid, rgba in palette.items() if rgba[3] >= 16}
    if not visible_ids:
        return None
    opaque_y = {cid: rgba[0] for cid, rgba in palette.items() if rgba[3] >= 128}

    # Find row bounds quickly
    min_y = h
    max_y_row = -1
    min_x = w
    max_x_row = -1
    y_counts: collections.Counter[int] = collections.Counter()
    max_luma = 0

    for row in range(h):
        row_off = row * w
        row_bytes = indexed[row_off:row_off + w]
        if not any(row_bytes):
            continue
        # Check if any visible pixel exists in this row
        row_min_x = -1
        row_max_x = -1
        for col, cid in enumerate(row_bytes):
            if cid in visible_ids:
                if row_min_x == -1:
                    row_min_x = col
                row_max_x = col
                yv = opaque_y.get(cid)
                if yv is not None:
                    y_counts[yv] += 1
                    if yv > max_luma:
                        max_luma = yv
        if row_min_x != -1:
            if row < min_y:
                min_y = row
            max_y_row = row
            if row_min_x < min_x:
                min_x = row_min_x
            if row_max_x > max_x_row:
                max_x_row = row_max_x

    if max_y_row < min_y or max_x_row < min_x or not y_counts:
        return None

    x0 = max(0, min_x - pad)
    y0 = max(0, min_y - pad)
    x1 = min(w, max_x_row + 1 + pad)
    y1 = min(h, max_y_row + 1 + pad)
    cw = x1 - x0
    ch = y1 - y0
    cropped = bytearray(cw * ch)
    for r in range(ch):
        src_off = (y0 + r) * w + x0
        dst_off = r * cw
        cropped[dst_off:dst_off + cw] = indexed[src_off:src_off + cw]

    # Pick dominant bright color as main_y (ignore black outlines Y < 40)
    bright_counts = {yv: cnt for yv, cnt in y_counts.items() if yv >= 40}
    if bright_counts:
        main_y = max(bright_counts.items(), key=lambda kv: kv[1])[0]
    else:
        main_y = max_luma
    return (cw, ch, bytes(cropped), main_y, max_luma)


def _extract_sample_frame(
    data: bytes,
    start_pos: int,
    pts_sec: float,
    canvas_w: int,
    canvas_h: int,
    label: str,
) -> Optional[SampleFrame]:
    """Decode one complete display set starting at `start_pos` (a PCS segment)."""
    n = len(data)
    pos = start_pos
    palettes: Dict[int, Dict[int, Tuple[int, int, int, int]]] = {}
    ods_chunks: Dict[int, bytearray] = {}
    ods_dims: Dict[int, Tuple[int, int]] = {}
    target_pal_id: Optional[int] = None
    target_obj_id: Optional[int] = None

    while pos + 13 <= n:
        if data[pos:pos + 2] != b"PG":
            break
        _, _, stype, ssize = struct.unpack_from(">IIBH", data, pos + 2)
        pay_start = pos + 13
        pay_end = pay_start + ssize
        if pay_end > n:
            break
        payload = data[pay_start:pay_end]
        pos = pay_end

        if stype == SEG_PCS:
            if target_pal_id is not None:
                # Reached next display set without END
                break
            if len(payload) >= 11:
                canvas_w, canvas_h = struct.unpack_from(">HH", payload, 0)
                target_pal_id = payload[9]
                num_objs = payload[10]
                if num_objs >= 1 and len(payload) >= 19:
                    target_obj_id = struct.unpack_from(">H", payload, 11)[0]
        elif stype == SEG_PDS and len(payload) >= 2:
            pid = payload[0]
            entries: Dict[int, Tuple[int, int, int, int]] = {}
            for i in range(2, len(payload) - 4, 5):
                cid, y, cr, cb, a = payload[i:i + 5]
                entries[cid] = (y, cr, cb, a)
            palettes[pid] = entries
        elif stype == SEG_ODS and len(payload) >= 4:
            oid = struct.unpack_from(">H", payload, 0)[0]
            seq_flag = payload[3]
            if seq_flag & 0x80:
                if len(payload) >= 11:
                    ow, oh = struct.unpack_from(">HH", payload, 7)
                    ods_dims[oid] = (ow, oh)
                    ods_chunks[oid] = bytearray(payload[11:])
            else:
                buf = ods_chunks.get(oid)
                if buf is not None:
                    buf.extend(payload[4:])
        elif stype == SEG_END:
            break

    if not palettes or not ods_chunks:
        return None
    pal = palettes.get(target_pal_id) if target_pal_id is not None else None
    if not pal:
        pal = next(iter(palettes.values()))
    oid = target_obj_id if (target_obj_id in ods_chunks) else next(iter(ods_chunks.keys()))
    ow, oh = ods_dims.get(oid, (0, 0))
    if ow <= 0 or oh <= 0:
        return None
    indexed = decode_pgs_rle(bytes(ods_chunks[oid]), ow, oh)
    cropped = _crop_indexed(indexed, ow, oh, pal, pad=12)
    if cropped is None:
        return None
    cw, ch, cbytes, main_y, max_y = cropped
    if max_y < 55:
        return None
    return SampleFrame(
        pts_sec=pts_sec,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        crop_w=cw,
        crop_h=ch,
        indexed=cbytes,
        palette=pal,
        main_y=main_y,
        max_y=max_y,
        label=label,
    )


def analyze_sup_file(path: str, max_samples: int = 10) -> SupAnalysis:
    """Fast single-pass analysis and representative sample frame extraction."""
    size_bytes = os.path.getsize(path)
    with open(path, "rb") as f:
        data = f.read()

    n = len(data)
    pos = 0
    resolutions: collections.Counter[Tuple[int, int]] = collections.Counter()
    fps_codes: collections.Counter[int] = collections.Counter()
    pcs_count = 0
    pds_count = 0
    ods_count = 0
    max_y_overall = 0
    pds_max_ys: List[int] = []
    first_pts: Optional[float] = None
    last_pts = 0.0

    # Record candidate PCS positions (start_pos, pts_sec, cw, ch)
    candidates: List[Tuple[int, float, int, int]] = []
    active_pts_list: List[float] = []
    cur_pcs: Optional[Tuple[int, float, int, int, int]] = None  # (pos, pts, cw, ch, num_objs)

    while pos + 13 <= n:
        if data[pos:pos + 2] != b"PG":
            break
        pts, _, stype, ssize = struct.unpack_from(">IIBH", data, pos + 2)
        pay_start = pos + 13
        pay_end = pay_start + ssize
        if pay_end > n:
            break
        pts_sec = pts / 90000.0
        if first_pts is None:
            first_pts = pts_sec
        last_pts = pts_sec

        if stype == SEG_PCS:
            pcs_count += 1
            if ssize >= 11:
                cw, ch, fr = struct.unpack_from(">HHB", data, pay_start)
                resolutions[(cw, ch)] += 1
                fps_codes[fr] += 1
                num_objs = data[pay_start + 10]
                if num_objs >= 1:
                    active_pts_list.append(pts_sec)
                cur_pcs = (pos, pts_sec, cw, ch, num_objs)
            else:
                cur_pcs = None
        elif stype == SEG_PDS:
            pds_count += 1
            if ssize >= 7:
                local_max = 0
                for i in range(pay_start + 2, pay_end - 4, 5):
                    y = data[i + 1]
                    a = data[i + 4]
                    if a >= 128 and y > local_max:
                        local_max = y
                if local_max > max_y_overall:
                    max_y_overall = local_max
                if local_max >= 45:
                    pds_max_ys.append(local_max)
        elif stype == SEG_ODS:
            ods_count += 1
            if cur_pcs is not None and cur_pcs[4] >= 1:
                # Only append once per PCS
                if not candidates or candidates[-1][0] != cur_pcs[0]:
                    candidates.append((cur_pcs[0], cur_pcs[1], cur_pcs[2], cur_pcs[3]))
                cur_pcs = None

        pos = pay_end

    resolution = resolutions.most_common(1)[0][0] if resolutions else (1920, 1080)
    fps_code = fps_codes.most_common(1)[0][0] if fps_codes else 0x10
    fps_num, fps_den, fps_label = FPS_MAP.get(fps_code, (24000, 1001, "23.976"))
    frame_sec = fps_den / float(fps_num)
    duration_sec = max(0.0, last_pts - (first_pts or 0.0))

    # Detect drifted/late 1-frame motion PTS that will stutter on MKV 1ms rounding
    motion_pts: List[float] = []
    for i in range(1, len(active_pts_list)):
        dt = active_pts_list[i] - active_pts_list[i - 1]
        if 0.7 * frame_sec <= dt <= 1.3 * frame_sec:
            motion_pts.append(active_pts_list[i])
    motion_frames = len(motion_pts)
    late_frames = 0
    offsets_ms: List[float] = []
    for t in motion_pts:
        k = round(t * fps_num / fps_den)
        grid_t = k * fps_den / fps_num
        offsets_ms.append((t - grid_t) * 1000.0)
        if round(t * 1000.0) > round(grid_t * 1000.0):
            late_frames += 1
    late_pct = (late_frames / motion_frames * 100.0) if motion_frames > 0 else 0.0
    avg_offset_ms = (sum(offsets_ms) / len(offsets_ms)) if offsets_ms else 0.0
    max_offset_ms = max(offsets_ms) if offsets_ms else 0.0
    recommend_fix_timing = (motion_frames >= 20) and (late_pct >= 5.0 or max_offset_ms >= 1.5)
    if motion_frames < 20:
        timing_summary = f"{fps_label}fps · 静态对白为主，无需帧微调"
    elif recommend_fix_timing:
        timing_summary = (
            f"{fps_label}fps · 检测到 {late_frames}/{motion_frames} 帧 ({late_pct:.1f}%) 偏晚"
            f"（最大 +{max_offset_ms:.1f}ms），建议防跳帧"
        )
    else:
        timing_summary = f"{fps_label}fps · 帧时序正常（{late_pct:.1f}% 偏晚），无需微调"

    if pds_max_ys:
        fallback_y = collections.Counter(pds_max_ys).most_common(1)[0][0]
    else:
        fallback_y = max_y_overall

    # Area-weighted neutral body-white detection across up to 120 evenly spaced display sets
    probe = WhiteProbe()
    if candidates:
        n_cand = len(candidates)
        sample_n = min(120, n_cand)
        if sample_n == n_cand:
            step_indices = range(n_cand)
        else:
            step_indices = [int(i * (n_cand - 1) / float(sample_n - 1)) for i in range(sample_n)]
        for ci in step_indices:
            _probe_display_set(data, candidates[ci][0], probe)

    body_res = probe.body_white()
    if body_res is not None and body_res[1] >= 0.05:
        typical_y = body_res[0]
        white_share = body_res[1]
        probe_method = "像素面积加权"
    else:
        typical_y = fallback_y
        white_share = 0.0
        probe_method = "调色板众数(彩色字幕回退)"

    # Classify source type & recommend parameters targeting DEFAULT_TARGET_NITS (203 nits)
    if max_y_overall <= 165:
        is_likely_hdr = True
        cur_nits = y_to_hdr_nits(typical_y)
        max_nits = y_to_hdr_nits(max_y_overall)
        rec_mode = "hdr_adjust"
        rec_gain = _clamp(round(DEFAULT_TARGET_NITS / max(cur_nits, 10.0), 2), 0.30, 4.00)
        rec_peak = 584.0
        if cur_nits < 120.0:
            diagnosis = (
                f"疑似偏暗 HDR (PQ) 字幕 · 正文仅约 {cur_nits:.0f} nits / 最高 {max_nits:.0f} nits"
                f"（建议微调提亮约 ×{rec_gain:.2f} 至 {int(DEFAULT_TARGET_NITS)} nits）"
            )
        else:
            diagnosis = (
                f"疑似 HDR (PQ) 字幕 · 正文约 {cur_nits:.0f} nits / 最高 {max_nits:.0f} nits"
                "（亮度正常，也可微调或转 SDR）"
            )
    elif typical_y <= 185 and max_y_overall >= 200:
        is_likely_hdr = False
        rec_mode = "sdr_to_hdr"
        rec_peak = round(peak_for_target_dialogue(typical_y, DEFAULT_TARGET_NITS, 2.4))
        rec_peak = _clamp(rec_peak, 200.0, 1500.0)
        rec_gain = 1.0
        diagnosis = (
            f"护眼压灰型 SDR 字幕 · 正文 Y={typical_y} / 最高 Y={max_y_overall}"
            f"（推荐峰值 {int(rec_peak)} nits，正文约 {int(DEFAULT_TARGET_NITS)} nits 透亮）"
        )
    else:
        is_likely_hdr = False
        rec_mode = "sdr_to_hdr"
        rec_peak = round(peak_for_target_dialogue(typical_y, DEFAULT_TARGET_NITS, 2.4))
        rec_peak = _clamp(rec_peak, 150.0, 500.0)
        rec_gain = 1.0
        diagnosis = (
            f"标准满白型 SDR 字幕 · 正文 Y={typical_y} / 最高 Y={max_y_overall}"
            f"（推荐峰值 {int(rec_peak)} nits，正文约 {int(DEFAULT_TARGET_NITS)} nits 透亮）"
        )

    # Pick representative sample frames across opening + body
    sample_frames: List[SampleFrame] = []
    if candidates:
        # Target timestamps: ~4 in opening (0..180s), ~6 spread across movie
        target_times: List[Tuple[float, str]] = []
        t_end = candidates[-1][1]
        for t, lbl in [(35.5, "片头"), (65.0, "片头特效"), (95.0, "片头特效"), (140.0, "片头")]:
            if t < t_end:
                target_times.append((t, lbl))
        body_start = min(300.0, t_end * 0.15)
        body_end = max(body_start + 1.0, t_end * 0.90)
        body_n = max(1, max_samples - len(target_times))
        if body_n == 1:
            target_times.append(((body_start + body_end) * 0.5, "正片对话"))
        else:
            for k in range(body_n):
                frac = k / float(body_n - 1)
                target_times.append((body_start + frac * (body_end - body_start), "正片对话"))

        used_positions = set()
        for t_goal, lbl in target_times:
            # Find nearest candidate index
            best_idx = min(range(len(candidates)), key=lambda i: abs(candidates[i][1] - t_goal))
            # Try best_idx and a few neighbors in case of blank/fade frame
            for delta in (0, 2, -2, 5, -5, 10, -10):
                idx = best_idx + delta
                if 0 <= idx < len(candidates):
                    c_pos, c_pts, c_w, c_h = candidates[idx]
                    if c_pos in used_positions:
                        continue
                    frame = _extract_sample_frame(data, c_pos, c_pts, c_w, c_h, lbl)
                    if frame is not None:
                        used_positions.add(c_pos)
                        sample_frames.append(frame)
                        break

        # Deduplicate close timestamps & sort
        sample_frames.sort(key=lambda sf: sf.pts_sec)

    return SupAnalysis(
        path=path,
        size_bytes=size_bytes,
        resolution=resolution,
        fps_code=fps_code,
        duration_sec=duration_sec,
        pcs_count=pcs_count,
        pds_count=pds_count,
        ods_count=ods_count,
        max_y_overall=max_y_overall,
        typical_y=typical_y,
        is_likely_hdr=is_likely_hdr,
        diagnosis=diagnosis,
        recommended_mode=rec_mode,
        recommended_peak_nits=rec_peak,
        recommended_hdr_gain=rec_gain,
        sample_frames=sample_frames,
        white_share=white_share,
        probe_method=probe_method,
        fps_label=fps_label,
        motion_frames=motion_frames,
        late_frames=late_frames,
        late_pct=late_pct,
        avg_offset_ms=avg_offset_ms,
        max_offset_ms=max_offset_ms,
        recommend_fix_timing=recommend_fix_timing,
        timing_summary=timing_summary,
    )


def _display_tonemap_linear(x: float) -> float:
    """Gentle highlight roll-off for simulating HDR nits/203 on an SDR desktop screen.

    Keeps 0..0.85 linear so dark gray (68 nit -> 0.335) vs crisp white (150 nit -> 0.739)
    shows accurate visual contrast, while softly compressing > 0.85..3.0+ into 0.85..1.0.
    """
    if x <= 0.0:
        return 0.0
    if x <= 0.85:
        return x
    extra = x - 0.85
    # Asymptotically approaches 1.0
    return 0.85 + 0.15 * (extra / (extra + 0.25))


def render_sample_rgba(
    frame: SampleFrame,
    palette_override: Optional[Dict[int, Tuple[int, int, int, int]]] = None,
    interpret_as_hdr: bool = False,
    preview_white_nits: float = 203.0,
) -> Tuple[bytes, float, float]:
    """Render `frame` to RGBA8888 bytes for preview display.

    Returns (rgba_bytes, main_nits_or_y, max_nits_or_y).
    When `interpret_as_hdr=True`, the values are measured in nits (ST.2084 PQ).
    When `interpret_as_hdr=False`, the values are measured as 8-bit SDR Y.
    """
    pal = palette_override if palette_override is not None else frame.palette
    # Build 256-entry RGBA lookup table
    lut = bytearray(256 * 4)
    y_counts_main = 0
    main_y = frame.main_y
    max_y = 0

    for cid, (y, cr, cb, a) in pal.items():
        if a == 0:
            continue
        if a >= 128 and y > max_y:
            max_y = y
        if interpret_as_hdr:
            rp, gp, bp = ycbcr_to_rgb(y, cr, cb, "bt2020")
            rl = pq_eotf_nits(rp)
            gl = pq_eotf_nits(gp)
            bl = pq_eotf_nits(bp)
            r7, g7, b7 = bt2020_to_bt709_linear(rl, gl, bl)
            r_disp = _display_tonemap_linear(r7 / preview_white_nits) ** (1.0 / 2.2)
            g_disp = _display_tonemap_linear(g7 / preview_white_nits) ** (1.0 / 2.2)
            b_disp = _display_tonemap_linear(b7 / preview_white_nits) ** (1.0 / 2.2)
        else:
            r_disp, g_disp, b_disp = ycbcr_to_rgb(y, cr, cb, "bt709")

        off = cid * 4
        lut[off] = _clamp_int(r_disp * 255.0, 0, 255)
        lut[off + 1] = _clamp_int(g_disp * 255.0, 0, 255)
        lut[off + 2] = _clamp_int(b_disp * 255.0, 0, 255)
        lut[off + 3] = a

    # Map indexed pixels through LUT
    w, h = frame.crop_w, frame.crop_h
    total = w * h
    indexed = frame.indexed
    rgba = bytearray(total * 4)
    lut_bytes = bytes(lut)
    # Fast per-pixel RGBA copy using pre-sliced 4-byte tuples
    lut_tbl = [lut_bytes[i * 4:(i + 1) * 4] for i in range(256)]
    for idx in range(total):
        c = indexed[idx]
        if c != 0:
            o = idx * 4
            rgba[o:o + 4] = lut_tbl[c]

    # Measure dominant/max Y in the active palette for accurate display readout
    frame_opaque_ids = set(indexed)
    best_cnt = -1
    best_y = 0
    best_max_y = 0
    # Quick count over non-zero pixels
    counts = collections.Counter(indexed)
    for cid, cnt in counts.items():
        if cid == 0 or cid not in pal:
            continue
        yv, _, _, a = pal[cid]
        if a >= 128:
            if yv > best_max_y:
                best_max_y = yv
            if yv >= 40 and cnt > best_cnt:
                best_cnt = cnt
                best_y = yv
    if best_y == 0:
        best_y = best_max_y or main_y
    if best_max_y == 0:
        best_max_y = max_y

    if interpret_as_hdr:
        return (bytes(rgba), y_to_hdr_nits(best_y), y_to_hdr_nits(best_max_y))
    return (bytes(rgba), float(best_y), float(best_max_y))


def convert_sup_file(
    src_path: str,
    dst_path: str,
    cfg: ConvertConfig,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict:
    """Losslessly convert a .sup file's PDS palettes according to `cfg`.

    All non-PDS segments are copied byte-for-byte. Transparent entries (Alpha==0)
    and all Alpha bytes are left untouched.
    """
    if os.path.abspath(src_path) == os.path.abspath(dst_path):
        raise ValueError("输出路径不能与原文件相同，以免覆盖原字幕。")

    total = os.path.getsize(src_path)
    cache: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
    pds_count = 0
    entries_updated = 0
    timing_adjusted = 0
    done = 0
    last_report = 0
    cur_fps_code = 0x10
    skip_color = (
        cfg.mode == "hdr_adjust"
        and abs(cfg.hdr_gain - 1.0) < 1e-6
        and abs(cfg.saturation_boost - 1.0) < 1e-6
        and abs(cfg.midtone_gamma_scale - 1.0) < 1e-6
        and cfg.neutral_snap_tol == 0
    )

    os.makedirs(os.path.dirname(os.path.abspath(dst_path)), exist_ok=True)
    tmp_path = dst_path + ".tmp_converting"

    try:
        with open(src_path, "rb") as fin, open(tmp_path, "wb") as fout:
            while True:
                if cancel_check and cancel_check():
                    raise InterruptedError("用户已取消转换")

                header = fin.read(13)
                if not header:
                    break
                if len(header) < 13 or header[0:2] != b"PG":
                    fout.write(header)
                    rest = fin.read()
                    if rest:
                        fout.write(rest)
                        done += len(rest)
                    done += len(header)
                    break

                stype = header[10]
                ssize = struct.unpack_from(">H", header, 11)[0]
                payload = fin.read(ssize)
                if len(payload) < ssize:
                    fout.write(header)
                    fout.write(payload)
                    done += 13 + len(payload)
                    break

                if stype == SEG_PCS and ssize >= 5:
                    cur_fps_code = payload[4]

                out_header = header
                if cfg.fix_frame_timing:
                    pts_ticks, dts_ticks = struct.unpack_from(">II", header, 2)
                    fps_num, fps_den, _ = FPS_MAP.get(cur_fps_code, (24000, 1001, "23.976"))
                    new_pts = snap_pts_to_grid(pts_ticks, fps_num, fps_den, cfg.timing_pad_ms)
                    if new_pts != pts_ticks:
                        delta = new_pts - pts_ticks
                        new_dts = max(0, min(new_pts, dts_ticks + delta)) if dts_ticks > 0 else 0
                        out_header = header[:2] + struct.pack(">II", new_pts, new_dts) + header[10:]
                        timing_adjusted += 1

                if stype == SEG_PDS and ssize >= 7 and not skip_color:
                    pds_count += 1
                    buf = bytearray(payload)
                    for i in range(2, ssize - 4, 5):
                        a = buf[i + 4]
                        if a == 0:
                            continue
                        y = buf[i + 1]
                        cr = buf[i + 2]
                        cb = buf[i + 3]
                        key = (y, cr, cb)
                        mapped = cache.get(key)
                        if mapped is None:
                            mapped = convert_color_entry(y, cr, cb, cfg)
                            cache[key] = mapped
                        buf[i + 1] = mapped[0]
                        buf[i + 2] = mapped[1]
                        buf[i + 3] = mapped[2]
                        entries_updated += 1
                    fout.write(out_header)
                    fout.write(buf)
                else:
                    if stype == SEG_PDS and ssize >= 7:
                        pds_count += 1
                    fout.write(out_header)
                    fout.write(payload)

                done += 13 + ssize
                if progress_cb and (done - last_report >= 4 * 1024 * 1024 or done >= total):
                    progress_cb(min(done, total), total)
                    last_report = done

        if os.path.exists(dst_path):
            os.remove(dst_path)
        os.replace(tmp_path, dst_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    return {
        "src_path": src_path,
        "dst_path": dst_path,
        "src_size": total,
        "dst_size": os.path.getsize(dst_path),
        "pds_count": pds_count,
        "entries_updated": entries_updated,
        "unique_colors": len(cache),
        "timing_adjusted": timing_adjusted,
    }
