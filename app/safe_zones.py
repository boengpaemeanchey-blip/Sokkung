"""Short-video safe zones: areas not covered by TikTok / Reels / Shorts app buttons.

Margins are fractions of the frame, measured on 1080x1920 from published
platform guides (Dec 2026), so they scale to any vertical output size:

    TikTok          top 108  bottom 320  left 60  right 120
    Instagram Reels top 210  bottom 310  left 60  right 84
    YouTube Shorts  top 120  bottom 360  left 60  right 96

"All platforms" takes the largest margin of each side plus ~50 px at the top
for phone notches, which is the zone to use when one video is posted
everywhere. Platforms move their buttons over time, so these are guides.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF


@dataclass(frozen=True)
class SafeZone:
    label_km: str
    label_en: str
    top: float
    bottom: float
    left: float
    right: float


_W, _H = 1080.0, 1920.0

SAFE_ZONES: dict[str, SafeZone] = {
    "all": SafeZone("គ្រប់ Platform", "All platforms", 260 / _H, 360 / _H, 90 / _W, 120 / _W),
    "tiktok": SafeZone("TikTok", "TikTok", 108 / _H, 320 / _H, 60 / _W, 120 / _W),
    "reels": SafeZone("Instagram / Facebook Reels", "Instagram / Facebook Reels", 210 / _H, 310 / _H, 60 / _W, 84 / _W),
    "shorts": SafeZone("YouTube Shorts", "YouTube Shorts", 120 / _H, 360 / _H, 60 / _W, 96 / _W),
}

DEFAULT_SAFE_ZONE = "all"


def safe_rect(zone_id: str, out_w: int, out_h: int) -> QRectF:
    """Return the safe area in output pixels for a zone id (empty rect if unknown)."""
    z = SAFE_ZONES.get(zone_id)
    if z is None:
        return QRectF()
    left = z.left * out_w
    top = z.top * out_h
    return QRectF(left, top, out_w * (1.0 - z.left - z.right), out_h * (1.0 - z.top - z.bottom))


def applies_to(out_w: int, out_h: int) -> bool:
    """Safe zones are only meaningful for vertical (portrait) videos."""
    return out_h > out_w


def is_inside(box: QRectF, zone_id: str, out_w: int, out_h: int) -> bool:
    """True when a rendered caption box sits fully inside the safe area."""
    if box.isEmpty() or not applies_to(out_w, out_h):
        return True
    return safe_rect(zone_id, out_w, out_h).adjusted(-1, -1, 1, 1).contains(box)


def fit_inside(
    box: QRectF, x_pct: float, y_pct: float, zone_id: str, out_w: int, out_h: int
) -> tuple[float, float]:
    """Shift a box (anchored at x_pct/y_pct) the least distance to fit the safe area.

    Returns the new (x_pct, y_pct). If the box is bigger than the safe area on
    an axis it is centred on that axis.
    """
    if box.isEmpty() or not applies_to(out_w, out_h):
        return x_pct, y_pct
    safe = safe_rect(zone_id, out_w, out_h)
    if safe.isEmpty():
        return x_pct, y_pct

    def _shift(lo: float, hi: float, s_lo: float, s_hi: float) -> float:
        if hi - lo > s_hi - s_lo:
            return (s_lo + s_hi) / 2.0 - (lo + hi) / 2.0
        if lo < s_lo:
            return s_lo - lo
        if hi > s_hi:
            return s_hi - hi
        return 0.0

    # The renderer centres the box on (x_pct, y_pct) and then clamps it to the
    # frame, so work from the unclamped centre to get a predictable shift.
    cx = out_w * x_pct / 100.0
    cy = out_h * y_pct / 100.0
    hw, hh = box.width() / 2.0, box.height() / 2.0
    dx = _shift(cx - hw, cx + hw, safe.left(), safe.right())
    dy = _shift(cy - hh, cy + hh, safe.top(), safe.bottom())
    return round(x_pct + dx / out_w * 100.0, 1), round(y_pct + dy / out_h * 100.0, 1)
