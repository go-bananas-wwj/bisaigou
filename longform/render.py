# /// script
# requires-python = ">=3.10"
# dependencies = ["beautifulsoup4==4.13.4", "pillow==11.3.0", "playwright==1.55.0", "qrcode==8.2", "zxing-cpp==2.3.0"]
# ///
"""Render a reviewed issue or a daily.py HTML snapshot to offline image proofs."""
import argparse
import base64
import hashlib
from datetime import date, datetime
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
import re
from shutil import which
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright
import qrcode
import zxingcpp

HERE = Path(__file__).resolve().parent
WIDTH = 360
SCALE = 3


def daily_issue(path):
    doc = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    main = doc.select_one("main")
    if not main or not main.h1:
        raise ValueError("需要 daily.py 生成的本地 HTML 快照")
    title = main.h1.get_text(strip=True)
    day = re.search(r"\d{4}-\d{2}-\d{2}", title)
    if not day:
        raise ValueError("日报标题缺少日期")
    content = main.find("section", recursive=False)
    issue = dict(
        layout="brief",
        date=day[0],
        title=title.split("｜")[0],
        edition="赛事日报",
        deck="",
        intro=[p.get_text(strip=True) for p in content.find_all("p", recursive=False)],
        events=[],
        outro="",
    )
    group = ""
    for node in content.find_all(["h2", "section"], recursive=False):
        if node.name == "h2":
            group = node.get_text(strip=True)
            continue
        body, facts, links = [], [], []
        for p in node.select("p"):
            text = p.get_text(strip=True)
            label, sep, val = text.partition("　")
            if sep and val.startswith("https://"):
                links.append([label, val])
            elif sep:
                facts.append([label, val])
            else:
                body.append(text)
        if content.get("data-format") == "new-competitions" and not links:
            catalogue = content.select_one("a[href]")
            if catalogue:
                links.append(["全部进行中的比赛", catalogue["href"]])
        state = (
            "waiting" if "结果" in group else "active" if "进行" in group else "open"
        )
        issue["events"].append(
            dict(
                section=group,
                state=state,
                name=node.h3.get_text(strip=True),
                body=body,
                facts=facts,
                links=links,
            )
        )
    return issue


def data_uri(content, mime="image/png"):
    return "data:" + mime + ";base64," + base64.b64encode(content).decode("ascii")


def paragraphs(lines):
    return "".join("<p>" + escape(line) + "</p>" for line in lines)


def qr_url(url):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        raise ValueError(f"需要公开 HTTPS 入口：{url}")
    code = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=6, border=4
    )
    code.add_data(url)
    code.make(fit=True)
    buf = BytesIO()
    code.make_image().save(buf, format="PNG")
    return data_uri(buf.getvalue())


def qr_links(links):
    if not links:
        raise ValueError("每场赛事须提供至少一个官方入口")
    blocks = []
    for label, url in links:
        blocks.append(
            f'<div class="link" data-url="{escape(url,quote=True)}"><img src="{qr_url(url)}" alt=""><span>{escape(label)}</span></div>'
        )
    return (
        '<div class="links">'
        + "".join(blocks)
        + '</div><p class="help">长按识别二维码，打开官方页面</p>'
    )


def brief_html(issue):
    """A continuous document; each event and its source image stay together."""
    title = escape(issue["title"]).replace("\n", "<br>")
    day = date.fromisoformat(issue["date"])
    if not title or not issue["events"]:
        raise ValueError("缺少刊头或赛事")
    first = (
        f'<header class="mast"><strong>比赛狗 · {escape(issue["edition"])}</strong>'
        f"<time>{day:%Y.%m.%d}</time></header><h1>{title}</h1>"
        f'<div class="lead">{paragraphs(issue["intro"])}</div>'
    )
    pages = []
    for event in issue["events"]:
        node = ""
        if event.get("at"):
            if event.get("local_date"):
                when = date.fromisoformat(event["at"]).strftime("%m 月 %d 日")
                zone = "主办方当地日期"
            else:
                dt = datetime.fromisoformat(event["at"])
                if dt.utcoffset() is None:
                    raise ValueError("截止时刻须带时区")
                when = dt.astimezone(ZoneInfo("Asia/Shanghai")).strftime(
                    "%m 月 %d 日 %H:%M"
                )
                zone = "北京时间"
            node = f'<div class="node"><strong>{when}</strong><span>{escape(event["action"])} · {zone}</span></div>'
        figure = ""
        if event.get("figure"):
            fig = event["figure"]
            file = (HERE / "assets" / fig["file"]).resolve()
            if not file.is_relative_to((HERE / "assets").resolve()) or not fig[
                "page"
            ].startswith("https://"):
                raise ValueError("配图须来自本地素材目录，并标注公开来源")
            with Image.open(file) as im:
                media = data_uri(file.read_bytes(), Image.MIME[im.format])
            caption = escape(fig["caption"])
            figure = (
                f'<figure class="citation" data-url="{escape(fig["page"],quote=True)}">'
                f'<img src="{media}" alt="{caption}"><figcaption>{caption}</figcaption></figure>'
            )
        fields = "".join(
            f"<div><dt>{escape(k)}</dt><dd>{escape(v)}</dd></div>"
            for k, v in event["facts"]
        )
        if not event["links"]:
            raise ValueError("每场赛事需要可访问的官方入口")
        links = "".join(
            f'<div class="link" data-url="{escape(url,quote=True)}"><img src="{qr_url(url)}" alt="">'
            f"<span>{escape(label)}<small>长按识别二维码</small></span></div>"
            for label, url in event["links"]
        )
        story = node + paragraphs(event["body"])
        if event.get("award"):
            story = (
                paragraphs(event["body"])
                + '<p class="award"><strong>能拿什么奖？</strong>'
                + escape(event["award"])
                + "</p>"
                + node
            )
        pages.append(
            f'<article class="page event">{first}<div class="state">{escape(event["section"])}</div>'
            f'<h2>{escape(event["name"])}</h2>{story}{figure}'
            f'<dl>{fields}</dl><div class="links">{links}</div></article>'
        )
        first = ""
    css = (HERE / "brief.css").read_text(encoding="utf-8")
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>'
        + css
        + "</style>"
        + "".join(pages)
        + "</html>"
    )


