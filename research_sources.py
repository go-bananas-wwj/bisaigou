"""Fetch first-party calls and dated policy bulletins for the existing morning run."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, date
from hashlib import sha256
import re
from threading import BoundedSemaphore
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
import requests
from urllib3.exceptions import HTTPError

from sources import CN
import developer_benefits as benefits


def plain(value):
    return " ".join(value.split())


def compact(value):
    return re.sub(r"\s+", "", value)


def unique(url):
    return sha256(url.encode()).hexdigest()[:16]


def https(base, ref):
    """Only follow public paths from the publisher's own index."""
    try:
        u = urlsplit(urljoin(base, ref))
        if (
            u.scheme not in ("https", "http")
            or u.netloc != urlsplit(base).netloc
            or u.username
            or u.password
            or u.query
            or u.fragment
            or not u.path.startswith("/")
            or len(u.path) > 340
            or re.search(r'[\s<>"\\\x00-\x1f]', ref)
            or ".." in u.path.split("/")
        ):
            return ""
        return urlunsplit(("https", u.netloc, u.path, "", ""))
    except (ValueError, TypeError):
        return ""


def fetch(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.hostname not in HOSTS
        or (parsed.hostname in benefits.HOSTS and url not in benefits.URLS)
        or parsed.netloc != parsed.hostname
        or parsed.fragment
        or (parsed.query and url not in INDEXES.values())
    ):
        raise ValueError("非白名单页面")
    idp = {
        "www.nature.com": "idp.nature.com",
        "link.springer.com": "idp.springer.com",
    }.get(parsed.hostname)
    with SLOTS[parsed.hostname], requests.Session() as session:
        session.trust_env = False
        target = url
        for _ in range(5):
            with session.get(
                target,
                allow_redirects=False,
                timeout=(5, 12),
                stream=True,
                # Some provider documentation serves a script shell when using
                # our news crawler's custom header. Its ordinary HTTP response
                # is the public server-rendered documentation; no login/cookie
                # or browser identity is needed.
                headers=None if url in benefits.URLS else {
                    "User-Agent": "Bisaigou/1.0 (public research alerts)",
                    "Accept": "text/html",
                },
            ) as r:
                if r.is_redirect:
                    target = urljoin(target, r.headers["Location"])
                    dest = urlsplit(target)
                    # Anonymous publisher cookie handshake. No user or API credentials.
                    if (
                        dest.username
                        or dest.password
                        or dest.fragment
                        or dest.netloc != dest.hostname
                    ):
                        raise ValueError("unexpected origin")
                    if (
                        idp
                        and dest.hostname == idp
                        and dest.path in ("/authorize", "/transit")
                        and dest.scheme == "https"
                    ):
                        continue
                    if (
                        dest.hostname == parsed.hostname
                        and dest.scheme == "https"
                        and dest.path == parsed.path
                        and (url not in benefits.URLS or target == url)
                    ):
                        continue
                    # This particular public government archive links to its own
                    # article path via HTTP. Only use the same path, no query.
                    if (
                        parsed.netloc == "www.moe.gov.cn"
                        and dest.netloc == parsed.netloc
                        and dest.path == parsed.path
                        and not dest.query
                        and dest.scheme == "http"
                    ):
                        continue
                    raise ValueError("external redirect")
                if (
                    r.status_code != 200
                    or urlsplit(target).hostname != parsed.hostname
                    or "html" not in r.headers.get("Content-Type", "").lower()
                ):
                    raise ValueError("原文暂不可用")
                raw = r.raw.read(3_000_001, decode_content=True)
                break
        else:
            raise ValueError("too many redirects")
    if not 260 <= len(raw) <= 3_000_000:
        raise ValueError("原文长度异常")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030", errors="replace")
    page = BeautifulSoup(text, "html.parser")
    for t in page.select("script,style,noscript,iframe,template,form"):
        t.decompose()
    return page


