# -*- coding: utf-8 -*-
"""生成桌面图标 assets/icon.ico 与 assets/icon_256.png。
设计：深色圆角方块（GitHub Dark 风格）+ 蓝色双向同步箭头环 + 白色上传箭头。
运行：py tools/make_icon.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024  # 超采样画布
OUT = Path(__file__).resolve().parents[1] / "assets"
OUT.mkdir(exist_ok=True)

TOP, BOTTOM = (13, 17, 23), (22, 27, 34)
BLUE, BLUE_D = (88, 166, 255), (31, 111, 235)
WHITE = (255, 255, 255)
GREEN = (63, 185, 80)

img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

# 1. 渐变圆角背景
grad = Image.new("RGB", (S, S))
gd = ImageDraw.Draw(grad)
for y in range(S):
    t = y / (S - 1)
    gd.line([(0, y), (S, y)], fill=tuple(int(TOP[i] + (BOTTOM[i] - TOP[i]) * t) for i in range(3)))
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.22), fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)

# 2. 同步箭头环：两段圆弧 + 三角箭头
cx = cy = S / 2
R = S * 0.30
W = int(S * 0.075)
for start in (200, 20):  # 两段弧，各 140°
    d.arc([cx - R, cy - R, cx + R, cy + R], start=start, end=start + 140, fill=BLUE, width=W)
    # 箭头位于弧末端，指向切线方向
    a = math.radians(start + 140)
    tip = (cx + R * math.cos(a), cy + R * math.sin(a))
    # PIL 的角度顺时针增长，切线方向 = a + 90°
    t = a + math.pi / 2
    bx, by = tip[0] - W * 1.5 * math.cos(t), tip[1] - W * 1.5 * math.sin(t)
    nx, ny = -math.sin(t), math.cos(t)
    d.polygon([tip, (bx + nx * W, by + ny * W), (bx - nx * W, by - ny * W)], fill=BLUE)

# 3. 中心白色上传箭头
aw = S * 0.085          # 箭杆半宽
top = cy - S * 0.17
shaft_bottom = cy + S * 0.15
head_w, head_h = S * 0.16, S * 0.16
d.rounded_rectangle([cx - aw, top + head_h * 0.6, cx + aw, shaft_bottom], radius=aw, fill=WHITE)
d.polygon([(cx, top), (cx - head_w, top + head_h), (cx + head_w, top + head_h)], fill=WHITE)
# 4. 底部托盘线 + 绿色状态点
d.rounded_rectangle([cx - S * 0.21, shaft_bottom + S * 0.045, cx + S * 0.21, shaft_bottom + S * 0.045 + W * 0.75],
                    radius=W * 0.35, fill=BLUE_D)
d.ellipse([cx + R * 0.62, cy - R * 1.22, cx + R * 0.62 + S * 0.085, cy - R * 1.22 + S * 0.085], fill=GREEN)

sizes = [256, 128, 64, 48, 32, 16]
frames = []
for n in sizes:
    f = img.resize((n, n), Image.LANCZOS)
    if n <= 32:  # 小尺寸加描边，保证在浅色桌面上可辨
        ImageDraw.Draw(f).rounded_rectangle([0, 0, n - 1, n - 1], radius=int(n * 0.22), outline=(48, 54, 61, 255), width=1)
    frames.append(f)
frames[0].save(OUT / "icon.ico", format="ICO", sizes=[(n, n) for n in sizes], append_images=frames[1:])
img.resize((256, 256), Image.LANCZOS).save(OUT / "icon_256.png")
print("icon written:", OUT / "icon.ico")
