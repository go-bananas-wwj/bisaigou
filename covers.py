"""Offline, deterministic 2.35:1 WeChat thumbnails. Private art is optional."""

from __future__ import annotations
from datetime import date, datetime, timedelta
from pathlib import Path
import os, re, tempfile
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
    ("#122546", "#13688a"),
    ("#102f38", "#097e76"),
    ("#17203e", "#425c92"),
    ("#163045", "#2e697a"),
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
        top = f"{capacity[1]}GB 显存"
        bottom = top
        strap = f"{win[0]} {win[1]} + 显卡" + ("（税前）" if "税前" in award else "")
    else:
        if "CAD" in task and "BIM" in task:
            top = "CAD → BIM"
            theme = "build"
        elif "PNG" in task and "SVG" in task:
            top = "PNG → SVG"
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
    if theme == "build":
        tag = tag.split("·")[0].strip()
    return dict(
        day=spec["day"],
        tag=headlines.short(tag, 24),
        top=top,
        bottom=bottom,
        strap=strap,
        theme=theme,
    )


def draw(plan, path, *, artwork=None):
    """One text-free master for both WeChat layouts and the square chat crop."""
    from PIL import Image, ImageDraw, ImageOps

    file = Path(artwork) if artwork is not None else None
    if file is not None and not file.is_file():
        raise ValueError("本期插画不存在")
    if file is None:
        assets = Path(
            os.getenv("BISAIGOU_ART_DIR") or Path.home() / ".local/share/bisaigou-brand"
        )
        file = assets / (plan["theme"] + ".png")
        if not file.is_file():
            file = assets / "trophy.png"
    art = None
    if file.is_file():
        with Image.open(file) as source:
            art = source.convert("RGBA")
    if art is not None and art.width / art.height >= 1.65:
        # The daily illustration already contains the whole scene and the
        # subject on the right. Crop only the excess around the center.
        fitted = ImageOps.fit(art, (W, H), method=Image.Resampling.LANCZOS)
        im = Image.new("RGB", (W, H), "#14232c")
        im.paste(fitted, mask=fitted.getchannel("A"))
    else:
        # Transparent mascot fallback. Use the whole horizontal field.
        day = date.fromisoformat(plan["day"])
        base, light = PALETTES[day.toordinal() % len(PALETTES)]
        im = ImageOps.colorize(
            Image.linear_gradient("L").rotate(-90), base, light
        ).resize((W, H))
        d = ImageDraw.Draw(im, "RGBA")
        for n in range(10):
            d.arc(
                (-480 + n * 58, -165 + n * 12, 1350 + n * 58, 900 + n * 12),
                190,
                348,
                fill=(147, 230, 234, 45),
                width=3,
            )

        def cup(x, y, k):
            def box(a, b, c, e):
                return (x + a * k, y + b * k, x + c * k, y + e * k)

            gold = "#f9bd47"
            for i in (-45, 120):
                d.ellipse(box(i, 20, i + 94, 134), outline=gold, width=round(14 * k))
            d.rounded_rectangle(box(0, 0, 170, 166), round(55 * k), fill=gold)
            d.rectangle(box(0, 0, 170, 53), fill="#ffda76")
            d.rectangle(box(74, 150, 96, 205), fill=gold)
            d.rounded_rectangle(box(28, 201, 142, 220), round(7 * k), fill=gold)

        cup(277, 140, 1.55)
        if art is not None:
            art.thumbnail((H - 16, H - 20), Image.Resampling.LANCZOS)
            im.paste(
                art,
                (SQUARE_LEFT + (H - art.width) // 2, H - art.height),
                art.getchannel("A"),
            )
        else:
            cup(1050, 132, 1.5)

    # Keep detail across the lower half on single-article cards. WeChat
    # supplies both the headline and its own scrim on multi-article cards.
    ramp = Image.new("L", (1, H))
    ramp.putdata([round(104 * max(0, (y / H - 0.42) / 0.58) ** 1.35) for y in range(H)])
    im.paste((3, 12, 21), (0, 0, W, H), ramp.resize((W, H)))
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
