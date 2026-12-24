"""Collect public organizer data. Unknown eligibility and ambiguous schedules stay in review."""

import re
import json
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime
from urllib.parse import urljoin, urlparse
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

import competition_feeds as feeds
import opportunities
import open_contests
import tech_events

CN = ZoneInfo("Asia/Shanghai")
TC = "https://tianchi.aliyun.com/competition/"
DP = "https://devpost.com/api/hackathons"
GLOBAL = "https://global-ai-builders-challenge.devpost.com/"
QODER = TC + "entrance/532536"
VALLEY = "https://cvaic.qyvtc.cn/rules"
DF = "https://www.datafountain.cn/competitions"
GRAND = "https://grand-challenge.org/challenges/"


@dataclass
class Event:
    url: str
    name: str
    task: str
    audience: str
    venue: str
    source: str
    registration: str = ""
    submission: str = ""
    final: str = ""
    announcement: str = ""
    result_url: str = ""
    stage: str = ""
    rules: str = ""
    registration_open: bool = False
    waiting: bool = False

    organizer: str = ""
    award: str = ""
    image_url: str = ""
    index_reference: str = ""
    date_only: bool = False
    listing_only: bool = False
    reviewed_at: str = ""
    platform_award: str = ""

    def data(self):
        return asdict(self)


def get(url):
    response = requests.get(
        url,
        timeout=(5, 15),
        headers={"User-Agent": "BisaiGou/1.0 (public competition digest)"},
    )
    response.raise_for_status()
    return response


def soup(url):
    return BeautifulSoup(get(url).content, "html.parser")


def stamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=CN).isoformat() if value else ""


def flat(text):
    return " ".join(text.split())


def required(text, phrases):
    compact = re.sub(r"\s+", "", text).lower()
    if not all(re.sub(r"\s+", "", phrase).lower() in compact for phrase in phrases):
        raise ValueError("官方细则有变或证据不足，待复核")


def tc_event(url, now):
    rid = url.rsplit("/", 1)[1]
    data = get(
        TC + "proxy/api/competition/api/race/getRaceDetail?raceId=" + rid
    ).json()["data"]
    item = data["raceVO"]
    rules = data["race"].get("introduction", "")
    brief = item.get("brief", "")
    seasons = [s for s in data["raceSeasons"] if s.get("currentSeasonFlag")]
    if len(seasons) != 1 or "赛后" in item["raceName"]:
        raise ValueError("赛季不明确或已转为赛后练习")
    season = seasons[0]
    registration = stamp(season.get("applyEndTime"))
    if url == QODER:
        required(
            rules,
            [
                "11 月 30 日 18:00",
                "线上直播路演",
                "阿里云大学生认证",
                "Qoder Sites",
                "12 月 15 日",
            ],
        )
        required(brief, ["全国在校大学生", "1—3 人组队", "11 月 30 日 18:00 前"])
        if not registration.startswith("2026-11-30T18:00"):
            raise ValueError("报名日期已变，需复核独立投稿节点")
        return Event(
            url,
            item["raceName"],
            "用 Qoder 做一个能公开访问的项目，部署到 Qoder Sites，再到天池赛题论坛发作品帖。可选学习科研、生活娱乐或技术向善方向。",
            "全国在校本专科生、硕博生（含港澳台），1–3 人。所有队员须完成天池实名和阿里云大学生认证。",
            "线上投稿，入围后线上直播路演",
            "天池",
            registration,
            stamp("2026-11-30 18:00"),
            final=stamp("2026-12-16 00:00"),
            stage="12 月 1–15 日安排决赛路演及奖项公布",
            registration_open=data.get("joinable") is True,
        )
    if (
        not registration
        or datetime.fromisoformat(registration) <= now
        or not data.get("joinable")
    ):
        raise ValueError("报名未开放或后续赛程待核实")
    if (
        season.get("applyStartTime")
        and datetime.fromisoformat(stamp(season["applyStartTime"])) > now
    ):
        raise ValueError("报名未开始")
    extra = tech_events.tianchi(url, rid, item["raceName"], rules, registration)
    if extra:
        return extra
    eligibility = re.search(
        r"(?:面向|参赛对象[：:])[^。\n]{0,22}(?:全国|全球)[^。\n]{2,85}", brief
    )
    if not eligibility or not re.search("学生|高校|科研|开发者|爱好者", eligibility[0]):
        raise ValueError("地区或身份资格待核实")
    venue = re.search(
        r"[^。\n]{0,20}(?:线上初赛|线上提交|线上比赛|线上参赛)[^。\n]{0,40}", brief
    )
    if not venue or ("线下" in rules and "线下" not in venue[0]):
        raise ValueError("到场要求待核实")
    return Event(
        url,
        item["raceName"],
        brief.split("。")[0][:120] + "。",
        eligibility[0],
        venue[0],
        "天池",
        registration=registration,
        registration_open=True,
    )


