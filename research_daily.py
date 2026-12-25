"""Select, render and verify the two additional articles in one daily message."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from html import escape
import json
import os
from pathlib import Path
import re

import board
import bulletin
import covers
import developer_benefits as perks
import fund_weekly as grants
import research_sources as sources
from sources import CN


def enabled():
    return (
        os.getenv("BISAIGOU_FUNDS") == "enabled"
        and os.getenv("BISAIGOU_RESEARCH") == "enabled"
    )


def stored(db, day):
    raw = db.execute(
        "SELECT features FROM daily_features WHERE day=?", (day,)
    ).fetchone()
    if not raw:
        return []
    bundle = json.loads(raw[0])
    if [v["spec"]["kind"] for v in bundle] not in (
        ["research", "news"],
        ["research"],
        ["news"],
    ):
        raise ValueError("附文顺序无效")
    return bundle


def history(db, day):
    """Only a successful send counts. A preview should never age an opportunity."""
    from broadcast import init

    init(db)
    seen, stories = {}, []
    for prior, raw in db.execute(
        """SELECT f.day,f.features FROM daily_features f JOIN broadcasts b USING(day)
        WHERE f.day<? AND b.status='SEND_SUCCESS' ORDER BY f.day DESC LIMIT 30""",
        (day,),
    ):
        for item in json.loads(raw):
            for row in item["spec"]["rows"]:
                seen.setdefault(row["id"], prior)
                if (
                    row.get("format") == "news"
                    and (date.fromisoformat(day) - date.fromisoformat(prior)).days <= 4
                ):
                    stories.append(row["original"])
    for prior, raw in db.execute(
        """SELECT w.day,w.spec FROM weekly_issues w JOIN broadcasts b USING(day)
        WHERE w.day<? AND b.status='SEND_SUCCESS' ORDER BY w.day DESC LIMIT 4""",
        (day,),
    ):
        for row in json.loads(raw)["rows"]:
            seen[row["id"]] = max(seen.get(row["id"], ""), prior)
    return seen, stories


def select_calls(rows, now, seen):
    # The publisher may only state a calendar day. Leave at least two full days.
    choices = [
        r
        for r in rows
        if date.fromisoformat(r["end"]) >= now.date() + timedelta(days=3)
    ]
    used = set()
    result = []
    for r in sorted(
        choices,
        key=lambda r: (
            seen.get(r["id"], ""),
            r["priority"],
            not r["rank"].startswith("CCF"),
            r["end"],
            r["id"],
        ),
    ):
        if len(result) >= 3:
            break
        if r["journal"] in used or any(o["topic"] == r["topic"] for o in result):
            continue
        # Mix publishers before taking a second IEEE magazine.
        if any(url_group(r) == url_group(o) for o in result) and any(
            url_group(x) not in {url_group(a) for a in result}
            and x["id"] not in seen
            and x["priority"] <= 3
            for x in choices
        ):
            continue
        result.append(r)
        used.add(r["journal"])
    return result


def url_group(r):
    return r["url"].split("/")[2]


def select_grants(rows, now, seen):
    chosen = []

    def rank(r):
        return (
            seen.get(r["id"], ""),
            r["type"] == "world",
            r["editor"].get("rank", 9),
            grants.deadline(r),
            r["id"],
        )

    eligible = sorted((r for r in rows if grants.eligible(r, now)), key=rank)
    # Put an opportunity that admits doctoral students near the top, even if
    # most notices require an earned degree. Exact conditions stay verbatim.
    roles = [
        lambda r: r["type"] != "world" and r["editor"].get("headline"),
        lambda r: "在读博士" in r.get("props", []),
        lambda r: re.search(
            r"青年|博士后|智能|算法|数据|芯片|信息|机器人|光学",
            r["title"] + r["editor"]["task"],
        ),
        lambda r: r["type"] != "world" and "高级职称" not in r["editor"]["audience"],
    ]
    for match in roles + [lambda r: True] * 4:
        for r in eligible:
            if not match(r) or any(
                r["url"] == x["url"] or r["host"] == x["host"] for x in chosen
            ):
                continue
            if r["type"] == "world" and any(x["type"] == "world" for x in chosen):
                continue
            if seen.get(r["id"]) == (
                now.date() - timedelta(days=1)
            ).isoformat() and any(
                not seen.get(x["id"])
                and match(x)
                and not any(x["host"] == v["host"] for v in chosen)
                for x in eligible
            ):
                continue
            chosen.append(r)
            break
        if len(chosen) == 4:
            break
    return chosen


def similar(a, b):
    def normalize(s):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", s.lower())

    x, y = map(normalize, (a, b))
    common = SequenceMatcher(None, x, y, autojunk=False).find_longest_match()
    return (
        x == y
        or (common.size >= 10 and common.size >= 0.5 * min(len(x), len(y)))
        or any(
            k in x and k in y
            for k in [
                "学位授予点合格评估",
                "中国互联网络发展状况统计报告",
                "生成式ai用户",
                "生成式人工智能用户",
                "电子信息产业重点领域标准",
                "数据赋能服务业扩能提质行动",
            ]
        )
    )


def select_news(rows, now, seen, stories):
    candidates = [
        r
        for r in rows
        if r["id"] not in seen
        and timedelta(0) <= now - sources.instant(r) <= timedelta(hours=72)
        and not any(similar(r["original"], s) for s in stories)
        and len(r["headline"]) <= 54
    ]

    def rank(r):
        age = (now - sources.instant(r)).total_seconds() / 3600
        return (
            int(age >= 30) + int(age >= 48),
            r["priority"],
            not r["summary"],
            age,
            r["id"],
        )

    chosen = []
    candidates.sort(key=rank)
    for diverse in (True, False):
        for r in candidates:
            if len(chosen) >= 4:
                break
            if any(
                similar(r["original"], s["original"]) or r["why"] == s["why"]
                for s in chosen
            ):
                continue
            if (
                diverse
                and any(r["topic"] == s["topic"] for s in chosen)
                and any(
                    x["topic"] not in {s["topic"] for s in chosen}
                    and x["reviewed"]
                    and not any(similar(x["original"], t["original"]) for t in chosen)
                    for x in candidates
                )
            ):
                continue
            if sum(s["topic"] == r["topic"] for s in chosen) >= 2:
                continue
            if sum(url_group(s) == url_group(r) for s in chosen) >= 2:
                continue
            chosen.append(r)
    return chosen


def make_spec(kind, day, base, papers=(), funds=(), news=(), benefits=()):
    if not (board.safe_url(base) and base.endswith("/")):
        raise ValueError("本期链接无效")

    def ids(items):
        return ".".join(r["id"] for r in items)

    def card(r, typ):
        is_news = typ == "news"
        return dict(
            r,
            format=typ,
            name=r["headline"] if is_news else r["journal"],
            official=r["url"],
            entry=r["url"],
            icon="chart" if is_news else "book",
            entry_alt="新闻来源" if is_news else "期刊征稿通知",
        )

    if kind == "research":
        rows = [card(r, "paper") for r in papers] + [
            grants._as_card(r, True) for r in funds
        ]
        url = base + "?view=research"
        if papers:
            url += "&papers=" + ids(papers)
        if funds:
            grants.issue_url(funds, base)
            url += "&picks=" + ids(funds)
        parts = []
        if papers:
            target = papers[0]
            end = date.fromisoformat(target["end"])
            subject = target["topic"].replace(" · ", "")
            prefix = target["journal"] if len(target["journal"]) <= 14 else subject
            if target["journal"] == "IEEE Network" and "无线边缘推理" in subject:
                prefix = "大模型边缘推理"
            parts.append(
                f"{prefix}专题征稿"
                if funds
                else f"{prefix}专题 {end.month} 月 {end.day} 日截稿"
            )
        if funds:
            n = len(funds)
            if any("在读博士" in r.get("props", []) for r in funds):
                parts.append(
                    f"{n} 项基金，博士生能申哪项？"
                    if n > 1
                    else "这项基金接受符合条件的在读博士"
                )
            else:
                parts.append(f"{n} 项开放基金接受申报")
        title = "！".join(parts)
        if len(title) > 52:
            title = (
                f"科研日报｜{len(papers)} 个征稿专题，{len(funds)} 项开放基金"
                if papers and funds
                else parts[-1]
            )
        topics = [x["topic"].split(" · ")[-1] for x in papers]
        digest = "、".join(topics) + "方向征稿。" if topics else "开放课题申请指南。"
        if funds:
            digest += "附资助额、资格和截止日。"
        theme = (
            "academic" if any("耐火材料" in x["title"] for x in funds) else "scholar"
        )
    elif kind == "news":
        rows = [card(r, "news") for r in news]
        if benefits:
            rows.extend(dict(r, format="benefit", name=r["title"], official=r["url"],
                             entry=r["url"], icon="chip", entry_alt="官方福利规则")
                        for r in benefits)
        title = "科教早报｜" + news[0]["headline"]
        digest = (
            "、".join(dict.fromkeys(r["topic"] for r in news))
            + f"。附 {len(news)} 条消息出处。"
        )
        url = base + "?view=news&ids=" + ids(news)
        if benefits:
            url += "&benefits=" + ids(benefits)
            extra = f" 附 {len(benefits)} 项开发者福利。"
            if len(digest + extra) <= 100:
                digest += extra
        theme = "news"
    else:
        raise ValueError("未知栏目")
    if (
        not 1 <= len(rows) <= 7
        or len(title) > 64
        or not title
        or len(digest) > 100
        or len(url.encode()) > 512
        or len(set(r["official"] for r in rows)) != len(rows)
    ):
        raise ValueError("稿件或链接异常")
    spec = dict(
        kind=kind,
        day=day,
        title=title,
        digest=digest,
        url=url,
        rows=rows,
        plan={"day": day, "theme": theme},
        papers=list(papers),
        funds=list(funds),
        news=list(news),
    )
    if benefits:
        spec["benefits"] = list(benefits)
    return spec


def select(data, now, base, seen=None, stories=()):
    day = now.date().isoformat()
    if data["updated"] != day:
        raise ValueError("基金快照过期")
    seen = seen or {}
    section = data.get("research") or {}
    if section:
        sources.public_snapshot(section, now.date())
        if (
            not timedelta(0)
            <= now - datetime.fromisoformat(section["checked_at"])
            <= timedelta(hours=4)
        ):
            raise ValueError("学术快照过期")
    cutoff = max(now, now.replace(hour=8, minute=45, second=0, microsecond=0))
    papers = select_calls(section.get("papers", []), cutoff, seen)
    funds = select_grants(data["rows"], cutoff, seen)
    news = select_news(section.get("news", []), cutoff, seen, stories)
    result = []
    if papers or funds:
        result.append(make_spec("research", day, base, papers, funds))
    if news:
        benefit_rows = perks.select(section.get("benefits", []), cutoff, seen)
        result.append(make_spec("news", day, base, news=news, benefits=benefit_rows))
    return result


def card(row, web=False):
    if "format" not in row:
        return bulletin.card(row, web)

    def para(text, size=14, color="#39434d", bold=False, gap=5):
        text = escape(text)
        return (
            f'<p style="text-align:left;font-size:{size}px;color:{color};margin:{gap}px 0 0;line-height:1.52;overflow-wrap:anywhere">'
            + (f"<strong>{text}</strong>" if bold else text)
            + "</p>"
            if text
            else ""
        )

    lines = []
    if row["format"] == "paper":
        lines.append(para(row["journal"], 19, "#182129", True, 0))
        lines.append(para(row["topic"], 15, bulletin.TEAL, True, 3))
        lines.append(para(row["scope"]))
        rank = row["rank"]
        if rank.startswith("JCR"):
            rank = f"{row['year']} {rank}"
        lines.append(para(rank, 14, "#233136", True))
        if row["cas"]:
            lines.append(
                para("2025 中科院大类 · " + row["cas"], 13, "#626c74", False, 2)
            )
        lines.append(para(row["fee"], 13, "#626c74"))
        lines.append(
            para("截稿 · " + row["end"].replace("-", "/"), 15, "#b52b20", True)
        )
    elif row["format"] == "benefit":
        lines.append(para(row["title"], 18, "#182129", True, 0))
        lines.append(para(row["category"], 12, "#626c74"))
        lines.append(para(row["amount"], 15, bulletin.TEAL, True))
        lines.append(para("资格 · " + row["eligibility"]))
        lines.append(para("适用范围 · " + row["region"]))
        lines.append(para("领取 · " + row["claim"]))
        lines.append(para("有效期 · " + row["validity"]))
        lines.append(para("费用风险 · " + row["risk"], 13, "#b52b20"))
        lines.append(para("官方核验 · " + row["checked"], 12, "#626c74"))
    else:
        lines.append(para(row["headline"], 18, "#182129", True, 0))
        lines.append(
            para(
                row["source"] + " · " + row["published"][5:10].replace("-", "/"),
                12,
                "#626c74",
            )
        )
        if row["summary"]:
            fact = (
                row["summary"]
                if row["reviewed"]
                else "原文摘句「" + row["summary"] + "」"
            )
            lines.append(para(fact, 15))
        lines.append(para(row["why"], 14, bulletin.TEAL, False, 8))
    return bulletin.article_row(row, "".join(lines), web)


def article(spec, *, web=False):
    rows = spec["rows"]
    if spec["kind"] == "research":
        calls = rows[: len(spec["papers"])]
        funds = rows[len(calls) :]
        sections = [
            (f"期刊征稿　{len(calls)} 个专题", calls, None),
            (f"开放基金　{len(funds)} 项", funds, None),
        ]
        action = "查看原文" if calls and funds else "查看官方入口"
        footer = "查看投稿与申报入口" if calls and funds else "查看全部官方入口"
        intro = "截稿日按期刊公告，时区以投稿系统为准。" if calls else ""
        dateline = "科研日报"
    else:
        news = rows[:len(spec["news"])]
        benefits = rows[len(news):]
        sections = [(f"科教动态　{len(news)} 条", news, None)]
        if benefits:
            sections.append((f"开发者福利　{len(benefits)} 项", benefits, None))
        action = "查阅来源"
        footer = "查看本期新闻原文与福利" if benefits else "查看本期新闻原文"
        intro = None
        dateline = "科教早报"
    now = datetime.fromisoformat(spec["day"]).replace(tzinfo=CN)
    body = bulletin.section_body(
        now,
        sections,
        web=web,
        intro=intro,
        action=action,
        footer=footer,
        render_card=card,
        dateline=dateline,
    )
    return dict(
        author="比赛狗",
        title=spec["title"],
        digest=spec["digest"],
        content=body,
        content_source_url=spec["url"],
        **covers.CROP_FIELDS,
    )


def render(spec, folder, *, artwork=None):
    folder.mkdir(parents=True, exist_ok=True)
    bulletin.prepare(spec["rows"], folder)
    plan = spec["plan"]
    if artwork is None:
        assets = Path(
            os.getenv("BISAIGOU_ART_DIR") or Path.home() / ".local/share/bisaigou-brand"
        )
        if not (assets / (plan["theme"] + ".png")).is_file():
            plan = dict(plan, theme="optics" if spec["kind"] == "news" else "research")
    covers.draw(plan, folder / "cover.jpg", artwork=artwork)
    payload = article(spec)
    for name, doc in [
        ("index.html", article(spec, web=True)),
        ("wechat.html", payload),
    ]:
        (folder / name).write_text(bulletin.preview_page(doc))
    (folder / "snapshot.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2)
    )
    return payload


def propose(db, day, state, wx):
    import wechat

    now = datetime.now(CN)
    if not enabled() or day != str(now.date()):
        raise ValueError("每日附文未启用或日期不符")
    try:
        data, live = grants.latest_data(state, day, now)
    except (OSError, KeyError, ValueError, TypeError, wechat.WeChatError) as exc:
        # Let the existing service retry a temporary outage before freezing a
        # competitions-only draft. Never take yesterday's notices as today's.
        if now.hour == 8 and now.minute < 30:
            raise wechat.WeChatError("等待当日科研站核验，暂不上传草稿") from exc
        print("科研站暂不可用，本期只发已核验赛事", type(exc).__name__, flush=True)
        return []
    specs = select(data, now, live, *history(db, day))
    bundle = []
    for spec in specs:
        folder = state / "research" / "issues" / day / spec["kind"]
        omitted = False
        try:
            payload = render(spec, folder)
            hosted = wechat.with_body_images(db, wx, payload, folder)
        except Exception:
            if not spec.get("benefits"):
                raise
            # Before the first bundle is frozen, a failed optional QR/material
            # may be removed; the original scientific news must still be ready.
            spec = make_spec("news", day, live, news=spec["news"])
            omitted = True
            payload = render(spec, folder)
            hosted = wechat.with_body_images(db, wx, payload, folder)
        cover = wechat.cover_id(db, wx, folder / "cover.jpg", upload=True)
        if not cover:
            raise ValueError("附文封面未确认")
        entry = {"spec": spec, "payload": dict(hosted, thumb_media_id=cover)}
        if omitted:
            entry["benefits_omitted"] = True
            print("福利素材预检未通过，本期保留原科教动态", flush=True)
        bundle.append(entry)
        print("当日附文备妥", spec["title"], len(spec["rows"]), "个来源", flush=True)
    if len(bundle) != 2:
        print("当日附文按核验结果收录", len(bundle), "篇", flush=True)
    return bundle


def validate(db, day, state, wx, bundle, now):
    """Rebuild using verified current data and successful prior issues, not the draft."""
    import wechat

    if (
        not enabled()
        or str(now.date()) != day
        or not bundle
        or bundle != stored(db, day)
    ):
        raise ValueError("每日附文记录异常")
    data, live = grants.latest_data(state, day, now)
    expected = select(data, now, live, *history(db, day))
    # Honor only the pre-freeze omission recorded in the exact stored bundle.
    # No post-freeze fallback: all other drift still stops sending.
    if len(expected) == len(bundle):
        for i, entry in enumerate(bundle):
            if entry.get("benefits_omitted") is True and expected[i]["kind"] == "news":
                expected[i] = make_spec("news", day, live, news=expected[i]["news"])
    if expected != [x["spec"] for x in bundle]:
        raise ValueError("本期征稿、基金或新闻与最新核验结果不符")
    for entry in bundle:
        spec = entry["spec"]
        folder = state / "research" / "issues" / day / spec["kind"]
        if json.loads((folder / "snapshot.json").read_text()) != spec:
            raise ValueError("本期稿件快照不符")
        cover = wechat.cover_id(db, wx, folder / "cover.jpg", upload=False)
        payload = wechat.with_body_images(db, wx, article(spec), folder, read_only=True)
        if not cover or dict(payload, thumb_media_id=cover) != entry["payload"]:
            raise ValueError("附文原稿或封面有变动")
