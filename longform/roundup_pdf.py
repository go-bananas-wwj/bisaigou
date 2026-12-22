# /// script
# requires-python = ">=3.10"
# dependencies = ["jinja2==3.1.6", "pillow==11.3.0", "playwright==1.55.0", "pypdf>=5,<7", "qrcode==8.2"]
# ///
"""Print the illustrated competition roundup and attach source notes in the margin."""
import argparse
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unicodedata

from jinja2 import Environment, FileSystemLoader
from playwright.sync_api import sync_playwright
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Text
from pypdf.generic import NameObject, TextStringObject
import qrcode
import os
import shutil

ROOT = Path(__file__).resolve().parent


def png_uri(data):
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def build(source, output, *, asset_dir=None, cards_dir=None):
    issue = json.loads(source.read_text(encoding="utf-8"))
    margin_notes = issue.get("margin_notes", True)
    for event in issue["events"]:
        if event.get("image"):
            folder = asset_dir or ROOT / "assets" / issue["date"].replace(".", "-")
            asset = folder / event["image"]
            event["picture"] = png_uri(asset.read_bytes())
        code = BytesIO()
        qrcode.make(event["source"]).save(code, format="PNG")
        event["qr"] = png_uri(code.getvalue())
    if issue.get("catalogue_url"):
        code = BytesIO()
        qrcode.make(issue["catalogue_url"]).save(code, format="PNG")
        issue["catalogue_qr"] = png_uri(code.getvalue())
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True)
    template = (
        "roundup-light.html" if issue.get("layout") == "light" else "roundup.html"
    )
    html = env.get_template(template).render(**issue)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        body = Path(tmp) / "body.pdf"
        with sync_playwright() as pw:
            mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
            exe = os.getenv("CHROME_BIN") or (
                str(mac) if mac.exists() else shutil.which("chromium")
            )
            browser = pw.chromium.launch(executable_path=exe)
            page = browser.new_page(device_scale_factor=3 if cards_dir else 1)
            page.set_content(html, wait_until="load")
            page.emulate_media(media="print")
            page.evaluate("document.fonts.ready")
            layout = page.locator("article").evaluate_all(
                """els => els.map(el => {
              const r=el.getBoundingClientRect();const bottom=el.querySelector('.sourcefoot').getBoundingClientRect().bottom;
              if(bottom>r.bottom-10)throw Error('内容超过页底');
              return ['.heading','.awardhead'].map(sel=>(el.querySelector(sel).getBoundingClientRect().top-r.top)/r.height);
            })"""
            )
            page.pdf(path=str(body), print_background=True, prefer_css_page_size=True)
            if cards_dir:
                from PIL import Image
                import zxingcpp

                page.emulate_media(media="screen")
                page.set_viewport_size({"width": 390, "height": 840})
                page.add_style_tag(
                    content=(ROOT / "templates/wechat-cards.css").read_text()
                )
                page.evaluate("document.fonts.ready")
                for i, card in enumerate(page.locator("article").all(), 1):
                    if card.locator(".official img").count() != 1 or card.evaluate(
                        "e=>e.scrollWidth>390"
                    ):
                        raise ValueError(f"第 {i} 场官方图片或宽度异常")
                    target = cards_dir / f"page-{i:02d}.jpg"
                    for quality in (88, 78, 65):
                        card.screenshot(
                            path=str(target),
                            type="jpeg",
                            quality=quality,
                            animations="disabled",
                        )
                        if target.stat().st_size < 1_000_000:
                            break
                    else:
                        raise ValueError(f"第 {i} 张正文图超出微信大小限制")
                    with Image.open(target) as image:
                        mobile = image.resize(
                            (360, round(image.height * 360 / image.width)),
                            Image.Resampling.LANCZOS,
                        )
                        codes = {code.text for code in zxingcpp.read_barcodes(mobile)}
                    expected = (
                        issue["catalogue_url"]
                        if i == len(issue["events"])
                        else issue["events"][i - 1]["source"]
                    )
                    if expected not in codes:
                        raise ValueError(f"第 {i} 场二维码未通过手机宽度核验")
            browser.close()

        writer = PdfWriter(clone_from=body)
        assert len(writer.pages) == len(issue["events"])
        for i, (event, anchors) in enumerate(zip(issue["events"], layout)):
            writer.add_outline_item(event["name"], i)
            if not margin_notes:
                continue
            box = writer.pages[i].mediabox
            for fraction, subject, note, url in zip(
                anchors,
                ["赛题原文", "奖项口径"],
                [event["quote"], event["note"]],
                [event["source"], event["award_url"]],
            ):
                y = float(box.height) * (1 - fraction)
                x = float(box.width) - 21
                annot = Text(
                    rect=(x, y - 12, x + 12, y),
                    text=note + "\n官方来源 " + url,
                    open=False,
                )
                annot[NameObject("/Name")] = NameObject("/Comment")
                annot[NameObject("/T")] = TextStringObject("比赛狗编辑")
                annot[NameObject("/Subj")] = TextStringObject(subject)
                writer.add_annotation(i, annot)
        writer.add_metadata({"/Title": issue["title"], "/Author": "比赛狗"})
        result = Path(tmp) / "final.pdf"
        writer.write(result)
        reader = PdfReader(result)
        for i, p in enumerate(reader.pages, 1):
            words = unicodedata.normalize("NFKC", p.extract_text())
            assert f"{i:02}" in "".join(words.split())
            assert sum(
                ref.get_object()["/Subtype"] == "/Text" for ref in p["/Annots"]
            ) == (2 if margin_notes else 0)
        result.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.source, args.output)