def international_eligibility(rules):
    # A worldwide IP licence or a hackathon name alone is not an eligibility statement.
    allowed = re.search(
        r"(?:open|eligible|participation|participate|participants?|entrants?|students?|developers?|individuals?)"
        r"[^.;!]{0,85}(?:worldwide|international(?:ly)?\b|around the world|all countries|any country|from anywhere|regardless of [^.;!]{0,25}location)",
        rules,
        re.I,
    )
    restricted = re.search(
        r"(?:must be|restricted to|limited to|exclusively for) [^.;!]{0,48}(?:residents of|enrolled at|citizens of|students at)",
        rules,
        re.I,
    )
    if not allowed or restricted:
        raise ValueError("平台目录之外发现的赛事，主办方规则未明确支持国内读者跨境参赛")


def devpost(url, now, *, check_international=False):
    page = soup(url)
    rules_url = urljoin(url, "rules")
    rules_page = soup(rules_url)
    main = rules_page.select_one("section#main") or rules_page.select_one("main")
    if not main:
        raise ValueError("缺少独立规则正文")
    rules = flat(main.get_text(" ", strip=True))
    if check_international:
        international_eligibility(rules)
    body = flat(page.get_text(" ", strip=True))
    eligibility = body.partition("Who can participate")[2].partition("View full rules")[
        0
    ]
    if (
        not eligibility
        or len(eligibility) > 2000
        or "Online" not in body.partition("View full rules")[2][:600]
    ):
        raise ValueError("地点或资格待核实")
    if (
        "All countries/territories" not in eligibility
        and "Specific countries/territories excluded" not in eligibility
    ) or re.search(r"China|Chinese|中国|PRC\b", eligibility + " " + rules, re.I):
        raise ValueError("需核实中国大陆参赛资格")
    if re.search(
        r"residents? of (?:the )?(?:United States|India|Canada) only|open only to|only open to",
        rules,
        re.I,
    ):
        raise ValueError("需核实地域或机构限制")
    name = page.select_one('meta[property="og:title"]')
    deadline = page.select_one("time#time-left[datetime]")
    meta = page.select_one('meta[property="og:description"]')
    ended = "This hackathon has ended" in body
    if not (name and meta and (deadline or ended)):
        raise ValueError("官方标题、任务或截止时间待核实")
    end = datetime.fromisoformat(deadline["datetime"]) if deadline else None
    if end and (not end.tzinfo or "Deadline:" not in body):
        raise ValueError("未找到含时区的截止时间")
    audience = []
    if "Students only" in eligibility:
        audience.append("限学生")
    if "Above legal age of majority" in eligibility:
        audience.append("须达到居住地法定成年年龄")
    ages = re.search(r"Ages (\d+)\+", eligibility)
    if ages:
        audience.append(ages[1] + " 周岁以上")
    if not audience:
        raise ValueError("身份条件待核实")
    # Additional constraints on a generic listing can invalidate a worldwide badge.
    if url not in (GLOBAL, "https://kiroween.devpost.com/") and re.search(
        r"university only|employees only|by invitation|enrolled at|selected universities|specific (?:school|universit)|must (?:attend|be a member)",
        rules,
        re.I,
    ):
        raise ValueError("额外身份条件待复核")
    age_text = "，".join(audience)
    title = flat(name["content"])
    if not title:
        raise ValueError("缺少官方赛事名称")
    task = flat(meta["content"])[:190]
    summaries = {
        "hackathon-girls-who-code": (
            "addresses a problem affecting women and girls",
            "围绕女性健康、教育机会、安全与无障碍或社会影响，做一个可演示的软件原型。",
        ),
        "ai-agents-founders-hetic-26": (
            "includes at least one human checkpoint",
            "做一个帮助创业者处理业务任务的 AI 智能体，在对外行动前保留人工核对步骤。",
        ),
        "genhacks-open": (
            "Build a new software or hardware project during GenHacks",
            "在赛期内开发软硬件作品，提交代码和不超过 3 分钟的演示；可选健康环保、机器人、AI 开发工具或开放赛道。",
        ),
        "firebasehybridaihackathon": (
            "Firebase AI Logic",
            "用 Firebase AI Logic 开发生成式 AI 应用，结合端侧与云端推理。",
        ),
        "redditgameofday2026": (
            "Demo post",
            "为 Reddit 开发每日游戏，提交应用页和运行游戏的公开演示帖。",
        ),
        "paypalaihackathon": (
            "PayPal developer platform",
            "用 PayPal 沙箱与自选 AI 工具开发或更新一个应用。",
        ),
        "amazonappdev2026": (
            "Amazon Developer tools",
            "用 Amazon 开发工具制作应用，在所选设备赛道提交可运行的演示。",
        ),
        "nebiusglobalaihackathon": (
            "NVIDIA open source model",
            "使用 NVIDIA 开源模型，在 Nebius Token Factory 或 AI Cloud 上运行作品。",
        ),
        "start-developer-competition-26": (
            "Meta VR devices",
            "面向 Meta VR 设备制作可运行的体验，按赛道提交作品。",
        ),
        "codegeist2026": (
            "Forge platform",
            "用 Forge 开发应用，接入至少一种 Atlassian 产品或平台功能。",
        ),
        "qnx": ("QNX 8.0", "开发面向 QNX 8.0 的软件、驱动、组件或开发工具。"),
        "aws-agentic-msp": (
            "AWS AI services",
            "用指定 AWS AI 服务构建可公开访问的托管服务解决方案。",
        ),
        "cognizant-agenticweb": (
            "open agentic web specification",
            "用开放 Web 技术搭建智能体可以访问和使用的网站，并提交公开网址。",
        ),
        "cloud9": (
            "JetBrains tool",
            "使用至少一种 JetBrains 工具，开发或显著更新一款电竞应用。",
        ),
    }
    entry = summaries.get(urlparse(url).hostname.split(".")[0])
    if entry:
        required(body, [entry[0]])
        task = entry[1]
    local_deadline = re.search(
        r"Deadline:\s*(.{5,65}?)\s+(?:Apple|Google|Outlook)", body
    )
    stage = "主办方标注的截止时间为 " + local_deadline[1] if local_deadline else ""
    result_time = ""
    if url == GLOBAL:
        required(
            rules,
            [
                "up to six people",
                "Participation is international",
                "November 28, 2026",
                "3:00 p.m. PST",
            ],
        )
        task = "做一个能帮助人学习、创作或解决日常问题的 AI 应用，提交可演示的作品。"
        age_text += "，可个人参赛或最多 6 人组队"
        if re.search(r"December 5, 2026,? at 3:00 p\.m\. PST", rules, re.I):
            result_time = "2026-12-05T15:00:00-08:00"
    if url == "https://kiroween.devpost.com/":
        required(rules, ["maximum 3 participants", "Kiro"])
        task = "用 Kiro 开发万圣节主题软件，在 Devpost 提交项目和演示，附上 Kiro 在开发过程中的使用说明。"
        age_text += "，每队最多 3 人"
    e = Event(
        url,
        title,
        task,
        age_text,
        "线上，英文赛题及规则",
        "Devpost",
        submission=end.isoformat() if end else "",
        stage=stage,
        announcement=result_time,
        rules=rules_url,
    )
    prizes = page.select_one("#prizes")
    prize_text = flat(prizes.get_text(" ", strip=True)) if prizes else ""
    prize_summaries = {
        "hackathon-girls-who-code": (
            "digital award certificates",
            "设非现金奖项，获奖项目可获得电子证书。",
        ),
        "ai-agents-founders-hetic-26": (
            "Grand Prize € 600 in cash",
            "主奖 600 欧元现金，亚军 250 欧元，设计专项奖 150 欧元。",
        ),
        "genhacks-open": (
            "1st place $CAD 500 in cash",
            "一等奖含 500 加元现金，另有平台使用额度。",
        ),
    }
    prize = prize_summaries.get(urlparse(url).hostname.split(".")[0])
    if prize and prize[0] in prize_text:
        if "hetic" not in url or (
            "€ 250 in cash" in prize_text and "€ 150 in cash" in prize_text
        ):
            e.award = prize[1]
    # Devpost switches to a winners gallery only after the organizer announces results.
    winners = [
        a
        for a in page.select("a[href]")
        if a.get_text(" ", strip=True).lower() in ("see winners", "view winners")
    ]
    if winners:
        e.result_url = urljoin(url, winners[0]["href"])
    elif ended or (end and end <= now):
        if not re.search(
            r"judging (?:is underway|in progress)|winners announced soon|winners (?:will be|have not been) announced",
            body,
            re.I,
        ) and not (result_time and datetime.fromisoformat(result_time) > now):
            raise ValueError("投稿已截止，尚缺评审或结果状态证据")
        planned = re.search(
            r"Winners announced soon View schedule ([A-Z][a-z]{2} \d{1,2}, 20\d{2})",
            body,
        )
        if planned:
            e.stage = (
                "主办方预计 "
                + datetime.strptime(planned[1], "%b %d, %Y").strftime(
                    "%Y 年 %m 月 %d 日"
                )
                + " 公布获奖结果（当地日期）"
            )
        e.waiting = True
    return e


