#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 APK/AAB 里的启动图标确实是金麒麟（不是 Capacitor 默认蓝斜杠标）。

用法：verify_apk.py <apk 或 aab 路径>
- 检查 res/mipmap-{mdpi,hdpi,xhdpi,xxhdpi,xxxhdpi}/ic_launcher.png 是否都在
  （APK 里目录带 -v4 后缀，AAB 里路径带 base/ 前缀，都按后缀匹配）
- 检查 mipmap-anydpi-v26/ic_launcher.xml 与 ic_launcher_round.xml 是否存在
- 把 xxxhdpi 的 ic_launcher.png 与 assets/icon.png 缩到同尺寸逐像素比对，
  平均色差 < 5 才算通过（aapt2 压 PNG 是无损的，像素应对得上）
任一项不过就 exit 1。
"""
import sys
import zipfile

from PIL import Image, ImageChops, ImageStat

ICON_SRC = "assets/icon.png"
DENSITIES = ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi")
MAX_MEAN_DIFF = 5.0


def find_entry(zf, suffix):
    for name in zf.namelist():
        if name.endswith(suffix):
            return name
    return None


def main():
    if len(sys.argv) != 2:
        print("用法：verify_apk.py <apk 或 aab 路径>", file=sys.stderr)
        return 2
    path = sys.argv[1]
    zf = zipfile.ZipFile(path)
    missing = []
    for d in DENSITIES:
        if not (find_entry(zf, f"mipmap-{d}-v4/ic_launcher.png")
                or find_entry(zf, f"mipmap-{d}/ic_launcher.png")):
            missing.append(f"mipmap-{d}/ic_launcher.png")
    for name in ("mipmap-anydpi-v26/ic_launcher.xml",
                 "mipmap-anydpi-v26/ic_launcher_round.xml"):
        if not find_entry(zf, name):
            missing.append(name)
    if missing:
        print(f"verify_apk: 缺少启动图标文件：{missing}", file=sys.stderr)
        return 1

    entry = (find_entry(zf, "mipmap-xxxhdpi-v4/ic_launcher.png")
             or find_entry(zf, "mipmap-xxxhdpi/ic_launcher.png"))
    got = Image.open(zf.open(entry)).convert("RGB")
    want = Image.open(ICON_SRC).convert("RGB").resize(got.size, Image.LANCZOS)
    diff = ImageChops.difference(got, want)
    mean = max(ImageStat.Stat(diff).mean)
    print(f"verify_apk: {path} xxxhdpi 图标 {got.size}，与金麒麟源图平均色差 {mean:.2f}")
    if mean >= MAX_MEAN_DIFF:
        print("verify_apk: 图标与金麒麟源图对不上（不是金麒麟）", file=sys.stderr)
        return 1
    print("verify_apk: OK，启动图标是金麒麟")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
