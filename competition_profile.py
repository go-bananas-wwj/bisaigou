"""Public catalogue metadata shared by the Studio and the daily editor.

Only an explicit organizer/eligibility finding can add a domestic flag. An
online venue, a Chinese title or a 'global' tag is not sufficient evidence.
"""

import re
import opportunities as extra
from urllib.parse import urlsplit

AI = "AI / 大模型"
DEV = "软件开发"
DATA = "算法 / 数据"
HARD = "硬件 / 机器人"
DESIGN = "设计 / 影像"
BUSINESS = "商业 / 金融"
RESEARCH = "科研 / 教育"
SECURITY = "网络安全"
GAMES = "游戏 / XR"
HEALTH = "医疗 / 健康"
OTHER = "综合创新"
# Stable entry IDs from the verified source adapters. Dates and amounts still
# come from the daily scan; the site never adds an event from this map.
TC = "https://tianchi.aliyun.com/competition/entrance/"
MS = "https://modelscope.cn/events/"
ATOM = "https://competitions.atomgit.com/competition/"
UCM = ATOM + "2130662551922257921/intro"
CANN = ATOM + "2057085957316272129/intro"
CAD_HOST = "同济大学工程智能研究院、同济大学机械工程与机器人学院、同济大学创新创业学院、华建数创（上海）科技有限公司、阿里云计算有限公司"
CAD_PROOF = "https://iaie.tongji.edu.cn/info/1007/1229.htm"
KNOWN = {
    MS
    + "443": dict(
        title="高德空间智能开发者大赛",
        tracks=[AI, DEV],
        art="map",
        label="空间智能",
        host="高德开放平台",
    ),
    MS
    + "451": dict(
        title="Build on SGLang 线上黑客松",
        tracks=[AI, DEV],
        art="compute",
        label="AI 应用",
        hack=True,
        host="SGLang、Datawhale、AMD、魔搭",
        proof="https://zero-to-sglang.datawhale.cc/ch/hackathon/",
    ),
    MS + "463": dict(title="QwenPaw 开发大赛", tracks=[AI, DEV], label="智能体"),
    TC
    + "532537": dict(
        title="国际工程智能大赛 · PNG2SVG",
        tracks=[AI, DATA],
        label="图纸矢量化",
        host=CAD_HOST,
        proof=CAD_PROOF,
        short_host="同济大学三院、华建数创、阿里云",
    ),
    TC
    + "532538": dict(
        title="国际工程智能大赛 · CAD2BIM",
        tracks=[AI, DATA],
        art="build",
        label="三维重建",
        host=CAD_HOST,
        proof=CAD_PROOF,
        short_host="同济大学三院、华建数创、阿里云",
    ),
    TC
    + "532515": dict(
        title="OpenLET 具身智能挑战赛",
        tracks=[AI, HARD],
        label="具身智能",
        host="开放原子开源基金会、OpenLET 具身智能开源数据集社区",
    ),
    TC
    + "532510": dict(
        title="知乎知学堂大模型挑战赛 · 复杂表格识别",
        tracks=[AI, DATA],
        label="多模态识别",
        host="知乎知学堂",
        role="赛题方",
    ),
    UCM: dict(title="UCM 算子挑战赛", tracks=[AI, HARD, DEV], label="推理加速"),
    CANN: dict(title="CANN 算子天梯赛", tracks=[AI, HARD], label="算子优化"),
    "https://new.saikr.com/vse/SCYX2026": dict(tracks=[BUSINESS], label="市场营销"),
    "https://new.saikr.com/vse/WOWTtranslation2026": dict(
        tracks=[RESEARCH], label="英语翻译"
    ),
    "https://www.worldphoto.org/sony-world-photography-awards/single-image": dict(
        tracks=[DESIGN], label="摄影"
    ),
}
# Use explicit themes where possible. Don't match "AI" inside a word such as
# "chair" or assign programming to every hackathon.
FIELDS = [
    (
        AI,
        r"人工智能|大模型|深度学习|机器学习|算子|图像识别|计算机视觉|具身智能|智能体|神经网络|(?<![a-z])(?:ai|llm|ml|gpt|agents?|agentic)(?![a-z])|neuroai|machine learning|computer vision|deep learning|Qwen|SGLang|CSAI",
    ),
    (
        DEV,
        r"编程|开发者|应用开发|软件|开源|(?<![a-z])(?:web|mobile|api|devops|coding|code|software|open source|low/no code|communication|voice skills|blockchain|robotic process automation)(?![a-z])|CodeFest|编译器",
    ),
    (
        DATA,
        r"算法|数据|数学|信息学|图模|data ?bases?|analytics|modeling|modelling|algorithm|quantum|computational|data science",
    ),
    (HARD, r"机器人|硬件|嵌入式|物联网|具身|芯片|IoT|hardware|robotics|embedded"),
    (
        DESIGN,
        r"摄影|设计|影像|动画|艺术|design|music/art|drawing|fashion|creative arts",
    ),
    (GAMES, r"游戏|虚拟现实|增强现实|gaming|games?|AR/VR|(?<![a-z])(?:XR|VR)(?![a-z])"),
    (SECURITY, r"网络安全|信息安全|cybersecurity|CTF|security"),
    (BUSINESS, r"金融|商业|营销|创业|finance|fintech|business|investing|entrepreneur"),
    (HEALTH, r"健康|医疗|医疗器械|health|medical|genome|biodiscovery|neuro"),
    (
        RESEARCH,
        r"科研|教育|科学|翻译|英语|science|research|education|materials|physics|genome|quantum",
    ),
]


