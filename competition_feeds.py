"""Public competition discovery. Index dates are leads, not verified deadlines."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

INDEX_SITE = "https://xn--ubtw9y6z8b.com"
INDEX = INDEX_SITE + "/api/search.json"
MS = "https://modelscope.cn"
WAY = "https://events.waytoagi.com"
SAIKR = "https://new.saikr.com"
ATOM = "https://competitions.atomgit.com"
TECH = re.compile(
    r"黑客松|编程|程序设计|开源|算法|科技|计算机|智能|数据|机器人|算子|模型|硬件|创作大赛|hackathon|(?<![a-z])AI(?![a-z])",
    re.I,
)
UNRELATED = re.compile(r"等级测评")


@dataclass
class Lead:
    url: str
    name: str
    reference: str
    kind: str = ""
    deadline: str = ""
    upstream_updated: str = ""
    upstream_record: dict = None


def public_json(url, **kwargs):
    response = requests.get(url, timeout=(5, 15), **kwargs)
    response.raise_for_status()
    return response.json()


def canonical(url):
    """Unify known event aliases and tracking links; keep meaningful query values."""
    try:
        p = urlsplit(url)
        if (
            p.scheme != "https"
            or not p.hostname
            or p.username
            or p.password
            or p.port not in (None, 443)
        ):
            return ""
        host = p.hostname.lower()
    except (TypeError, ValueError, AttributeError):
        return ""
    if host in {"modelscope.cn", "www.modelscope.cn"}:
        match = re.fullmatch(r"/(?:competition|events)/(\d+)(?:/[^/]*)?/?", p.path)
        if match:
            return MS + "/events/" + match[1]
    if host == "events.waytoagi.com":
        match = re.fullmatch(r"/events/(?:[^/]+-)?(e_[a-zA-Z0-9]+)/*", p.path)
        if match:
            return WAY + "/events/" + match[1]
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(p.query, keep_blank_values=True)
            if not k.lower().startswith("utm_")
        ]
    )
    return urlunsplit(("https", host, p.path or "/", query, ""))


def index_leads(now):
    data = public_json(INDEX)
    updated = datetime.fromisoformat(data["updated_at"].replace("Z", "+00:00"))
    if (
        updated.tzinfo is None
        or now - updated > timedelta(days=7)
        or updated - now > timedelta(days=1)
    ):
        raise ValueError("索引更新时间异常")
    result = []
    for r in data["results"]:
        name = r.get("name") or ""
        url = canonical(r.get("url"))
        if not url or not name or UNRELATED.search(name) or not r.get("publish_ready"):
            continue
        if r.get("mode") == "offline" and str(r.get("country", "")).lower() not in (
            "cn",
            "china",
            "中国",
        ):
            continue
        if (
            not re.search(r"赛|征集|征文|奖|competition|contest", name, re.I)
            and not TECH.search(name)
            and not re.search(
                r"(?:unstop\.com/hackathons/|dorahacks\.io/hackathon/|\.devpost\.com/)",
                url,
            )
        ):
            continue
        if r.get("lifecycle") not in ("ongoing", "recruiting"):
            end = str(r.get("end") or "")[:10]
            if (
                not (now - timedelta(days=7)).date().isoformat()
                <= end
                <= now.date().isoformat()
            ):
                continue
        if (
            str(r.get("end") or "")[:10]
            and str(r["end"])[:10] < (now - timedelta(days=7)).date().isoformat()
        ):
            continue
        result.append(
            Lead(
                url,
                name,
                INDEX_SITE + "/e/" + r["id"],
                r.get("deadline_kind") or "",
                r.get("deadline") or "",
                data["updated_at"],
                r,
            )
        )
    return result


def modelscope_list():
    url = MS + "/events"
    r = requests.get(url, timeout=(5, 15))
    r.raise_for_status()
    anchors = BeautifulSoup(r.content, "html.parser").select('a[href^="/events/"]')
    if not anchors:
        raise ValueError("魔搭列表无活动卡")
    rows = []
    for a in anchors:
        parts = list(a.stripped_strings)
        path = a["href"]
        if parts and re.search("比赛|竞赛|黑客松", unquote(path) + parts[0]):
            target = canonical(MS + path)
            if re.fullmatch(MS + r"/events/\d+", target):
                rows.append(Lead(target, parts[0], url))
    return rows


def way_list():
    url = WAY + "/api/events"
    rows = public_json(url)["items"]
    return [
        Lead(WAY + "/events/" + r["id"], r["title"], url)
        for r in rows
        if r.get("eventKind") == "hackathon"
        and r.get("timeStatus") in ("upcoming", "ongoing")
        and not UNRELATED.search(r["title"])
        and re.fullmatch(r"e_[a-zA-Z0-9]+", r["id"])
    ]


def saikr_list(category, now):
    url = "https://apiv4buffer.saikr.com/api/pc/contest/lists"
    data = public_json(
        url,
        params={
            "page": 1,
            "limit": 30,
            "univs_id": "",
            "class_id": category,
            "level": 0,
            "sort": 0,
        },
        headers={"Origin": SAIKR, "Referer": SAIKR + "/contests"},
    )
    rows = []
    for r in data["data"]["list"]:
        slug = r.get("contest_url", "").lstrip("/")
        if not re.fullmatch(r"vse/[\w-]+", slug) or UNRELATED.search(r["contest_name"]):
            continue
        if (
            max(int(r.get(k) or 0) for k in ("regist_end_time", "contest_end_time"))
            < now.timestamp()
        ):
            continue
        rows.append(Lead(SAIKR + "/" + slug, r["contest_name"], SAIKR + "/contests"))
    return rows


def atom_list(now):
    api = "https://web-api.atomgit.com/aihub/api/v1/activity/page"
    headers = {"Origin": ATOM, "Referer": ATOM + "/competition"}
    rows = []
    for page in range(1, 4):
        data = public_json(
            api, params={"page": page, "per_page": 100, "__s": "compe"}, headers=headers
        )
        for r in data["content"]:
            ident = str(r.get("activity_id", ""))
            end = str(r.get("activity_end_time") or "")[:10]
            if (
                not ident.isdigit()
                or end < now.date().isoformat()
                or not TECH.search(r.get("activity_name", ""))
            ):
                continue
            rows.append(
                Lead(
                    ATOM + "/competition/" + ident + "/intro",
                    r["activity_name"],
                    ATOM + "/competition",
                )
            )
        if page >= int(data["page_count"]):
            break
    return rows
