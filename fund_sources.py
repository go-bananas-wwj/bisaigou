"""Discover grant calls from official public announcements, without a search API.

A listing is a lead, never evidence of an application window. Only an unambiguous
call with a dated submission instruction may enter the index. More restrictive
rules apply to the weekly article. Local editorial records supersede discovery.
"""

from __future__ import annotations

import hashlib
import re
import time
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urljoin, urlsplit, parse_qsl, urlencode

import requests
from bs4 import BeautifulSoup
from fund_channels import CHANNELS
from sources import CN

CALL = re.compile(
    r"开放(?:性|式|共享|联合|合作|研究|资助|创新|课题|项目|专项){0,2}(?:基金|课题|研究项目)|开放课题|开放研究基[金金]|联合开放基金|开放合作项目|研究基金课题|专项开放基金"
)
SUBMIT = re.compile(
    "申请|申报|征集|申请书|受理|申领|项目指南|课题指南|指南发布|项目征集"
)
REJECT = re.compile(
    "结果|公示|名单|立项|中期|总结|会议通知|评审会|获批|评选|结题|验收|拟资助|拟支持|通知书|学术交流|指南建议|启动会|获奖|录用|延期结题|管理条例|管理办法|研究计划表|项目汇报|招聘|招生|采购|项目任务书|申报经验|评议|已结束|停止受理|撤销|取消申报|暂停受理"
)
CLOSED = re.compile(
    "申请已截止|申报已截止|已停止受理|终止申报|撤回本(?:次|轮)|已暂停申报|本次申报取消|暂停受理申请|停止接受申请|本次申报作废|已关闭申报|停止本次申报"
)
WORLD = re.compile(
    r"国际合作|合作研究项目|合作交流项目|国际交流|\b(?:open calls?|international exchanges|applications?|proposals?|research grants?|china|funding opportunity|fellowships?)\b",
    re.I,
)
DATE = re.compile(r"(?<!\d)(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})(?:日|号|(?!\d))")
CLOCK = re.compile(
    r"^(?:[\s(（,，、]*(?:北京|当地)?时间[)）]*)?[（(,， ]*(?:上午|下午|晚上|中午)?(\d{1,2})(?:[:时点](\d{1,2})分?|[点时](?:整)?)(?!\d)"
)
LIMIT = 2500000
HEADER = {
    "User-Agent": "Mozilla/5.0 (compatible; Bisaigou/1.0; public grant notices)",
    "Accept": "text/html,application/xhtml+xml",
}
SAFEKEYS = {
    "a",
    "c",
    "m",
    "id",
    "tid",
    "p",
    "aid",
    "page_id",
    "nid",
    "wbnewsid",
    "wbtreeid",
    "urltype",
    "archive",
    "cid",
    "articleid",
    "contentid",
    "newsid",
    "infoid",
    "id_news",
    "typeid",
    "classid",
    "sid",
    "catid",
    "lang",
    "category",
    "page",
    "columnid",
    "channelid",
}


@dataclass(frozen=True)
class Lead:
    kind: str
    org: str
    url: str
    title: str
    index: str


def compact(s):
    text = unicodedata.normalize("NFKC", s)
    # Preserve the boundary in "2030-01-10 17:00" after whitespace cleanup.
    text = re.sub(r"(20\d\d[-./]\d\d?[-./]\d\d?)\s+(?=\d\d?:\d\d)", r"\1日", text)
    return re.sub(r"\s+", "", text).strip()


def normalize(s):
    return (
        compact(s)
        .lower()
        .translate(str.maketrans({"—": "-", "–": "-", "－": "-", "‐": "-"}))
    )


def canonical(url):
    p = urlsplit(url)
    host = p.hostname or ""
    if host.startswith("www.") and host.endswith(".cas.cn"):
        host = host[4:]
    if host.endswith(".edu.cn") and "/page" in p.path:
        m = re.search(r"/c\d+a(\d+)/pagem?\.htm", p.path)
        if m:
            return host + "/notice/" + m[1]
    return host + p.path.rstrip("/") + "?" + urlencode(sorted(parse_qsl(p.query)))


def safe(url, origin=None):
    """Outbound calls stay on the configured site, including redirects."""
    try:
        p = urlsplit(url)
        if (
            p.scheme != "https"
            or p.port not in (None, 443)
            or not p.hostname
            or p.username
            or p.password
            or p.fragment
        ):
            return False
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", p.hostname):
            return False
        if (
            re.search(r'[<>"\\\s\x00-\x1f]', url)
            or len(url) > 390
            or ".." in p.path
            or "@" in p.netloc
        ):
            return False
        if origin and (urlsplit(origin).hostname or "").removeprefix(
            "www."
        ) != p.hostname.removeprefix("www."):
            return False
        if any(
            k.lower() not in SAFEKEYS or not re.fullmatch(r"[\w.-]{0,80}", v)
            for k, v in parse_qsl(p.query, keep_blank_values=True)
        ):
            return False
        return not re.search(
            r"\.(pdf|docx?|xlsx?|pptx?|jpe?g|gif|png|rar|zip|7z|mp4|exe|xml|bin)$",
            p.path,
            re.I,
        )
    except (ValueError, TypeError):
        return False


