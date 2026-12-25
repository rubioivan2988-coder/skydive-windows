"""Generate SkyDive application icons (PNG and multi-size ICO) using Pillow."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

ASSETS_DIR = Path(__file__).resolve().parent


def render_icon(size: int = 512) -> Image.Image:
    """Draw a crisp SkyDive badge icon with sky-blue/indigo gradient and glowing dive arrow."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    radius = int(size * 0.22)

    # Outer dark glass rounded square
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(12, 18, 36, 255),
        outline=(56, 189, 248, 220),
        width=max(2, int(size * 0.025)),
    )

    # Subtle glowing inner ring layers
    cx, cy = size // 2, size // 2
    for i, alpha in ((0.35, 35), (0.31, 60), (0.27, 90)):
        r = int(size * i)
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            outline=(56, 189, 248, alpha),
            width=max(1, int(size * 0.015)),
        )

    # Stylized orbital radar arc / cursor reticle
    r_inner = int(size * 0.26)
    draw.arc(
        [cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner],
        start=210,
        end=40,
        fill=(99, 102, 241, 255),
        width=max(2, int(size * 0.045)),
    )

    # Bold diving cursor chevron (white + cyan tip)
    pts_shadow = [
        (int(size * 0.34), int(size * 0.26) + int(size * 0.02)),
        (int(size * 0.72), int(size * 0.49) + int(size * 0.02)),
        (int(size * 0.52), int(size * 0.55) + int(size * 0.02)),
        (int(size * 0.46), int(size * 0.76) + int(size * 0.02)),
    ]
    draw.polygon(pts_shadow, fill=(14, 165, 233, 95))

    pts = [
        (int(size * 0.34), int(size * 0.25)),
        (int(size * 0.72), int(size * 0.48)),
        (int(size * 0.52), int(size * 0.54)),
        (int(size * 0.46), int(size * 0.75)),
    ]
    draw.polygon(pts, fill=(248, 250, 252, 255))

    # Glowing AI spark dot
    dot_r = int(size * 0.055)
    dx, dy = int(size * 0.69), int(size * 0.29)
    draw.ellipse([dx - dot_r * 2, dy - dot_r * 2, dx + dot_r * 2, dy + dot_r * 2], fill=(56, 189, 248, 80))
    draw.ellipse([dx - dot_r, dy - dot_r, dx + dot_r, dy + dot_r], fill=(56, 189, 248, 255))

    return img


def generate_icons(output_dir: Path | None = None) -> tuple[Path, Path]:
    target = output_dir or ASSETS_DIR
    target.mkdir(parents=True, exist_ok=True)
    png_path = target / "skydive.png"
    ico_path = target / "skydive.ico"

    master = render_icon(512)
    master.save(png_path, format="PNG")
    master.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return png_path, ico_path


if __name__ == "__main__":
    png, ico = generate_icons()
    print(f"Icons generated: {png} | {ico}")
