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


def banner(dest):
    im = Image.new("RGB", (1200, 268), "#103f44")
    d = ImageDraw.Draw(im)
    gold = "#ffca55"
    ink = "#14373a"
    cream = "#fff6df"
    coral = "#ff805e"
    for x in range(-280, 1400, 54):
        d.line((x, 268, x + 220, 0), fill="#194c50", width=3)
    for x in (-110, 980):
        for i in range(7):
            d.arc(
                (x - i * 27, 65 - i * 26, x + 350 + i * 27, 430 + i * 26),
                185,
                352,
                fill="#30726a",
                width=4,
            )
    for i in range(3):
        for j in range(5):
            for x in (24, 1056):
                if (i + j) % 2 == 0:
                    d.rectangle(
                        (x + 24 * j, 18 + i * 24, x + 24 * j + 23, 41 + i * 24),
                        "#77c6ab",
                    )
    for x, y, r, c in [
        (176, 122, 32, gold),
        (340, 57, 17, cream),
        (438, 157, 30, coral),
        (728, 47, 16, gold),
        (948, 76, 28, cream),
        (1040, 183, 19, coral),
        (290, 200, 15, cream),
    ]:
        d.polygon(
            [
                (x, y - r),
                (x + r * 0.24, y - r * 0.24),
                (x + r, y),
                (x + r * 0.24, y + r * 0.24),
                (x, y + r),
                (x - r * 0.24, y + r * 0.24),
                (x - r, y),
                (x - r * 0.24, y - r * 0.24),
            ],
            fill=c,
        )
    for x, y, c in [
        (225, 55, coral),
        (370, 185, gold),
        (984, 199, gold),
        (784, 101, cream),
        (456, 63, "#77c6ab"),
    ]:
        d.line((x, y, x + 18, y + 20), fill=c, width=10)
    # Trophy
    for x in [758, 831]:
        d.ellipse((x, 131, x + 62, 191), outline=gold, width=13)
    d.rounded_rectangle((785, 118, 866, 209), 32, gold)
    d.rectangle((785, 117, 866, 158), gold)
    d.rounded_rectangle((778, 112, 873, 124), 6, "#ffedaa")
    d.rectangle((816, 201, 835, 231), gold)
    d.rounded_rectangle((791, 225, 860, 238), 6, gold)
    d.rounded_rectangle((782, 237, 869, 268), 6, coral)
    d.polygon(
        [
            (826, 136),
            (833, 150),
            (848, 152),
            (837, 163),
            (840, 178),
            (826, 171),
            (811, 178),
            (814, 163),
            (803, 152),
            (819, 150),
        ],
        coral,
    )
    # Spaniel peeking over the baseline
    d.ellipse((494, 28, 706, 242), cream)
    for x in (470, 657):
        d.rounded_rectangle((x, 54, x + 73, 204), 35, "#c96b43")
    d.ellipse((534, 72, 595, 155), "#e89b5e")
    for x in (566, 634):
        d.ellipse((x - 9, 109, x + 9, 134), ink)
        d.ellipse((x - 4, 111, x + 1, 117), "white")
    d.rounded_rectangle((586, 177, 614, 219), 14, coral)
    for x in (549, 600):
        d.arc((x, 138, x + 51, 192), 0, 180, ink, width=7)
    d.rounded_rectangle((578, 144, 622, 168), 12, ink)
    d.rounded_rectangle((502, 47, 698, 77), 13, coral)
    d.line((504, 63, 695, 63), fill=cream, width=6)
    for x in (478, 624):
        d.rounded_rectangle((x, 215, x + 98, 300), 40, cream)
        for i in (31, 65):
            d.line((x + i, 246, x + i, 268), fill="#debb90", width=5)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, quality=95, subsampling=0)


if __name__ == "__main__":
    for url, kind, name in json.load(sys.stdin):
        if kind == "banner":
            banner(Path(sys.argv[1]) / name)
        else:
            make(url, kind, Path(sys.argv[1]) / name)
