"""Deterministic WeChat edition from verified rows. No network or model calls."""

from datetime import datetime, timedelta

from html import escape
import json
from pathlib import Path
import re
import os, subprocess, sys, hashlib, shutil
import board
import opportunities as extra
import covers
import headlines
from sources import CN

INK = "#152e35"
TEAL = "#006e60"
LABELS = {"registration": "报名截止", "submission": "作品截止", "final": "赛程节点"}


def deadline(row):
    dt = datetime.fromisoformat(row["next_at"]).astimezone(CN)
    label = LABELS[row["next_kind"]]
    if (
        row.get("registration")
        and row["registration"] == row.get("submission") == row["next_at"]
    ):
        label = "报名、提交同日截止"
    when = f"{dt.year} 年 {dt.month} 月 {dt.day} 日"
    if not row.get("date_only"):
        when += dt.strftime(" %H:%M")
    return dt, label, when


def clipped(value, limit):
    return value if len(value) <= limit else value[: limit - 1] + "…"


def display_name(r):
    if r.get("title"):
        return r["title"]

    name = re.sub(r"^20\d\d年(?:第[一二三四五六七八九十]+届)?", "", r["name"])
    return re.sub(r"^.*?「激励需求」", "", name)


def reward(r):
    value = r.get("award") or ""
    amounts = re.findall(r"每题 (\d+(?:\.\d+)?) 万元", value)
    if len(amounts) == 2 and "税前" in value and "最优团队" in value:
        return f"单题最高 {max(amounts,key=float)} 万元（税前）"
    if "专属积分" in value and "兑换奖品" in value:
        return "月榜积分可换奖品"
    return clipped(value, 32)


def category(row):
    if row.get("icon") in {"book", "camera", "chart", "chip", "cup"}:
        return row["icon"]
    if row.get("art") == "map":
        return "chart"
    if row.get("art") == "build":
        return "camera"
    if row.get("focus") == "图纸矢量化":
        return "book"
    name = row["name"]
    for pattern, icon in [
        (
            r"计算机|编程|算法|算子|人工智能|黑客松|机器学习|开源|机器人|大模型|\bAI\b|hackathon",
            "chip",
        ),
        ("摄影|影像", "camera"),
        ("翻译|写作|英语|文学|征文", "book"),
        ("营销|商业|创业|金融", "chart"),
    ]:
        if re.search(pattern, name, re.I):
            return icon
    return "cup"


def technical(row):
    return (
        bool(
            {"AI / 大模型", "软件开发", "算法 / 数据", "硬件 / 机器人", "网络安全"}
            & set(row.get("tracks", []))
        )
        or category(row) == "chip"
        or row.get("hackathon", False)
    )


def priority(row):
    return (
        row.get("editor_order", 100),
        not row.get("domestic", False),
        not technical(row),
        not row.get("cash", False),
        deadline(row)[0],
        row["name"],
    )


def artwork(row):
    url = board.safe_url(row.get("official") or row.get("entry"))
    if not url:
        return None
    icon = category(row)
    tag = hashlib.sha256(("mono1:" + icon + url).encode()).hexdigest()[:20]
    return url, icon, f"entries/{tag}.jpg"


def prepare(rows, root):
    # Only functional QR codes are embedded in the article. The single daily
    # cover is set on the WeChat message itself, never duplicated in the body.
    root = Path(root)
    cache = root.parent.parent / "qr-cache" if root.parent.name == "issues" else None
    if cache:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    jobs = []
    for row in rows:
        asset = artwork(row)
        if not asset:
            continue
        target = root / asset[2]
        if target.is_file():
            continue
        reusable = cache / target.name if cache else None
        if reusable and reusable.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(reusable, target)
        else:
            jobs.append(asset)
    if jobs:
        subprocess.run(
            [
                os.getenv("BISAIGOU_RENDER_PYTHON", sys.executable),
                str(Path(__file__).with_name("entry_art.py")),
                str(root),
            ],
            input=json.dumps(jobs),
            text=True,
            check=True,
            timeout=90,
        )
        if cache:
            for _, _, relative in jobs:
                target = cache / Path(relative).name
                tmp = target.with_suffix(".tmp")
                shutil.copyfile(root / relative, tmp)
                tmp.replace(target)


