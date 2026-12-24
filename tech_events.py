"""Official platform listings and organizer rules for the public calendar."""

from datetime import datetime
import re
from bs4 import BeautifulSoup


def devpost_end(value):
    # The directory supplies a date range, with no timezone or cutoff hour.
    start, end = value.split(" - ")
    if end[0].isdigit():
        end = start.split()[0] + " " + end
    return datetime.strptime(end, "%b %d, %Y")


def directory(now, warnings=None):
    from sources import CN, DP, Event, get

    import overseas

    reviews = overseas.load(now, warnings)
    out = {}
    page = 1
    while True:
        for attempt in range(2):
            try:
                data = get(DP + f"?status[]=open&page={page}").json()
                break
            except (ValueError, OSError):
                if attempt:
                    if not out or warnings is None:
                        raise
                    warnings.append(
                        f"Devpost 第 {page} 页不可用，已保留本轮已核验的前序页"
                    )
                    return out
        meta = data["meta"]
        for row in data["hackathons"]:
            url = row["url"].rstrip("/") + "/"
            if not re.fullmatch(r"https://[a-z0-9-]+\.devpost\.com/", url):
                continue
            if (
                row.get("invite_only") is not False
                or row.get("open_state") != "open"
                or row["displayed_location"]["location"] != "Online"
                or row.get("winners_announced")
                or not row.get("start_a_submission_url")
            ):
                continue
            try:
                end = devpost_end(row["submission_period_dates"]).replace(tzinfo=CN)
            except (ValueError, IndexError):
                continue
            prizes = row.get("prizes_counts") or {}
            cash, other = prizes.get("cash", 0), prizes.get("other", 0)
            if not cash and not other:
                continue
            value = BeautifulSoup(row["prize_amount"], "html.parser").get_text(
                strip=True
            )
            award = []
            if cash:
                award.append(f"现金奖项 {cash} 项")
            if other:
                award.append(f"非现金奖项 {other} 项")
            if re.search("[1-9]", value):
                award.append(
                    "平台标示总价值 " + value + "（含非现金奖励时不等于现金总额）"
                )
            themes = "、".join(t["name"] for t in row.get("themes", []))
            event = Event(
                url,
                row["title"],
                "线上黑客松 · " + (themes or row["title"]),
                "平台显示公开投稿，地区、年龄、学生身份及领奖限制请核对 Rules。",
                "线上",
                "Devpost",
                submission=end.isoformat(),
                organizer=row.get("organization_name") or "Devpost",
                award="；".join(award),
                date_only=True,
                stage="日期按平台原文展示，具体时区和截止时刻以赛事页为准。",
                listing_only=True,
            )
            overseas.match(event, reviews.get(url), now)
            if datetime.fromisoformat(event.submission) > now:
                out[url] = event
        if page * meta["per_page"] >= meta["total_count"] or not data["hackathons"]:
            break
        page += 1
    return out