IEEE = "https://www.comsoc.org/publications/"
NATURE = "https://www.nature.com/"
INDEXES = {
    "network": IEEE + "magazines/ieee-network/cfp",
    "comm": IEEE + "magazines/ieee-communications-magazine/cfp",
    "wireless": IEEE + "magazines/ieee-wireless-communications/cfp",
    "iot": IEEE + "magazines/ieee-internet-things-magazine/cfp",
    "jsac": IEEE + "journals/ieee-jsac/cfp",
    "srep": NATURE + "srep/calls-for-papers",
    "srep2": NATURE + "srep/calls-for-papers?page=2",
    "srep3": NATURE + "srep/calls-for-papers?page=3",
    "eng": NATURE + "commseng/calls-for-papers",
    "hss": NATURE + "palcomms/calls-for-papers",
    "ml": "https://link.springer.com/journal/10994/collections",
    "jos": "https://www.jos.org.cn/jos/home",
    "joc": "https://www.joconline.com.cn/zh/home/",
}
IEEE_RANK = (
    "https://open.ieee.org/wp-content/uploads/IEEE-Title-List-September-2026-CAPES.pdf"
)
CCF_LIST = "https://lib.cmc.edu.cn/2024-gzl.pdf#page=182"
# Explicit data vintage. Never infer a JCR quartile from SJR or a domestic grade.
# name, category, JCR, JIF, metric source, 2025 CAS major category (when sourced), source
JOURNALS = {
    "network": (
        "IEEE Network",
        "电信学",
        "Q1",
        "8.8",
        IEEE_RANK,
        "计算机科学 3 区",
        "https://www.sci365.cn/journals/ieee-network-08908044/",
    ),
    "comm": (
        "IEEE Communications Magazine",
        "电信学",
        "Q1",
        "8.3",
        IEEE_RANK,
        "计算机科学 2 区",
        "https://www.sci365.cn/journals/ieee-communications-magazine-01636804/",
    ),
    "jsac": (
        "IEEE Journal on Selected Areas in Communications",
        "电信学",
        "Q1",
        "16.8",
        IEEE_RANK,
        "计算机科学 1 区",
        "https://www.sci365.cn/journals/ieee-journal-on-selected-areas-in-communications-07338716/",
    ),
    "wireless": (
        "IEEE Wireless Communications",
        "无线通信",
        "Q1",
        "13.4",
        IEEE_RANK,
        "计算机科学 2 区",
        "https://www.sci365.cn/journals/ieee-wireless-communications-15361284/",
    ),
    "iot": (
        "IEEE Internet of Things Magazine",
        "物联网",
        "Q1",
        "5.8",
        IEEE_RANK,
        "",
        "",
    ),
    "srep": (
        "Scientific Reports",
        "综合科学",
        "Q1",
        "4.9",
        "https://lib.nbt.edu.cn/subject/indexed/paper_print.php?sid=17065&son=if&whatdb=scie",
        "综合性期刊 3 区",
        "https://www.sci365.cn/journals/scientific-reports-20452322/",
    ),
    "eng": (
        "Communications Engineering",
        "综合工程",
        "Q1",
        "7.0",
        "https://www.letpub.com/journal-selector/journal/42527",
        "",
        "",
    ),
    "hss": (
        "Humanities and Social Sciences Communications",
        "人文社科",
        "Q1",
        "4.8",
        "https://www.iit.comillas.edu/publicacion/info_revista/en/902/Humanities_and_Social_Sciences_Communications",
        "",
        "",
    ),
    "ml": (
        "Machine Learning",
        "人工智能",
        "Q2",
        "4.9",
        "https://akaturk.com/journals/24775?lang=en",
        "计算机科学 4 区",
        "https://www.sci365.cn/journals/machine-learning-08856125/",
    ),
    "jos": ("软件学报", "计算机科学", "", "", CCF_LIST, "", ""),
    "joc": ("通信学报", "信息通信", "", "", CCF_LIST, "", ""),
}
# Short editorial descriptions describe scope, never acceptance odds.
TOPICS = (
    (
        "distributed intelligence and collaborative inference",
        "大模型 · 无线边缘推理",
        "研究模型怎样在终端、边缘节点和云端协同推理。",
        1,
    ),
    (
        "internet of agents for communications",
        "智能体互联",
        "多智能体如何发现彼此、交换信息并协作完成任务？",
        2,
    ),
    (
        "agent gateways",
        "智能体网关",
        "关注智能体之间的协议适配、任务编排和服务互通。",
        5,
    ),
    (
        "sovereign ai for 6g",
        "6G · 本地化 AI",
        "研究数据与模型受地域限制时，6G 网络如何部署和协同。",
        5,
    ),
    ("upper mid-band", "6G · 中频通信", "关注 FR3 频段的系统设计、部署与性能。", 7),
    (
        "intelligent electromagnetic environments",
        "智能电磁环境",
        "研究无线信道变化时如何自适应调整收发机。",
        6,
    ),
    (
        "3d metasurface",
        "无线通信 · 超表面",
        "用建模或 AI 方法改进三维超表面辅助的无线通信。",
        4,
    ),
    (
        "radio environment intelligence",
        "无线感知 · 频谱管理",
        "从无线环境感知到自主调度，研究闭环频谱管理。",
        5,
    ),
    ("underwater acoustic", "水声通信", "研究水下声学链路、信号处理与组网技术。", 5),
    (
        "underwater communication",
        "水下网络 · 边缘计算",
        "研究如何在水下通信节点之间分配计算任务。",
        6,
    ),
    (
        "native satellite ai",
        "卫星网络 · AI",
        "探索如何在卫星网络内部部署和协同运行模型。",
        5,
    ),
    (
        "ai-driven robust and trustworthy v2x",
        "车联网 · 6G",
        "关注智能交通中车路协同的可靠性与鲁棒性。",
        5,
    ),
    (
        "intelligent pattern recognition in iot",
        "物联网 · 模式识别",
        "从传感数据识别到端边云协同，研究物联网智能决策。",
        5,
    ),
    (
        "internet of things in public safety",
        "物联网 · 公共安全",
        "研究感知网络在预警、应急和公共安全中的应用。",
        7,
    ),
    (
        "vision-language-action",
        "具身智能 · 视觉语言动作模型",
        "用真实机器人或物理系统检验智能体换到新环境后的表现。",
        2,
    ),
    (
        "geospatial artificial intelligence",
        "遥感 · 地理空间 AI",
        "研究如何用地球观测数据识别环境变化。",
        3,
    ),
    (
        "ai data centers",
        "AI 数据中心 · 能源",
        "把算力调度、供电和碳排放放在同一个研究问题里。",
        3,
    ),
    (
        "intelligent tactile sensing",
        "机器人 · 触觉感知",
        "从传感材料、算法到具身系统，研究机器人如何利用触觉。",
        4,
    ),
    (
        "visual servoing",
        "机器人 · 视觉伺服",
        "用视觉反馈控制机器人运动，关注精度与实时性。",
        5,
    ),
    ("voice user interfaces", "语音交互", "研究语音界面、对话设计与用户体验。", 6),
    ("social robotics", "机器人 · 健康", "关注社交机器人在临床和治疗场景中的研究。", 7),
    (
        "distributed optical fiber",
        "光纤传感",
        "研究如何利用光纤进行分布式感知和测量。",
        6,
    ),
    (
        "advanced materials|additive manufacturing",
        "增材制造",
        "研究增材制造的工艺、材料或结构性能。",
        6,
    ),
    (
        "multimodal literacy",
        "多模态与媒介素养",
        "研究图像、文字和其他媒介如何影响理解与学习。",
        5,
    ),
    ("digital archives", "数字人文 · 档案", "关注数字档案、元数据与文化遗产研究。", 6),
    (
        "multilingual educational",
        "教育 · 多语教学",
        "探讨多语环境下的教育实践与学习问题。",
        6,
    ),
    (
        "human judgment",
        "数字治理 · 人机决策",
        "关注数字服务中人的判断、治理与福祉。",
        5,
    ),
    (
        "network resilience in transportation",
        "交通 · 网络韧性",
        "研究交通网络受到扰动时如何维持运行和恢复。",
        6,
    ),
    ("membrane transport", "材料 · 膜分离", "研究膜传输、分离机理与工程过程。", 6),
    ("perovskite light", "光电材料", "研究钙钛矿发光材料、器件与光源。", 7),
    (
        "quantum nanostructures",
        "光子学 · 纳米结构",
        "关注量子纳米结构在光子学和计算中的应用。",
        8,
    ),
    (
        "fire performance",
        "土木 · 结构抗火",
        "研究高温条件下结构体系的耐火性能与评估方法。",
        6,
    ),
    (
        "microplastics",
        "环境 · 微塑料",
        "关注微塑料的迁移、降解或环境影响，具体范围见征稿页。",
        7,
    ),
    (
        "phase-change reconfigurable",
        "光子学 · 相变材料",
        "研究可重构光子器件与相变材料。",
        6,
    ),
    (
        "ecml pkdd",
        "机器学习 · 欧洲会议期刊通道",
        "先核对期刊通道的投稿范围、选项与会议报告要求。",
        5,
    ),
    (
        "物理世界的机器学习",
        "机器学习 · 物理世界",
        "关注世界模型、仿真到实机迁移与具身智能评测。",
        2,
    ),
    (
        "绿色通信与计算",
        "6G · 绿色计算",
        "研究通信与计算融合、能效评估和边缘计算卸载。",
        3,
    ),
)
EN_DAY = r"\d{1,2} [A-Za-z]+ 20\d\d"


