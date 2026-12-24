"""Rank factual, single-contest angles without counting articles or summing prizes."""

import re
from datetime import datetime, timedelta
from sources import CN

LIMIT = 42
CURRENCY = r"(?:美元|加元|澳元|欧元|英镑|日元|元)"
WIN = re.compile(
    r"(冠军|第一名|一等奖)\s*(?:可获|为|获|奖金|奖励|奖|各含|含)?\s*(\d[\d,]*(?:\.\d+)?\s*万?\s*"
    + CURRENCY
    + r")"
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
    return re.sub(r"(?<=\d)(?=万|" + CURRENCY + ")", " ", raw)


def win_details(r):
    """Keep the prize level, currency and any hardware on the same award."""
    award = award_text(r)
    win = WIN.search(award)
    if not win:
        return None
    level, amount = win.groups()
    prefix = award[: win.start()]
    if level == "冠军" and prefix.endswith("单张组总"):
        level = "单张组总冠军"
    elif level == "一等奖" and prefix.endswith("季度"):
        level = "季度一等奖"
    elif level == "第一名":
        level = "冠军"
    # Only an explicit conjunction after this amount can add a GPU to it.
    gpu = bool(
        re.match(
            r"\s*(?:和|及|另加|加|[+＋])[^。；;，,、\n]{0,48}显卡", award[win.end() :]
        )
    )
    if re.search(
        r"第二名|第三名|二等奖|三等奖|亚军|季军|抽奖|抽取",
        award[win.end() :].split("显卡")[0],
    ):
        gpu = False
    return level, format_amount(amount), gpu


def task_hook(desc):
    first = clean(re.split(r"[。！？!?；;]", desc, 1)[0])
    if re.search(
        r"不是|并非|禁止|不得|不能|无需|不允许|必须|至少|仅限|奖金|一等奖|冠军", first
    ):
        return ""
    if 5 <= len(first) <= 21 and first.startswith(
        (
            "用",
            "让",
            "把",
            "做",
            "开发",
            "编写",
            "设计",
            "为",
            "给",
            "将",
            "搭建",
            "训练",
        )
    ):
        return first
    return ""


def candidates(r, now):
    title = subject(r)
    award = award_text(r)
    desc = clean(r.get("task", ""))
    who = r.get("audience") or ""
    capacity = CAPACITY.search(r.get("stage") or "")
    action = "开放投稿" if r.get("next_kind") == "submission" else "开放报名"
    if re.search("[a-zA-Z0-9]$", title):
        action = " " + action
    win = win_details(r)
    task = task_hook(desc)
    if win:
        level, money, gpu = win
        amount = money + ("（税前）" if "税前" in award else "")
        prize = f"{level} {amount}"
        if level == "冠军" and gpu and ("黑客松" in title or r.get("hackathon")):
            if capacity:
                yield 99, f"每队独享 {capacity[1]}GB 显存！{title}冠军拿 {amount}和显卡"
            yield 87, f"冠军拿 {amount}和显卡！{title}{action}"
            yield 85, f"{title}，冠军拿 {amount}和显卡"
        if "黑客松" in title and capacity and not gpu:
            yield 84, f"每队独享 {capacity[1]}GB 显存！{title}{prize}"
        if "CAD" in desc and "BIM" in desc and "AI / 大模型" in r.get("tracks", []):
            yield 91, f"让 AI 把施工图变成 3D 模型！{prize}"
        elif "PNG" in desc and "SVG" in desc and "AI / 大模型" in r.get("tracks", []):
            yield 89, f"把 PNG 工程图变成可编辑的 SVG！{prize}"
        elif "表格" in desc and "通义千问" in desc:
            if "PDF" in desc and "Excel" in desc:
                yield 90, f"用通义千问把 PDF 表格转成 Excel！{prize}"
            yield 85, f"让通义千问读懂复杂表格！{prize}"
        elif "Twilio" in title and "语音" in desc and "两个赛道各设" in award:
            yield 90, f"用 Twilio 做实时语音 AI！两个赛道各设{prize}"
        elif (
            "Cloud9" in title
            and "JetBrains" in desc
            and "电竞" in desc
            and "三个赛道" in award
        ):
            yield 89, f"用 JetBrains 做电竞应用！三个赛道{level}各拿 {amount}"
        elif "开放智能体" in desc and "网站" in desc:
            yield 88, f"给 AI 智能体搭个网站！{prize}"
        elif (
            "前 3 张免费" in r.get("venue", "")
            and level == "单张组总冠军"
            and "索尼" in title
        ):
            yield 87, f"前 3 张免费投！索尼世界摄影大赛{prize}"
        if "在校生" in who and "GenHacks" in title and "软" in desc and "硬件" in desc:
            yield 86, (
                f"学生可以单人参赛！GenHacks {prize}"
                if "个人" in who
                else f"学生专场！GenHacks {prize}"
            )
        if "个人赛" in who or "单人投稿" in who:
            yield 83, f"不用组队！{title}{prize}"
        if task and title not in task:
            yield 82, f"{task}！{prize}"
        # A specific, verifiable payoff can also lead a newly discovered event.
        yield 79, f"{prize}！{title}{action}"
        yield 76, f"{title}，{prize}"
    if "每题" in award and "最优团队" in award:
        match = re.fullmatch(r"单题最高 ([\d,]+ 元)（税前）", r.get("prize", ""))
        if match and "算子" in title and "推理" in desc:
            if "UCM" in title:
                yield 90, f"单题最高 {format_amount(match[1])}（税前）！UCM 算子赛为大模型提速"
            else:
                yield 90, f"单题最高 {format_amount(match[1])}（税前）！{title}给大模型推理提速"
    individual = re.search(r"各获\s*([\d,]+\s*元)", award)
    if individual and "高德" in title and "个人赛" in who and "AI" in desc:
        yield 88, f"不用组队！用高德地图做 AI 应用，争取 {format_amount(individual[1])}现金奖"
    pool = re.search(
        r"(总奖金池|奖金池|总奖金)\s*(?:为|共计|达)?\s*([\d,.]+\s*万?\s*(?:美元|元))",
        award,
    )
    if pool and not win and "每题" not in award:
        hook = f"{pool[1]} {format_amount(pool[2])}" + (
            "（税前）" if "税前" in award else ""
        )
        yield 74, f"{hook}！{short(title,LIMIT-len(hook)-1)}"
    if (
        "具身智能" in title
        and "工业任务" in desc
        and "月度仿真榜前六名" in (r.get("award") or "")
    ):
        yield 68, f"训练机器人做工业任务！{title}月度仿真榜前六名有奖"
    if "插件" in desc and "Token" in (r.get("award") or "") and "QwenPaw" in title:
        credit = re.search(r"一等奖为价值\s*([\d,]+\s*元)的\s*Token", r["award"])
        if credit:
            yield 70, f"给 QwenPaw 写个插件！一等奖是价值 {format_amount(credit[1])}的 Token"
        yield 66, (
            "给 QwenPaw 写个插件！一等奖能赢多少 Token？"
            if "一等奖" in r["award"]
            else "给 QwenPaw 写个插件，能赢多少 Token？"
        )
    if (
        "按月" in (r.get("award") or "")
        and "积分" in r["award"]
        and "兑换奖品" in r["award"]
    ):
        yield 60, f"打榜攒积分换奖品！{title}按月评选"
    if task and title not in task:
        yield 52, f"{task}！试试{title}"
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
    gap = " " if ":" in date else ""
    ending = f"{date}{gap}{label}截止"
    if now < d <= now + timedelta(days=7):
        yield 45, f"{ending}！{short(title,LIMIT-len(ending)-1)}"
    yield 35, f"{short(title,LIMIT-len(ending)-1)}，{ending}"
    yield 20, f"{short(title,28)}的参赛条件与赛程"


def select(rows, now, recent=()):
    """Choose one verified lead. Topic, task and prize must belong to it."""
    bonus = {"new": 14, "yesterday": 5, "ongoing": 0, "overseas": 0}
    ranked = []
    # The database supplies newest first. A different angle on the same
    # contest can still feel repetitive, so also rotate the leading event.
    recent = tuple(recent)[:7]
    recent_hooks = {t.split("！", 1)[0] for t in recent[:3] if "！" in t}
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
                or line.count("！") > 1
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
                - 7 * (line.split("！", 1)[0] in recent_hooks)
                - 4 * (len(line) > 36)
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