def valley(url, now):
    rules = flat(soup(url).get_text(" ", strip=True))
    schedule = soup("https://cvaic.qyvtc.cn/").select_one("#schedule")
    if not schedule:
        raise ValueError("缺少官方赛程")
    dates = flat(schedule.get_text(" ", strip=True))
    required(
        rules,
        [
            "全国学校及科研机构",
            "1—3名选手",
            "11月20日24:00",
            "12月3日24:00",
            "晋级且已获授权",
        ],
    )
    required(dates, ["12月4日—5日", "庆阳职业技术学院", "12月6日", "颁奖"])
    if now.date().isoformat() > "2026-12-05":
        raise ValueError("需核验现场决赛结果公告")
    return Event(
        url,
        "2026 年中国算谷人工智能大赛",
        "晋级队伍须在决赛窗口提交并冻结作品，随后参加现场展示答辩。模型算法与科学智能创新赛道接受科研团队。",
        "仅已报名并获晋级授权的队伍；单位推荐，1–3 名选手，另配 1 名指导教师或领队。",
        "线上交材料，12 月 4–5 日到甘肃庆阳答辩",
        "赛事组委会",
        stamp("2026-11-21 00:00"),
        stamp("2026-12-04 00:00"),
        final=stamp("2026-12-06 00:00"),
        stage="决赛材料提交窗口为 11 月 29 日 00:00 至 12 月 3 日 24:00（北京时间）",
    )


