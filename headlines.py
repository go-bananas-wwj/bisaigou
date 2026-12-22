"""Rank factual, single-contest angles without counting articles or summing prizes."""

import re
from datetime import datetime, timedelta
from sources import CN

LIMIT = 42
WIN = re.compile(
    r"(冠军|第一名|一等奖)\s*(?:可获|为|获|奖金|奖励|奖)?\s*(\d[\d,]*(?:\.\d+)?\s*万?\s*(?:美元|元))"
)
CAPACITY = re.compile(r"每队独享\s*(\d{1,4})\s*GB\s*显存", re.I)


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip(" 。！!，,：:·｜|")


def short(text, size):
    text = clean(text)
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def subject(r):
    title = clean(r.get("title") or r["name"])
    title = re.sub(r"^20\d\d年(?:第[一二三四五六七八九十]+届)?", "", title)
    if title.startswith("Build on ") and title.endswith("黑客松"):
        title = title.removeprefix("Build on ")
    return re.sub(r"\s*线上黑客松$", " 黑客松", title)


def award_text(r):
    if r.get("listing_only") or r.get("cash") is False:
        return ""
    raw = clean(r.get("award"))
    if re.search(
        "非现金|等值|代金券|报名费|未公布|无现金|没有现金|待定|代币|Token|学分|礼品卡|抵用券|价值|瓜分|最高可达",
        raw,
        re.I,
    ):
        return ""
    return raw


def format_amount(raw):
    """Use exact amounts; never round a number to obtain a stronger headline."""
    raw = re.sub(r"[ ,]", "", raw)
    match = re.fullmatch(r"(\d+)(元|美元)", raw)
    if match and int(match[1]) >= 10000 and int(match[1]) % 100 == 0:
        return f"{int(match[1])/10000:.2f}".rstrip("0").rstrip(".") + " 万" + match[2]
    return re.sub(r"(?<=\d)(?=万|美元|元)", " ", raw)