def day_en(s):
    return datetime.strptime(s.strip(), "%d %B %Y").date()


# A new call does not have to match a previously curated title. Match fields
# conservatively and retain the publisher's actual title on the detail page.
FIELDS = (
    (
        r"large language models?|foundation models?|大语言模型|大模型|\bLLMs?\b",
        "大模型",
    ),
    (r"multi[- ]?agent|agentic|intelligent agents?|智能体", "智能体"),
    (
        r"computer vision|image (?:analysis|processing|recognition)|计算机视觉|图像处理",
        "计算机视觉",
    ),
    (r"generative (?:ai|artificial intelligence)|生成式人工智能", "生成式 AI"),
    (r"embodied intelligence|robotics?|autonomous vehicles?|具身智能|机器人", "机器人"),
    (
        r"natural language processing|computational linguistics|自然语言处理",
        "自然语言处理",
    ),
    (
        r"machine learning|deep learning|reinforcement learning|neural networks?|机器学习|深度学习|神经网络",
        "机器学习",
    ),
    (r"data mining|big data|data science|大数据|数据挖掘", "数据科学"),
    (r"artificial intelligence|人工智能|\bAI\b", "人工智能"),
    (r"software engineering|软件工程|程序分析|软件测试", "软件工程"),
    (
        r"edge computing|cloud computing|distributed systems?|边缘计算|分布式系统",
        "计算系统",
    ),
    (r"satellite communication|satellite networks?|卫星通信", "卫星通信"),
    (r"wireless|\b[56]G\b|无线通信", "无线通信"),
    (r"internet of things|\bIoT\b|物联网", "物联网"),
    (r"remote sensing|earth observation|遥感", "地球观测"),
    (r"semiconductors?|integrated circuits?|集成电路|半导体", "集成电路"),
    (
        r"\bphotonics\b|optoelectronic|optical (?:communication|sensing)|光子学|光传感",
        "光电技术",
    ),
    (r"smart manufacturing|industrial automation|智能制造", "智能制造"),
    (r"turbulent flows?|fluid dynamics|流体力学", "流体力学"),
    (r"renewable energy|energy storage|smart grids?|可再生能源|储能", "能源技术"),
    (r"water treatment|wastewater|climate change|水处理|气候变化", "环境工程"),
    (
        r"learning analytics|higher education|educational technology|高等教育|教育技术",
        "教育研究",
    ),
    (r"digital humanities|digital archives|数字人文", "数字人文"),
    (
        r"startup ecosystems?|entrepreneurship|technology transfer|技术转移|创新创业",
        "创新创业",
    ),
)


