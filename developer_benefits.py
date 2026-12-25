"""Only curated, currently verified first-party developer benefits.

Community posts are discovery hints, never proof of availability or eligibility.
All published text is a bounded editorial paraphrase of checks on official pages.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from hashlib import sha256
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree
import re
from urllib.parse import urlsplit

import requests
from urllib3.exceptions import HTTPError
from sources import CN


def source(url, title, category, amount, eligibility, region, claim, validity, risk,
           markers, *, start="", end=""):
    return (dict(url=url, title=title, category=category, amount=amount,
                 eligibility=eligibility, region=region, claim=claim,
                 validity=validity, risk=risk, start=start, end=end),
            markers)


SOURCES = [
    source(
        "https://www.qiniu.com/ai/free-models/conatus-2026", "七牛云 Conatus Free",
        "AI API · 限时活动", "实名用户每日 1 亿 Token（以控制台为准）",
        "须登录、完成实名认证且未受风控限制",
        "地区和账户实际资格以七牛云控制台为准",
        "实名认证后开通，不充值也可获得基础额度；同账号密钥共享",
        "每日北京时间 00:00 刷新，剩余额度不结转；本期至 2026-12-31 23:59",
        "本免费模型额度用尽或活动结束即停止，不自动切为付费模型；勿把充值提升额度算免费",
        (
            "Conatus Free", "2026 年 10 月 24 日 00:00",
            "2026 年 12 月 31 日 23:59", "活动进行中",
            "已认证用户每日 1 亿 Token", "实名认证", "每日 00:00（北京时间）重置",
            "同一账号下所有 API Key 共享额度", "免费额度用尽后停止调用",
            "不自动转为付费模型", "任意一笔大于 100 元且已到账的充值",
        ), start="2026-10-24T00:00", end="2026-12-31T23:59",
    ),
    source(
        "https://cloud.tencent.com/document/product/1823/130053",
        "腾讯云 TokenHub 新人体验", "AI API · 限时活动",
        "语言及多模态理解模型 100 万 Tokens 体验额度（实际领取以控制台为准）",
        "主账号新人规则；同账号同模型仅可领一次、额度不可转让",
        "腾讯云中国站说明；地区和账号实际资格以控制台为准",
        "控制台模型广场或开通管理领取，或符合条件模型首次调用自动领取",
        "领取后有效期 1 年；本期活动截至 2026-12-31，官方未公布具体时刻",
        "额度耗尽后未开启后付费会停用；开启后付费则按量计费",
        (
            "TokenHub 当前为每个主账号提供一次免费体验额度",
            "本期活动时间截至 2026 年 12 月 31 日",
            "所有语言模型均提供 100 万 Tokens 的免费体验额度，有效期 1 年",
            "所有多模态理解模型均提供 100 万 Tokens 的免费体验额度，有效期 1 年",
            "免费额度不可转让、不可叠加、不可兑换现金",
            "免费额度用尽后，如果未开启后付费，服务将自动停止",
            "每个账号每个模型仅可领取一次", "同一账号下的所有模型共享额度",
        ), end="2026-12-31",
    ),
    source(
        "https://help.aliyun.com/zh/model-studio/new-free-quota/",
        "阿里云百炼新人额度", "AI API · 新人权益",
        "支持的模型通常各有 100 万 Token，新人额度及余额以控制台为准",
        "首次开通百炼并实名认证，同一认证主体不得重复领取",
        "仅华北2（北京）地域的支持模型",
        "首次开通后系统按规则发放，不需购买；登录控制台核对额度",
        "一般 90 天，起算依开通、模型发布或模型申请通过日期；老用户规则另见官网",
        "默认可能转为按量计费；主动启用额度用尽停用开关，勿超额",
        (
            "首次开通阿里云百炼", "实名认证", "同一实名认证主体下重新注册账号",
            "仅华北2（北京）地域模型享有免费额度", "通常为 100 万 Token",
            "免费额度的有效期为 90 天", "免费额度用完后自动转为按量付费",
            "该功能默认关闭", "免费额度用完即停",
        ),
    ),
    source(
        "https://education.github.com/pack", "GitHub 学生开发者包",
        "学生开发工具", "学生期间可享 GitHub Pro；合作方福利各自有规则",
        "符合 GitHub Education 学生核验要求，需官方审核",
        "具体地区与合作商权益资格尚未确认，以各产品条款为准",
        "官方 Student Developer Pack 页面申请；不代办核验",
        "学生身份与各合作方有效期按实际审核结果，非统一永久额度",
        "合作产品费用与续订规则不同，激活前逐项核对，无统一零费用承诺",
        ("GitHub Student Developer Pack", "Sign up for Student Developer Pack",
         "Free GitHub Pro while you are a student", "verified students"),
    ),
]
WATCH = {
    "https://www.kimi.com/news/kimi-for-science-program": "首期截止；新批次需核对官方新公告",
    "https://modelscope.cn/docs/notebook/intro": "动态页面权益/地域/期限待核验",
}
BY_URL = {row["url"]: (row, checks) for row, checks in SOURCES}
URLS = frozenset((*BY_URL, *WATCH))
HOSTS = frozenset(urlsplit(url).hostname for url in URLS)


def _compact(text):
    return re.sub(r"\s+", "", str(text)).casefold()


def _row(template, checked):
    return dict(template, id=sha256(template["url"].encode()).hexdigest()[:16],
                checked=checked)


def active(row, now):
    """A date-only limit admits the published calendar day, never invents a time."""
    now = now.astimezone(CN)
    start, end = row["start"], row["end"]
    if start and now < datetime.fromisoformat(start).replace(tzinfo=CN):
        return False
    if end:
        if len(end) == 10:
            return now.date() <= date.fromisoformat(end)
        return now < datetime.fromisoformat(end).replace(tzinfo=CN)
    return True


def public_rows(items, day):
    """Optional public rows must match the vetted template and today's verification."""
    if not isinstance(items, list):
        return []
    result, ids = [], set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        spec = BY_URL.get(item["url"])
        if not spec:
            continue
        expected = _row(spec[0], day.isoformat())
        if (expected["id"] in ids or not active(expected, datetime.combine(day, datetime.min.time(), CN))
                or any(item.get(k) != v for k, v in expected.items())):
            continue
        result.append(expected)
        ids.add(expected["id"])
    return result