def tianchi_list():
    rows = get(TC + "proxy/api/competition/api/race/listBrief").json()["data"]["list"]
    if not rows:
        raise ValueError("赛事列表为空")
    return [
        (TC + "entrance/" + str(r["raceId"]), r["raceName"])
        for r in rows
        if r.get("raceState") == "ONGOING"
    ]


def devpost_list(status="open"):
    rows = get(
        DP
        + "?status[]="
        + status
        + "&orderBy="
        + ("recently-added" if status == "open" else "deadline")
    ).json()["hackathons"]
    if not rows:
        raise ValueError("赛事列表为空")
    return [
        (r["url"].rstrip("/") + "/", r["title"])
        for r in rows
        if r.get("displayed_location", {}).get("location") == "Online"
        and re.fullmatch(r"https://[a-z0-9-]+\.devpost\.com/?", r["url"])
    ][: 12 if status == "open" else 4]


def links(url, selector, pattern):
    output = {}
    for anchor in soup(url).select(selector):
        target = urljoin(url, anchor.get("href", "")).split("#")[0]
        title = flat(anchor.get_text(" ", strip=True))
        if not title and url == GRAND:
            title = flat(anchor.parent.get_text(" ", strip=True))
        if title and re.fullmatch(pattern, target):
            output[target] = title[:140]
    if not output:
        raise ValueError("未获取到可识别的赛事链接")
    return list(output.items())[:16]