def pick(rows, fresh, now, previous=(), last_seen=None):
    last_seen = last_seen or {}
    review_cutoff = now + timedelta(minutes=15)
    active = {
        k: v
        for k, v in rows.items()
        if not v.get("listing_only")
        and (
            v.get("source") != "Devpost"
            or (
                v.get("overseas")
                and v.get("reviewed_at")
                and timedelta(0)
                <= now - datetime.fromisoformat(v["reviewed_at"])
                <= timedelta(hours=71, minutes=45)
            )
        )
        and (
            extra.kaggle_notice(v, review_cutoff)
            if v.get("source") == extra.KAGGLE
            else v.get("domestic") is not False
        )
        and (
            v.get("source") not in (extra.STARTUP, extra.CAMPUS)
            or extra.recent(v.get("reviewed_at"), review_cutoff)
        )
        and v["status"] in ("可报名", "可投稿")
        and deadline(v)[0] > now
        and re.search(r"奖|积分|元|金牌|银牌|铜牌|USD|[$¥€]", v.get("award") or "")
        and not re.search(r"无奖|暂无|待定|未公布|未确认", v["award"])
    }
    if not any(v.get("source") != extra.KAGGLE for v in active.values()):
        return {}
    # A previous issue_day suppresses a second full write-up, not the recap.
    today = now.astimezone(CN).date()
    yesterday = (today - timedelta(days=1)).isoformat()
    previous_order = {url: n for n, url in enumerate(previous)}
    groups = {"new": [], "yesterday": [], "ongoing": [], "overseas": []}
    for k, r in active.items():
        seen = r.get("first_verified")
        # Once an issue exists, recall its actual new picks. Other still-open
        # entries (including yesterday's carry-overs) belong in the short list.
        if r.get("overseas"):
            kind = "overseas"
        elif seen == yesterday and (
            not previous_order or r.get("entry") in previous_order
        ):
            kind = "yesterday"
        elif k in fresh and (not seen or seen == today.isoformat()):
            kind = "new"
        else:
            kind = "ongoing"
        groups[kind].append((k, r))
    result = {}
    # Keep the single mobile issue short. Reserve space for international picks.
    # Rotate one separately labelled Kaggle notice within the overseas cap.
    notices = sorted(
        ((k, r) for k, r in groups["overseas"] if r.get("source") == extra.KAGGLE),
        key=lambda x: (last_seen.get(x[1]["entry"], ""), x[1]["next_at"]),
    )[:1]
    groups["overseas"] = [
        (k, r) for k, r in groups["overseas"] if r.get("source") != extra.KAGGLE
    ]
    global_slots = min(3, len(groups["overseas"]) + len(notices))
    for kind, limit in [("new", 6), ("yesterday", 6), ("ongoing", 8), ("overseas", 3)]:
        if kind == "overseas":
            limit -= len(notices)
        if kind != "overseas":
            limit = min(limit, 12 - global_slots - len(result))
        group = groups[kind]

        def rank(item):
            row = item[1]
            url = row.get("entry")
            if kind == "yesterday":
                return previous_order.get(url, 999), priority(row)
            if kind == "new":
                return (row.get("source") != extra.CAMPUS, priority(row))
            return (
                not row.get("cash", False),
                not technical(row),
                deadline(row)[0] > now + timedelta(days=3),
                last_seen.get(url, ""),
                priority(row),
            )

        group.sort(key=rank)
        for k, r in group[:limit]:
            result[k] = dict(r, section=kind)
    for k, r in notices:
        result[k] = dict(r, section="overseas")
    return result


def one_sentence(row):
    """Use the organizer description; never generate a new claim."""
    task = row.get("editor_intro") or row.get("task") or ""
    sentence = re.split(r"[。！？\n]", task.strip())[0].strip(" ，；")
    if sentence.startswith(row["name"] + " · "):
        sentence = sentence.split(" · ", 1)[1]
    if len(sentence) > 46:
        head = sentence[:46]
        boundary = max(head.rfind(k) for k in ("，", "；", "、"))
        sentence = head[:boundary] if boundary >= 20 else head.rstrip() + "…"
    return sentence + (
        "。" if sentence and not sentence.endswith(("…", "!", "?", ".")) else ""
    )


def reward_line(row):
    """One consistent benefit line; keep non-cash rewards explicitly labeled."""
    full = (row.get("award") or "").strip()
    value = (row.get("editor_prize") or row.get("prize") or full).strip()
    if not value:
        return ""
    if "非现金" in full and "非现金" not in value:
        value += "（非现金）"
    if "月度仿真榜前六名" in full and "真机任务优胜奖" in full:
        value = "月度仿真榜前 6 名获奖，另设真机任务奖"
    return f'<p style="margin:7px 0 5px;font-size:16px;line-height:1.42;font-weight:700;color:#b52b20"><strong>{escape(value)}</strong></p>'


