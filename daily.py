from contextlib import closing
from collections import Counter
import argparse
import fcntl
import html
import json
import os
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from sources import CN, Event, collect
import board
import headlines
import covers
import illustrated
from wechat import WeChatError, MissingWeChatSecret, deliver

ROOT = Path(__file__).resolve().parent
STATE = Path(os.getenv("BISAIGOU_STATE", Path.home() / ".local/share/bisaigou"))
ESC = html.escape


def database(path):
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS brief_inputs(day TEXT PRIMARY KEY,spec TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS daily_features(day TEXT PRIMARY KEY,features TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS weekly_issues(
            day TEXT PRIMARY KEY,week TEXT NOT NULL UNIQUE,spec TEXT NOT NULL,payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS wx_body_assets(appid TEXT,sha256 TEXT,url TEXT,PRIMARY KEY(appid,sha256));
        CREATE TABLE IF NOT EXISTS news_seen(identity TEXT PRIMARY KEY,first_verified TEXT,baseline INTEGER,issue_day TEXT);
        CREATE TABLE IF NOT EXISTS news_alias(url TEXT,season TEXT,identity TEXT,PRIMARY KEY(url,season));
        CREATE TABLE IF NOT EXISTS news_issues(day TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS events(url TEXT PRIMARY KEY, first_seen TEXT, checked TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS review(url TEXT PRIMARY KEY, name TEXT, reason TEXT, checked TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE IF NOT EXISTS issues(day TEXT PRIMARY KEY, article TEXT, status TEXT, media TEXT);
        CREATE TABLE IF NOT EXISTS mentions(day TEXT,url TEXT,kind TEXT,PRIMARY KEY(day,url));
        CREATE TABLE IF NOT EXISTS index_evidence(reference TEXT PRIMARY KEY, url TEXT, upstream_updated TEXT, record TEXT);
        CREATE TABLE IF NOT EXISTS source_checks(url TEXT PRIMARY KEY, checked TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS discovery(
            url TEXT, channel TEXT, reference TEXT, name TEXT, deadline_kind TEXT, deadline_hint TEXT,
            checked TEXT, status TEXT, PRIMARY KEY(url,channel));
        CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,at TEXT,details TEXT);
    """
    )
    return db


def article(rows, now):
    day = now.date().isoformat()
    count = len(rows)
    title = (
        headlines.choose(rows.values(), now)
        if count
        else f"比赛狗｜本地核验记录 · {day}"
    )
    digest = (
        f"本期介绍 {count} 场新收录赛事，完整赛程见进行中赛事表。"
        if count
        else "本期暂无新收录赛事，进行中赛事表已更新。"
    )
    if count:
        lead = f"以下 {count} 场比赛在昨天或今天首次通过比赛狗核验，时间均为北京时间。"
    else:
        lead = "本轮核验后，近两日暂无可首次介绍的新增赛事。"
    body = [f'<section data-format="new-competitions"><p>{lead}</p>']
    if count:
        body.append("<h2>近两日新收录</h2>")
    labels = {"registration": "报名截止", "submission": "作品截止", "final": "赛程节点"}
    for i, row in enumerate(rows.values(), 1):
        when = (
            datetime.fromisoformat(row["next_at"])
            .astimezone(CN)
            .strftime("%m 月 %d 日 %H:%M")
        )
        body.append(
            f'<section><h3>{i:02d}　{ESC(row["name"])}</h3>'
            f'<p>{ESC(row["task"])}</p><p>{ESC(row["audience"])} · {ESC(row["venue"])}</p>'
        )
        if row["award"]:
            body.append("<p>奖励　" + ESC(row["award"]) + "</p>")
        body.append(f'<p>{labels[row["next_kind"]]}　{when}</p></section>')
    body.append(
        f'<p>点击文末「阅读原文」查看<a href="{board.PUBLIC_URL}">全部进行中的比赛</a>，可按截止时间和参赛状态筛选。</p>'
    )
    return {
        "title": title,
        "author": "比赛狗",
        "digest": digest,
        "content": "".join(body) + "</section>",
        "content_source_url": board.PUBLIC_URL,
    }


def update_catalogue(db, events, now):
    if not events:
        raise RuntimeError("本轮没有核验成功的赛事，保留上次赛事表，暂缓生成日报")
    with db:
        first = not db.execute(
            "SELECT 1 FROM settings WHERE key='news_initialized'"
        ).fetchone()
        if first:
            for data, seen in db.execute(
                "SELECT data,first_seen FROM events ORDER BY first_seen"
            ):
                board.remember(db, Event(**json.loads(data)), seen, baseline=True)
        # A new installation's first inventory establishes the baseline.
        baseline = (
            first and not db.execute("SELECT 1 FROM news_seen LIMIT 1").fetchone()
        )
        for e in events:
            board.remember(db, e, now.date().isoformat(), baseline=baseline)
        if first:
            db.execute(
                "INSERT INTO settings VALUES('news_initialized',?)", (now.isoformat(),)
            )
        rows = board.active_rows(db, events, now)
    public = {
        key: r
        for key, r in rows.items()
        if r["status"] in ("可报名", "可投稿")
        and r["award"].strip()
        and not re.search(r"暂无|待定|无奖|未公布|未确认", r["award"])
    }
    if public or not (STATE / "catalogue.json").exists():
        board.save_snapshot(STATE / "catalogue.json", public, now)
    else:
        print("没有确认开放且设奖的赛事，保留上次快照", file=sys.stderr)
    return rows


def save_preview(day, draft):
    folder = STATE / "issues" / day
    folder.mkdir(parents=True, exist_ok=True)
    page = (
        '<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        + "<title>"
        + ESC(draft["title"])
        + "</title><style>body{font:16px/1.7 system-ui,sans-serif;max-width:640px;margin:auto;padding:22px;overflow-wrap:anywhere}h1{font-size:25px}</style>"
        + "<main><h1>"
        + ESC(draft["title"])
        + "</h1>"
        + draft["content"]
        + "</main></html>"
    )
    path = folder / "index.html"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(page, encoding="utf-8")
    tmp.replace(path)
    return path


def scan(db, now):
    day = now.date().isoformat()
    tracked = [
        r[0]
        for r in db.execute(
            "SELECT url FROM events WHERE checked>=? UNION SELECT url FROM source_checks WHERE checked>=?",
            ((now.date() - timedelta(days=30)).isoformat(),) * 2,
        )
    ]
    provenance = {}
    events, held, warnings = collect(now, tracked, provenance)
    good = {e.url for e in events}
    listed = {e.url for e in events if e.listing_only}
    counts = Counter()
    with db:
        for url, entries in provenance.items():
            for channel, lead in entries.items():
                if lead.upstream_record is not None:
                    db.execute(
                        "INSERT OR REPLACE INTO index_evidence VALUES(?,?,?,?)",
                        (
                            lead.reference,
                            url,
                            lead.upstream_updated,
                            json.dumps(lead.upstream_record, ensure_ascii=False),
                        ),
                    )
                counts[channel] += 1
                db.execute(
                    "INSERT OR REPLACE INTO discovery VALUES (?,?,?,?,?,?,?,?)",
                    (
                        url,
                        channel,
                        lead.reference,
                        lead.name,
                        lead.kind,
                        lead.deadline,
                        now.isoformat(),
                        (
                            "platform"
                            if url in listed
                            else "verified" if url in good else "review"
                        ),
                    ),
                )
        for url, (name, reason) in held.items():
            db.execute(
                "INSERT OR REPLACE INTO review VALUES(?,?,?,?)",
                (url, name, reason, day),
            )
        db.executemany(
            "INSERT OR REPLACE INTO source_checks VALUES(?,?,?)",
            [
                (e.url, now.isoformat(), json.dumps(e.data(), ensure_ascii=False))
                for e in events
            ],
        )
        db.executemany(
            "DELETE FROM source_checks WHERE url=?", [(url,) for url in held]
        )
        db.executemany("DELETE FROM review WHERE url=?", [(url,) for url in good])
        db.execute(
            "INSERT INTO runs(at,details) VALUES(?,?)",
            (
                now.isoformat(),
                json.dumps(
                    {
                        "verified": len(events) - len(listed),
                        "platform": len(listed),
                        "review": len(held),
                        "sources": counts,
                        "warnings": warnings,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
    print(
        f"主办方核验通过 {len(events)-len(listed)} 条，平台开放 {len(listed)} 条，待核实 {len(held)} 条。",
        flush=True,
    )
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True), flush=True)
    for message in warnings:
        print(message, flush=True)
    return events


def collect_for_issue(db, now):
    """Reuse a completed Beijing-day scan on rendering, upload or boot retries."""
    day = now.date().isoformat()
    previous = db.execute(
        "SELECT at,details FROM runs WHERE at>=? AND at<? ORDER BY id DESC LIMIT 1",
        (day, (now.date() + timedelta(days=1)).isoformat()),
    ).fetchone()
    if not previous:
        return scan(db, now)
    at, details = previous
    data = json.loads(details)
    events = [
        Event(**json.loads(v[0]))
        for v in db.execute("SELECT data FROM source_checks WHERE checked=?", (at,))
    ]
    if not events or len(events) != data["verified"] + data.get("platform", 0):
        raise RuntimeError("当日采集记录为空或不完整，未重新抓取、未群发")
    print("复用当日来源核验结果", at)
    return events


def run(day, submit, scan_only=False, *, defer_draft=False, synced=False):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        (STATE / "daily.lock").open("a") as lock,
        closing(database(STATE / "ledger.sqlite")) as db,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = datetime.now(CN)
        if scan_only:
            if day != now.date().isoformat() or submit:
                raise RuntimeError("线索刷新仅用于当天，不能同时投递")
            events = scan(db, now)
            if events:
                update_catalogue(db, events, now)
                board.sync(STATE / "catalogue.json")
            return
        row = db.execute(
            "SELECT article,status,media FROM issues WHERE day=?", (day,)
        ).fetchone()
        if not row and day != now.date().isoformat():
            raise RuntimeError("该日没有已核验的历史快照，不能用今天的规则回填")
        if submit and day != now.date().isoformat():
            raise RuntimeError("只允许向草稿箱写入北京时间当天的日报")
        generated = db.execute(
            "SELECT 1 FROM news_issues WHERE day=?", (day,)
        ).fetchone()
        replace_legacy = (
            row
            and not generated
            and row[1] == "ready"
            and row[2] is None
            and day == now.date().isoformat()
        )
        if row and not replace_legacy:
            draft = json.loads(row[0])
        else:
            events = collect_for_issue(db, now)
            rows = update_catalogue(db, events, now)
            from bulletin import pick

            previous = db.execute(
                "SELECT spec FROM brief_inputs WHERE day=?",
                ((now.date() - timedelta(days=1)).isoformat(),),
            ).fetchone()
            previous_new = (
                [
                    r["entry"]
                    for r in json.loads(previous[0])["rows"]
                    if r.get("section", "new") == "new"
                ]
                if previous
                else []
            )
            last_seen = dict(
                db.execute(
                    "SELECT url, MAX(day) FROM mentions WHERE day<? GROUP BY url",
                    (day,),
                )
            )
            cutoff = (
                max(now, now.replace(hour=8, minute=30, second=0, microsecond=0))
                if submit
                else now
            )
            selected = pick(
                rows, board.new_items(db, rows, now), cutoff, previous_new, last_seen
            )
            if not selected and submit:
                board.sync(STATE / "catalogue.json")
                print("无符合条件的赛事，已跳过空稿", day)
                return
            from bulletin import cards, arrange

            recent_titles = [
                json.loads(a).get("title", "")
                for (a,) in db.execute(
                    "SELECT article FROM issues WHERE day<? ORDER BY day DESC LIMIT 7",
                    (day,),
                )
            ]
            edition = {"recent_titles": recent_titles}
            draft = (
                cards(selected, now, edition=edition)
                if selected
                else article(selected, now)
            )
            with db:
                for e in events:
                    db.execute(
                        """INSERT INTO events VALUES(?,?,?,?) ON CONFLICT(url) DO UPDATE SET
                               checked=excluded.checked,data=excluded.data""",
                        (e.url, day, day, json.dumps(e.data(), ensure_ascii=False)),
                    )
                if replace_legacy:
                    db.execute(
                        "UPDATE issues SET article=? WHERE day=?",
                        (json.dumps(draft, ensure_ascii=False), day),
                    )
                else:
                    db.execute(
                        "INSERT INTO issues VALUES(?,?,'ready',NULL)",
                        (day, json.dumps(draft, ensure_ascii=False)),
                    )
                if selected:
                    db.execute(
                        "INSERT OR IGNORE INTO settings VALUES(?,?)",
                        ("mobile:" + day, "v1"),
                    )
                image_urls = {e.url: e.image_url for e in events}
                illustrated.freeze(
                    db,
                    day,
                    [
                        dict(r, image_url=image_urls.get(r["entry"], ""))
                        for r in (
                            arrange(selected, now, edition)[1] if selected else []
                        )
                    ],
                    edition=edition,
                )
                db.execute("INSERT INTO news_issues VALUES(?)", (day,))
                db.executemany(
                    "UPDATE news_seen SET issue_day=? WHERE identity=?",
                    [
                        (day, key)
                        for key, r in selected.items()
                        if r["section"] == "new"
                    ],
                )
                db.executemany(
                    "INSERT OR REPLACE INTO mentions VALUES(?,?,?)",
                    [
                        (
                            day,
                            r["entry"],
                            {
                                "new": "今日新增",
                                "yesterday": "昨日新增比赛",
                                "ongoing": "正在进行",
                                "overseas": "海外线上",
                            }[r["section"]],
                        )
                        for r in selected.values()
                    ],
                )
        # Never replace a previous-format draft already submitted to WeChat.
        status, media = db.execute(
            "SELECT status,media FROM issues WHERE day=?", (day,)
        ).fetchone()
        has_inputs = db.execute(
            "SELECT 1 FROM brief_inputs WHERE day=?", (day,)
        ).fetchone()
        if not db.execute(
            "SELECT 1 FROM settings WHERE key=?", ("mobile:" + day,)
        ).fetchone() and (
            has_inputs
            or (
                status == "ready"
                and media is None
                and db.execute(
                    "SELECT 1 FROM news_issues WHERE day=?", (day,)
                ).fetchone()
            )
        ):
            draft = illustrated.format_issue(db, day, draft, STATE)
            with db:
                db.execute(
                    "UPDATE issues SET article=? WHERE day=?",
                    (json.dumps(draft, ensure_ascii=False), day),
                )
        cover_path = STATE / "issues" / day / "cover.jpg"
        if has_inputs and "entries/" in draft["content"]:
            from bulletin import prepare

            frozen = db.execute(
                "SELECT spec FROM brief_inputs WHERE day=?", (day,)
            ).fetchone()[0]
            spec_data = json.loads(frozen)
            prepare(spec_data["rows"], STATE / "issues" / day)
            if not media and status == "ready" and not cover_path.exists():
                covers.render(spec_data, draft["title"], cover_path.parent)
        print("预览", save_preview(day, draft), flush=True)
        if (
            submit
            and not synced
            and (STATE / "catalogue.json").exists()
            and day == now.date().isoformat()
        ):
            try:
                board.sync(STATE / "catalogue.json")
            except RuntimeError as error:
                if os.getenv("BISAIGOU_MASS") == "enabled":
                    raise
                print(f"总表同步失败，请核查：{error}", file=sys.stderr)
        if defer_draft:
            print("当日选题和备用封面已就绪，稍后再上传草稿", day)
            return
        if submit:
            spec = db.execute(
                "SELECT spec FROM brief_inputs WHERE day=?", (day,)
            ).fetchone()
            if spec and not json.loads(spec[0])["rows"]:
                print("无符合条件的赛事，已跳过空稿", day)
                return
            print(
                "封面来源",
                (
                    "当日 GPT 插画"
                    if (cover_path.parent / "fallback.jpg").is_file()
                    else "本地素材"
                ),
            )
            deliver(
                db,
                day,
                draft,
                cover_path,
                asset_root=STATE / "issues" / day,
                weekly_state=(
                    STATE if os.getenv("BISAIGOU_FUNDS") == "enabled" else None
                ),
            )
            print("微信草稿已核验", day)


if __name__ == "__main__":
    from home_network import configure

    configure()
    parser = argparse.ArgumentParser(description="比赛狗日报")
    parser.add_argument(
        "--date", type=date.fromisoformat, default=datetime.now(CN).date()
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--scan-only",
        action="store_true",
        help="刷新来源、核验记录和待审线索，保留当天期稿",
    )
    mode.add_argument("--draft", action="store_true", help="写入并核验当天的微信草稿")
    args = parser.parse_args()
    try:
        run(args.date.isoformat(), args.draft, args.scan_only)
    except MissingWeChatSecret as error:
        print(error, file=sys.stderr)
        sys.exit(78)
    except (WeChatError, RuntimeError) as error:
        sys.exit(str(error))
