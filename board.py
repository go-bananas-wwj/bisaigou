"""Public catalogue rows and first-seen identities, shared by the daily scan and exporter."""

import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
import re

import requests
from sources import CN
from competition_profile import decorate

PUBLIC_URL = os.getenv("BISAIGOU_PUBLIC_URL") or "https://example.org/"


def safe_url(value):
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme == "https"
            and parsed.hostname
            and not re.search(r'[\s\x00-\x1f<>"\\]', value)
            and not parsed.username
            and not parsed.password
        ):
            return value
    except (ValueError, TypeError):
        pass
    return ""


def issue_url(rows, base=None):
    """Order only known catalogue IDs. No arbitrary redirects or tracking data."""
    url = base or PUBLIC_URL
    ids = [r.get("id") or "" for r in rows]
    if not 1 <= len(ids) <= 12 or not all(
        re.fullmatch("[a-f0-9]{20}", key) for key in ids
    ):
        return url
    return url + "?picks=" + ".".join(ids)


def identity(event, day):
    date_str = event.registration or event.submission or event.final or day
    explicit = re.search(r"\b20\d{2}\b", event.name)
    season = explicit[0] if explicit else date_str[:4]
    return season + "/" + re.sub(r"[\W_]+", "", event.name).casefold(), season


def remember(db, event, day, baseline=False):
    key, season = identity(event, day)
    db.execute(
        "INSERT OR IGNORE INTO news_alias VALUES(?,?,?)", (event.url, season, key)
    )
    key = db.execute(
        "SELECT identity FROM news_alias WHERE url=? AND season=?", (event.url, season)
    ).fetchone()[0]
    db.execute(
        "INSERT OR IGNORE INTO news_seen VALUES(?,?,?,NULL)", (key, day, int(baseline))
    )
    return key


def phase(event, now):
    if event.waiting or event.result_url:
        return None
    dates = {
        k: datetime.fromisoformat(v)
        for k in ("registration", "submission", "final")
        if (v := getattr(event, k))
    }
    future = [(dt, k) for k, dt in dates.items() if dt > now]
    if not future:
        return None
    dt, kind = min(future)
    if event.registration_open and dates.get("registration", now) > now:
        status = "可报名"
    elif "registration" in dates and dates["registration"] <= now:
        status = "仅已报名"
    elif "submission" in dates and dates["submission"] > now:
        status = "可投稿"
    else:
        status = "赛程中"
    return status, kind, dt


def active_rows(db, events, now):
    rows = {}
    for event in sorted(events, key=lambda e: (e.source, e.url)):
        state = phase(event, now)
        if not state or not safe_url(event.url):
            continue
        key = remember(db, event, now.date().isoformat())
        if key in rows:
            continue
        first = db.execute(
            "SELECT first_verified FROM news_seen WHERE identity=?", (key,)
        ).fetchone()[0]
        rows[key] = dict(
            id=hashlib.sha256(key.encode()).hexdigest()[:20],
            name=event.name,
            organizer=event.organizer,
            source=event.source,
            task=event.task,
            audience=event.audience,
            venue=event.venue,
            award=event.award,
            stage=event.stage,
            date_only=event.date_only,
            listing_only=event.listing_only,
            reviewed_at=event.reviewed_at,
            proof=safe_url(event.rules) if event.reviewed_at else "",
            official=(
                event.url
                if event.reviewed_at
                else safe_url(event.rules or event.url) or event.url
            ),
            entry=event.url,
            index=safe_url(event.index_reference),
            registration=event.registration,
            submission=event.submission,
            final=event.final,
            registration_open=event.registration_open,
            first_verified=first,
            status=state[0],
            next_kind=state[1],
            next_at=state[2].astimezone(CN).isoformat(),
        )
    for row in rows.values():
        decorate(row)
    return dict(
        sorted(rows.items(), key=lambda item: (item[1]["next_at"], item[1]["name"]))
    )


def new_items(db, rows, now):
    begin = (now.date() - timedelta(days=1)).isoformat()
    day = now.date().isoformat()
    allowed = {
        r[0]
        for r in db.execute(
            "SELECT identity FROM news_seen WHERE baseline=0 AND first_verified BETWEEN ? AND ? AND (issue_day IS NULL OR issue_day=?)",
            (begin, day, day),
        )
    }
    return {
        k: v
        for k, v in rows.items()
        if k in allowed and v["status"] in ("可报名", "可投稿")
    }


def save_snapshot(path, rows, checked):
    payload = {"updated_at": checked.isoformat(), "results": list(rows.values())}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    tmp.replace(path)


def sync(path):
    endpoint = os.getenv("BISAIGOU_CATALOG_API")
    if not endpoint:
        return
    if not safe_url(endpoint) or not os.getenv("BISAIGOU_CATALOG_KEY"):
        raise RuntimeError("创空间同步地址或写入凭据缺失")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    try:
        current = requests.get(endpoint + "/version", timeout=(6, 25))
        if current.ok and current.json().get("sha256") == digest:
            return
        result = requests.put(
            endpoint,
            headers={
                "Authorization": "Bearer " + os.environ["BISAIGOU_CATALOG_KEY"],
                "Content-Type": "application/json",
            },
            data=data,
            timeout=(6, 35),
            allow_redirects=False,
        )
        if result.status_code != 200 or result.json().get("sha256") != digest:
            raise RuntimeError(f"创空间同步未确认，HTTP {result.status_code}")
    except (requests.RequestException, ValueError):
        raise RuntimeError("创空间连接失败，服务器已保留最新快照") from None