def fetch_clues():
    """One anonymous request to the official public RSS endpoint, no redirects."""
    with requests.Session() as session:
        session.trust_env = False
        with session.get("https://rss.nodeseek.com/", timeout=(3, 4),
                         allow_redirects=False, stream=True) as resp:
            if resp.status_code != 200 or "xml" not in resp.headers.get("Content-Type", "").lower():
                raise ValueError("RSS unavailable")
            return resp.raw.read(200001, decode_content=True)


def forum_clues(now, get):
    """Private editorial triage only: no descriptions, credentials, or external fetches."""
    try:
        raw = get()
        if not isinstance(raw, bytes) or not 0 < len(raw) <= 200000 or any(
            token in raw.upper() for token in (b"<!DOCTYPE", b"<!ENTITY")
        ):
            return [], "invalid"
        root = ElementTree.fromstring(raw)
        if root.tag != "rss" or root.find("./channel") is None:
            return [], "invalid"
    except Exception as error:  # Optional feed must never block official benefits.
        return [], type(error).__name__
    result, seen = [], set()
    for item in root.findall("./channel/item")[:40]:
        title = " ".join((item.findtext("title") or "").split())[:160]
        link = (item.findtext("link") or "").strip()
        try:
            stamp = parsedate_to_datetime(item.findtext("pubDate") or "")
            u = urlsplit(link)
            if stamp.tzinfo is None:
                continue
            if (u.scheme != "https" or u.netloc not in ("www.nodeseek.com", "nodeseek.com")
                    or u.query or u.fragment or not re.fullmatch(r"/post-\d+-\d+/?", u.path)
                    or not timedelta(0) <= now - stamp <= timedelta(days=7)
                    or not re.search(r"免费|福利|额度|算力|学生|科研|教育|Token|GPU|API|模型", title, re.I)
                    or u.path in seen or not title):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        result.append({"title": title, "url": link, "published": stamp.astimezone(CN).isoformat(timespec="minutes"),
                       "status": "论坛线索，未核对官方条款"})
        seen.add(u.path)
    return result[:8], "ok"


def scan(now, get, *, rss_get=None):
    now = now.astimezone(CN)
    def attempt(url):
        try:
            page = get(url)
            return _compact(page.get_text(" ", strip=True)) if page else ""
        except (OSError, ValueError, TypeError, AttributeError, requests.RequestException, HTTPError):
            return ""
    unchecked, watch, rows = [], {}, []
    urls = sorted(URLS)
    with ThreadPoolExecutor(max_workers=7) as pool:
        clues = pool.submit(forum_clues, now, rss_get) if rss_get else None
        for url, body in zip(urls, pool.map(attempt, urls)):
            if url in WATCH:
                # Watch lists are private report evidence, never published as open.
                status = "原文待人工复核" if body else "原文不可读"
                if url.startswith("https://www.kimi.com") and _compact("首期截止时间 12月8日") in body:
                    status = "原首期仍已截止；新批次待确认"
                watch[url] = status + " · " + WATCH[url]
                continue
            spec, markers = BY_URL[url]
            row = _row(spec, now.date().isoformat())
            if (not body or any(_compact(x) not in body for x in markers)
                    or any(x in body for x in ("活动已结束", "该活动已结束"))):
                unchecked.append(url)
                continue
            if active(row, now):
                rows.append(row)
        community, rss_status = clues.result() if clues else ([], "not_requested")
    rows.sort(key=lambda r: (r["end"] or "9999", r["id"]))
    return rows, {"unchecked": sorted(unchecked), "watch": watch, "forum_clues": community, "rss_status": rss_status}


def select(rows, now, seen):
    now = now.astimezone(CN)
    recent = (now.date() - timedelta(days=7)).isoformat()
    # Keep only unseen or cooled-down benefits. Time-limited offers go first.
    candidates = [
        r for r in public_rows(rows, now.date())
        if active(r, now) and seen.get(r["id"], "") <= recent
    ]
    candidates.sort(key=lambda r: (r["end"] or "9999", seen.get(r["id"], ""), r["id"]))
    return candidates[:2]


if __name__ == "__main__":
    # Only the optional child owns this hard deadline. The main research
    # collector and public snapshot cannot be held hostage by its threads.
    import json
    import signal
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(20)
    import home_network
    import research_sources
    home_network.configure()
    rows, health = scan(datetime.now(CN), research_sources.fetch, rss_get=fetch_clues)
    print(json.dumps({"rows": rows, "health": health}, ensure_ascii=False))