def tracks(name, task):
    text = " ".join((name, task))
    return [label for label, pattern in FIELDS if re.search(pattern, text, re.I)] or [
        OTHER
    ]


def is_cash(award):
    if re.search(r"非现金奖项|现金奖项", award):
        return bool(re.search(r"(?<!非)现金奖项\s*[1-9]", award))
    if re.search(
        "非现金|代币|Token|等值|价值|报名费|无现金|没有现金|现金待定|非货币",
        award,
        re.I,
    ):
        return False
    return bool(
        re.search(r"\d[\d,.]*\s*万?\s*(?:元|美元|欧元|英镑)|现金奖励|\$[\d,]+", award)
    )


def decorate(r):
    url = r["entry"].rstrip("/")
    info = KNOWN.get(url, {})
    name = r["name"].strip()
    award = (r.get("award") or "").strip()
    source = r.get("source", "")
    host = (info.get("host") or r.get("organizer") or "").strip()
    if host.lower() in (
        "nill",
        "nil",
        "null",
        "devpost",
        "student organization",
        "none",
        "n/a",
        "unknown",
        "-",
    ):
        host = ""
    categories = info.get("tracks") or tracks(name, r.get("task", ""))
    hack = bool(
        info.get("hack")
        or source == "Devpost"
        or re.search("黑客松|hackathon", name, re.I)
    )
    cn = bool(info and not r.get("listing_only"))
    cash = is_cash(award)
    title = info.get("title") or re.sub(
        r"^20\d\d年(?:第[一二三四五六七八九十]+届)?", "", name
    )
    prize = award
    if (
        source in (extra.STARTUP, extra.CAMPUS, extra.KAGGLE)
        and r.get("reviewed_at")
        and not r.get("listing_only")
    ):
        cn = source != extra.KAGGLE
        info = {"label": source}
        if source == extra.KAGGLE:
            r["overseas"] = True
            r["region_note"] = "地区与领奖资格待核对"
            categories = list(dict.fromkeys([DATA] + categories))
        elif source == extra.STARTUP:
            categories = list(dict.fromkeys([BUSINESS] + categories))
        else:
            categories = list(dict.fromkeys([RESEARCH] + categories))
            if re.search("推免|保研|免试攻读", r.get("stage") or ""):
                r["stage"] = r["proof"] = ""
    elif source == "Devpost" and r.get("reviewed_at") and not r.get("listing_only"):
        cn = True
        r["overseas"] = True
        r["proof"] = url + "/rules"
        if re.search(r"\d[\d,.]*\s*(?:加元|澳元|日元)", award):
            cash = True
    elif source == "Devpost":
        code = urlsplit(url).hostname.split(".")[0]
        # A zero-dollar placeholder in Devpost's prize counter is not cash.
        cash = (
            cash
            and "平台标示总价值" in award
            and bool(re.search(r"平台标示总价值 [^；（]*[1-9]", award))
        )
        if not cash and "现金奖项" in award and not award.startswith("非现金"):
            prize = (
                "设有非现金奖项，详见赛事规则"
                if code in ("code-for-humanity", "syntax-summit", "unihacks-youth")
                else "平台列有奖项，奖励形式待核实"
            )
            award = prize
        if code == "forgehacks-december-2026":
            cash = False
            prize = award = "以赞助额度、会员和软件许可为主，现金未确认"
        elif code == "checkpoint-x-lineage":
            cash = False
            prize = award = "主办方注明为非现金奖励"
        elif code == "zyrelyx-global-ai-hackathon":
            cash = False
            prize = award = "API 额度、软件许可及平台资源"
        elif code == "cracklehacks":
            cash = False
            prize = award = "含礼品卡与工具权益，现金份额待核实"
        elif cash and code not in {
            "twilio",
            "cognizant-agenticweb",
            "cloud9",
            "pico-space-program",
            "nebiusaibuilderhackathon",
            "genhacks-open",
            "hackthefashion-global-26",
            "constructed-2026",
            "hackrise-26",
            "cosmohacks",
            "hackout-branchout",
        }:
            cash = False
            value = award.split("平台标示总价值 ")[-1].split("（")[0].strip()
            prize = award = "平台标示 " + value + "，奖励形式待核实"
        elif cash:
            value = award.split("平台标示总价值 ")[-1].split("（")[0].strip()
            prize = (
                "含现金 · 总价值 " if "非现金奖项" in award else "现金奖励 "
            ) + value
        if (
            code
            in (
                "ai-for-humanity",
                "code-for-humanity",
                "syntax-summit",
                "unihacks-youth",
            )
            and "总价值" not in award
        ):
            prize = award = "非现金奖项，详见赛事规则"
        prefix = DP_NOTES.get(code, "")
        if prefix:
            r["audience"] = prefix + "。请核对官方 Rules 中的参赛及领奖限制。"
        if code in (
            "checkpoint-x-lineage",
            "forgehacks-december-2026",
            "zyrelyx-global-ai-hackathon",
            "cracklehacks",
        ):
            r["proof"] = url + ("/rules" if code == "forgehacks-december-2026" else "/")
        if code in ("pico-space-program", "nebiusaibuilderhackathon"):
            r["region_note"] = "中国大陆不在领奖地区名单内"
            r["proof"] = url + "/rules"
    elif url == UCM and "6.48 万元" in award:
        prize = "单题最高 64,800 元（税前）"
    elif url == CANN:
        prize = "月榜积分可兑换奖品"
    elif url == MS + "451" and "8,000 元" in award:
        prize = "冠军 8,000 元＋AMD 显卡"
    elif url == MS + "443" and "5,000 元" in award:
        prize = "4 个首席名额各 5,000 元"
    elif url == MS + "463":
        prize = "一等奖为等值 5,000 元的 Token"
    elif url == TC + "532515":
        prize = "月榜、赛季奖及真机任务奖"
    elif url in (TC + "532537", TC + "532538") and "5 万元" in award:
        prize = (
            "一等奖 25,000 元（税前）"
            if "25,000" in award
            else "单题奖池 5 万元（税前）"
        )
    r.update(
        title=title,
        organizer=host,
        host_label=info.get("role", "主办"),
        short_host=info.get("short_host", host),
        tracks=categories,
        focus=info.get("label", ""),
        hackathon=hack,
        domestic=cn,
        cash=cash,
        prize=prize,
        award=award,
        art=info.get("art", ""),
        proof=info.get("proof", r.get("proof", "")),
    )
    return r