def card(row, web=False):
    dt, label, _ = deadline(row)
    label = {"registration": "报名", "submission": "投稿", "final": "赛程"}[
        row["next_kind"]
    ]
    if row.get("registration") and row["registration"] == row.get("submission"):
        label = "报名及提交"
    when = dt.strftime("%m/%d")
    if not row.get("date_only"):
        when += dt.strftime(" %H:%M")
    else:
        when += "（时刻未公布）"
    who = row.get("audience", "")
    if "NVIDIA GPU" in who and "昇腾 A5" in who:
        who = "1–3 人 · 需 NVIDIA GPU 或昇腾 A5"
    elif "先报名再组队" in who:
        who = who.split("，先报名")[0]
    elif "面向公众，限" in who:
        who = who.replace("面向公众，限", "公众 · 限")
    venue = row.get("venue", "")
    cost = re.search(r"费用 ([\d.]+ 元/人)|前 \d+ 张免费", venue)
    if cost:
        who += " · " + ("费用 " + cost[1] if cost[1] else cost[0])
    who = row.get("editor_who", who)
    label = row.get("editor_label", label)
    when = row.get("editor_time", when)
    fresh = row.get("section", "new") == "new" or row.get("featured")
    name_size = 21 if fresh else 18
    text = f'<p style="margin:0;text-align:left;font-size:{name_size}px;line-height:1.32;font-weight:750;letter-spacing:-0.3px;color:#182129"><strong>{escape(display_name(row))}</strong></p>'
    byline = row.get("short_host") or row.get("organizer", "")
    if fresh and byline:
        text += f'<p style="font-size:12px;font-weight:400;line-height:1.5;margin:4px 0 0;color:#626c74">{escape(row.get("host_label","主办"))} · {escape(byline)}</p>'
    intro = one_sentence(row)
    if intro:
        text += f'<p style="margin:6px 0 0;font-size:14px;line-height:1.58;color:#39434d">{escape(intro)}</p>'
    if (
        fresh
        and "每队独享" in (row.get("stage") or "")
        and "显存" in row["stage"]
        and "显存" not in intro
    ):
        text += f'<p style="font-size:13px;line-height:1.5;color:#425958;margin:4px 0">{escape(row["stage"])}</p>'
    text += reward_line(row)
    if (
        fresh
        or row.get("overseas")
        or row.get("source") in (extra.STARTUP, extra.CAMPUS)
    ) and who:
        text += f'<p style="margin:0 0 4px;font-size:13px;line-height:1.5;color:#626c74">{escape(clipped(who,54))}</p>'
    elif cost:
        fee = "费用 " + cost[1] if cost[1] else cost[0]
        text += f'<p style="margin:0;font-size:13px;line-height:1.5;color:#626c74">{escape(fee)}</p>'
    text += f'<p style="margin:3px 0 0;font-size:13px;line-height:1.5;color:#626c74">{escape(label)}截止 · {escape(when)}</p>'
    stage = row.get("stage") or ""
    if "赛季提交一般在最后一天中午结束" in stage:
        text += '<p style="margin:4px 0 0;font-size:13px;line-height:1.55;color:#39434d"><strong>赛季提交通常在最后一天中午截止。</strong>须先看完指定课程。</p>'
    return article_row(row, text, web)


def article_row(row, text, web=False):
    """Consistent typography and QR placement across all three sections."""
    art = artwork(row)
    right = ""
    if art:
        url, icon, path = art
        color = TEAL
        caption = (
            f'<a href="{escape(url)}" target="_blank" rel="noopener noreferrer" style="display:inline-block;color:{color};font-size:14px;text-decoration:underline;text-underline-offset:3px"><strong>点击跳转 ↗</strong></a>'
            if web
            else f'<strong style="font-size:13px;color:{color}">长按识别</strong>'
        )
        right = f"""<td style="width:90px;border:0 none!important;text-align:right;vertical-align:top;padding:0"><img src="{path}" alt="{escape(row.get('entry_alt', '赛事入口'))}" style="width:86px;height:86px;display:inline-block;vertical-align:top"/><p style="text-align:center;width:86px;margin:4px 0 0 auto;line-height:1.6">{caption}</p></td>"""
    return f'<section style="padding:16px 0 18px;background:#ffffff;border-bottom:1px solid #e4e8e9;margin:0;text-align:left"><table border="0" cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;table-layout:fixed;border:0 none!important"><tbody style="border:0"><tr style="border:0"><td style="border:0 none!important;padding:0 10px 0 0;text-align:left;vertical-align:top">{text}</td>{right}</tr></tbody></table></section>'