def track(title):
    if re.search(
        r"invitation only|invited papers only|selected papers|best papers|proceedings|by invitation|仅限邀请|仅接受约稿|推免|保研|malware|attack|poisoning|cryptograph|vulnerabilit|exploit|pathogen|bioweapon|gene editing|病毒|病原|攻击|漏洞|武器|密码分析",
        title,
        re.I,
    ):
        return None
    for pattern, topic, abstract, priority in TOPICS:
        if re.search(pattern, title, re.I):
            return topic, abstract, priority
    tags = [tag for pattern, tag in FIELDS if re.search(pattern, title, re.I)]
    if tags:
        # Use the real call title instead of inventing a contribution or result.
        topic = " · ".join(tags[:2])
        clean = re.sub(r"^.*?(?:专刊征文|专题征文)[：:]", "", title)
        clean = re.split(r"[(（]截稿", clean, 1)[0].strip()
        scope = clean if len(clean) >= 8 else title
        return topic, scope, 4 if tags[0] in {x[1] for x in FIELDS[:10]} else 6
    return None


def index_entries(k, page):
    root = INDEXES[k]
    if root.startswith(IEEE):
        for tr in page.select("tr"):
            cells = tr.select("td")
            link = tr.select_one('a[href*="/cfp/"]')
            if not link or len(cells) != 3:
                continue
            url = https(root, link["href"])
            stamp = plain(cells[-1].get_text(" "))
            if not url.startswith(root + "/") or not re.fullmatch(EN_DAY, stamp):
                continue
            yield url, plain(link.get_text(" ")), day_en(stamp)
    elif root.startswith(NATURE) or k == "ml":
        for card in page.select("article"):
            a = card.select_one(
                'h3 a[href*="/collections/"],h2 a[href*="/collections/"]'
            )
            if not a:
                continue
            url = https(root, a["href"])
            body = plain(card.get_text(" "))
            d = re.search(
                r"Submission status:? Open (?:Submission )?[Dd]eadline:? ("
                + EN_DAY
                + ")",
                body,
            )
            if d and url and re.fullmatch("/collections/[a-z0-9]+", urlsplit(url).path):
                yield url, plain(a.get_text(" ")), day_en(d[1])
    else:
        for link in page.select("a[href]"):
            title = plain(link.get_text(" "))
            if not re.search("专刊征文|专题征文", title):
                continue
            ref = link["href"]
            # JOC's official homepage sometimes emits a placeholder origin.
            if k == "joc" and re.fullmatch(r"http://undefined/zh/news/\d+/", ref):
                ref = urlsplit(ref).path
            url = https("https://www.jos.org.cn/" if k == "jos" else root, ref)
            if url and re.fullmatch(
                r"/(?:jos/news/view/\d+|zh/news/\d+/)", urlsplit(url).path
            ):
                yield url, title, None


def confirm_call(k, url, title, listed_end, page, now):
    key = "srep" if k.startswith("srep") else k
    name, area, q, jif, ref, cas, cas_ref = JOURNALS[key]
    scope = track(title)
    if not scope or len(title) > 210 or re.search(r"[<>\x00-\x1f]", title):
        return
    topic, summary, priority = scope
    text = plain(page.get_text(" ", strip=True))
    if not text or re.search(
        r"call (?:is )?closed|no longer accepting submissions|submission status:? closed|invitation.only|by invitation only|仅限约稿|暂停征稿|已截稿|征稿结束",
        text,
        re.I,
    ):
        return
    head = page.select_one("h1") if listed_end else page.title
    if not head or compact(title).lower() != compact(head.get_text()).lower():
        return
    if INDEXES[k].startswith(IEEE):
        dates = {
            day_en(d)
            for d in re.findall(
                r"(?:Manuscript )?Submission (?:Deadline|Date)\s*:?\s*(" + EN_DAY + ")",
                text,
            )
        }
        if dates != {listed_end}:
            return
        end = listed_end
        fee = "混合出版，开放获取可选，费用以作者指南为准"
        if key == "network":
            fee = "混合出版，开放获取可选。正文最多 4,500 词"
        rank = f"JCR Q{q[-1]} · JIF {jif}"
    elif listed_end:
        if not re.search("Submission status:? Open|Open for submissions", text, re.I):
            return
        d = re.search("Submission deadline:? *(" + EN_DAY + ")", text, re.I)
        if not d or day_en(d[1]) != listed_end:
            return
        if key == "ml":
            if "Participating journal: Machine Learning" not in text:
                return
            fee = "混合出版，先核对会议期刊通道要求"
        else:
            # Only accept collections linked from this journal's own index.
            if name.lower().replace("and", "&") not in text.lower().replace("and", "&"):
                return
            fee = "开放获取，录用涉及文章处理费，减免以期刊为准"
        rank = f"JCR {q} · JIF {jif}"
        end = listed_end
    else:
        matches = set(
            re.findall(
                r"(?:截稿时间|征文截止日期)[：:]?(20\d\d)年(\d{1,2})月(\d{1,2})[日号]",
                compact(text),
            )
        )
        if len(matches) != 1:
            return
        end = date(*map(int, next(iter(matches))))
        if "投稿" not in text or name not in compact(text):
            return
        fee = "投稿方式与版面费以本专题通知为准"
        if key == "jos" and "物理世界的机器学习" in title:
            if not all(
                x in compact(text) for x in ("CCML2027", "不收审理费", "标准版面费")
            ):
                return
            fee = "无审理费，录用收版面费。过初审须到 CCML 2027 报告"
        elif key == "joc" and "绿色通信" in title:
            fee = "请在投稿时注明专题，费用见期刊指南"
        rank = "CCF 计算领域 T1（2022 版）"
    if end <= now.date() + timedelta(days=1) or end > now.date() + timedelta(days=550):
        return
    return dict(
        id=unique(url),
        journal=name,
        category=area,
        topic=topic,
        scope=summary,
        title=title,
        rank=rank,
        ranking=ref,
        cas=cas,
        cas_ref=cas_ref,
        year=2025 if q else 2022,
        fee=fee,
        end=end.isoformat(),
        url=url,
        checked=now.date().isoformat(),
        priority=priority,
    )