def render_html(issue):
    e = escape
    day = date.fromisoformat(issue["date"])
    if not issue["events"] or not issue["title"].strip():
        raise ValueError("缺少文章标题或赛事")
    title_lines = issue.get("title_lines", [issue["title"]])
    if "".join(title_lines) != issue["title"]:
        raise ValueError("刊头断行文字与文章标题不一致")
    headline = "<br>".join(e(line) for line in title_lines)
    head = (
        f'<header><span class="brand">比赛狗</span><span class="meta">{e(issue["edition"])}<br>{day:%Y.%m.%d}</span></header>'
        f'<div class="pad"><h1>{headline}</h1><p class="deck">{e(issue["deck"])}</p></div>'
    )
    hero_path = HERE / "assets/track-dog.png"
    hero = data_uri(hero_path.read_bytes()) if hero_path.exists() else ""
    pages = [
        f'<article class="page">{head}<img class="hero" src="{hero}" alt=""><div class="lead">{paragraphs(issue["intro"])}</div></article>'
    ]
    for i, event in enumerate(issue["events"], 1):
        state = event["state"]
        if state not in {"open", "active", "waiting"}:
            raise ValueError("未知赛事状态")
        body = paragraphs(event["body"])
        fields = "".join(
            f'<div class="field"><b>{e(k)}</b><p>{e(v)}</p></div>'
            for k, v in event["facts"]
        )
        datebox = ""
        if event.get("when"):
            month, day_number = (int(x) for x in event["when"].split("."))
            date(day.year, month, day_number)
            text = "".join(event["body"] + [v for _, v in event["facts"]]).replace(
                " ", ""
            )
            if f"{month}月{day_number}日" not in text or event["clock"] not in text:
                raise ValueError(f"时间卡与正文缺少相同日期或时刻：{event['name']}")
            datebox = (
                f'<div class="datebox"><span class="date">{e(event["when"])}</span><span class="clock">{e(event["clock"])}</span>'
                f'<div class="when">{e(event["when_label"])}</div></div>'
            )
        end = ""
        if i == len(issue["events"]) and issue.get("outro"):
            end = (
                "<footer><strong>比赛狗</strong>"
                + paragraphs([issue["outro"]])
                + "</footer>"
            )
        pages.append(
            f'<article class="page event {state}"><div class="running"><b>{e(event["section"])}</b><span class="number">{i:02} / {len(issue["events"]):02}</span></div>'
            f'<h2>{e(event["name"])}</h2><div class="subtitle">{e(event.get("subtitle",""))}</div>{datebox}{body}{fields}{qr_links(event["links"])}{end}</article>'
        )
    css = (HERE / "layout.css").read_text(encoding="utf-8")
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>'
        + css
        + "</style>"
        + "".join(pages)
        + "</html>"
    )


def browser_binary():
    custom = os.getenv("CHROME_BIN")
    if custom:
        return custom
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return str(mac) if mac.is_file() else which("google-chrome") or which("chromium")