def candidates(r, now):
    title = subject(r)
    award = award_text(r)
    desc = clean(r.get("task", ""))
    capacity = CAPACITY.search(r.get("stage") or "")
    win = WIN.search(award)
    if win:
        level, amount = win.groups()
        amount = format_amount(amount) + ("（税前）" if "税前" in award else "")
        if "单张组总冠军" in award:
            level = "单张组总冠军"
        elif "季度一等奖" in award:
            level = "季度一等奖"
        elif level == "第一名":
            level = "冠军"
        if (
            level == "冠军"
            and re.search(r"(?:冠军|第一名)[^。；、\n]{0,60}显卡", award)
            and "黑客松" in title
        ):
            if capacity:
                yield 95, f"每队独享 {capacity[1]}GB 显存！{title}冠军拿 {amount}和显卡"
            yield 85, f"{title}，冠军拿 {amount}和显卡"
        if "CAD" in desc and "BIM" in desc and "AI / 大模型" in r.get("tracks", []):
            yield 88, f"让 AI 把施工图变成 3D 模型，{level} {amount}"
        elif "PNG" in desc and "SVG" in desc and "AI / 大模型" in r.get("tracks", []):
            yield 86, f"让 AI 把工程图还原成可编辑的 SVG，{level} {amount}"
        elif "表格" in desc and "通义千问" in desc:
            yield 85, f"用通义千问读懂复杂表格，{level} {amount}"
        yield 79, f"{title}，{level} {amount}"
    if "每题" in award and "最优团队" in award:
        match = re.fullmatch(r"单题最高 ([\d,.]+ 元（税前）)", r.get("prize", ""))
        if match and "算子" in title and "推理" in desc:
            yield 82, f"给大模型推理提速，{title}单题最高 {match[1]}"
    individual = re.search(r"各获\s*([\d,]+\s*元)", award)
    if individual and "高德" in title and "个人赛" in r.get("audience", ""):
        yield 80, f"一个人也能参赛！用高德地图做 AI 应用，争取 {format_amount(individual[1])}现金奖"
    # A short concrete task can lead even when the prize is unfamiliar.
    first = clean(desc.split("。")[0])
    if (
        4 <= len(first) <= 19
        and first.startswith(("用", "让", "把", "做", "开发"))
        and win
        and not re.search("不是|并非|禁止|不得", first)
    ):
        yield 81, f"{first}，{level} {amount}"
    if "个人赛" in r.get("audience", "") and win:
        yield 78, f"一个人就能报！{title}，{level} {amount}"
    pool = re.search(
        r"(总奖金池|奖金池|总奖金)\s*(?:为|共计|达)?\s*([\d,.]+\s*万?\s*(?:美元|元))",
        award,
    )
    if pool and not win and "每题" not in award:
        yield 69, f"{title}，{pool[1]} {pool[2]}" + (
            "（税前）" if "税前" in award else ""
        )
    if "插件" in desc and "Token" in (r.get("award") or "") and "QwenPaw" in title:
        yield 60, "给 QwenPaw 写个插件，能赢多少 Token？"
    if (
        "按月" in (r.get("award") or "")
        and "积分" in r["award"]
        and "兑换奖品" in r["award"]
    ):
        yield 56, f"{title}按月打榜，达标选手可获积分换奖品"
    task = clean(desc.split("。")[0])
    if (
        4 <= len(task) <= 23
        and title not in task
        and task.startswith(("让", "用", "把", "为", "给", "将", "做", "开发"))
    ):
        yield 52, f"{task}，试试{title}"
    d = datetime.fromisoformat(r["next_at"]).astimezone(CN)
    label = {"registration": "报名", "submission": "投稿", "final": "本阶段"}.get(
        r.get("next_kind"), "本阶段"
    )
    date = f"{d.month} 月 {d.day} 日"
    if not r.get("date_only") and d.hour == d.minute == d.second == 0:
        day = d - timedelta(days=1)
        date = f"{day.month} 月 {day.day} 日 24:00"
    elif d.date() == now.astimezone(CN).date() and not r.get("date_only") and d > now:
        date = f"今天 {d:%H:%M}"
    ending = f"{date} {label}截止"
    yield 35, f"{short(title,LIMIT-len(ending)-1)}，{ending}"
    yield 20, f"{short(title,28)}的参赛条件与赛程"


def select(rows, now, recent=()):
    """Choose one verified lead. Topic, task and prize must belong to it."""
    bonus = {"new": 14, "yesterday": 5, "ongoing": 0}
    ranked = []
    # The database supplies newest first. A different angle on the same
    # contest can still feel repetitive, so also rotate the leading event.
    recent = tuple(recent)[:7]
    for i, r in enumerate(rows):
        if (
            r.get("listing_only")
            or r.get("domestic") is False
            or datetime.fromisoformat(r["next_at"]).astimezone(CN) <= now
        ):
            continue
        options = [(score, clean(line)) for score, line in candidates(r, now)]
        variants = {line for _, line in options}
        repeated_topic = any(
            title in variants or (len(subject(r)) >= 4 and subject(r) in title)
            for title in recent[:2]
        )
        for score, line in options:
            if (
                not line
                or len(line) > LIMIT
                or re.search(r"今日新增|新收录\s*\d+|新增\s*\d+", line)
            ):
                continue
            tech = r.get("hackathon") or bool(
                set(r.get("tracks", ()))
                & {"AI / 大模型", "软件开发", "硬件 / 机器人", "算法 / 数据"}
            )
            adjusted = (
                score
                + bonus.get(r.get("section", "new"), 0)
                + 8 * bool(tech)
                + 6 * bool(award_text(r))
                - 18 * repeated_topic
            )
            ranked.append(
                (
                    (
                        line in recent,
                        not r.get("domestic", False),
                        -adjusted,
                        i,
                    ),
                    line,
                    r,
                )
            )
    return (
        min(ranked, key=lambda x: x[0])[1:]
        if ranked
        else ("比赛狗参赛指南｜报名条件与截止日期", None)
    )


def choose(rows, now, recent=()):
    return select(rows, now, recent)[0]
