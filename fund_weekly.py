"""Independent WeChat feature. Use the daily's exact typography, QR art and cover renderer."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import board
import bulletin
import covers
from sources import CN

GROUPS = (
    ("cas", "中科院开放课题", bulletin.TEAL, 3),
    ("cn", "国内开放基金", "#286095", 4),
    ("world", "海外与国际合作", "#6341a3", 1),
)


def deadline(r):
    dt = datetime.fromisoformat(r["end"]).replace(tzinfo=CN)
    # Do not infer a midnight deadline when the original notice just gives a day.
    if len(r["end"]) == 10 and "提前" not in r.get("props", []):
        dt += timedelta(days=1)
    return dt


def eligible(r, now):
    return (
        r["type"] in ("cas", "cn", "world")
        and r.get("checked") == now.date().isoformat()
        and not r.get("retained")
        and r.get("start", "") <= now.date().isoformat()
        and not {"先确认", "待核", "提前"}.intersection(r.get("props", []))
        and bool(board.safe_url(r.get("url")))
        and bool(r.get("editor"))
        and len(r["editor"].get("audience", "")) <= 54
        and len(r["editor"].get("task", "").rstrip("。")) <= 46
        and deadline(r) > now + timedelta(hours=36)
    )


def week(day):
    d = date.fromisoformat(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def issue_url(rows, base):
    keys = [r["id"] for r in rows]
    if (
        not board.safe_url(base)
        or not base.endswith("/")
        or not 1 <= len(keys) <= 8
        or len(keys) != len(set(keys))
        or not all(re.fullmatch("[a-z0-9-]{1,32}", k) for k in keys)
    ):
        raise ValueError("基金阅读原文地址或项目编号无效")
    return base + "?picks=" + ".".join(keys)


def _as_card(r, featured=False):
    edit = r["editor"]
    end = deadline(r)
    shown = datetime.fromisoformat(r["end"])
    fmt = shown.strftime("%m/%d")
    if r.get("time24"):
        fmt += " 24:00"
    elif len(r["end"]) > 10:
        fmt += shown.strftime(" %H:%M")
    else:
        fmt += "（时刻未公布）"
    if (
        len(edit["audience"]) > 54
        or len(edit["task"].rstrip("。")) > 46
        or not edit["prize"]
        or not edit["audience"]
    ):
        raise ValueError("请精简基金资格或课题描述，避免截掉关键条件")
    return dict(
        id=r["id"],
        name=r["title"],
        title=r["title"],
        entry=r["url"],
        official=r["url"],
        task=edit["task"],
        prize=edit["prize"],
        award=edit["prize"],
        audience=edit["audience"],
        section=r["type"],
        featured=featured,
        short_host=edit["short_host"],
        host_label="资助方" if r["type"] == "world" else "发布",
        entry_alt="官方申报指南",
        icon=edit["icon"],
        next_at=end.isoformat(),
        next_kind="registration",
        date_only=len(r["end"]) == 10,
        editor_label=r.get("stage", "申报"),
        editor_time=fmt,
        overseas=r["type"] == "world",
    )


def select(records, now, base, last_seen=None, last_leads=()):
    """Choose at most 3 CAS + 4 domestic + 1 international. A notice appears once."""
    last_seen = last_seen or {}

    def rank(r):
        return (
            last_seen.get(r["id"], ""),
            r["editor"].get("rank", 9),
            deadline(r),
            r["id"],
        )

    available = sorted((r for r in records if eligible(r, now)), key=rank)
    if not available:
        return None
    leads = [
        r for r in available if r["type"] != "world" and r["editor"].get("headline")
    ]
    leads.sort(key=lambda r: (r["id"] in last_leads, r["type"] != "cas", rank(r)))
    if not leads:
        leads = [r for r in available if r["type"] != "world"]
    if not leads:
        return None
    main = leads[0]
    chosen = [main]
    hosts = {main["host"]: 1}
    for code, _, _, limit in GROUPS:
        for r in available:
            if sum(x["type"] == code for x in chosen) >= limit:
                break
            if r["type"] != code or r["url"] in {x["url"] for x in chosen}:
                continue
            if hosts.get(r["host"], 0) >= 2:
                continue
            chosen.append(r)
            hosts[r["host"]] = hosts.get(r["host"], 0) + 1
    # Never imply a headline amount belongs to a different opportunity.
    edit = main["editor"]
    ending = datetime.fromisoformat(main["end"])
    when = f"{ending.month} 月 {ending.day} 日"
    title = edit.get("headline") or f"{main['title']}！{when}申报截止"
    if len(title) > 64:
        raise ValueError("标题过长")
    plan = dict(
        day=now.date().isoformat(),
        tag="科研基金周刊",
        top=edit.get("top") or main["title"][:12],
        bottom=edit.get("bottom") or f"{when}截止",
        strap=(
            (edit["short_host"] + "  /  " + when + "截止")
            if edit.get("bottom")
            else edit["short_host"]
        ),
        theme={
            "camera": "optics",
            "book": "research",
            "chip": "code",
            "chart": "research",
        }.get(edit["icon"], "research"),
    )
    # Every grant needs the same eligibility and host treatment as a new competition.
    rows = [_as_card(r, True) for r in chosen]
    summary = f"{when}申报截止。附 {len(rows)} 个申请入口。"
    if edit.get("digest_who"):
        summary = f"{edit['digest_who']}，{when}截止。附 {len(rows)} 个入口。"
    return dict(
        day=plan["day"],
        rows=rows,
        plan=plan,
        title=title,
        digest=summary,
        url=issue_url(rows, base),
        records=chosen,
    )


def article(spec, *, web=False):
    now = datetime.fromisoformat(spec["day"]).replace(tzinfo=CN)
    items = spec["rows"]
    soon = date.fromisoformat(spec["records"][0]["end"][:10]) <= now.date() + timedelta(
        days=7
    )
    sections = [("本周精选" + (" · 7 天内截止" if soon else ""), items[:1], "#ab3f23")]
    for typ, label, color, _ in GROUPS:
        group = [r for r in items[1:] if r["section"] == typ]
        sections.append((f"{label}　{len(group)} 项", group, color))
    body = bulletin.section_body(
        now, sections, web=web, action="申请", footer="查看全部可申请的基金"
    )
    return dict(
        author="比赛狗",
        title=spec["title"],
        digest=spec["digest"],
        content=body,
        content_source_url=spec["url"],
        **covers.CROP_FIELDS,
    )


def render(spec, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    bulletin.prepare(spec["rows"], folder)
    covers.draw(spec["plan"], folder / "cover.jpg")
    draft = article(spec)
    for name, doc in (("index.html", article(spec, web=True)), ("wechat.html", draft)):
        (folder / name).write_text(bulletin.preview_page(doc))
    (folder / "snapshot.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2)
    )
    return draft


def stored(db, day):
    record = db.execute(
        "SELECT spec,payload FROM weekly_issues WHERE day=?", (day,)
    ).fetchone()
    if not record:
        return None
    spec, payload = map(json.loads, record)
    return spec, payload


def offered(db, day):
    """Catch up within the same week only if there was no previous submission."""
    scheduled = int(os.environ.get("BISAIGOU_FUND_WEEKDAY", "3"))
    if not 1 <= scheduled <= 7:
        raise ValueError("基金周刊日期须为1至7")
    if date.fromisoformat(day).isoweekday() < scheduled:
        return False
    return not db.execute(
        "SELECT 1 FROM weekly_issues WHERE week=? AND day<>?", (week(day), day)
    ).fetchone()


def latest_data(state, day, now):
    import fund_sync

    folder = state / "funds" / "history" / day
    data = fund_sync.read(state / "funds" / "latest.json")
    stamp = fund_sync.read(folder / "verified.json")
    studio, live = fund_sync.config()
    if (
        data["updated"] != day
        or stamp["day"] != day
        or stamp["site"] != studio
        or not timedelta(0)
        <= now - datetime.fromisoformat(stamp["at"])
        <= timedelta(hours=4)
    ):
        raise ValueError("没有当天同步成功的基金站")
    page = (folder / "public" / "index.html").read_bytes()
    expected = fund_sync.public_data(data)
    if (
        hashlib.sha256(page).hexdigest() != stamp["sha256"]
        or fund_sync.snapshot(page.decode()) != expected
    ):
        raise ValueError("基金本地文件与当日快照不一致")
    if not fund_sync.current(live, expected, verify_page=page):
        from wechat import WeChatError

        raise WeChatError("基金创空间暂未通过线上复核")
    return data, live


def latest(state, day, now):
    data, live = latest_data(state, day, now)
    return data["rows"], live


def propose(db, day, state, wx):
    """Prepare and host images; no draft or mass submission here."""
    import wechat

    if os.getenv("BISAIGOU_FUNDS") != "enabled" or not offered(db, day):
        return None
    now = datetime.now(CN)
    if str(now.date()) != day:
        return None
    rows, live = latest(state, day, now)
    from broadcast import init

    init(db)
    history = {}
    previous = []
    for prior, raw in db.execute(
        "SELECT w.day,w.spec FROM weekly_issues w JOIN broadcasts b ON w.day=b.day "
        "WHERE w.day<? AND b.status='SEND_SUCCESS' ORDER BY w.day DESC LIMIT 8",
        (day,),
    ):
        items = json.loads(raw)["rows"]
        previous.append(items[0]["id"])
        for row in items:
            history.setdefault(row["id"], prior)
    cutoff = max(now, now.replace(hour=8, minute=45, second=0, microsecond=0))
    spec = select(rows, cutoff, live, history, previous[:2])
    if not spec:
        print("本周暂时没有符合要求的科研基金")
        return None
    folder = state / "funds" / "issues" / day
    original = render(spec, folder)
    hosted = wechat.with_body_images(db, wx, original, folder)
    cover = wechat.cover_id(db, wx, folder / "cover.jpg", upload=True)
    if not cover:
        raise ValueError("缺少基金封面")
    print("基金周刊备妥", spec["title"], len(spec["rows"]), "个申报入口", flush=True)
    return spec, dict(hosted, thumb_media_id=cover)


def validate(db, day, state, wx, spec, payload, now):
    """Check frozen contents, dates and original materials on the second article."""
    import wechat

    if os.getenv("BISAIGOU_FUNDS") != "enabled":
        raise ValueError("基金周刊开关已关闭")
    if (
        not payload.get("title")
        or len(payload["title"]) > 64
        or payload.get("author") != "比赛狗"
    ):
        raise ValueError("基金文章署名或标题无效")
    if spec["day"] != day or day != str(now.date()) or not offered(db, day):
        raise ValueError("基金周刊日期冲突")
    rows, live = latest(state, day, now)
    ids = {r["id"]: r for r in rows}
    records = spec["records"]
    if not records or not all(
        ids.get(r["id"]) == r and eligible(r, now) for r in records
    ):
        raise ValueError("基金材料未核验、已变更或即将过期")
    expected_rows = [_as_card(r, True) for r in records]
    if (
        spec["rows"] != expected_rows
        or spec["url"] != issue_url(expected_rows, live)
        or len({r["official"] for r in expected_rows}) != len(expected_rows)
        or sum(r["overseas"] for r in expected_rows) > 1
    ):
        raise ValueError("申报顺序或原文链接与周刊不符")
    folder = state / "funds" / "issues" / day
    if json.loads((folder / "snapshot.json").read_text()) != spec:
        raise ValueError("基金当期文件和台账不一致")
    cover = wechat.cover_id(db, wx, folder / "cover.jpg", upload=False)
    expected = wechat.with_body_images(db, wx, article(spec), folder, read_only=True)
    if not cover or dict(expected, thumb_media_id=cover) != payload:
        raise ValueError("基金原稿或封面有变动")