NEWS_INDEXES = {
    "moe": "https://www.moe.gov.cn/",
    "education": "https://www.moe.gov.cn/jyb_xwfb/s5147/",
    "qa": "https://www.moe.gov.cn/jyb_xwfb/s271/",
    "press": "https://www.moe.gov.cn/jyb_xwfb/gzdt_gzdt/s5987/",
    "academia": "https://www.cas.cn/yw/",
    "progress": "https://www.cas.cn/syky/",
    "science": "https://www.cas.cn/kj/",
    "tech": "https://www.most.gov.cn/dfkj/",
    "ministry": "https://www.most.gov.cn/kjbgz/",
    "xinhua": "https://www.news.cn/tech/",
    "data": "https://www.nda.gov.cn/sjj/index_pc.html",
}
CREDIT = {
    "www.moe.gov.cn": "教育部",
    "www.cas.cn": "中国科学院",
    "www.most.gov.cn": "科技部",
    "www.news.cn": "新华网",
    "www.nda.gov.cn": "国家数据局",
}
HOSTS = {urlsplit(u).hostname for u in [*INDEXES.values(), *NEWS_INDEXES.values()]} | benefits.HOSTS
SLOTS = {host: BoundedSemaphore(2) for host in HOSTS}
# Choose concrete research or policy developments, not meeting reports, opinions or promotions.
IGNORE = re.compile(
    r"推免|保研|招生简章|招聘|广告|解读视频|党组|重要讲话|慰问|出席|致辞|考察|调研|会见|参观|座谈|会议精神|总结会|工作会议|动员会|宣讲会|颁奖礼|宣传周|座谈会|系列报道|人物专访|学习贯彻|法治宣传|国际锐评|专访|依法严厉打击|防骗|编者按|回顾|组图|盘点|故事|短剧|下半场|赋能经济转型|深入贯彻|学习体会|交流合作活动|交流会|座谈交流|撤回|撤稿|更正|已失效|已废止|已取消|勒索|攻击|破解|病毒|病原|致病|传染病|化学武器|基因编辑"
)
BEATS = (
    (
        "教育政策",
        r"学位|研究生|人才培养|学科建设|学科专业|研究生教育|博士后|职业教育|高校毕业|大学生就业|高等教育|新工科|高校教师|学术规范|科研诚信",
        0,
    ),
    (
        "科研资助",
        r"自然科学基金|科研经费|科研项目|开放课题|青年科学|青年人才|青年基金|实验室开放|科研设施|基础研究|科研联合体|青年科技|科研评价|职称评审|项目申报|博士基金",
        0,
    ),
    (
        "创新创业",
        r"大赛|竞赛|挑战杯|黑客松|创业|成果转化|成果交易|科技成果|成果转移|产学研|大学科技园|概念验证|技术转移|科研仪器",
        1,
    ),
    (
        "人工智能",
        r"人工智能|大模型|算力|具身智能|神经网络|机器学习|智能体|深度学习|自动驾驶|机器人|语音合成|推理加速|声码器|计算机视觉|开源|智能计算|(?:^|[^a-z])AI(?:$|[^a-z])",
        1,
    ),
    (
        "技术政策",
        r"数字经济|数据要素|数据赋能|数据产业|数据集建设|数据流通|数据基础制度|高质量数据集|标准供给|标准体系|科技创新政策|高新技术企业|数字化转型|科研数据|电子信息产业|数据基础设施|科技计划|实验室建设|科技伦理",
        1,
    ),
    (
        "前沿研究",
        r"光学|光电|半导体|光子|微波|光伏|新材料|储能|电池|新一代通信|无线通信|卫星互联网|6G|智能制造|计算机|信号处理|芯片|集成电路|遥感|传感器|空间站|新型塑料|碳中和|碳排放|物联网|高温合金|风光选址|低空经济|风电|地球观测",
        3,
    ),
)
NEWS_PATH = re.compile(
    r"/sjj/(?:swdt/xwfb|zwgk/(?:zcfb|tzgg))/\d{4}/20\d{20,24}_pc\.html|/(?:[a-zA-Z0-9_/-]+/)?20\d{4}/t20\d{6}_\d+\.s?html|/tech/20\d{6}/[a-f0-9]{32}/c\.html"
)