def get_page(url):
    if not safe(url):
        raise ValueError("非公告地址")
    with requests.Session() as session:
        if (urlsplit(url).hostname or "").endswith((".cn", ".nies.org")):
            # Domestic boards need the same direct network route as WeChat.
            session.trust_env = False
        return _get(session, url)


def _get(session, url):
    current = url
    for _ in range(4):
        with session.get(
            current, headers=HEADER, stream=True, timeout=(6, 11), allow_redirects=False
        ) as res:
            if res.is_redirect:
                current = urljoin(current, res.headers["Location"]).split("#")[0]
                if not safe(current, url):
                    raise ValueError("不跟随站外跳转")
                continue
            res.raise_for_status()
            if "html" not in res.headers.get("Content-Type", "text/html").lower():
                raise ValueError("非网页")
            data = bytearray()
            for b in res.iter_content(65536):
                data.extend(b)
                if len(data) > LIMIT:
                    raise ValueError("网页超限")
            if len(data) < 260:
                raise ValueError("网页过短")
            return bytes(data)
    raise ValueError("重定向过多")


def soup_for(data):
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            data = data.decode("gb18030", errors="replace")
    soup = BeautifulSoup(data, "html.parser")
    for tag in soup.select("script,style,template,noscript,iframe,svg,form input"):
        tag.decompose()
    return soup


def body(soup):
    for selector in (
        ".TRS_UEDITOR",
        ".TRS_Editor",
        ".v_news_content",
        ".wp_articlecontent",
        ".entry-content",
        "#vsb_content",
        ".article-content",
        ".view_cnt",
        ".article-body",
        ".article",
        "article",
        "main",
    ):
        tag = soup.select_one(selector)
        if tag and len(tag.get_text(strip=True)) > 140:
            break
    else:
        tag = soup.body or soup
    for el in tag.select(
        "nav,footer,.prevnext,.prev-next,.footer,.sidebar,.pagination,.related,.share"
    ):
        el.decompose()
    text = compact(tag.get_text())
    return re.split(
        r"上一篇[:：]|下一篇[:：]|上一条[:：]|下一条[:：]|相关链接[:：]|友情链接", text
    )[0]