# Explicit qualifications from the public Who can participate panels and Rules.
DP_NOTES = {
    "frontier26": "年满 13 岁，仅限学生",
    "inceptrix-hackathon": "须达到居住地法定成年年龄，仅限高校学生",
    "slayy-hacks": "须达到居住地法定成年年龄，仅限学生",
    "genhacks-open": "年满 13 岁，仅限学生",
    "ai-for-humanity": "年满 13 岁，仅限学生",
    "forgehacks-december-2026": "年满 13 岁，仅限学生",
    "global-fintech-2026": "年满 13 岁，仅限学生",
    "checkpoint-x-lineage": "13–18 岁，仅限学生",
    "constructed-2026": "年满 13 岁，仅限学生",
    "cracklehacks": "年满 13 岁，仅限高中生",
    "305codefestdec2026": "须达到居住地法定成年年龄，仅限学生",
    "ecwoc": "须达到居住地法定成年年龄，仅限学生",
    "hackthefashion-global-26": "须达到居住地法定成年年龄，仅限学生",
    "zyrelyx-global-ai-hackathon": "须达到居住地法定成年年龄，仅限学生",
    "innovart2027": "年满 13 岁，仅限学生",
    "codethecure-winter-hackathon": "年满 13 岁，仅限学生",
    "ai-in-finance-investing": "年满 14 岁，仅限学生",
    "cognizant-agenticweb": "须达到居住地法定成年年龄",
    "cloud9": "须达到居住地法定成年年龄",
    "syntax-summit": "须达到居住地法定成年年龄，仅限学生",
    "code-for-humanity": "须达到居住地法定成年年龄，仅限学生",
    "syntax-hacks-2026": "年满 13 岁，仅限学生",
    "cosmohacks": "年满 13 岁，仅限学生",
    "twilio": "须达到居住地法定成年年龄",
    "unihacks-youth": "13–18 岁，仅限学生",
    "hackrise-26": "须达到居住地法定成年年龄，仅限高校学生",
    "pico-space-program": "中国大陆居民不能作为代表或领取奖金，可按规则作为团队成员参与",
    "hackout-branchout": "13–18 岁，仅限高中生",
    "agentra-2k26": "须达到居住地法定成年年龄，仅限学生",
    "teens-in-ai": "年满 13 岁，仅限学生",
    "nebiusaibuilderhackathon": "仅限指定地区，未列中国大陆",
    "phystech2027": "须达到居住地法定成年年龄，仅限学生",
}