def model(url, ident, d, rules, end):
    from sources import Event, required, soup, flat

    venue = "线上"
    stage = ""
    if ident == "443":
        required(
            rules,
            ["高德千舆", "个人参赛制", "5,000 元现金奖励", "线下答辩", "V1 图知认证"],
        )
        task = "用高德千舆或高德开放平台做空间智能 AI 应用。"
        who = "个人赛，先完成 V1 图知认证，再申报作品"
        award = "最高荣誉获 iPhone DUO，其他首席各获 5,000 元"
        venue = "线上申报，入围后线下答辩"
    elif ident == "463":
        required(
            rules,
            [
                "单人投稿不组队",
                "功能扩展插件",
                "Agent Card",
                "价值 ¥5,000 Token",
                "2027 年 1 月 12 日 23:59",
            ],
        )
        if end.strftime("%Y%m%d%H%M") != "202701122359":
            raise ValueError("投稿截止时间不符")
        task = "为 QwenPaw 制作可复用的 Agent Card 或可安装的插件。"
        who = "个人账号参赛，单人投稿"
        award = "每赛道一等奖为价值 5,000 元的 Token，非现金"
    elif ident == "451":
        required(rules, ["zero-to-sglang/ch/hackathon/"])
        text = flat(
            soup("https://zero-to-sglang.datawhale.cc/ch/hackathon/").get_text(
                " ", strip=True
            )
        )
        required(
            text,
            [
                "2026.12.12 – 2027.01.04",
                "01.04 24:00 报名截止",
                "3–5 人",
                "第一名 总评分第 1 ¥8,000",
                "全员注册 ADP",
                "RX 9070 XT",
                "线上路演",
            ],
        )
        if end.strftime("%Y%m%d%H%M") != "202701050000":
            raise ValueError("锁队时间不符")
        memory = re.search(r"（(\d+)GB\s*显存，单队独占）", text)
        if memory:
            stage = f"赛时每队独享 {memory[1]}GB 显存，云端算力限比赛期间使用。"
        task = "自建 SGLang 推理服务，开发 Agent 或行业应用。"
        who = "3–5 人组队，全员须注册 ADP 并通过资格核验"
        award = "第一名 8,000 元及 AMD Radeon RX 9070 XT 显卡"
        venue = "线上，1 月 4 日结束时锁队，1 月 15 日结束时截止提交"
    else:
        return
    return Event(
        url,
        d["Title"],
        task,
        who,
        venue,
        "魔搭社区",
        registration=end.isoformat(),
        registration_open=True,
        stage=stage,
        organizer="、".join(o["Name"] for o in d["OrganizerInfo"] if o.get("Name")),
        award=award,
    )


def tianchi(url, rid, name, rules, registration):
    from sources import Event, required

    stage = ""
    if rid in ("532537", "532538"):
        required(
            rules,
            [
                "面向全社会开放",
                "1～5 人",
                "每个赛题奖金池为人民币",
                "50,000 元",
                "线上自动评测",
                "截止报名组队与初赛提交",
                "25,000 元/队",
            ],
        )
        if not registration.startswith("2027-02-15"):
            raise ValueError("初赛日期变更")
        task = (
            "将工程图纸从 PNG 重建为 SVG 矢量图。"
            if rid == "532537"
            else "用成套 CAD 施工图重建 BIM 模型。"
        )
        who = "面向全社会，1–5 人组队"
        award = "本赛题奖金池 5 万元，一等奖 25,000 元（税前）"
        stage = "初赛线上自动评测，两个赛题分别评奖"
    elif rid == "532510":
        required(
            rules,
            [
                "不允许多人组队",
                "通义千问",
                "一等奖1个，6000元",
                "不具备获奖资格",
                "实名认证",
                "赛季提交截止时间一般为最后一日中午12点",
                "选手需观看完课程后再行参赛",
                "仅能使用阿里云“通义千问",
            ],
        )
        task = "用通义千问识别图片和 PDF 中的复杂表格，提交 Excel 结果。"
        who = "个人实名参赛，阿里巴巴集团及赛题方内部员工无获奖资格"
        award = "季度一等奖 6,000 元"
        stage = "须先看完指定课程，模型限阿里云通义千问。赛季提交一般在最后一天中午结束，可能早于报名截止。"
    elif rid == "532515":
        required(
            rules,
            [
                "面向全社会开放",
                "1—5 人",
                "月度仿真榜前六名",
                "真机任务优胜奖",
                "线上提交模型",
            ],
        )
        task = "围绕工业任务训练具身智能模型，参加仿真与真机评测。"
        who = "面向全社会，1–5 人组队"
        award = "月度仿真榜前六名设一、二、三等奖，另设真机任务优胜奖"
        stage = "按赛季参赛，月度评选另有节点"
    else:
        return
    return Event(
        url,
        name,
        task,
        who,
        "线上提交",
        "天池",
        registration=registration,
        registration_open=True,
        award=award,
        stage=stage,
    )