def links(source, soup, today):
    kind, org, url = source
    result = {}
    if len(soup.select("a[href]")) < 2:
        raise ValueError("未读到公告列表")
    for a in soup.select("a[href]"):
        title = compact(max([a.get_text(strip=True), str(a.get("title", ""))], key=len))
        if len(title) < 7 or len(title) > 220:
            continue
        title = re.sub(
            r"^(?:\[?(?:20\d\d[-./年]\d\d?[-./月]\d\d?日?|\d\d?\d\d?月20\d\d|\d\d20\d\d-\d\d|\d\d-\d\d/20\d\d)\]?)",
            "",
            title,
        )
        title = re.sub(r"\[?20\d{2}[-./]\d{1,2}[-./]\d{1,2}\]?$", "", title).strip()
        if len(title) % 2 == 0 and title[: len(title) // 2] == title[len(title) // 2 :]:
            title = title[: len(title) // 2]
        if kind in ("world", "nsfc"):
            if not WORLD.search(a.get_text(" ", strip=True)) or REJECT.search(title):
                continue
            title = " ".join(a.get_text(" ", strip=True).split()) or title
        elif not CALL.search(title) or not SUBMIT.search(title) or REJECT.search(title):
            continue
        try:
            link = urljoin(url, a["href"].strip()).partition("#")[0]
            parsed_host = urlsplit(link).hostname
        except ValueError:
            continue
        if link.startswith("http://"):
            link = "https://" + link[7:]
        if (
            urlsplit(url).hostname
            and urlsplit(url).hostname.endswith(".cas.cn")
            and parsed_host == ("www." + urlsplit(url).hostname)
        ):
            link = link.replace("https://www.", "https://", 1)
        if not safe(link, url) or canonical(link) == canonical(url):
            continue
        stamp = re.search(r"/(?:t)?(20\d\d)(\d\d)(?:/|\d\d[_/])", urlsplit(link).path)
        if (
            stamp
            and int(stamp[1]) * 12 + int(stamp[2]) < today.year * 12 + today.month - 4
        ):
            continue
        years = re.findall(r"20\d{2}(?=年|[~—至-]20)", title)
        if years and max(map(int, years)) < today.year - 1:
            continue
        result.setdefault(canonical(link), Lead(kind, org, link, title, url))
        if len(result) >= 18:
            break
    return list(result.values())


def time_window(text, today):
    """Use submission language close to each date. Never infer from issue/award years."""
    options = []
    start = None
    for m in DATE.finditer(text):
        try:
            d = date(*map(int, m.groups()))
        except ValueError:
            continue
        before = re.split(r"[。;!！?？]", text[max(0, m.start() - 62) : m.start()])[-1]
        after = text[m.end() : m.end() + 40]
        context = before[-30:]
        if re.search(
            "合同|验收|实施期|起止年|研究期|结题|评审|立项|执行|经费使用|公示|获批|批准书|任务书|结果|中期|指南征集|申报意向|答辩|合同书|完成时间|发表|指南建议",
            context,
        ):
            continue
        if re.search(
            r"北京以外|美东|伦敦|欧洲|当地时间|太平洋|UTC|GMT|CET",
            before + after[:12],
            re.I,
        ):
            raise ValueError("境外时区须复核")
        window = bool(
            re.search(
                r"(?:申请|受理|接收|申报|提交|报送|征集|收件)(?:书|材料)?(?:受理|接收|起止|开放)?(?:时间|期限|日期|时限|期|起止日期)",
                before,
            )
        )
        if window and re.match(r"^(?:起|开始|—|―|~|至|-|到)", after):
            start = d.isoformat()
            continue
        timed = CLOCK.match(after)
        end_index = timed.end() if timed else 0
        following = after[end_index:]
        if not (
            re.search(
                r"(?:截止|截至)(?:受理)?(?:时间|时限|日期|日)?(?:为|至|到|于|是|定于|:|：|不晚于|自即日起|即日起至|自发布之日起至|自通知发布之日起至|北京时间|\s|\(|\))*$",
                before,
            )
            or re.match(r"^(?:为)?(?:截止|止)", following)
            or re.search(r"(?:即日起|发布之日起|申报之日)至$", before)
            or (
                window
                and (
                    "至" in before
                    or "—" in before
                    or re.search(r"20\d{2}.*[-~到]$", before)
                )
            )
            or (
                re.match(r"^(?:之)?前", following)
                and re.search(
                    r"申报|报送|申请|电子版|递交|邮寄|提交|发送|寄至|报至|报到|上传",
                    before + following[:29],
                )
            )
        ):
            continue
        if re.search("校内截止|院内截止|校内申报|学校截止|本校截止", before):
            raise ValueError("校内截止")
        if not timed and re.match(
            r"^[（(,，]?(?:北京|下午|上午|晚上|中午|下班|[0-9]+[:点时])", after
        ):
            raise ValueError("时刻须复核")
        if timed:
            h, mi = int(timed[1]), int(timed[2] or 0)
            if re.search("下午|晚上|中午", timed[0]) and h < 12:
                h += 12
            if h == 24 and not mi:
                val = d.isoformat()
            elif h < 24 and mi < 60:
                val = f"{d}T{h:02d}:{mi:02d}"
            else:
                raise ValueError("截止时间异常")
        else:
            val = d.isoformat()
        options.append(
            (
                val,
                not timed and bool(re.match(r"^(?:之)?前", after)),
                timed is not None and h == 24,
            )
        )
    if not options:
        raise ValueError("没有明确的受理截止")
    if len({x[0] for x in options}) != 1:
        raise ValueError("多个申报节点须复核")
    end, _, end24 = options[0]
    if end[:10] < today.isoformat():
        raise ValueError("已过截止")
    if start and start > end:
        raise ValueError("受理期顺序异常")
    if end[:10] > (today + timedelta(days=220)).isoformat():
        raise ValueError("日期跨度异常")
    return start, end, any(o[1] for o in options), end24


def topics(title, text):
    areas = [
        (
            "人工智能",
            "人工智能|智能计算|大数据|机器学习|机器人|深度学习|视觉|数据挖掘|大模型|AI赋能|智能感知",
        ),
        (
            "地球与空间",
            "大气|地球|空间科学|地月|天文|航天|遥感|海洋|地质|气候|行星|卫星",
        ),
        (
            "智能装备",
            "自动驾驶|智能装备|传感|制造|车辆|机器人|智能控制|航行|工业控制|智能汽车|机械",
        ),
        (
            "能源与材料",
            "聚合物|材料|能源|储能|纤维|电池|化学|合金|陶瓷|器件|矿产|冶金|催化",
        ),
        ("数理与光学", "物理|数学|光学|光子|光电|数学|量子|激光|数理|成像|光谱|光伏"),
        ("生命与医学", "药物|医学|临床|健康|医疗|营养|疾病|生物医学|诊疗|生命科学"),
        (
            "生态环境",
            "生态|环境|农业|森林|水文|野外|植被|草地|植物|生物多样性|作物|土壤",
        ),
        (
            "信息与管理",
            "软件|网络|通信|管理|测绘|信息|计算|安全|电子|芯片|集成电路|系统工程",
        ),
        ("人文社科", "产业|社会|文化|经济|教育研究|治理|哲学|人文|传播|语言|艺术|体育"),
    ]
    return (
        [k for k, p in areas if re.search(p, title)]
        or [k for k, p in areas if re.search(p, text[:330])]
    )[:2] or ["交叉研究"]


def sentence(text, pattern, limit=84, require=None):
    for s in re.split("[。;!?！？]", text):
        s = re.sub(
            r"^[一二三四五六七八九十]+、(?:申请人?|申报|资助|开放基金课题申请人)(?:条件与要求|资格|要求|条件|对象|范围|手续)",
            "",
            s,
        )
        s = re.sub(
            r"^(?:[一二三四五六七八九十]+、.{1,12}(?=\d[.、])|\d[.、]|\(\d\)|[（(][一二三四五六七八九十][）)])+",
            "",
            s,
        )
        if (
            re.search(pattern, s)
            and (not require or re.search(require, s))
            and 7 <= len(s) <= limit
            and not re.search(r"@|[<>]|http|\d{8}|[附表]件|\S{30}英文", s)
        ):
            return s
    return ""


def extract(lead, soup, today):
    if lead.kind in ("nsfc", "world"):
        raise ValueError("海外须核对双方受理期及中国资格")
    if REJECT.search(lead.title) or not (
        CALL.search(lead.title) and SUBMIT.search(lead.title)
    ):
        raise ValueError("非当期征集")
    if re.search(
        "转发|转知|关于组织|代发|校内|征求意见|补充通知|拟申报|延长|延期|更正|调整|变更|指南征集|预通知|预申报|申报意向|征集指南",
        lead.title,
    ):
        raise ValueError("转发、更正或校内通知")
    text = body(soup)
    if (
        not 160 <= len(text) <= 40000
        or CLOSED.search(text)
        or re.search(
            "截止(?:日期|时间)?(?:延期|调整|变更|延长)至|原通知作废|已失效", text
        )
    ):
        raise ValueError("页面正文缺失或停止受理")
    if re.search(
        "仅面向本|只面向本|限本校|仅限本|不接受校外|校内截止|限校内|不对外开放|请各学院|校内申报|各二级学院|校内遴选|校内推荐|转发.{0,14}通知|仅限依托单位|只接收本|院内截止",
        text,
    ):
        raise ValueError("校内或二次转发")
    if not CALL.search(text) or not re.search(
        "申请书|申报书|电子版|提交申请|填写申请|提交材料|申请表", text
    ):
        raise ValueError("无申报正文")
    start, end, early, t24 = time_window(text, today)
    if early and end <= today.isoformat():
        raise ValueError("已过截止")
    if end[:10] <= today.isoformat():
        raise ValueError("当日截止待复核")
    if re.search(
        "自筹经费|不提供经费|申报费|评审费|自费|不予资助.*经费|本次不设|共建单位内部",
        text,
    ):
        raise ValueError("经费类型待核对")
    heading = next(
        (
            v.get_text(strip=True)
            for v in soup.select("h1, h2, h3, title")
            if CALL.search(v.get_text(strip=True))
            and 10 <= len(v.get_text(strip=True)) <= 76
        ),
        "",
    )
    if heading and (re.search(r"…|\.{3}", lead.title) or len(lead.title) > 66):
        heading = compact(heading)
        if not REJECT.search(heading) and SUBMIT.search(heading):
            lead = Lead(lead.kind, lead.org, lead.url, heading, lead.index)
    title = re.sub(
        r"^关于(?:发布|开展|申报|申请|征集|受理)|^(?:【通知】|【基金】|\[通知\])|(?:的通知|申请指南|申报指南|申请通知|申报通知|申请公告|申报公告|申报工作|申报工作的通知)$",
        "",
        lead.title,
    ).strip("《》")
    if len(title) > 67 or re.search(r"[<>{}@]|http|\.{3}|…", title):
        raise ValueError("标题缺失或截断")
    if len(title) < 6 or not (
        "实验室" in title
        or "中心" in title
        or "研究站" in title
        or "基地" in title
        or "监测站" in title
        or "观测站" in title
        or "专项" in title
    ):
        title = lead.org + " · " + title
    # Preserve order and line breaks within numbered eligibility clauses.
    criteria = re.split(
        r"(?:[一二三四五六七八九十]+、)?(?:申请条件|申报条件|申请人资格|申请者资格|项目申请条件|申报对象|资助对象)",
        text,
        maxsplit=1,
    )[-1].removeprefix("与要求")
    criteria = re.sub(r"(?<=。)[0-9]+[.、]", "", criteria)
    short = sentence(
        criteria,
        r"申请人|申请者|申报者|申报人|须有|具有|须为",
        110,
        r"博士|硕士|职称|技术职务|学位|硕士生|博士生",
    )
    if not short:
        short = sentence(
            criteria,
            r"申请人(?:应|需|须|原则上|必须|要求|一般|为|具有)|申请者(?:应|需|须|原则上|必须|一般|为|具有)|面向(?:国内|全国|校外|实验室外|非本|社会|高校)|申报人(?:须|应|需|具有)|凡具有|均可申请|申请人资格|具有.*职称|拟资助领域|课题面向|申请人.*?人员|校内外",
            110,
            r"博士|硕士|职称|技术职务|研究人员|科研人员|实验室以外|科技人员|研究生|科研机构|高校|研究机构|职务|学位|科技工作者",
        )
    if not short:
        raise ValueError("需核实申请人资格")
    if not re.search(
        r"博士|硕士|职称|技术职务|研究人员|科研人员|本实验室以外|科技人员|研究生|科研机构|高校|研究机构|职务|学位|科技工作者",
        short,
    ):
        raise ValueError("资格条件不足")
    money = sentence(
        text,
        r"(?:每项|每个项目|单项|资助额度|资助强度|资助经费|资助金额|经费资助).{0,23}\d(?:\.\d+)?万?元|\d+万元[/／]项",
    )
    amounts = set(
        re.findall(
            r"(?<![\d.])(\d+(?:\.\d+)?(?:万?\s*[-–—至~]\d+(?:\.\d+)?)?万)元", text
        )
    )
    val = "额度见指南"
    if (
        len(amounts) == 1
        and money
        and not re.search(
            "合计|总额|总计|自筹|共计|资助总|经费总|项目总|经费预算|年均|每年|/年|万元以上|万元以下|人均|配套|分年度",
            money,
        )
    ):
        amount = next(iter(amounts)) + "元"
        if re.search("每项|单项|每个项目|/项|/课题|/个", money) and amount in money:
            val = (
                "最高"
                if re.search("不超过|上限|最高|不高于|至多", money)
                else (
                    "一般"
                    if re.search("一般.{0,5}(?:不超过|为|资助)?[0-9]+(?:万|元)", money)
                    or "一般项目" in money
                    else ""
                )
            ) + amount
    if len(amounts) > 1 or not money:
        money = "按指南中相应课题类型核对资助额度和用款要求"
    props = []
    if early:
        props.append("提前")
    if not re.search(
        r"无(?:须|需).{0,14}合作|不(?:必|要求|需要).{0,14}合作", text
    ) and re.search(
        r"(须|需|必须|应当|至少).{0,23}(合作者|合作人员|共同申请|联合申请|联合申报|合作研究者|合作研究人员|合作联系人|合作提出)",
        text,
    ):
        props.append("合作")
    if re.search(
        "不外拨|不予外拨|不转拨|不转入|仅限在.{1,16}报销|统一报账|经费不拨付", text
    ):
        props.append("报销")
    if re.search(
        "含在读博士|在读博士(?:研究生)?(?:可|可以|也可|均可)", text
    ) and not re.search("在读.{0,9}(?:不能|不予|不得|不可)|不含在读", text):
        props.append("在读博士")
    if re.search("企业", short) and not re.search(
        "不接受企业|不包括企业|企业不得", text
    ):
        props.append("企业")
    steps = []
    for pattern, label in [
        ("盖章|公章", "单位签章"),
        ("纸质|一式.{1,2}份|邮寄", "纸质材料"),
        ("电子版|电子文档|邮件|电子申请书", "电子材料"),
        ("网上申报|系统提交|在线申报", "网上申报"),
        ("推荐信|专家推荐", "专家推荐条件"),
    ]:
        if re.search(pattern, text):
            steps.append(label)
    more = (
        "请核对" + "、".join(steps) + "的具体要求。"
        if steps
        else "请按本批次原文下载申报材料。"
    )
    if "合作" in props:
        more += (
            "需指定站内或依托单位的合作人员。"
            if "监测站" in title
            else "须留意合作人员要求。"
        )
    if re.search("(?:只能|仅可|限)同时主持1项|只能主持1项", text):
        more += "同期限主持1项。"
    if "纸质版(一式四份)" in text:
        more += "纸质申请书一式四份。"
    if "报销" in props:
        more += "经费使用地点或拨付方式有限制。"
    # The listing must also identify the call. Fail closed on placeholder pages or unrelated links.
    raw = compact(soup.get_text())
    token = re.sub(r"^(?:20\d\d年度?)|20\d\d年度?.*|(?:开放|专项).*", "", title).strip(
        "《》"
    )
    if token and len(token) >= 5 and token[:7] not in raw and token[:7] not in lead.org:
        raise ValueError("公告与标题不符")
    if "生态质量综合监测站" in title and "博士学位或中级及以上" in short:
        title = (
            title.split("生态质量综合监测站", 1)[1].split("20", 1)[0]
            + " · 生态质量监测开放课题"
        )
        short = (
            "一般须博士或中级及以上职称"
            if "一般具有博士" in text
            else "须博士或中级及以上职称"
        ) + "，由实际负责人申请"
    r = dict(
        id=hashlib.sha256(canonical(lead.url).encode()).hexdigest()[:16],
        type=lead.kind,
        title=title,
        host=("中科院" if lead.kind == "cas" else "") + lead.org,
        tags=topics(title, text),
        value=val,
        money=money + "。",
        who=short + "。其他限制以当期指南为准。",
        how=more,
        props=props,
        url=lead.url,
        end=end,
        checked=today.isoformat(),
        auto=True,
    )
    if start:
        r["start"] = start
    if t24:
        r["time24"] = True
    # Only compact, source-backed, self-contained calls are eligible for automatic WeChat use.
    if (
        val != "额度见指南"
        and len(short) <= 48
        and re.search("职称|博士|学位|硕士|技术职务", short)
        and len(title) <= 35
        and not early
        and not re.search(
            "以下人员|本单位|本校|另有要求|不得申报|申请者年龄|限项|不得申请|非本实验室人员除外|已获资助|另行通知|自筹|配套",
            text,
        )
    ):
        who = short
        if "合作" in props and "合作" not in who:
            who += "，须合作"
        if "报销" in props and "报销" not in who:
            who += "，用款受限"
        if len(who) <= 54:
            intro = more.split("。")[0] + "。"
            if "生态质量监测" in title:
                intro = (
                    "研究"
                    + title.split("站")[0]
                    + "站的生态环境，纸质申请书一式四份，同时报送电子版。"
                    if "一式四份" in more
                    else intro
                )
            r["editor"] = dict(
                short_host=r["host"],
                task=intro,
                prize="单项资助" + val,
                audience=who,
                icon="book" if "人工智能" not in r["tags"] else "chip",
                rank=5,
            )
    return r


def attachment_ok(item, page_url, raw):
    """Compare approved document bytes, without unpacking or executing remote files."""
    from urllib.parse import unquote

    url = item["url"]
    if (
        urlsplit(url).scheme != "https"
        or urlsplit(url).netloc != urlsplit(page_url).netloc
        or urlsplit(url).path.split("/")[-1]
        not in unquote(raw.decode("utf8", "ignore"))
    ):
        return False
    with requests.Session() as session:
        if urlsplit(url).hostname.endswith((".cn", ".nies.org")):
            session.trust_env = False
        with session.get(
            url,
            headers={"User-Agent": HEADER["User-Agent"]},
            stream=True,
            allow_redirects=False,
            timeout=(6, 15),
        ) as res:
            res.raise_for_status()
            if res.status_code != 200:
                return False
            h = hashlib.sha256()
            size = 0
            for piece in res.iter_content(65536):
                size += len(piece)
                if size > 8_000_000:
                    raise ValueError("附件过大")
                h.update(piece)
            return h.hexdigest() == item["sha256"]


def reviewed(r, raw, fetch, check_attachment, today):
    checks = r.get("checks", [])
    if len(checks) < 3 or any(not isinstance(x, str) or not x.strip() for x in checks):
        raise ValueError("未设置核验依据")
    page = soup_for(raw)
    text = normalize(page.get_text())
    if re.search(
        r"(?:申请|受理|申报|截止)(?:日期|时限|时间|期限)?(?:顺延|延长|延期|推迟|变更|调整)(?:至|到|为)|本通知作废|本指南已失效",
        text,
    ):
        raise ValueError("发现受理时间调整或撤回通知")
    if CLOSED.search(text) or not all(normalize(x) in text for x in checks):
        raise ValueError("原通知的日期、金额或申请条件已变化")
    if r.get("extra"):
        other = normalize(soup_for(fetch(r["extra"])).get_text())
        if not r.get("extra_checks") or not all(
            normalize(x) in other for x in r["extra_checks"]
        ):
            raise ValueError("合作方申请窗口须复核")
    if not all(
        check_attachment(doc, r["url"], raw) for doc in r.get("attachments", [])
    ):
        raise ValueError("指南附件已更新或无法确认")
    return dict(r, checked=today.isoformat())


def _pass(urls, fn, workers):
    """Limit concurrent requests to one per site. One bad site cannot block the rest."""
    groups = defaultdict(list)
    for url in urls:
        groups[urlsplit(url).hostname].append(url)

    def work(batch):
        results = []
        for i, url in enumerate(batch):
            if i:
                time.sleep(0.32)
            try:
                results.append((url, fn(url), None))
            except Exception as exc:
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    msg = "HTTP " + str(exc.response.status_code)
                elif type(exc) is ValueError:
                    msg = str(exc)[:80]
                else:
                    msg = type(exc).__name__
                results.append((url, None, msg))
        return results

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for group in pool.map(work, groups.values()):
            yield from group


def parallel(urls, fn, workers=7, *, attempts=None, retry_seconds=180):
    """Retry only transient GET failures in separate passes, keeping source order."""
    order = list(urls)
    pending = order
    results = {}
    until = time.monotonic() + retry_seconds
    for i in range(3):
        if i:
            if not pending or time.monotonic() >= until:
                break
            time.sleep(i)
        pending_next = []
        for url, value, error in _pass(pending, fn, workers):
            if attempts is not None:
                attempts[url] = i + 1
            results[url] = (value, error)
            if error in {
                "Timeout",
                "ConnectTimeout",
                "ReadTimeout",
                "ConnectionError",
                "ProxyError",
                "HTTP 502",
                "HTTP 503",
                "HTTP 504",
                "ChunkedEncodingError",
            }:
                pending_next.append(url)
        pending = pending_next
    for url in order:
        yield url, *results[url]


def signature(r):
    # Keep registrations for two calls from the same lab distinct.
    return normalize(
        re.sub(
            r"(?:关于|转发|申请|申报|指南|公告|通知|发布|征集|项目申报|[【】()（）《》\s])",
            "",
            r["title"],
        )
    )


def active(r, today):
    d = today.isoformat()
    return r["end"][:10] > d or (
        r["end"][:10] == d and "提前" not in r.get("props", [])
    )


ROYAL = "https://royalsociety.org/grants/international-exchanges/"
CALENDAR = "https://www.royalsociety.org/grants/application-dates/"


def royal_exchange(cache, today):
    """For a recurring international call, require matching *current* scheme and calendar.
    Never project dates from an earlier round. Only information on the Global scheme
    applies to mainland collaborators. Other cost-share calls are out of scope.
    """
    page = soup_for(cache[ROYAL])
    text = normalize(page.get_text(" ", strip=True))
    expected = (
        "Sino-British Fellowship Trust",
        "researchers in China",
        "new research collaborations",
        "PhD or have equivalent research experience",
        "fixed or permanent contract",
        "natural sciences",
        "up to £3,000",
        "up to £6,000",
        "up to £12,000",
    )
    if not all(normalize(k) in text for k in expected):
        raise ValueError("英国皇家学会项目适用地区或条件需复核")
    choices = []
    for tr in soup_for(cache[CALENDAR]).select("tr"):
        fields = [
            " ".join(cell.get_text(" ", strip=True).split())
            for cell in tr.select("td,th")
        ]
        if len(fields) < 3:
            continue
        label, opened, closed = fields[:3]
        match = re.fullmatch(r"International Exchanges Global Round (\d+)", label, re.I)
        if not match:
            continue
        dates = normalize(
            "Global Round "
            + match[1]
            + " Open date "
            + opened
            + " Close date "
            + closed
        )
        if dates not in text:
            continue
        start, end = [datetime.strptime(d, "%d %B %Y").date() for d in (opened, closed)]
        if end <= today or start > end or start > today + timedelta(days=180):
            continue
        if start <= today and "status:open" not in text:
            continue
        choices.append((start, end, match[1]))
    if not choices:
        raise ValueError("无双来源一致的开放或预告轮次")
    start, end, num = min(choices)
    return dict(
        id=f"royal-{start.year}-{num}",
        type="world",
        title=f"英国皇家学会国际交流 · 全球第{num}轮",
        host="英国皇家学会 · International Exchanges",
        tags=["国际交流", "交叉研究"],
        value="最高 1.2 万英镑",
        money="支持差旅、生活及研究开支。单次短访最高3,000英镑，一年内多次互访最高6,000英镑，两年内多次互访最高12,000英镑。",
        who="英国科研人员牵头，可与中国研究人员共同申请。双方须有博士学位或同等研究经验，并在合资格机构有覆盖项目期的聘用合同。限自然科学新合作。",
        how=f"拟于英国当地 {start:%Y-%m-%d} 开放，{end:%Y-%m-%d} 截止。通过 Flexi-Grant 提交，预留机构审批时间。请核对当轮 Global Round 细则，勿套用其他轮次时刻。",
        props=["合作"],
        url=ROYAL,
        extra=CALENDAR,
        start=str(start),
        end=str(end),
        checked=str(today),
        local_date="英国",
    )


def scan(
    seed,
    now,
    previous=None,
    *,
    channels=CHANNELS,
    fetch=get_page,
    check_attachment=attachment_ok,
):
    today = now.astimezone(CN).date()
    old = {
        canonical(r["url"]): r
        for r in (previous or {}).get("rows", [])
        if active(r, today)
    }
    reviews = {canonical(r["url"]): r for r in seed["rows"]}
    stats = []
    waiting = []
    leads = {}
    sources = {u: (k, n, u) for k, n, u in channels}
    cache = {}

    def from_index(url):
        raw = fetch(url)
        if canonical(url) in reviews or url in (ROYAL, CALENDAR):
            cache[url] = raw
        return links(sources[url], soup_for(raw), today)

    attempts = {}
    detail_attempts = {}
    for url, items, err in parallel(sources, from_index, attempts=attempts):
        kind, org, _ = sources[url]
        stats.append(
            dict(
                kind=kind,
                source=org,
                url=url,
                found=len(items or []),
                attempts=attempts[url],
                status=err or "ok",
            )
        )
        for lead in items or []:
            if lead.kind in ("nsfc", "world"):
                if canonical(lead.url) not in reviews:
                    waiting.append(
                        dict(
                            url=lead.url,
                            title=lead.title,
                            source=lead.org,
                            reason="国际合作方与大陆资格待核实",
                        )
                    )
                continue
            leads.setdefault(canonical(lead.url), lead)
    counts = Counter(v["kind"] for v in stats if v["status"] == "ok")
    if (
        sum(counts.values()) < max(1, len(sources) // 2)
        or counts["cas"] < sum(k == "cas" for k, _, _ in channels) // 2
    ):
        raise RuntimeError("可用基金来源过少，保留已发布快照")
    print(
        "基金公告栏读取完成",
        sum(counts.values()),
        "/",
        len(sources),
        "准备复核指南",
        flush=True,
    )
    follow = {}
    for key, r in reviews.items():
        if not active(r, today):
            continue
        if r["type"] == "check":
            waiting.append(
                dict(
                    url=r["url"],
                    title=r["title"],
                    source=r["host"],
                    reason=r.get("review", "人工复核"),
                )
            )
            continue
        follow[r["url"]] = None
    # A still-open grant may have rolled off its index. Revisit its original URL daily.
    for key, r in old.items():
        if key not in reviews and r.get("auto") and r.get("index") in sources:
            kind, org, idx = sources[r["index"]]
            leads.setdefault(key, Lead(kind, org, r["url"], r["original"], idx))
    # Never silently publish a mirror of a reviewed or explicitly deferred notice.
    for key, lead in leads.items():
        if key in reviews:
            continue
        if len(follow) >= len(reviews) + 180:
            waiting.append(
                dict(
                    url=lead.url,
                    title=lead.title,
                    source=lead.org,
                    reason="本轮已达详情读取上限",
                )
            )
            continue
        follow[lead.url] = lead

    def inspect(url):
        raw = cache.get(url) or fetch(url)
        if follow[url] is None:
            return reviewed(
                reviews[canonical(url)], raw, fetch, check_attachment, today
            )
        lead = follow[url]
        item = extract(lead, soup_for(raw), today)
        item.update(index=lead.index, original=lead.title)
        return item

    rows = []
    seen = set()
    for url, r, error in parallel(follow, inspect, attempts=detail_attempts):
        key = canonical(url)
        if error:
            lead = follow[url]
            source = lead.org if lead else reviews[key]["host"]
            title = lead.title if lead else reviews[key]["title"]
            if error != "已过截止":
                waiting.append(dict(url=url, title=title, source=source, reason=error))
            # A transient network error may preserve a recently verified website listing.
            # Never take it into the weekly. A factual mismatch drops the listing immediately.
            if key in old and (
                error
                in (
                    "Timeout",
                    "ReadTimeout",
                    "ConnectTimeout",
                    "ConnectionError",
                    "ProxyError",
                    "SSLError",
                    "HTTP 429",
                )
                or error.startswith("HTTP 5")
            ):
                prior = old[key]
                if prior.get("checked", "") >= (today - timedelta(days=2)).isoformat():
                    r = dict(prior, retained=True, new_today=False)
        if not r:
            continue
        if r.get("auto") and any(
            x["type"] == r["type"]
            and (
                signature(x) == signature(r)
                or (
                    x["end"] == r["end"]
                    and (signature(x) in signature(r) or signature(r) in signature(x))
                    and min(len(signature(x)), len(signature(r))) > 5
                )
            )
            for x in rows
        ):
            continue
        if signature(r) in seen:
            continue
        seen.add(signature(r))
        rows.append(r)
    if ROYAL in cache and CALENDAR in cache and canonical(ROYAL) not in reviews:
        try:
            exchange = royal_exchange(cache, today)
            rows.append(exchange)
        except (KeyError, TypeError, ValueError):
            waiting.append(
                dict(
                    url=ROYAL,
                    title="英国皇家学会国际交流",
                    source="Royal Society",
                    reason="当期日历或项目规则须复核",
                )
            )
    fresh = [
        r for r in rows if r.get("checked") == str(today) and not r.get("retained")
    ]
    if not fresh or (len(old) >= 6 and len(rows) < len(old) // 2):
        raise RuntimeError("没有足够的在申官网记录，保留上次数据")
    for r in rows:
        r.setdefault(
            "first_seen", old.get(canonical(r["url"]), {}).get("first_seen", str(today))
        )
    rows.sort(key=lambda r: (r["end"], r["id"]))
    report = {
        "at": now.isoformat(),
        "boards": dict(counts),
        "total": len(stats),
        "ok": sum(counts.values()),
        "leads": len(leads),
        "details": len(follow),
        "recovered_boards": sum(
            v["status"] == "ok" and v["attempts"] > 1 for v in stats
        ),
        "retried_details": sum(x > 1 for x in detail_attempts.values()),
        "verified": len(fresh),
        "retained": len(rows) - len(fresh),
        "added": sum(canonical(r["url"]) not in old for r in rows),
        "sources": stats,
        "review": waiting,
    }
    return {"updated": str(today), "rows": rows}, report