def _document_text(node):
    # The event editor serializes elements as [tag, attributes, ...children].
    if isinstance(node, str):
        return node
    if not isinstance(node, list) or len(node) < 2:
        return ""
    text = "".join(_document_text(child) for child in node[2:])
    return text + ("\n" if node[0] in ("p", "li") else "")


def modelscope_event(url, now):
    ident = url.rsplit("/", 1)[1]
    evidence = f"{feeds.MS}/api/v1/competitions/{ident}/detail"
    d = feeds.public_json(evidence)["Data"]
    if (
        str(d["Id"]) != ident
        or d["EventType"] != "competition"
        or str(d["PublishStatus"]) != "1"
    ):
        raise ValueError("魔搭未确认该赛事的公开身份")
    end = datetime.fromtimestamp(int(d["RegistrationDeadline"] or 0), CN)
    if not d.get("RegistrationDeadline"):
        raise ValueError("魔搭尚无明确报名截止时间")
    if end <= now or int(d.get("SignUpStart") or 0) > now.timestamp():
        raise ValueError(f"魔搭报名字段为 {end:%Y-%m-%d %H:%M}，后续窗口须查主办方公告")
    sections = json.loads(d["Content"])
    rules = "\n".join(
        _document_text(section["content"])
        for section in sections
        if section.get("content")
    )
    extra = tech_events.model(url, ident, d, rules, end)
    if extra:
        return extra
    participation = re.search(
        r"(?:支持|允许|面向)[^。\n]{0,20}(?:单人或团队参赛|高校.{0,4}科研团队)[^。\n]{0,40}",
        rules,
    )
    if not participation or "面向全球" not in rules or "全程线上" not in rules:
        raise ValueError("魔搭已取得详情，参赛资格或到场要求需复核")
    venue = "线上报名、开发和提交"
    if "线下" in rules or "到场" in rules:
        if "也支持线上云路演" not in rules:
            raise ValueError("决赛是否须线下到场待复核")
        venue += "，决赛支持线上路演"
    topic = next(
        (line for line in rules.splitlines() if "三大主题" in line and len(line) < 180),
        "",
    )
    if not topic:
        raise ValueError("参赛任务须与官网核对")
    if ident == "421":
        required(topic, ["知识与探索", "陪伴与交互", "出海"])
        topic = "基于知乎的社区场景和 AI 开放能力，在知识探索、陪伴交互、出海三个方向中选一个，做出可演示的原型。"
    organizers = "、".join(o["Name"] for o in d["OrganizerInfo"] if o.get("Name"))
    return Event(
        url,
        d["Title"],
        topic,
        participation[0],
        venue,
        "魔搭社区",
        registration=end.isoformat(),
        registration_open=True,
        organizer=organizers,
        award=str(d.get("BonusDesc") or ""),
        rules=url,
        image_url=d.get("ImageUrl") or "",
    )


