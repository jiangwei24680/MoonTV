#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 assets/icon.png（金麒麟）生成到安卓工程的启动图标。

背景：工作流每次 `npx cap add android` 都会重新生成 android/ 工程，
从不把 assets/icon.png 生成到启动图标，APK 里一直是 Capacitor 默认
蓝色斜杠标。本脚本在 cap add/sync 之后、gradle 构建之前运行，
把金麒麟图标写进 android/app/src/main/res：
- mipmap-{mdpi,hdpi,xhdpi,xxhdpi,xxxhdpi}/ic_launcher.png（传统图标）
- 同目录 ic_launcher_round.png（圆形裁剪）
- 同目录 ic_launcher_foreground.png（自适应图标前景，与 @capacitor/assets 行为一致）
- values/ic_launcher_background.xml（自适应图标底色，取图标渐变中间色；
  模板的 mipmap-anydpi-v26/*.xml 本来就引用 @color/ic_launcher_background）

只改安卓启动图标，不动 public/logo.png（加载动画）与任何 splash。
幂等：重复运行会覆盖为同一批文件；图标源缺失或尺寸不对会直接失败。
"""
import hashlib
import os
import sys

from PIL import Image, ImageDraw

ICON_SRC = "assets/icon.png"
RES = "android/app/src/main/res"

# 传统启动图标尺寸（mdpi 基线 48dp）
LEGACY = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
# 自适应图标前景图层尺寸（108dp）
ADAPTIVE = {"mdpi": 108, "hdpi": 162, "xhdpi": 216, "xxhdpi": 324, "xxxhdpi": 432}

ADAPTIVE_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
</adaptive-icon>
"""


def background_color(icon):
    """自适应图标底色：取图标左边缘中点的渐变中间色。"""
    return icon.getpixel((0, icon.height // 2))


def round_icon(icon, size):
    """圆形裁剪的图标（透明底）。"""
    img = icon.resize((size, size), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def main():
    if not os.path.isfile(ICON_SRC):
        print(f"generate_icons: 图标源 {ICON_SRC} 不存在", file=sys.stderr)
        return 1
    with open(ICON_SRC, "rb") as f:
        digest = hashlib.md5(f.read()).hexdigest()
    icon = Image.open(ICON_SRC).convert("RGB")
    if icon.size != (1600, 1600):
        print(f"generate_icons: 图标源尺寸 {icon.size}，期望 1600x1600", file=sys.stderr)
        return 1
    bg = background_color(icon)
    bg_hex = f"#{bg[0]:02X}{bg[1]:02X}{bg[2]:02X}"
    print(f"generate_icons: 图标源 {ICON_SRC} md5={digest[:12]} 底色={bg_hex}")

    written = []
    for density, size in LEGACY.items():
        d = os.path.join(RES, f"mipmap-{density}")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "ic_launcher.png")
        icon.resize((size, size), Image.LANCZOS).save(p)
        written.append(p)
        p = os.path.join(d, "ic_launcher_round.png")
        round_icon(icon, size).save(p)
        written.append(p)
    for density, size in ADAPTIVE.items():
        d = os.path.join(RES, f"mipmap-{density}")
        p = os.path.join(d, "ic_launcher_foreground.png")
        icon.resize((size, size), Image.LANCZOS).save(p)
        written.append(p)
    # 自适应图标底色（模板默认值是白色 #FFFFFF，须改成图标蓝）
    values_dir = os.path.join(RES, "values")
    os.makedirs(values_dir, exist_ok=True)
    p = os.path.join(values_dir, "ic_launcher_background.xml")
    with open(p, "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
                f'    <color name="ic_launcher_background">{bg_hex}</color>\n</resources>\n')
    written.append(p)
    # 自适应图标定义（模板自带时已是此引用；缺失时补一份）
    v26 = os.path.join(RES, "mipmap-anydpi-v26")
    os.makedirs(v26, exist_ok=True)
    for name in ("ic_launcher.xml", "ic_launcher_round.xml"):
        p = os.path.join(v26, name)
        if not os.path.isfile(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(ADAPTIVE_XML)
            written.append(p)
    print(f"generate_icons: OK，写了 {len(written)} 个文件")
    for p in sorted(written):
        print("  ", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