def beat(title):
    if (
        not 6 <= len(title) <= 74
        or IGNORE.search(title)
        or re.search(
            r"读懂|一图|回眸|记者手记|评论员|高质量发展大会|观察[丨｜]|观点[丨｜]",
            title,
        )
    ):
        return
    for label, pat, rank in BEATS:
        if re.search(pat, title, re.I):
            return label, rank


def news_candidates(key, page, now):
    base = NEWS_INDEXES[key]
    selector = {
        "progress": "#content li a",
        "science": "#content li a",
        "academia": "#content li a",
        "xinhua": ".item .tit a",
    }.get(key, "a[href]")
    for a in page.select(selector):
        url = https(base, a.get("href", ""))
        if not url or not NEWS_PATH.fullmatch(urlsplit(url).path):
            continue
        title = plain(a.get("title") or a.get_text(" ", strip=True))
        info = beat(title)
        if not info:
            continue
        # A URL can contain the date when a draft was made; use only the
        # linked article's publication metadata for acceptance.
        m = re.search(r"(20\d{6})", urlsplit(url).path)
        if m:
            try:
                stamp = datetime.strptime(m[1], "%Y%m%d").date()
            except ValueError:
                continue
            if stamp < now.date() - timedelta(days=21):
                continue
        yield info[1], url, title


def _meta(doc, key):
    e = doc.find("meta", attrs={"name": re.compile("^" + key + "$", re.I)})
    return plain(e.get("content") or "") if e else ""


def news_date(soup, text, now):
    raw = _meta(soup, "PubDate") or _meta(soup, "publishdate")
    if re.fullmatch(r"20\d{2}\.\d\d\.\d\d", raw):
        raw = raw.replace(".", "-")
    m = re.fullmatch(r"(20\d\d-\d\d-\d\d)(?:[ T](\d\d:\d\d)(?::\d\d)?)?", raw)
    if not m:
        return
    day = date.fromisoformat(m[1])
    clock = m[2]
    if not clock:
        actual = re.search(re.escape(m[1]) + r" (\d\d:\d\d):\d\d", text)
        if actual:
            clock = actual[1]
    dt = datetime.fromisoformat(m[1] + ("T" + clock if clock else "")).replace(
        tzinfo=CN
    )
    if not timedelta(0) <= now - dt <= timedelta(hours=72):
        return
    return dt.isoformat(timespec="minutes") if clock else str(day)


def verified_note(notes, url, body):
    note = notes.get(url)
    if not isinstance(note, dict):
        return
    if not note.get("markers") or not all(
        isinstance(x, str) and len(x) > 1 and compact(x) in compact(body)
        for x in note["markers"]
    ):
        return
    for key, limit in [("headline", 40), ("summary", 105), ("why", 70)]:
        value = note.get(key)
        if (
            not isinstance(value, str)
            or not 5 <= len(value) <= limit
            or re.search(r"<|>|https?://|[\n\r]|推免|保研", value)
        ):
            return
    return {k: note[k] for k in ("headline", "summary", "why")}


def reader_angle(title, topic):
    pairs = (
        (
            "学位授予|研究生教育",
            "先看适用对象是培养单位、学位点还是个人，再对照学校的实施细则。",
        ),
        (
            "招生|研究生考试|考研",
            "核对报考类别和院校通知，尤其留意材料提交和复核时间。",
        ),
        ("标准|规范", "做项目时，先查标准编号、适用对象和实施日期，再选测试指标。"),
        (
            "声码器|神经网络|大模型|算力|推理|芯片",
            "做复现实验时，把测试设备、精度和资源消耗放在一起比较。",
        ),
        (
            "开放课题|基金|项目申报|经费",
            "申请前先核对依托单位、申请人资格和校内截止日。",
        ),
        ("竞赛|大赛|挑战杯", "参赛前先看校内选拔安排，确认能否跨校组队。"),
        ("机器人|具身", "做样机的团队可以对照输入传感器、现场环境和演示条件。"),
        ("成果|创业|技术转移", "准备路演时，先整理验证场景、潜在用户和成果权属。"),
        ("数据|互联网用户", "引用数字时保留统计时点、样本范围和指标定义。"),
        ("合作|联合体", "寻找合作时，优先核对牵头机构和参与单位公布的任务分工。"),
    )
    for pattern, hint in pairs:
        if re.search(pattern, title):
            return hint
    return {
        "科研资助": "先核对适用机构和申请阶段，再判断能否以个人身份参与。",
        "教育政策": "留意文件的适用范围和执行时间，学校安排以本校通知为准。",
        "人工智能": "对比同类方法时，留意数据来源、评测条件与算力成本。",
        "创新创业": "转化前先确认技术适用场景、验证成本和合作条件。",
        "技术政策": "申报或立项前先查原文件的适用行业、实施时间和具体条款。",
        "前沿研究": "查论文原文时，重点看实验条件、对照方法和结果的适用范围。",
    }[topic]