def way_event(url, now):
    page = soup(url)
    records = [
        json.loads(el.get_text())
        for el in page.select('script[type="application/ld+json"]')
    ]
    event = next(
        (r for r in records if isinstance(r, dict) and r.get("@type") == "Event"), None
    )
    if not event or feeds.canonical(event.get("url")) != url:
        raise ValueError("WaytoAGI 未核实活动身份")
    if (
        event.get("eventStatus") != "https://schema.org/EventScheduled"
        or event.get("eventAttendanceMode")
        != "https://schema.org/OnlineEventAttendanceMode"
    ):
        raise ValueError("赛事状态或现场参赛条件需复核")
    start = datetime.fromisoformat(event["startDate"])
    end = datetime.fromisoformat(event["endDate"])
    if not start.tzinfo or not end.tzinfo or not start <= now < end:
        raise ValueError("活动不在当前窗口，待核实其他节点")
    body = flat(page.get_text(" ", strip=True))
    # Match the published submission period before using the calendar's precise end time.
    interval = re.search(
        r"投稿时间[：:]\s*(\d{4})[.](\d{1,2})[.](\d{1,2})\s*[—–~-]+\s*(?:(\d{4})[.])?(\d{1,2})[.](\d{1,2})",
        body,
    )
    if (
        not interval
        or tuple(map(int, (interval[1], interval[2], interval[3])))
        != (start.year, start.month, start.day)
        or tuple(map(int, (interval[4] or interval[1], interval[5], interval[6])))
        != (end.year, end.month, end.day)
    ):
        raise ValueError("主办方明确的投稿期与平台活动时间尚未对齐")
    who = re.search(r"个人或不超过\s*\d+\s*人的团队均可参赛", body)
    task = re.search(
        r"须以[^。；]{1,90}(?:核心生成工具|核心工具)[，,]提交[^。；]{2,120}", body
    )
    if (
        not who
        or not task
        or re.search(
            r"仅限|限指定|地区限制|限定地区",
            body.partition("活动介绍")[2].partition("Events WaytoAGI")[0],
        )
    ):
        raise ValueError("任务或地域、身份条件待核实")
    prize = re.search(r"现金奖励共计\s*[¥￥]\s*[0-9,]+", body)
    img = page.select_one('meta[property="og:image"]')
    return Event(
        url,
        event["name"],
        task[0],
        who[0],
        "线上",
        "WaytoAGI",
        submission=end.isoformat(),
        organizer=event["organizer"]["name"],
        rules=event["url"],
        award=prize[0] if prize else "",
        image_url=img.get("content", "") if img else "",
    )


def saikr_event(url, now):
    d = feeds.public_json(
        "https://apiv4buffer.saikr.com/api/pc/contest/info",
        params={"contest_url": url.rsplit("/", 1)[1], "isp": ""},
        headers={"Origin": feeds.SAIKR, "Referer": feeds.SAIKR + "/contests"},
    )["data"]
    if (
        not isinstance(d, dict)
        or d.get("is_redirect_external")
        or not d.get("is_show_regist_time")
    ):
        raise ValueError("赛氪报名时间或第一源待复核")
    text = flat(
        BeautifulSoup(d.get("content", ""), "html.parser").get_text(" ", strip=True)
    )

    start, end = [
        datetime.strptime(d[k], "%Y/%m/%d %H:%M:%S").replace(tzinfo=CN)
        for k in ("regist_start_time", "regist_end_time")
    ]
    verified = open_contests.campus(d, text, start, end, now, url)
    if verified:
        return verified
    if len((d.get("contest_stage") or {}).get("list") or []) > 1:
        raise ValueError("赛氪多阶段赛事，报名与各轮投稿时间需分别核验")
    who = re.search(
        r"面向全国[^。]{0,65}(?:在校大学生|高校学生|本科生|研究生)[^。]{0,65}", text
    )
    venue = re.search(r"(?:全程线上|线上参赛|线上比赛)", text)
    task = (d.get("participation_detail") or {}).get("explain") or ""
    if (
        not start <= now < end
        or not who
        or not venue
        or "线下" in text
        or len(task.strip()) < 12
    ):
        raise ValueError("赛氪参赛条件、任务、形式或报名窗口待复核")
    return Event(
        url,
        d["contest_name"],
        task,
        who[0],
        venue[0],
        "赛氪",
        registration=end.isoformat(),
        registration_open=True,
        organizer="、".join(d.get("organiser") or []),
        image_url=d.get("web_pic_big", ""),
    )


