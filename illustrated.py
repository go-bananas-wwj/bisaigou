"""Freeze each issue's verified selection, render once, and reuse it on delivery retries."""

import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import board

ROOT = Path(__file__).resolve().parent


def freeze(db, day, rows, *, edition=None):
    spec = {"day": day, "catalogue_url": board.PUBLIC_URL, "rows": list(rows)}
    if edition:
        spec["edition"] = edition
    db.execute(
        "INSERT OR IGNORE INTO brief_inputs VALUES(?,?)",
        (day, json.dumps(spec, ensure_ascii=False)),
    )


def restore(db, day, article):
    """Recover pre-upgrade ready issues from their edition and archived board, never a new search."""
    rows = db.execute(
        "SELECT url FROM mentions WHERE day=? AND kind='近两日新收录'", (day,)
    ).fetchall()
    from bs4 import BeautifulSoup

    original = [
        re.sub(r"^\d+\s+", "", h.get_text(strip=True))
        for h in BeautifulSoup(article["content"], "html.parser").select("section h3")
    ]
    if not original and not rows and "暂无" in article["content"]:
        freeze(db, day, [])
        return
    from datetime import datetime
    from sources import CN, Event

    archived = []
    for (url,) in rows:
        rec = db.execute(
            "SELECT data,checked FROM events WHERE url=?", (url,)
        ).fetchone()
        if not rec or rec[1] != day:
            raise RuntimeError("旧期稿无法从当日台账恢复配图输入")
        archived.append(Event(**json.loads(rec[0])))
    point = datetime.fromisoformat(day + "T00:00:00").replace(tzinfo=CN)
    snapshots = {r["name"]: r for r in board.active_rows(db, archived, point).values()}
    if not original or set(original) != set(snapshots):
        raise RuntimeError("旧版期稿与已核验赛事名单不一致")
    source_images = {e.name: e.image_url for e in archived}
    freeze(
        db,
        day,
        [dict(snapshots[name], image_url=source_images[name]) for name in original],
    )


def format_issue(db, day, draft, state):
    row = db.execute("SELECT spec FROM brief_inputs WHERE day=?", (day,)).fetchone()
    if not row:
        with db:
            restore(db, day, draft)
        row = db.execute("SELECT spec FROM brief_inputs WHERE day=?", (day,)).fetchone()
    spec = json.loads(row[0])
    rows = spec["rows"]
    if not rows:
        return draft
    folder = state / "issues" / day
    folder.mkdir(parents=True, exist_ok=True)
    data = row[0].encode()
    digest = hashlib.sha256(data).hexdigest()
    target = folder / "brief"
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            stage = Path(tmp) / "rendered"
            stage.mkdir()
            inputs = stage / "input.json"
            inputs.write_bytes(data)
            python = os.getenv("BISAIGOU_RENDER_PYTHON", sys.executable)
            try:
                subprocess.run(
                    [
                        python,
                        str(ROOT / "longform/make_daily_brief.py"),
                        str(inputs),
                        str(stage),
                    ],
                    check=True,
                    timeout=1000,
                )
            except (subprocess.SubprocessError, OSError) as ex:
                raise RuntimeError("简版配图未完成，已保留本期选赛快照以供重试") from ex
            stage.rename(target)
    manifest = json.loads((target / "manifest.json").read_text())
    if (
        manifest["input_hash"] != digest
        or manifest["catalogue_url"] != board.PUBLIC_URL
        or len(manifest["pages"]) != len(rows)
    ):
        raise RuntimeError("已排版文件与当期选赛快照不一致")
    body = []
    for n, p in enumerate(manifest["pages"], 1):
        name = f"page-{n:02d}.jpg"
        if (
            p["file"] != name
            or hashlib.sha256((target / name).read_bytes()).hexdigest() != p["sha256"]
        ):
            raise RuntimeError("当日简版图片未通过校验")
        body.append(
            f'<p style="margin:0"><img src="brief/{name}" alt="{html.escape(p["name"],quote=True)}" style="display:block;width:100%;height:auto" /></p>'
        )
    if any(r.get("index") for r in rows):
        body.append(
            "<p>部分线索来自黑客松.com（https://黑客松.com，CC BY 4.0），已回查官方规则。</p>"
        )
    body.append(
        f'<p>点击「阅读原文」查看<a href="{board.PUBLIC_URL}">比赛狗 · 魔搭赛事总表</a>。</p>'
    )
    return dict(draft, content="".join(body), content_source_url=board.PUBLIC_URL)