def read_news(url, listed, page, now, notes):
    host = urlsplit(url).hostname
    if host not in CREDIT or not NEWS_PATH.fullmatch(urlsplit(url).path):
        return
    title = _meta(page, "ArticleTitle")
    if not title:
        h = page.select_one("h1 .title,h1")
        if h:
            title = plain(h.get_text(" ", strip=True))
    if not title or not (
        compact(listed) in compact(title) or compact(title) in compact(listed)
    ):
        return
    subject = beat(title)
    if not subject:
        return
    topic, priority = subject
    box = page.select_one(".TRS_Editor,.TRS_UEDITOR,#detailContent") or page.select_one(
        ".moe-detail-box"
    )
    if host == "www.nda.gov.cn":
        if (
            not urlsplit(url).path.startswith("/sjj/")
            or _meta(page, "ContentSource") != "国家数据局"
        ):
            return
        box = page.select_one(".detail .article")
    if not box:
        return
    text = plain(box.get_text(" ", strip=True))
    if len(text) < 95 or re.search(
        "该信息已撤销|本文已删除|页面不存在|该文件已废止|404 Not Found", text, re.I
    ):
        return
    issued = news_date(page, plain(page.get_text(" ", strip=True)), now)
    if not issued:
        return
    values = verified_note(notes, url, text)
    curated = bool(values)
    if (
        host == "www.moe.gov.cn"
        and not curated
        and not re.search("教育部|学位|研究生|教育|大学生", title)
    ):
        return
    if values:
        priority -= 2
    else:
        # When there is no verified paraphrase use an attributed short original
        # sentence, or just a precise source headline. Never generate facts.
        fact = ""
        sentences = re.split(r"[。！？]", text[:900])
        for phrase in sentences:
            phrase = plain(phrase)
            if (
                not (13 <= len(phrase) <= 36)
                or phrase in title
                or re.search(
                    r"记者|通讯员|[:：;；“”]|^\d|他|她|表示|链接|来源|[^\w]@|点击|相关链接|^[其这该一二三四五六七八九十]|研究工作得到|研究得到|提供支持|有力支持|基金资助|资助下|本报|\bhttp|\bwww|图为|\d{7}|【|】|推免|保研",
                    phrase,
                )
            ):
                continue
            if not phrase.startswith(
                (
                    "研究成果发表",
                    "研究工作",
                    "有关工作",
                    "研究得到",
                    "相关研究",
                    "相关成果",
                    "论文发表",
                    "近期",
                    "本次",
                )
            ) and re.search(
                "发布|实施|结果|项目|突破|中心|合作|申请|研究|开放|试点|启动|学位|公布|开发|取得|评估|模型|通过|试验|芯片|标准|发现|应用",
                phrase,
            ):
                fact = phrase + "。"
                break
        values = dict(headline=title, summary=fact, why=reader_angle(title, topic))
    src = CREDIT[host]
    if host == "www.news.cn":
        release = page.select_one(".source")
        media = (
            re.sub(r"^来源[:： ]*", "", plain(release.get_text())) if release else ""
        )
        if (
            media
            and media not in ("新华网", "新华社")
            and media
            not in (
                "科技日报",
                "人民日报",
                "经济日报",
                "中国教育报",
                "工人日报",
                "中国青年报",
                "光明日报",
            )
        ):
            return
        if media and media != src:
            src += " · " + media
    elif host == "www.moe.gov.cn" and _meta(page, "ContentSource") == "《中国教育报》":
        src += " · 中国教育报"
    return dict(
        id=unique(url),
        source=src,
        url=url,
        published=issued,
        topic=topic,
        original=title,
        reviewed=curated,
        priority=priority,
        checked=now.date().isoformat(),
        **values,
    )