def atom_event(url, now):
    ident = url.split("/")[-2]
    api = f"https://web-api.atomgit.com/aihub/api/v1/activity/{ident}"
    headers = {"Origin": feeds.ATOM, "Referer": feeds.ATOM + "/competition"}
    d = feeds.public_json(api, params={"__s": "compe"}, headers=headers)
    if str(d.get("activity_id")) != ident or d.get("publish_status") != 1:
        raise ValueError("AtomGit 尚未确认公开赛事身份")
    detail = feeds.public_json(
        api + "/content", params={"__s": "compe"}, headers=headers
    )
    if str(detail.get("activity_id")) != ident:
        raise ValueError("AtomGit 细则与赛事不匹配")
    description = base64.b64decode(detail["activity_content"], validate=True).decode(
        "utf-8"
    )
    from atom_rules import reviewed_atom

    event = reviewed_atom(d, description, url, now)
    if event:
        return event
    # This host is explicitly named by the organizing committee as its final authority.
    primary = "https://cann-mfg.gccorg.com/"
    if primary not in description or "制造行业算子专场" not in d["activity_name"]:
        raise ValueError("已读取 AtomGit 赛题，主办方资格、赛段和截止口径待核实")
    body = flat(soup(primary).get_text(" ", strip=True))
    required(
        body,
        [
            "制造行业",
            "1–3 人",
            "线上预赛",
            "广州线下决赛",
            "预赛 + 决赛奖金总额（含税）",
        ],
    )
    required(description, ["面向全社会开放", "各领域开发者可自行组队参赛"])
    match = re.search(
        r"报名及预赛截止[：:]\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(\d{1,2}):(\d{2})（北京时间）",
        body,
    )
    if not match:
        raise ValueError("组委会报名及预赛截止时间待核实")
    end = datetime(*map(int, match.groups()), tzinfo=CN)
    if end <= now:
        raise ValueError("预赛窗口已结束，需核对决赛或获奖通知")
    prize = re.search(r"([0-9.]+)\s*万元\s*预赛\s*\+\s*决赛奖金总额（含税）", body)
    return Event(
        url,
        d["activity_name"],
        d["description"],
        "面向全社会，1–3 人组队",
        "线上预赛，晋级后在广州参加线下决赛",
        "AtomGit",
        registration=end.isoformat(),
        submission=end.isoformat(),
        registration_open=True,
        organizer=d["sponsor"],
        rules=primary,
        award=f"预赛和决赛奖金合计 {prize[1]} 万元（含税）" if prize else "",
    )


