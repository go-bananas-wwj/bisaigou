"""Offline, deterministic 2.35:1 WeChat thumbnails. Private art is optional."""

from __future__ import annotations
from datetime import date, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import math, os, re, random, tempfile
import headlines
from sources import CN

W, H = 1504, 640
# WeChat uses normalized coordinates with at most six decimal places.
# A single upload supplies both the feed banner and the square chat image.
SQUARE_LEFT = W - H
CROP_FIELDS = {
    "pic_crop_235_1": "0_0_1_1",
    "pic_crop_1_1": f"{SQUARE_LEFT / W:.6f}_0_1_1",
}
PALETTES = [
    ("#081748", "#224dc4", "#ffcf44", "#6bedff"),
    ("#071f30", "#006c67", "#fbda53", "#65ffcc"),
    ("#261146", "#7038bc", "#ffe557", "#e5bdff"),
    ("#3f1714", "#ba401f", "#ffec8d", "#ffb788"),
    ("#10183a", "#00688e", "#f9ff79", "#72e2fb"),
    ("#270e3e", "#a01c63", "#ffca61", "#ffb5dc"),
]


def lead_row(spec, title):
    dt = datetime.fromisoformat(spec["day"]).replace(tzinfo=CN)
    rows = spec["rows"]
    if not rows:
        raise ValueError("空稿无法生成封面")
    # Match the frozen headline, even when the best entry is not first.
    winning_title, chosen = headlines.select(
        rows, dt, spec.get("edition", {}).get("recent_titles", ())
    )
    row = (
        chosen
        if chosen and winning_title == title
        else next(
            (
                r
                for r in rows
                if any(
                    headlines.clean(text) == title
                    for _, text in headlines.candidates(r, dt)
                )
            ),
            None,
        )
    )
    if row is None:
        row = next((r for r in rows if headlines.subject(r) in title), rows[0])
    return row


def make_plan(spec, title):
    row = lead_row(spec, title)
    name = headlines.subject(row)
    task = row.get("task", "")
    deadline = datetime.fromisoformat(row["next_at"]).astimezone(CN)
    when = f"{deadline.month} 月 {deadline.day} 日" + (
        "报名截止" if row.get("next_kind") == "registration" else "投稿截止"
    )
    if not row.get("date_only") and deadline.hour == deadline.minute == 0:

        prev = deadline - timedelta(days=1)
        when = f"{prev.month} 月 {prev.day} 日 24:00 截止"
    award = headlines.award_text(row)
    prize = row.get("editor_prize") or row.get("prize") or row.get("award", "")
    capacity = headlines.CAPACITY.search(row.get("stage") or "")
    win = headlines.win_details(row)
    theme = (
        "code"
        if row.get("hackathon")
        or {"AI / 大模型", "软件开发", "算法 / 数据"} & set(row.get("tracks", []))
        else "trophy"
    )
    top = name
    bottom = when
    if capacity and win and win[2]:
        theme = "gpu"
        top = "每队独享"
        bottom = f"{capacity[1]}GB 显存"
        strap = f"{win[0]} {win[1]} + 显卡" + ("（税前）" if "税前" in award else "")
    else:
        if "CAD" in task and "BIM" in task:
            top = "施工图变 3D"
            theme = "build"
        elif "PNG" in task and "SVG" in task:
            top = "工程图转 SVG"
            theme = "build"
        elif "高德" in name and "地图" in title:
            top = "用地图做 AI"
        elif "表格" in task and "通义千问" in task:
            top = "AI 读懂表格"
        elif "算子" in name and "推理" in task:
            top = "给大模型提速"
        elif "语音" in task and "Twilio" in name:
            top = "实时语音 AI"
        elif "电竞" in task and "JetBrains" in task:
            top = "做一款电竞应用"
        elif "开放智能体" in task and "网站" in task:
            top = "给智能体搭网站"
        elif "QwenPaw" in name:
            top = "给智能体写插件"
        elif len(top) > 16:
            top = headlines.short(top, 16)
        if win:
            bottom = f"{win[0]} {win[1]}"
            if win[2]:
                bottom += " + 显卡"
        elif award and "单题最高" in prize:
            bottom = prize.split("（")[0]
        elif award and "各获" in award and "高德" in name:
            cash = re.search(r"各获\s*([\d,]+\s*元)", award)
            if cash:
                bottom = "首席现金奖 " + headlines.format_amount(cash[1])
        elif "Token" in prize:
            bottom = "Token 奖励"
        elif "积分" in prize:
            bottom = "积分奖励"
        elif award and re.search("总奖金|奖池", award) and len(award) < 16:
            bottom = award
        strap = (
            when
            if bottom != when
            else (
                prize
                if 0 < len(prize) <= 17
                else row.get("focus") or row.get("source", "赛事指南")
            )
        )
        if "税前" in award and bottom != when:
            strap = "税前奖金  /  " + when
    tag = (
        name
        if name != top
        else (row.get("focus") or (row.get("tracks") or ["赛事精选"])[0])
    )
    return dict(
        day=spec["day"],
        tag=headlines.short(tag, 24),
        top=top,
        bottom=bottom,
        strap=strap,
        theme=theme,
    )