def scan(now, previous=None, notes=None, get=fetch):
    from collections import Counter

    now = now.astimezone(CN)
    checked = now.date().isoformat()
    notes = notes or {}
    previous = previous or {}
    first = {
        p["id"]: p.get("first", previous.get("updated", checked))
        for p in previous.get("papers", [])
    }
    errors = Counter()

    def attempt(item):
        try:
            return get(item)
        except (OSError, ValueError, HTTPError, requests.RequestException) as e:
            errors[(urlsplit(item).hostname or "") + " " + type(e).__name__] += 1

    links = {}
    news = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        sources = {**INDEXES, **NEWS_INDEXES}
        for key, page in zip(sources, pool.map(attempt, sources.values())):
            if page is None:
                continue
            try:
                if key in NEWS_INDEXES:
                    for rank, url, title in news_candidates(key, page, now):
                        if url not in news or len(title) > len(news[url][1]):
                            news[url] = (rank, title)
                else:
                    for url, title, stamp in index_entries(key, page):
                        if track(title) and (
                            not stamp or stamp > now.date() + timedelta(days=1)
                        ):
                            links.setdefault(url, (key, title, stamp))
            except (ValueError, TypeError, KeyError, IndexError):
                errors[key + " list"] += 1

        # Keep newest reports inside the finite request budget, then require
        # a date on every individual source page before using the story.
        def news_rank(u):
            guess = re.search(r"20\d{6}", urlsplit(u).path)
            return (-(int(guess[0]) if guess else 0), news[u][0], u)

        story_urls = sorted(news, key=news_rank)[:64]
        paper_urls = sorted(
            links, key=lambda u: (track(links[u][1])[2], links[u][2] or date.min, u)
        )[:70]
        jobs = story_urls + paper_urls
        papers = []
        reports = []
        for url, page in zip(jobs, pool.map(attempt, jobs)):
            if page is None:
                continue
            try:
                if url in links:
                    key, title, stamp = links[url]
                    r = confirm_call(key, url, title, stamp, page, now)
                    if r:
                        r["first"] = first.get(r["id"], checked)
                        public_snapshot(
                            {"checked_at": now.isoformat(), "papers": [r]}, now.date()
                        )
                        papers.append(r)
                else:
                    r = read_news(url, news[url][1], page, now, notes)
                    if r:
                        public_snapshot(
                            {"checked_at": now.isoformat(), "news": [r]}, now.date()
                        )
                        reports.append(r)
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                errors["unreadable"] += 1
    papers.sort(key=lambda r: (r["end"], r["journal"], r["id"]))
    reports.sort(key=lambda r: r["published"], reverse=True)
    # Preserve links for earlier articles without presenting them as fresh.
    active = {x["id"] for x in reports}
    archive = [
        r
        for r in previous.get("news", []) + previous.get("archive", [])
        if r["id"] not in active
        and timedelta(0) <= now - instant(r) <= timedelta(days=14)
    ]
    return {
        "archive": archive[:120],
        "checked_at": now.isoformat(timespec="seconds"),
        "papers": papers,
        "news": reports,
    }, {"candidates": len(jobs), "failed": dict(errors)}


# Published fields are deliberately enumerated. Raw HTML, review notes and
# transport details never leave the server.
PAPER_FIELDS = "id journal category topic scope title rank ranking cas cas_ref year fee end url checked first".split()
NEWS_FIELDS = "id source topic original published headline summary why url reviewed checked".split()


def instant(record):
    stamp = datetime.fromisoformat(record["published"])
    return stamp.astimezone(CN) if stamp.tzinfo else stamp.replace(tzinfo=CN)


def public_snapshot(data, day):
    now = datetime.fromisoformat(data["checked_at"])
    if now.tzinfo is None or now.astimezone(CN).date() != day:
        raise ValueError("研究快照日期不符")
    seen = set()
    public = {"checked_at": data["checked_at"]}
    for key in ("papers", "news", "archive"):
        public[key] = []
        for item in data.get(key, []):
            fields = PAPER_FIELDS if key == "papers" else NEWS_FIELDS
            row = {k: item[k] for k in fields}
            url = row["url"]
            origin = urlsplit(url)
            on = date.fromisoformat(row["checked"])
            if (
                origin.hostname not in HOSTS
                or https(url, url) != url
                or origin.fragment
                or unique(url) != row["id"]
                or row["id"] in seen
                or any(
                    not isinstance(v, (str, bool, int))
                    or len(str(v)) > 400
                    or re.search(r"[<>\x00-\x1f]|推免|保研", str(v))
                    for v in row.values()
                )
                or on > day
                or (key != "archive" and on != day)
            ):
                raise ValueError("研究页面含无效数据或重复来源")
            if key == "papers":
                if (
                    date.fromisoformat(row["end"]) <= day
                    or date.fromisoformat(row["first"]) > day
                    or not row["rank"]
                    or not row["topic"]
                    or not row["title"]
                    or not row["scope"]
                ):
                    raise ValueError("期刊日期或分区不完整")
                venue = next(
                    (v for v in JOURNALS.values() if v[0] == row["journal"]), None
                )
                if (
                    not venue
                    or row["category"] != venue[1]
                    or (row["ranking"], row["cas"], row["cas_ref"]) != venue[4:]
                ):
                    raise ValueError("分区出处与期刊不符")
                expected = (
                    f"JCR {venue[2]} · JIF {venue[3]}"
                    if venue[2]
                    else "CCF 计算领域 T1（2022 版）"
                )
                if row["rank"] != expected or row["year"] != (
                    2025 if venue[2] else 2022
                ):
                    raise ValueError("期刊分级或年份不匹配")
                code = next(k for k, v in JOURNALS.items() if v == venue)
                if origin.netloc != urlsplit(INDEXES[code]).netloc or (
                    origin.hostname == "www.comsoc.org"
                    and not url.startswith(INDEXES[code] + "/")
                ):
                    raise ValueError("期刊官网不匹配")
            elif (
                origin.hostname not in CREDIT
                or not NEWS_PATH.fullmatch(origin.path)
                or not row["source"].startswith(CREDIT[origin.hostname])
                or not row["headline"]
                or not row["why"]
                or not row["original"]
                or type(row["reviewed"]) is not bool
                or not timedelta(0)
                <= now - instant(row)
                <= timedelta(hours=24 * 14 if key == "archive" else 72)
            ):
                raise ValueError("新闻来源或时效不符")
            seen.add(row["id"])
            public[key].append(row)
    if "benefits" in data:
        public["benefits"] = benefits.public_rows(data["benefits"], day)
    return public
