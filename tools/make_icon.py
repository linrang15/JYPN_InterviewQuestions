"""生成应用图标 assets/icon.ico（多尺寸）与 assets/icon.png。

用法：
    python tools/make_icon.py
依赖：Pillow（仅生成图标时需要，不在运行依赖中）。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
S = 512
DARK = (21, 23, 27, 255)
AMBER = (245, 179, 1, 255)
BLUE = (74, 144, 217, 255)
WHITE = (255, 255, 255, 255)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle([0, 0, S - 1, S - 1], radius=110, fill=DARK)
    # 场记板上盖
    draw.rounded_rectangle([88, 120, 424, 208], radius=18, fill=AMBER)
    for x in range(112, 424, 64):
        draw.polygon([(x, 120), (x + 28, 120), (x + 8, 208), (x - 20, 208)], fill=DARK)
    # 场记板主体
    draw.rounded_rectangle([88, 208, 424, 404], radius=24, fill=BLUE)
    # 播放三角
    draw.polygon([(222, 252), (222, 352), (312, 302)], fill=WHITE)

    img.save(ASSETS / "icon.png")
    img.save(
        ASSETS / "icon.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"已生成 {ASSETS / 'icon.ico'} 与 {ASSETS / 'icon.png'}")


if __name__ == "__main__":
    main()