def _layout(rows, now, edition=None):
    """Keep cover choice, rendered sections and verification QR order in sync."""
    edition = edition or {}
    if not rows:
        raise ValueError("没有可展示的赛事")
    items = sorted(rows.values(), key=priority)
    new = [r for r in items if r.get("section", "new") == "new"]
    yesterday = [r for r in items if r.get("section") == "yesterday"]
    ongoing = [r for r in items if r.get("section") == "ongoing"]
    overseas = [r for r in items if r.get("section") == "overseas"]
    overseas.sort(key=lambda r: r.get("source") == extra.KAGGLE)
    title, lead = headlines.select(items, now, edition.get("recent_titles", ()))
    if lead and lead.get("section", "new") != "new":
        return (
            title,
            lead,
            [lead] + [r for r in new + yesterday + ongoing + overseas if r is not lead],
        )
    for section in (new, yesterday, ongoing, overseas):
        if lead in section:
            section.remove(lead)
            section.insert(0, lead)
            break
    return title, lead, new + yesterday + ongoing + overseas


def arrange(rows, now, edition=None):
    title, _, items = _layout(rows, now, edition)
    return title, items


def share_digest(lead, count):
    """Add facts not repeated by the headline. Keep the chat summary short."""
    when = deadline(lead)[0]
    kind = {"registration": "报名", "submission": "投稿", "final": "本阶段"}[
        lead["next_kind"]
    ]
    if not lead.get("date_only") and when.time() == datetime.min.time():
        when -= timedelta(days=1)
        end = f"{when.month} 月 {when.day} 日 24:00 {kind}截止"
    else:
        end = f"{when.month} 月 {when.day} 日{kind}截止"
    if "锁队" in (lead.get("venue") or "") and kind == "报名":
        end = f"{when.month} 月 {when.day} 日锁队"
    audience = lead.get("audience") or ""
    size = re.search(r"(\d+)\s*[-–—~至]\s*(\d+)\s*人", audience)
    if "限" in audience and "在校生" in audience:
        who = "限在校生"
    elif size:
        who = f"{size[1]}–{size[2]} 人组队"
    elif "个人赛" in audience or "单人投稿" in audience or "个人实名参赛" in audience:
        who = "个人参赛"
    elif lead.get("overseas"):
        who = "海外线上赛"
    elif "前 3 张免费" in (lead.get("venue") or ""):
        who = "前 3 张免费"
    else:
        who = ""
    summary = (who + "，" if who else "") + end + "。"
    extra = f"附 {count} 个参赛入口。" if count > 1 else "内附参赛入口。"
    return summary + extra if len(summary + extra) <= 34 else summary


def section_body(
    now,
    sections,
    *,
    web=False,
    intro=None,
    action="报名",
    footer="查看全部进行中的比赛",
    render_card=card,
    dateline="北京时间",
):
    """One white background and the same bottom-left reading link for all editions."""
    bits = [
        f'<section style="font-size:15px;line-height:1.55;color:{INK};overflow-wrap:anywhere"><p style="font-size:13px;color:{TEAL};margin:10px 0 12px"><strong>比赛狗 / {now:%m.%d}</strong>　·　{escape(dateline)}　·　长按识别二维码</p>'
    ]
    if not web:
        bits.append(
            f'<p style="font-size:13px;line-height:1.5;margin:0 0 12px;color:{TEAL}">电脑端请点文末「阅读原文」，按本文顺序{action}。</p>'
        )
    if intro:
        bits.append(
            f'<p style="font-size:15px;line-height:1.65;margin:10px 0">{escape(intro)}</p>'
        )
    for label, group, _ in sections:
        if not group:
            continue
        bits.append(
            f'<section style="padding:0 10px;margin:28px 0 2px;color:{INK};border-left:4px solid {TEAL};font-size:20px;line-height:1.4;font-weight:700"><strong>{escape(label)}</strong></section>'
        )
        bits.extend(render_card(r, web) for r in group)
    bits.append(
        f'<section style="margin:48px 0 0;padding:16px 12px 10px 16px;background:#f5f7f7;border-radius:6px;text-align:left;color:{TEAL}">'
        f'<p style="margin:0 0 6px;font-size:22px;line-height:1.4;font-weight:700;text-align:left"><strong>{escape(footer)}</strong></p>'
        '<p style="margin:0;font-size:17px;line-height:1.5;font-weight:600;text-align:left">'
        '<strong style="display:inline-block;vertical-align:middle;font-size:32px;line-height:1.1;margin-right:8px;font-family:Apple Symbols,Arial Unicode MS,DejaVu Sans,sans-serif">↙</strong>'
        '<strong style="vertical-align:middle">点击左下角「阅读原文」</strong></p></section>'
    )
    bits.append("</section>")
    return "".join(bits)