@lru_cache(maxsize=4)
def font_path():
    opts = [
        os.getenv("BISAIGOU_FONT"),
        Path.home() / ".local/share/fonts/NotoSansSC-Black.otf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
    ]
    for item in opts:
        if item and Path(item).is_file():
            return str(item)
    raise RuntimeError("请通过 BISAIGOU_FONT 指定可读的中文粗体字体文件")


def _rgb(hexcolor):
    return tuple(bytes.fromhex(hexcolor.lstrip("#")))


def draw(plan, path, *, artwork=None):
    from PIL import Image, ImageDraw, ImageFont

    day = date.fromisoformat(plan["day"])
    anchor = day.toordinal()
    theme = plan["theme"]
    base, light, accent, sub = PALETTES[
        (anchor - date(2026, 12, 22).toordinal()) % len(PALETTES)
    ]
    seed = sha256((plan["day"] + plan["tag"]).encode()).hexdigest()
    rng = random.Random(seed)
    # A date-dependent print pattern, not a network request.
    bg = Image.new("RGB", (188, 80))
    dark, bright = _rgb(base), _rgb(light)
    bg.putdata(
        [
            tuple(
                int(
                    a
                    + (b - a) * max(0, 1 - math.hypot((x - 136) / 168, (y - 26) / 120))
                )
                for a, b in zip(dark, bright)
            )
            for y in range(80)
            for x in range(188)
        ]
    )
    im = bg.resize((W, H), Image.Resampling.BICUBIC)
    d = ImageDraw.Draw(im, "RGBA")
    for radius in range(230, 765, 48):
        d.ellipse(
            (1140 - radius, 314 - radius, 1140 + radius, 314 + radius),
            outline=(*_rgb(sub), 35),
            width=2,
        )
    for i in range(38):
        x, y = rng.randrange(750, W + 20), rng.randrange(13, H)
        d.line(
            (x, y, x + rng.randrange(14, 83), y - 20),
            fill=(*_rgb(sub), rng.randrange(35, 125)),
            width=rng.choice([2, 4, 6]),
        )
    for x in range(76, 680, 23):
        for y in range(582, 656, 22):
            d.ellipse((x, y, x + 4, y + 4), fill=(255, 255, 255, 45))
    for x, y, n in [(841, 120, 24), (1410, 90, 16), (855, 502, 14), (1460, 471, 20)]:
        d.polygon(
            [
                (x, y - n),
                (x + n * 0.25, y - n * 0.25),
                (x + n, y),
                (x + n * 0.25, y + n * 0.25),
                (x, y + n),
                (x - n * 0.25, y + n * 0.25),
                (x - n, y),
                (x - n * 0.25, y - n * 0.25),
            ],
            fill=accent,
        )

    def label(text, x, mid, width, maximum, color, stroke=0):
        for size in range(maximum, 15, -2):
            f = ImageFont.truetype(font_path(), size)
            left, t, right, b = d.textbbox((0, 0), text, font=f, stroke_width=stroke)
            if right - left <= width:
                break
        if right - left > width:
            raise ValueError("封面文字过长")
        d.text(
            (x - left, mid - (t + b) / 2), text, fill=color, font=f, stroke_width=stroke
        )

    d.rounded_rectangle((72, 48, 263, 114), radius=33, fill=accent)
    label("比赛狗", 106, 80, 130, 38, base)
    label(day.strftime("%m.%d"), 293, 81, 143, 38, "white")
    d.line((441, 62, 441, 102), fill=(*_rgb(sub), 185), width=3)
    label(plan["tag"], 472, 82, SQUARE_LEFT - 488, 36, sub)
    label(plan["top"], 72, 221, SQUARE_LEFT - 88, 116, "white", 1)
    label(plan["bottom"], 72, 380, SQUARE_LEFT - 88, 143, accent, 1)
    d.rounded_rectangle((74, 501, 84, 559), 5, fill=sub)
    label(plan["strap"], 111, 530, SQUARE_LEFT - 127, 51, "white")
    assets = Path(
        os.getenv("BISAIGOU_ART_DIR") or Path.home() / ".local/share/bisaigou-brand"
    )
    file = Path(artwork) if artwork is not None else assets / (theme + ".png")
    if artwork is not None and not file.is_file():
        raise ValueError("本期插画不存在")
    if not file.is_file():
        file = assets / "trophy.png"
    if file.is_file():
        with Image.open(file) as source:
            art = source.convert("RGBA")
            art.thumbnail((H - 16, H - 23), Image.Resampling.LANCZOS)
            im.paste(
                art,
                (SQUARE_LEFT + (H - art.width) // 2, H - art.height),
                art.getchannel("A"),
            )
    else:
        # Fully offline public edition: a tournament ticket and its date.
        d.rounded_rectangle((955, 111, 1415, 535), 48, fill=accent)
        for x in [955, 1415]:
            d.ellipse((x - 20, 373, x + 20, 413), fill=light)
        for x in range(989, 1392, 30):
            d.line((x, 393, x + 14, 393), fill=base, width=3)
        label(day.strftime("%d"), 1040, 254, 339, 218, base)
        label(day.strftime("%Y  /  %m"), 1020, 457, 333, 56, base)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, suffix=".jpg"
    ) as handle:
        tmp = Path(handle.name)
    try:
        im.save(tmp, quality=92, optimize=True, subsampling=0)
        with Image.open(tmp) as check:
            check.verify()
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def render(spec, title, folder):
    return draw(make_plan(spec, title), Path(folder) / "cover.jpg")