def collect(now, tracked, provenance=None):
    directory_error = []
    try:
        platform = tech_events.directory(now, directory_error)
    except Exception as e:
        platform = {}
        directory_error.append("Devpost 列表不可用 " + type(e).__name__)
    reviewed = opportunities.collect(now, directory_error)
    discover = {
        "黑客松.com": lambda: feeds.index_leads(now),
        "魔搭社区": feeds.modelscope_list,
        "WaytoAGI": feeds.way_list,
        "AtomGit": lambda: feeds.atom_list(now),
        **{
            f"赛氪/{label}": lambda cid=cid: feeds.saikr_list(cid, now)
            for cid, label in (
                (0, "综合"),
                (2, "程序设计"),
                (4, "机器人"),
                (1006, "人工智能"),
            )
        },
        "世界摄影组织": lambda: [(open_contests.SONY, "索尼世界摄影大赛·单张组")],
        "天池": tianchi_list,
        "Devpost": lambda: [(u, e.name) for u, e in platform.items()],
        "Devpost 评审": lambda: devpost_list("ended"),
        "DataFountain": lambda: links(
            DF, "a[href]", r"https://www\.datafountain\.cn/competitions/\d+"
        ),
        "Grand Challenge": lambda: links(
            GRAND, "a[href]", r"https://[\w-]+\.grand-challenge\.org/"
        ),
        "Kaggle": lambda: links(
            "https://www.kaggle.com/competitions",
            "a[href]",
            r"https://www\.kaggle\.com/competitions/[\w-]+",
        ),
    }
    candidates = dict.fromkeys([QODER, GLOBAL, VALLEY, *tracked, *reviewed], "")
    notes, verified, held = directory_error, [], {}
    evidence = {} if provenance is None else provenance
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fn): name for name, fn in discover.items()}
        for job in as_completed(futures):
            try:
                channel = futures[job]
                for item in job.result():
                    if isinstance(item, feeds.Lead):
                        lead = item
                    else:
                        url, title = item
                        lead = feeds.Lead(url, title, url)
                    url = feeds.canonical(lead.url)
                    if not url:
                        continue
                    evidence.setdefault(url, {})[channel] = lead
                    candidates[url] = lead.name or candidates.get(url, "")
            except Exception as error:
                notes.append(f"{futures[job]}：{type(error).__name__}，列表暂不可用")
        jobs = {}
        for url, name in candidates.items():
            if url in reviewed:
                event = reviewed[url]
                evidence.setdefault(url, {})[event.source] = feeds.Lead(
                    url, event.name, event.rules or url
                )
                verified.append(event)
                continue
            if url in platform:
                verified.append(platform[url])
                continue
            if re.fullmatch(r"https://modelscope\.cn/events/\d+", url):
                fn = modelscope_event
            elif re.fullmatch(
                r"https://events\.waytoagi\.com/events/e_[a-zA-Z0-9]+", url
            ):
                fn = way_event
            elif re.fullmatch(r"https://new\.saikr\.com/vse/[\w-]+", url):
                fn = saikr_event
            elif re.fullmatch(
                r"https://tianchi\.aliyun\.com/competition/entrance/\d+", url
            ):
                fn = tc_event
            elif re.fullmatch(r"https://[a-z0-9-]+\.devpost\.com/", url):
                fn = devpost
            elif re.fullmatch(
                r"https://competitions\.atomgit\.com/competition/\d+/intro", url
            ):
                fn = atom_event
            elif url == open_contests.SONY:
                fn = open_contests.photo
            elif url == VALLEY:
                fn = valley
            else:
                held[url] = (
                    name,
                    "、".join(sorted(evidence.get(url, {})))
                    + "：需核验主办方资格和节点",
                )
                continue
            if fn is devpost and url != GLOBAL:
                direct = {"Devpost", "Devpost 评审"}.intersection(evidence.get(url, {}))
                job = pool.submit(fn, url, now, check_international=not direct)
            else:
                job = pool.submit(fn, url, now)
            jobs[job] = url
        for job in as_completed(jobs):
            url = jobs[job]
            try:
                event = job.result()
                hint = evidence.get(url, {}).get("黑客松.com")
                if (
                    hint
                    and hint.kind in ("registration", "submission")
                    and hint.deadline
                ):
                    official = getattr(event, hint.kind)
                    if official:
                        # An index timestamp may only have day precision.
                        hint_time = datetime.fromisoformat(
                            hint.deadline.replace("Z", "+00:00")
                        )
                        hint_date = (
                            hint_time.astimezone(CN).date()
                            if hint_time.tzinfo
                            else hint_time.date()
                        )
                        if (
                            hint_date
                            != datetime.fromisoformat(official).astimezone(CN).date()
                        ):
                            raise ValueError(
                                "同类截止日期与公开索引冲突，待核对主办方最新通知"
                            )
                if hint:
                    event.index_reference = hint.reference
                verified.append(event)
            except Exception as error:
                reason = (
                    str(error)
                    if isinstance(error, ValueError)
                    else type(error).__name__
                )
                hint = evidence.get(url, {}).get("黑客松.com")
                if (
                    hint
                    and hint.deadline
                    and hint.kind
                    and reason.startswith("魔搭报名字段为")
                ):
                    reason += f"；索引标注 {hint.kind} {hint.deadline}"
                held[url] = (candidates[url], reason[:240])
    return verified, held, sorted(notes)
