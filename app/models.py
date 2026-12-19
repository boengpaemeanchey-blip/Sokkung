"""Data models, presets, and SRT/text helpers for ONC Caption Studio."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv"}


@dataclass
class CaptionSegment:
    """A single caption text entry with optional timing, position, and style overrides."""

    text: str = "សូមសរសេរ Caption នៅទីនេះ"
    start_sec: float = 0.0
    end_sec: float = 0.0  # <= 0 means until end of video
    uid: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    x_pct: float | None = None
    y_pct: float | None = None
    style_overrides: dict[str, Any] = field(default_factory=dict)

    def is_full_duration(self) -> bool:
        """Return True if this caption spans from start_sec to the end of the video."""
        return self.end_sec <= 0.0 or self.end_sec <= self.start_sec

    def is_visible_at(self, t_sec: float, total_duration: float) -> bool:
        """Return True if this caption should be shown at timestamp t_sec."""
        if not self.text.strip():
            return False
        effective_end = total_duration if self.is_full_duration() else self.end_sec
        return self.start_sec <= t_sec <= effective_end

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CaptionSegment":
        allowed = {"text", "start_sec", "end_sec", "uid", "x_pct", "y_pct", "style_overrides"}
        clean = {k: v for k, v in data.items() if k in allowed}
        return cls(**clean)


@dataclass
class CaptionStyle:
    """Visual styling and placement settings for rendered captions."""

    font_family: str = "AKbalthom Freedom Plus"
    font_size: int = 54
    bold: bool = False
    italic: bool = False
    text_color: str = "#FFFFFF"
    outline_enabled: bool = True
    outline_color: str = "#000000"
    outline_width: int = 5
    shadow_enabled: bool = True
    shadow_color: str = "#000000"
    shadow_opacity: int = 180
    shadow_offset_x: int = 3
    shadow_offset_y: int = 4
    bg_enabled: bool = False
    bg_color: str = "#000000"
    bg_opacity: int = 185
    bg_padding_x: int = 24
    bg_padding_y: int = 14
    bg_radius: int = 18
    align: str = "center"  # "left", "center", "right"
    x_pct: float = 50.0  # 0..100 (% of output width)
    y_pct: float = 75.0  # 0..100 (% of output height); 75 keeps 9:16 captions above app buttons
    max_width_pct: float = 88.0  # Max text wrap width % of output width
    line_spacing: float = 1.25
    # Motion: see app/caption_animation.py ANIMATIONS for the ids
    animation: str = "none"
    anim_in: str = "none"  # entrance motion, see caption_animation.IN_MOTIONS
    anim_out: str = "none"  # exit motion, see caption_animation.OUT_MOTIONS
    anim_speed: float = 1.0  # 0.5 = slower, 2.0 = faster
    highlight_color: str = "#FFE135"  # active word colour for karaoke / word effects
    # Static looks: highlighted word, gradient text and glow (see caption_renderer)
    emphasis: str = "none"  # "none", "color" (recolour the word) or "box" (word on a colour box)
    emphasis_target: str = "last"  # "last", "first" or "alternate", see text_units.emphasis_ranges
    emphasis_color: str = "#39FF14"  # word colour ("color") or box colour ("box")
    emphasis_text_color: str = "#000000"  # word text colour inside the box ("box")
    text_gradient: str = ""  # "" = solid text_color, else 2+ comma-separated hex colours, left to right
    glow_enabled: bool = False
    glow_color: str = "#A855F7"


@dataclass
class VideoEditSettings:
    """Video cutting, cropping, color grading, sizing, audio, and watermark settings."""

    aspect_ratio: str = "original"  # "original", "9:16", "16:9", "1:1", "4:5"
    fit_mode: str = "blur_pad"  # "blur_pad", "solid_pad", "crop_fill"
    pad_color: str = "#000000"
    # Custom crop percentages (0..45 each side)
    crop_left_pct: float = 0.0
    crop_right_pct: float = 0.0
    crop_top_pct: float = 0.0
    crop_bottom_pct: float = 0.0
    # Color grading
    brightness: float = 0.0  # -0.50 .. +0.50
    contrast: float = 1.0    # 0.50 .. 2.00
    saturation: float = 1.0  # 0.00 .. 2.00
    gamma: float = 1.0       # 0.50 .. 2.00
    warmth: int = 0          # -50 .. +50 (cool .. warm)
    # Trim, speed, audio, overlays
    trim_start_sec: float = 0.0
    trim_end_cut_sec: float = 0.0  # seconds trimmed off the end
    speed: float = 1.0  # 0.5 .. 2.0
    volume_pct: int = 100  # 0 .. 200
    watermark_path: str = ""
    watermark_pos: str = "top_right"  # top_left, top_right, bottom_left, bottom_right
    watermark_size_pct: int = 16  # % of output width
    watermark_opacity: int = 85  # 0..100
    bgm_path: str = ""
    bgm_volume_pct: int = 25
    voiceover_path: str = ""
    voiceover_volume_pct: int = 120


@dataclass
class ExportSettings:
    """Batch export output configuration."""

    output_dir: str = ""
    filename_prefix: str = ""
    filename_suffix: str = "_captioned"
    resolution_preset: str = "auto"  # "auto", "720p", "1080p", "2k", "4k", "custom"
    custom_width: int = 1080
    custom_height: int = 1920
    encoder: str = "auto"  # "auto", "libx264", "h264_nvenc", "h264_qsv", "h264_amf"
    quality: str = "balanced"  # "fast", "balanced", "high"
    fps_mode: str = "original"  # "original", "30", "60"
    overwrite: bool = True


@dataclass
class VideoItem:
    """A single video entry in the batch queue."""

    path: str
    filename: str = ""
    width: int = 1080
    height: int = 1920
    duration: float = 0.0
    fps: float = 30.0
    has_audio: bool = True
    selected: bool = True
    status: str = "pending"  # "pending", "processing", "done", "error", "cancelled"
    progress: int = 0
    error_message: str = ""
    output_path: str = ""
    use_custom_caption: bool = False
    custom_segments: list[CaptionSegment] = field(default_factory=lambda: [CaptionSegment()])
    custom_voiceover_path: str = ""

    def __post_init__(self) -> None:
        if not self.filename:
            self.filename = Path(self.path).name


@dataclass
class ProjectTemplate:
    """Serializable project/style preset."""

    name: str = "Default"
    caption_mode: str = "shared"  # "shared" or "per_video"
    shared_segments: list[CaptionSegment] = field(default_factory=lambda: [CaptionSegment()])
    # Hook banners shown on every video (usually near the top), on top of captions.
    hook_segments: list[CaptionSegment] = field(default_factory=list)
    style: CaptionStyle = field(default_factory=CaptionStyle)
    edit: VideoEditSettings = field(default_factory=VideoEditSettings)
    export: ExportSettings = field(default_factory=ExportSettings)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectTemplate":
        shared = [CaptionSegment.from_dict(s) for s in data.get("shared_segments", [])] or [CaptionSegment()]
        hooks = [CaptionSegment.from_dict(s) for s in data.get("hook_segments", [])]
        style_keys = {f.name for f in fields(CaptionStyle)}
        style = CaptionStyle(**{k: v for k, v in data.get("style", {}).items() if k in style_keys})
        edit = VideoEditSettings(**data.get("edit", {}))
        export = ExportSettings(**data.get("export", {}))
        return cls(
            name=data.get("name", "Template"),
            caption_mode=data.get("caption_mode", "shared"),
            shared_segments=shared,
            hook_segments=hooks,
            style=style,
            edit=edit,
            export=export,
        )

    def save_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load_json(cls, path: str | Path) -> "ProjectTemplate":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)


STYLE_PRESETS: dict[str, dict[str, Any]] = {
    # --- Subtitle looks (gallery order: bars, outline, two-colour words, gradients, glow) ---
    "Black Bar": {
        "font_size": 50,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#000000",
        "bg_opacity": 255,
        "bg_padding_x": 26,
        "bg_padding_y": 10,
        "bg_radius": 0,
    },
    "White Bar": {
        "font_size": 50,
        "bold": True,
        "text_color": "#111111",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#FFFFFF",
        "bg_opacity": 255,
        "bg_padding_x": 26,
        "bg_padding_y": 10,
        "bg_radius": 18,
    },
    "Border": {
        "font_size": 56,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 9,
        "shadow_enabled": False,
        "bg_enabled": False,
    },
    "Highlight": {
        "font_size": 58,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 7,
        "shadow_enabled": False,
        "bg_enabled": False,
        "emphasis": "color",
        "emphasis_target": "last",
        "emphasis_color": "#39FF14",
    },
    "Block": {
        "font_size": 56,
        "bold": True,
        "text_color": "#FFE135",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": False,
        "emphasis": "box",
        "emphasis_target": "last",
        "emphasis_color": "#FFE135",
        "emphasis_text_color": "#000000",
    },
    "Translucent": {
        "font_size": 52,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#000000",
        "bg_opacity": 140,
        "bg_padding_x": 24,
        "bg_padding_y": 10,
        "bg_radius": 14,
        "emphasis": "color",
        "emphasis_target": "last",
        "emphasis_color": "#FFE135",
    },
    "Red Word Box": {
        "font_size": 56,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": False,
        "bg_enabled": False,
        "emphasis": "box",
        "emphasis_target": "last",
        "emphasis_color": "#FF2D55",
        "emphasis_text_color": "#FFFFFF",
    },
    "Mint Gradient": {
        "font_size": 58,
        "bold": True,
        "text_color": "#34D399",
        "text_gradient": "#A7F3D0,#34D399,#22D3EE",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": False,
        "bg_enabled": False,
    },
    "Sunset Gradient": {
        "font_size": 58,
        "bold": True,
        "text_color": "#FB923C",
        "text_gradient": "#FDE047,#FB923C,#F43F5E",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": False,
        "bg_enabled": False,
    },
    "Neon Glow": {
        "font_size": 56,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": False,
        "glow_enabled": True,
        "glow_color": "#A855F7",
    },
    "Drop Shadow": {
        "font_size": 58,
        "bold": True,
        "text_color": "#FFE135",
        "outline_enabled": False,
        "shadow_enabled": True,
        "shadow_color": "#000000",
        "shadow_opacity": 255,
        "shadow_offset_x": 5,
        "shadow_offset_y": 6,
        "bg_enabled": False,
    },
    "TikTok Yellow Bold": {
        "font_size": 58,
        "bold": True,
        "text_color": "#FFE135",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": True,
        "bg_enabled": False,
    },
    "Reels Dark Pill": {
        "font_size": 48,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#111111",
        "bg_opacity": 205,
        "bg_padding_x": 28,
        "bg_padding_y": 14,
        "bg_radius": 22,
    },
    "White Highlight Box": {
        "font_size": 48,
        "bold": True,
        "text_color": "#111111",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#FFFFFF",
        "bg_opacity": 240,
        "bg_padding_x": 26,
        "bg_padding_y": 12,
        "bg_radius": 16,
    },
    "Clean White Outline": {
        "font_size": 54,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 5,
        "shadow_enabled": True,
        "bg_enabled": False,
    },
    "Neon Pink Glow": {
        "font_size": 56,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#E11D74",
        "outline_width": 6,
        "shadow_enabled": True,
        "shadow_color": "#FF2E93",
        "shadow_opacity": 210,
        "bg_enabled": False,
    },
    "🔥 Karaoke Yellow": {
        "font_size": 60,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": True,
        "bg_enabled": False,
        "animation": "karaoke",
        "highlight_color": "#FFE135",
        "anim_in": "pop",
        "anim_out": "fade",
    },
    "🔥 Word Pop Green": {
        "font_size": 62,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": True,
        "bg_enabled": False,
        "animation": "word_pop",
        "highlight_color": "#39FF14",
        "anim_in": "none",
        "anim_out": "fade",
    },
    "🔥 Pop Box": {
        "font_size": 52,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#7C3AED",
        "bg_opacity": 240,
        "bg_padding_x": 28,
        "bg_padding_y": 14,
        "bg_radius": 20,
        "animation": "none",
        "anim_in": "pop",
        "anim_out": "zoom_out",
    },
    "🔥 Typewriter Clean": {
        "font_size": 50,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#000000",
        "bg_opacity": 170,
        "bg_padding_x": 24,
        "bg_padding_y": 12,
        "bg_radius": 12,
        "animation": "typewriter",
        "anim_in": "none",
        "anim_out": "fade",
    },
    "✨ Slide Smooth": {
        "font_size": 56,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 5,
        "shadow_enabled": True,
        "bg_enabled": False,
        "animation": "none",
        "anim_in": "slide_up",
        "anim_out": "slide_up",
    },
    "✨ Bounce Drop": {
        "font_size": 58,
        "bold": True,
        "text_color": "#FFE135",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 6,
        "shadow_enabled": True,
        "bg_enabled": False,
        "animation": "none",
        "anim_in": "drop_bounce",
        "anim_out": "drop",
    },
    "✨ Zoom Cinematic": {
        "font_size": 54,
        "bold": True,
        "text_color": "#FFFFFF",
        "outline_enabled": False,
        "shadow_enabled": True,
        "shadow_opacity": 220,
        "bg_enabled": False,
        "animation": "none",
        "anim_in": "zoom_in",
        "anim_out": "zoom_out",
    },
    "✨ Spin Pop Box": {
        "font_size": 52,
        "bold": True,
        "text_color": "#111111",
        "outline_enabled": False,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#22D3EE",
        "bg_opacity": 245,
        "bg_padding_x": 26,
        "bg_padding_y": 12,
        "bg_radius": 18,
        "animation": "none",
        "anim_in": "spin",
        "anim_out": "pop_out",
    },
    "Royal Gold Box": {
        "font_size": 50,
        "bold": True,
        "text_color": "#FFD166",
        "outline_enabled": True,
        "outline_color": "#1A1200",
        "outline_width": 3,
        "shadow_enabled": False,
        "bg_enabled": True,
        "bg_color": "#141414",
        "bg_opacity": 195,
        "bg_padding_x": 26,
        "bg_padding_y": 14,
        "bg_radius": 14,
    },
}

# Look fields every preset sets, so picking a look fully replaces the previous one
# (motion fields are left alone unless the preset names them).
LOOK_DEFAULTS: dict[str, Any] = {
    "emphasis": "none",
    "text_gradient": "",
    "glow_enabled": False,
}


def preset_values(name: str) -> dict[str, Any]:
    """Style values of a preset, including the look fields it leaves at default."""
    preset = STYLE_PRESETS.get(name)
    if preset is None:
        return {}
    return {**LOOK_DEFAULTS, **preset}



_HOOK_BOX_BASE: dict[str, Any] = {
    "font_size": 64,
    "bold": True,
    "outline_enabled": False,
    "shadow_enabled": False,
    "bg_enabled": True,
    "bg_opacity": 255,
    "bg_padding_x": 30,
    "bg_padding_y": 16,
    "bg_radius": 16,
    "align": "center",
    "max_width_pct": 76.0,  # stays clear of the right-side app buttons
}

HOOK_PRESETS: dict[str, dict[str, Any]] = {
    "Yellow Box": {**_HOOK_BOX_BASE, "text_color": "#111111", "bg_color": "#FFE135"},
    "Red Box": {**_HOOK_BOX_BASE, "text_color": "#FFFFFF", "bg_color": "#E11D48"},
    "Black Box": {**_HOOK_BOX_BASE, "text_color": "#FFFFFF", "bg_color": "#111111", "bg_opacity": 225},
    "White Box": {**_HOOK_BOX_BASE, "text_color": "#111111", "bg_color": "#FFFFFF"},
    "Bold Outline": {
        **_HOOK_BOX_BASE,
        "bg_enabled": False,
        "text_color": "#FFE135",
        "outline_enabled": True,
        "outline_color": "#000000",
        "outline_width": 7,
        "shadow_enabled": True,
    },
}

HOOK_DEFAULT_TEXT = "សូមមើលរហូតដល់ចប់!"


def new_hook_segment(text: str = HOOK_DEFAULT_TEXT, preset: str = "Yellow Box", y_pct: float = 18.0) -> CaptionSegment:
    """Create a hook banner layer: a caption with a bold box style near the top."""
    overrides = dict(HOOK_PRESETS.get(preset, HOOK_PRESETS["Yellow Box"]))
    overrides["hook_preset"] = preset
    overrides.setdefault("anim_in", "pop")
    return CaptionSegment(text=text, start_sec=0.0, end_sec=0.0, x_pct=50.0, y_pct=y_pct, style_overrides=overrides)


ASPECT_RATIO_DIMENSIONS: dict[str, tuple[int, int] | None] = {
    "original": None,
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}


COLOR_PRESETS: dict[str, dict[str, Any]] = {
    "Default": {"brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "gamma": 1.0, "warmth": 0},
    "Vivid": {"brightness": 0.03, "contrast": 1.18, "saturation": 1.32, "gamma": 1.05, "warmth": 4},
    "Warm": {"brightness": 0.04, "contrast": 1.06, "saturation": 1.12, "gamma": 1.05, "warmth": 24},
    "Cool": {"brightness": 0.01, "contrast": 1.08, "saturation": 1.02, "gamma": 0.98, "warmth": -24},
    "Cinematic": {"brightness": -0.02, "contrast": 1.24, "saturation": 0.85, "gamma": 0.95, "warmth": 8},
    "B&W": {"brightness": 0.02, "contrast": 1.22, "saturation": 0.0, "gamma": 1.0, "warmth": 0},
}


def compute_cropped_dimensions(src_w: int, src_h: int, edit: VideoEditSettings) -> tuple[int, int]:
    """Compute even source dimensions after applying percentage crop."""
    keep_w = max(0.1, 1.0 - (edit.crop_left_pct + edit.crop_right_pct) / 100.0)
    keep_h = max(0.1, 1.0 - (edit.crop_top_pct + edit.crop_bottom_pct) / 100.0)
    w = max(2, (int(round(src_w * keep_w)) // 2) * 2)
    h = max(2, (int(round(src_h * keep_h)) // 2) * 2)
    return w, h


RESOLUTION_SHORT_SIDE: dict[str, int] = {
    "720p": 720,
    "1080p": 1080,
    "2k": 1440,
    "4k": 2160,
}

ASPECT_RATIOS_FLOAT: dict[str, tuple[int, int]] = {
    "9:16": (9, 16),
    "16:9": (16, 9),
    "1:1": (1, 1),
    "4:5": (4, 5),
}


def compute_output_dimensions(
    src_w: int,
    src_h: int,
    aspect_ratio: str,
    resolution_preset: str = "auto",
    custom_width: int = 1080,
    custom_height: int = 1920,
) -> tuple[int, int]:
    """Compute even output width/height for aspect ratio + export resolution preset."""
    if resolution_preset == "custom":
        w = max(16, (int(custom_width) // 2) * 2)
        h = max(16, (int(custom_height) // 2) * 2)
        return w, h

    short_target = RESOLUTION_SHORT_SIDE.get(resolution_preset)

    if aspect_ratio in ASPECT_RATIOS_FLOAT:
        rw, rh = ASPECT_RATIOS_FLOAT[aspect_ratio]
        base_short = short_target if short_target is not None else 1080
        if rw <= rh:
            w = base_short
            h = int(round(base_short * (rh / rw)))
        else:
            h = base_short
            w = int(round(base_short * (rw / rh)))
        return max(2, (w // 2) * 2), max(2, (h // 2) * 2)

    # aspect_ratio == "original"
    if short_target is not None:
        cur_short = max(2, min(src_w, src_h))
        scale = short_target / cur_short
        w = int(round(src_w * scale))
        h = int(round(src_h * scale))
        return max(2, (w // 2) * 2), max(2, (h // 2) * 2)

    w = src_w if src_w % 2 == 0 else src_w + 1
    h = src_h if src_h % 2 == 0 else src_h + 1
    return max(2, w), max(2, h)


def format_time_mmss(seconds: float) -> str:
    """Format seconds as MM:SS.d."""
    seconds = max(0.0, seconds)
    mins = int(seconds // 60)
    secs = seconds % 60
    return f"{mins:02d}:{secs:04.1f}"


def _parse_srt_timestamp(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    if len(parts) != 3:
        return 0.0
    h, m, s = parts
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_srt_file(path: str | Path) -> list[CaptionSegment]:
    """Parse an .srt subtitle file into a list of CaptionSegment objects."""
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    blocks = re.split(r"\r?\n\r?\n+", raw.strip())
    segments: list[CaptionSegment] = []
    time_re = re.compile(
        r"(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})"
    )
    for block in blocks:
        lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        match = None
        text_start_idx = 0
        for idx, ln in enumerate(lines[:3]):
            m = time_re.search(ln)
            if m:
                match = m
                text_start_idx = idx + 1
                break
        if not match:
            continue
        start_sec = _parse_srt_timestamp(match.group(1))
        end_sec = _parse_srt_timestamp(match.group(2))
        text = "\n".join(lines[text_start_idx:]).strip()
        if text:
            segments.append(CaptionSegment(text=text, start_sec=start_sec, end_sec=end_sec))
    return segments


def resolve_segment_style(base_style: CaptionStyle, seg: CaptionSegment) -> CaptionStyle:
    """Return effective CaptionStyle for a CaptionSegment with its overrides and position."""
    merged = replace(base_style)
    if seg.style_overrides and "hook_preset" in seg.style_overrides:
        # hook banners keep their own look; caption looks (highlight word, gradient, glow) don't leak in
        for k, v in LOOK_DEFAULTS.items():
            setattr(merged, k, v)
    if seg.style_overrides:
        valid_fields = {k for k in asdict(base_style).keys()}
        for k, v in seg.style_overrides.items():
            if k in valid_fields and k not in ("x_pct", "y_pct"):
                setattr(merged, k, v)
    if seg.x_pct is not None:
        merged.x_pct = float(seg.x_pct)
    if seg.y_pct is not None:
        merged.y_pct = float(seg.y_pct)
    return merged


def next_caption_y(segs: list[CaptionSegment], default_y: float = 80.0) -> float:
    """Choose a non-overlapping vertical Y% when adding a new simultaneous caption box."""
    used_y = [float(s.y_pct if s.y_pct is not None else default_y) for s in segs]
    candidates = [18.0, 50.0, 82.0, 34.0, 66.0, 12.0, 88.0, 42.0, 58.0, 26.0, 74.0]
    for cy in candidates:
        if all(abs(cy - uy) >= 11.0 for uy in used_y):
            return cy
    return min(90.0, max(12.0, (used_y[-1] + 14.0) % 85.0))