def cards(rows, now, *, web=False, edition=None):
    edition = edition or {}
    title, lead, items = _layout(rows, now, edition)
    featured = []
    if items[0].get("section", "new") != "new":
        featured = [dict(items[0], featured=True)]
    rest = items[len(featured) :]
    new = [r for r in rest if r.get("section", "new") == "new"]
    yesterday = [r for r in rest if r.get("section") == "yesterday"]
    ongoing = [r for r in rest if r.get("section") == "ongoing"]
    overseas = [r for r in rest if r.get("section") == "overseas"]
    highlight = "今日精选"
    if featured:
        if featured[0].get("overseas"):
            highlight += " · 海外线上"
        if deadline(featured[0])[0] <= now + timedelta(days=7):
            highlight += " · 7 天内截止"
    groups = [
        (highlight, featured, "#ab3f23"),
        ("今日新增", new, "#ab3f23"),
        ("昨日新增比赛", yesterday, "#286095"),
        ("正在进行", ongoing, TEAL),
        ("海外线上", [r for r in overseas if r.get("source") != extra.KAGGLE], TEAL),
        ("Kaggle 赛讯", [r for r in overseas if r.get("source") == extra.KAGGLE], TEAL),
    ]
    sections = []
    for label, group, color in groups:
        if not group:
            continue
        unit = edition.get("unit", "场") if label == "今日新增" else "场"
        count = "" if label == highlight else f"　{len(group)} {unit}"
        sections.append((label + count, group, color))
    bits = section_body(now, sections, web=web, intro=edition.get("lead"))
    return dict(
        title=title,
        author="比赛狗",
        digest=edition.get("digest") or share_digest(lead or items[0], len(items)),
        content=bits,
        **covers.CROP_FIELDS,
        content_source_url=board.issue_url(items),
    )


def preview(spec):
    article = cards(
        dict(enumerate(spec["rows"])),
        datetime.fromisoformat(spec["day"]).replace(tzinfo=CN),
        web=True,
        edition=spec.get("edition"),
    )
    return preview_page(article, spec.get("catalogue_url"))


def preview_page(article, catalogue_url=None):
    title = escape(article["title"])
    base = board.safe_url(catalogue_url)
    source_url = article["content_source_url"]
    if base:
        source_url = base + source_url.removeprefix(board.PUBLIC_URL)
    heading = re.sub(
        r"(\d[\d.,]* +(?:万?美元|万?元)(?:和显卡)?)",
        r'<span style="white-space:nowrap">\1</span>',
        title,
    )
    for word in ("黑客松", "一等奖", "冠军"):
        heading = heading.replace(
            word, f'<span style="white-space:nowrap">{word}</span>'
        )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{margin:0;background:#f3f5f4;color:{INK};font:16px/1.6 system-ui,sans-serif}}main{{max-width:540px;margin:auto;padding:24px 20px;background:white}}h1{{font-size:26px;line-height:1.35;font-weight:750;letter-spacing:-0.4px;margin:0 0 18px;text-wrap:balance}}@media(max-width:430px){{h1{{font-size:23px}}}}a{{color:{TEAL}}}</style>
<main><h1>{heading}</h1>{article['content']}<a href="{escape(source_url)}" style="display:block;text-align:left;margin-top:18px;font-weight:bold">阅读原文</a></main></html>"""


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="从已核验快照离线排版，不投递微信")
    parser.add_argument("snapshot", type=Path)
    path = parser.parse_args().snapshot
    target = path.with_name("index.html")
    spec = json.loads(path.read_text(encoding="utf-8"))
    prepare(spec["rows"], path.parent)
    target.write_text(preview(spec), encoding="utf-8")
    print(target)
