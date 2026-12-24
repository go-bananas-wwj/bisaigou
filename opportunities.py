"""Reviewed calls from organizers and universities. Never treat a prize as a school credit."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json, os, re, sys, tempfile
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
from urllib3.exceptions import HTTPError
from bs4 import BeautifulSoup

CN = ZoneInfo("Asia/Shanghai")
KAGGLE = "Kaggle"
STARTUP = "创新创业"
CAMPUS = "高校竞赛"
NOTICE = "资格待核对，参赛及领奖以 Kaggle Rules 为准"
KURL = re.compile(r"https://www\.kaggle\.com/competitions/[a-z0-9-]+")
LIMIT = 72


def path():
    return (
        Path(os.getenv("BISAIGOU_STATE", Path.home() / ".local/share/bisaigou"))
        / "opportunities.json"
    )


def valid_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    return (
        parsed.scheme == "https"
        and host == parsed.netloc
        and not parsed.query
        and not parsed.fragment
        and not re.search(r'[\s\\<>"\x00-\x1f]', url)
        and (
            host.endswith((".edu.cn", ".gov.cn"))
            or host in {"contest.comap.com", "www.3chuang.net"}
            or KURL.fullmatch(url)
        )
    )


def recent(checked, now):
    try:
        return (
            timedelta(0)
            <= now - datetime.fromisoformat(checked)
            <= timedelta(hours=LIMIT)
        )
    except (TypeError, ValueError):
        return False


def kaggle_notice(r, now):
    # Listings without confirmed regional eligibility are never headline candidates.
    return bool(
        r.get("source") == KAGGLE
        and r.get("domestic") is False
        and r.get("overseas")
        and r.get("audience") == NOTICE
        and KURL.fullmatch(r.get("entry", ""))
        and r.get("official") == r["entry"]
        and r.get("proof") == r["entry"] + "/rules"
        and r.get("registration_open")
        and r.get("status") == "可报名"
        and recent(r.get("reviewed_at"), now)
    )


def validate(r, now):
    for k in (
        "entry",
        "name",
        "organizer",
        "task",
        "award",
        "audience",
        "venue",
        "group",
        "deadline",
        "checked_at",
    ):
        v = r[k]
        if (
            not isinstance(v, str)
            or not 1 <= len(v.strip()) <= 155
            or re.search(r"[<>\x00-\x1f]", v)
        ):
            raise ValueError("invalid field")
    if any(
        re.search(r"推免|保研|免试攻读", r[k])
        for k in ("name", "organizer", "task", "award", "audience", "venue")
    ):
        raise ValueError("school recognition must stay in private notes")
    if not valid_url(r["entry"]) or r["group"] not in (KAGGLE, STARTUP, CAMPUS):
        raise ValueError("untrusted source")
    if bool(KURL.fullmatch(r["entry"])) != (r["group"] == KAGGLE):
        raise ValueError("category mismatch")
    if r["group"] == KAGGLE and (
        r["audience"] != NOTICE or "Kaggle" not in r["name"] or "美元" not in r["award"]
    ):
        raise ValueError("Kaggle disclosure missing")
    if (
        not recent(r["checked_at"], now)
        or not datetime.fromisoformat(r["deadline"]) > now
    ):
        raise ValueError("expired")
    if any(
        t in r["award"] for t in ("奖金待定", "无奖", "未公布", "未确认")
    ) or not re.search("奖|美元|元", r["award"]):
        raise ValueError("missing verified reward")
    if len(r["audience"]) > 54 or not isinstance(r.get("date_only", False), bool):
        raise ValueError("invalid audience or date precision")
    if r.get("kind", "registration") not in ("registration", "submission"):
        raise ValueError("bad deadline")
    if (
        not r.get("checks")
        or not isinstance(r["checks"], dict)
        or r["entry"] not in r["checks"]
        or len(r["checks"]) > 4
    ):
        raise ValueError("need official evidence")
    for url, markers in r["checks"].items():
        if (
            not valid_url(url)
            or not isinstance(markers, list)
            or not markers
            or any(not isinstance(m, str) or not m.strip() for m in markers)
        ):
            raise ValueError("bad evidence")
    if r.get("proof") and r["proof"] not in r["checks"]:
        raise ValueError("missing source")
    if r.get("policy"):
        if not (
            r["group"] == CAMPUS
            and r.get("proof")
            and urlsplit(r["proof"]).hostname.endswith(".edu.cn")
            and re.search(r"20\d\d\s*[届年]", r["policy"])
            and "学院" in r["policy"]
            and "推免" in r["policy"]
            and len(r["policy"]) <= 100
        ):
            raise ValueError("school, cohort and official policy required")


def check_page(url, markers):
    with requests.Session() as session:
        if urlsplit(url).hostname.endswith(".cn"):
            session.trust_env = False
        with session.get(
            url, timeout=(5, 12), stream=True, allow_redirects=False
        ) as res:
            if res.status_code != 200:
                raise ValueError("source offline")
            data = res.raw.read(2600001, decode_content=True)
    if len(data) > 2600000:
        raise ValueError("oversize")
    doc = BeautifulSoup(data, "html.parser")
    text = (
        doc.get_text(" ", strip=True)
        + " "
        + " ".join(x.get("content", "") for x in doc.select("meta[name=description]"))
    )
    flat = "".join(text.split())
    if not all("".join(m.split()) in flat for m in markers) or re.search(
        "暂停报名|取消本届|停止接受报名|活动取消", flat
    ):
        raise ValueError("source changed")


def event(r, now):
    from sources import Event

    validate(r, now)
    for url, markers in r["checks"].items():
        if r.get("policy") and url == r["proof"] and url != r["entry"]:
            continue
        check_page(url, markers)
    k = r.get("kind", "registration")
    return Event(
        r["entry"],
        r["name"],
        r["task"],
        r["audience"],
        r["venue"],
        r["group"],
        organizer=r["organizer"],
        award=r["award"],
        reviewed_at=r["checked_at"],
        date_only=r.get("date_only", False),
        registration_open=k == "registration",
        # Campus policies are editor-only evidence, never public competition data.
        rules=(
            r["entry"] + "/rules"
            if r["group"] == KAGGLE
            else "" if r.get("policy") else r.get("proof", r["entry"])
        ),
        **{k: r["deadline"]},
    )


def read():
    p = path()
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    if not isinstance(data, list) or len(data) > 32:
        raise ValueError("invalid reviews")
    return data


def collect(now, notes):
    try:
        records = read()
    except (OSError, ValueError):
        notes.append("扩展赛事核验记录异常")
        return {}

    def one(r):
        try:
            return event(r, now)
        except (
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            OSError,
            requests.RequestException,
            HTTPError,
        ):
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        out = {e.url: e for e in pool.map(one, records) if e}
    if len(out) < len(records):
        notes.append(f"扩展赛事核验未通过或已过期 {len(records)-len(out)} 条")
    return out


def install(records, now):
    if not isinstance(records, list) or not 1 <= len(records) <= 32:
        raise ValueError("invalid batch")
    for r in records:
        validate(r, now)
    if len({r["entry"] for r in records}) != len(records):
        raise ValueError("duplicate")
    dest = path()
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", dir=dest.parent, delete=False) as f:
        json.dump(records, f, ensure_ascii=False, indent=2)
    os.replace(f.name, dest)


if __name__ == "__main__":
    if sys.argv[1:] == ["list"]:
        print(json.dumps(read(), ensure_ascii=False))
    elif sys.argv[1:] == ["install"]:
        install(json.load(sys.stdin), datetime.now(CN))
        print("已更新赛事复核记录")
    else:
        raise SystemExit("usage: opportunities.py list | install")