def inspect_page(locator, path):
    geometry = locator.evaluate(
        """el=>{
      const p=el.getBoundingClientRect();
      const overflow=[...el.querySelectorAll('*')].some(c=>c.getBoundingClientRect().right>p.right+1);
      const bounds=selector=>[...el.querySelectorAll(selector)].map(c=>{
        const r=c.getBoundingClientRect();
        return {url:c.dataset.url,label:c.innerText,x:r.x-p.x,y:r.y-p.y,w:r.width,h:r.height};
      });return {w:p.width,h:p.height,overflow,links:bounds('.link'),citations:bounds('.citation')}
    }"""
    )
    if geometry["overflow"] or geometry["h"] > 1600:
        raise ValueError("版面超宽或单页超过 1600 逻辑像素，请拆分过长段落后重排")
    locator.screenshot(path=str(path), animations="disabled")
    with Image.open(path) as im:
        if im.width != WIDTH * SCALE:
            raise ValueError("导出宽度异常")
        for link in geometry["links"]:
            for w in (320, 390):
                scale = w / WIDTH
                mobile = im.resize(
                    (w, round(im.height * w / im.width)), Image.Resampling.LANCZOS
                )
                x, y, lw, lh = [link[k] for k in ("x", "y", "w", "h")]
                region = mobile.crop(
                    tuple(round(v * scale) for v in (x, y, x + lw, y + lh))
                )
                found = zxingcpp.read_barcode(region)
                if not found or found.text != link["url"]:
                    raise ValueError(f"{w}px 下二维码无法还原官方链接：{link['label']}")
        return {
            "file": path.name,
            "width": im.width,
            "height": im.height,
            "links": geometry["links"],
            "citations": geometry["citations"],
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }


def proof(folder, pages, issue):
    images = []
    heights = sum(p["height"] for p in pages)
    total = Image.new("RGB", (WIDTH * SCALE, heights))
    top = 0
    for p in pages:
        with Image.open(folder / p["file"]) as im:
            total.paste(im, (0, top))
            top += im.height
        anchors = []
        for link in p["links"] + p["citations"]:
            x, y, w, h = [link[k] for k in ("x", "y", "w", "h")]
            style = f"left:{100*x/WIDTH}%;top:{100*y*SCALE/p['height']}%;width:{100*w/WIDTH}%;height:{100*h*SCALE/p['height']}%"
            anchors.append(
                f'<a href="{escape(link["url"],quote=True)}" aria-label="{escape(link["label"],quote=True)}" style="{style}"></a>'
            )
        images.append(
            f'<section><img src="{p["file"]}" alt="{escape(p["alt"],quote=True)}">{"".join(anchors)}</section>'
        )
    total.save(folder / "full.png")
    with Image.open(folder / "full.png") as full:
        y = 0
        for p in pages:
            with Image.open(folder / p["file"]) as part:
                if ImageChops.difference(
                    full.crop((0, y, full.width, y + part.height)), part.convert("RGB")
                ).getbbox():
                    raise RuntimeError("拼图像素存在差异")
                y += part.height
    code = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>'
        + escape(issue["title"])
        + "</title><style>*{box-sizing:border-box}body{margin:auto;background:#dfdfdd}main{max-width:390px;margin:auto}section{position:relative}img{display:block;width:100%}a{position:absolute}a:focus-visible{outline:3px solid blue}</style><main>"
        + "".join(images)
        + "</main></html>"
    )
    (folder / "preview.html").write_text(code, encoding="utf-8")


def run(source, output):
    issue = (
        daily_issue(source)
        if source.suffix.lower() == ".html"
        else json.loads(source.read_text(encoding="utf-8"))
    )
    markup = brief_html(issue) if issue.get("layout") == "brief" else render_html(issue)
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_binary())
            ctx = browser.new_context(
                viewport={"width": WIDTH, "height": 760},
                device_scale_factor=SCALE,
                locale="zh-CN",
            )
            page = ctx.new_page()
            page.set_content(markup, wait_until="load")
            page.evaluate("document.fonts.ready")
            pages = []
            for n, loc in enumerate(page.locator(".page").all(), 1):
                record = inspect_page(loc, stage / f"page-{n:02d}.png")
                record["alt"] = loc.inner_text()
                pages.append(record)
            browser.close()
        proof(stage, pages, issue)
        manifest = {
            "date": issue["date"],
            "title": issue["title"],
            "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "qr_checked_at_widths": [320, 390],
            "pages": pages,
        }
        (stage / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        for artifact in stage.iterdir():
            artifact.replace(output / artifact.name)
        valid = {p["file"] for p in pages}
        for previous in output.glob("page-*.png"):
            if (
                re.fullmatch(r"page-\d+\.png", previous.name)
                and previous.name not in valid
            ):
                previous.unlink()
    print(
        f"{len(pages)} 张分图，{sum(len(p['links']) for p in pages)} 个二维码双尺寸校验通过。预览 {output/'preview.html'}"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path, help="本期专用的渲染输出目录")
    args = cli.parse_args()
    run(args.source, args.output)
