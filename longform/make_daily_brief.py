"""Build the approved daily layout, its PDF and WeChat-ready raster pages."""

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

from official_art import extract
from roundup_pdf import build, ROOT

LABELS = {"registration": "报名截止", "submission": "作品截止", "final": "赛程节点"}


def run(spec_path, folder):
    spec = json.loads(spec_path.read_text())
    day, rows = spec["day"], spec["rows"]
    marks = {
        "title": f"近两日新收录 {len(rows)} 场比赛",
        "intro": "按下一截止时间排列，文中时间均为北京时间。",
        "layout": "light",
        "margin_notes": False,
        "date": day.replace("-", "."),
        "events": [],
    }
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_BIN"))
        for i, row in enumerate(rows, 1):
            art = f"official-{i:02d}.png"
            info = extract(row, folder / art, browser)
            marks["events"].append(
                dict(
                    name=row["name"],
                    status=row["status"],
                    purpose=row["task"],
                    timing=datetime.fromisoformat(row["next_at"]).strftime(
                        "%m 月 %d 日 %H:%M"
                    ),
                    action=LABELS[row["next_kind"]],
                    eligible=" · ".join(filter(None, [row["audience"], row["venue"]])),
                    image=art,
                    **info,
                    award="赛事奖励",
                    unit="",
                    award_summary=row["award"]
                    or "本次核验未取得具体奖励，详见官方细则。",
                    source=row["entry"],
                    award_url=row["official"],
                )
            )
        browser.close()
    marks["catalogue_url"] = spec["catalogue_url"]
    issue = folder / "issue.json"
    issue.write_text(json.dumps(marks, indent=2, ensure_ascii=False))
    build(issue, folder / "日报.pdf", asset_dir=folder, cards_dir=folder)
    pages = []
    for i, e in enumerate(marks["events"], 1):
        p = folder / f"page-{i:02d}.jpg"
        pages.append(
            dict(
                file=p.name,
                name=e["name"],
                source=e["image_url"],
                caption=e["caption"],
                sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
            )
        )
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "pages": pages,
                "day": day,
                "catalogue_url": marks["catalogue_url"],
                "input_hash": hashlib.sha256(spec_path.read_bytes()).hexdigest(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
