"""Generate and check the small illustrated entry codes for a daily edition."""

import json, sys
from pathlib import Path
from PIL import Image, ImageDraw
import qrcode, zxingcpp


def make(url, kind, dest):
    ink, accent = "#1b2930", "#285856"
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_H, box_size=10, border=4
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color=ink, back_color="white").convert("RGB")
    n = img.width
    d = ImageDraw.Draw(img)
    # High correction level leaves room for a small, category-specific emblem.
    x = n // 2
    d.rounded_rectangle((x - 44, x - 44, x + 44, x + 44), 20, "white")
    d.rounded_rectangle((x - 38, x - 38, x + 38, x + 38), 17, accent)

    def points(*pairs):
        return [(x + i, x + j) for i, j in pairs]

    if kind == "camera":
        d.rounded_rectangle(points((-27, -15), (27, 20)), 6, "white")
        d.rectangle(points((-13, -21), (10, -12)), "white")
        d.ellipse(points((-12, -10), (12, 14)), accent)
        d.ellipse(points((-6, -4), (6, 8)), "white")
    elif kind == "chart":
        for i in range(3):
            d.rectangle(points((-23 + i * 18, 4 - i * 11), (-13 + i * 18, 21)), "white")
        d.line(
            points((-25, -10), (-11, -20), (-4, -17), (8, -26)), fill="white", width=5
        )
    elif kind == "book":
        for s in (-1, 1):
            d.polygon(
                points((s * 3, -15), (s * 26, -21), (s * 26, 15), (s * 3, 21)), "white"
            )
    elif kind == "chip":
        d.rectangle(points((-18, -18), (18, 18)), outline="white", width=5)
        d.rectangle(points((-7, -7), (7, 7)), fill="white")
        for s in [-1, 1]:
            for k in [-11, 0, 11]:
                d.line(points((s * 18, k), (s * 26, k)), fill="white", width=5)
                d.line(points((k, s * 18), (k, s * 26)), fill="white", width=5)
    else:
        d.polygon(points((-19, -20), (19, -20), (14, 1), (0, 13), (-14, 1)), "white")
        d.line(points((0, 4), (0, 21)), fill="white", width=6)
        d.line(points((-14, 21), (14, 21)), fill="white", width=6)
    frame = img
    dest.parent.mkdir(parents=True, exist_ok=True)
    frame.save(dest, quality=96, subsampling=0)
    check = Image.open(dest)
    for size in (check.width, 192):
        code = zxingcpp.read_barcode(check.resize((size, size)))
        if not code or code.text != url:
            raise ValueError("赛事二维码校验失败")


if __name__ == "__main__":
    for url, kind, name in json.load(sys.stdin):
        make(url, kind, Path(sys.argv[1]) / name)
