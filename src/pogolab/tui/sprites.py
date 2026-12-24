"""Lossless pixel-art sprite loader and PIL renderer for the TUI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image as PILImage
from PIL import ImageChops, ImageFilter

from pogolab.data.loader import DEFAULT_DATA_DIR


@dataclass(frozen=True, slots=True)
class SpriteData:
    """Palette-indexed pixel sprite cropped tightly to its non-transparent bounds."""

    palette: dict[str, str]
    grid: tuple[str, ...]

    @property
    def width(self) -> int:
        return len(self.grid[0]) if self.grid else 0

    @property
    def height(self) -> int:
        return len(self.grid)


@lru_cache(maxsize=4)
def load_sprites(path: Path | None = None) -> dict[str, SpriteData]:
    """Load species pixel sprites from ``data/sprites.json``.

    Returns an empty mapping if the sprite file is not present.
    """
    sprite_path = path or (DEFAULT_DATA_DIR / "sprites.json")
    if not sprite_path.is_file():
        return {}

    with sprite_path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    sprites: dict[str, SpriteData] = {}
    for species_id, entry in raw.items():
        sprites[species_id] = SpriteData(
            palette=dict(entry["p"]),
            grid=tuple(entry["g"]),
        )
    return sprites


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    return (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))


def _hex_to_grayscale(color: str) -> str:
    """Convert a ``#rrggbb`` color to a dimmed grayscale hex string (for fainted sprites)."""
    r, g, b = _hex_to_rgb(color)
    lum = int((0.299 * r + 0.587 * g + 0.114 * b) * 0.55)
    return f"#{lum:02x}{lum:02x}{lum:02x}"


@lru_cache(maxsize=1)
def _radial_haze_mask(grid_size: int = 64) -> PILImage.Image:
    """Precompute a smooth circular radial falloff mask (0..255) for shadow haze."""
    half = (grid_size - 1) / 2.0
    max_r = half * 0.96
    values: list[int] = []
    for y in range(grid_size):
        dy = (y - half) / max_r
        for x in range(grid_size):
            dx = (x - half) / max_r
            dist = (dx * dx + dy * dy) ** 0.5
            if dist >= 1.0:
                values.append(0)
            else:
                # Smooth bell-like falloff: rich center fading softly to 0 at the edge
                t = 1.0 - dist
                alpha = int(155 * (t * t * (1.5 - 0.5 * t)))
                values.append(min(255, max(0, alpha)))
    mask = PILImage.new("L", (grid_size, grid_size))
    mask.putdata(values)
    return mask


def _apply_shadow_aura(sprite_img: PILImage.Image) -> PILImage.Image:
    """Composite a soft purple radial haze + silhouette glow behind a crisp sprite."""
    w, h = sprite_img.size

    # Layer 1: circular radial purple haze behind the Pokémon
    radial_mask = _radial_haze_mask().resize((w, h), PILImage.Resampling.BILINEAR)
    haze = PILImage.new("RGBA", (w, h), (126, 34, 206, 0))  # #7E22CE
    haze.putalpha(radial_mask)

    # Layer 2: vibrant purple glow hugging the Pokémon's silhouette
    sprite_alpha = sprite_img.getchannel("A")
    blur_radius = max(2.0, min(w, h) * 0.038)
    glow_mask = sprite_alpha.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    # Boost glow alpha slightly so the outline aura reads clearly around thin limbs
    glow_mask = glow_mask.point(lambda a: min(215, int(a * 1.45)))
    # Exclude the crisp foreground interior isn't needed since we composite sprite on top
    glow = PILImage.new("RGBA", (w, h), (168, 85, 247, 0))  # #A855F7
    glow.putalpha(glow_mask)

    combined = PILImage.alpha_composite(haze, glow)
    # Subtle dark-violet core boost right behind the sprite for depth
    inner_mask = ImageChops.multiply(radial_mask, glow_mask)
    inner = PILImage.new("RGBA", (w, h), (147, 51, 234, 0))  # #9333EA
    inner.putalpha(inner_mask)
    combined = PILImage.alpha_composite(combined, inner)

    return PILImage.alpha_composite(combined, sprite_img)


def sprite_to_pil(
    sprite: SpriteData,
    *,
    flip_x: bool = False,
    fainted: bool = False,
    shadow: bool = False,
    scale: int = 3,
    square_pad: bool = True,
) -> PILImage.Image:
    """Convert a ``SpriteData`` to a crisp RGBA ``PIL.Image`` (lossless pixel art).

    When ``square_pad`` is True, centers the sprite inside a transparent square
    canvas of ``max(width, height)`` so narrow or wide sprites keep their true
    aspect ratio inside square/fixed widget slots. Integer nearest-neighbor
    ``scale`` keeps pixel edges sharp under Sixel / Kitty / iTerm2 rendering.
    When ``shadow`` is True (and not ``fainted``), composites a soft purple
    shadow haze behind the sprite.
    """
    src_w = sprite.width
    src_h = sprite.height
    if src_w == 0 or src_h == 0:
        return PILImage.new("RGBA", (1, 1), (0, 0, 0, 0))

    palette = sprite.palette
    if fainted:
        palette = {k: _hex_to_grayscale(v) for k, v in palette.items()}
    rgba_map = {k: (*_hex_to_rgb(v), 255) for k, v in palette.items()}

    img = PILImage.new("RGBA", (src_w, src_h), (0, 0, 0, 0))
    pixels: list[tuple[int, int, int, int]] = []
    for row in sprite.grid:
        iterable = reversed(row) if flip_x else row
        for ch in iterable:
            pixels.append((0, 0, 0, 0) if ch == "." else rgba_map.get(ch, (0, 0, 0, 0)))
    img.putdata(pixels)

    show_shadow = shadow and not fainted
    if square_pad:
        side = max(src_w, src_h)
        pad = max(4, round(side * 0.09))
        canvas_side = side + 2 * pad
        if canvas_side != src_w or canvas_side != src_h:
            canvas = PILImage.new("RGBA", (canvas_side, canvas_side), (0, 0, 0, 0))
            canvas.paste(img, ((canvas_side - src_w) // 2, (canvas_side - src_h) // 2))
            img = canvas
    elif show_shadow:
        pad = max(4, round(max(src_w, src_h) * 0.09))
        canvas = PILImage.new("RGBA", (src_w + 2 * pad, src_h + 2 * pad), (0, 0, 0, 0))
        canvas.paste(img, (pad, pad))
        img = canvas

    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), PILImage.Resampling.NEAREST)

    if show_shadow:
        img = _apply_shadow_aura(img)
    return img
