"""Generate and check the small illustrated entry codes for a daily edition."""

import json, sys
from pathlib import Path
from PIL import Image, ImageDraw
import qrcode, zxingcpp


def make(url, kind, dest):
    ink, accent, pale = {
        "camera": ("#372558", "#8753d1", "#f3eeff"),
        "book": ("#143955", "#2878b6", "#eaf6ff"),
        "chart": ("#532618", "#eb6338", "#fff1e6"),
        "chip": ("#073f40", "#018679", "#e4faf2"),
        "cup": ("#533326", "#c66b14", "#fff4dc"),
    }[kind]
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
    frame = Image.new("RGB", (n + 36, n + 36), "white")
    draw = ImageDraw.Draw(frame)
    draw.rounded_rectangle((0, 0, n + 35, n + 35), 48, pale)
    frame.paste(img, (18, 18))
    for a, b in [(0, 0), (n + 35, 0), (0, n + 35), (n + 35, n + 35)]:
        u = 1 if a == 0 else -1
        v = 1 if b == 0 else -1
        draw.line(
            [
                (a + u * 62, b + v * 12),
                (a + u * 26, b + v * 12),
                (a + u * 12, b + v * 26),
                (a + u * 12, b + v * 62),
            ],
            fill=accent,
            width=9,
        )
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
