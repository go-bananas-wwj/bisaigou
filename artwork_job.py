"""Read a single public illustration brief and accept today's PNG on stdin.

The SSH command never reads WeChat credentials or submits a draft. Only a
finished, validated JPEG can replace the already-rendered fallback.
"""

from contextlib import closing
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import argparse, fcntl, json, os, sqlite3, sys, tempfile

from PIL import Image
import covers
from sources import CN

OPEN = 7 * 60 + 40
CLOSE = 8 * 60 + 15
MAX_BYTES = 12 * 1024 * 1024


def clock():
    return datetime.now(CN)


def current(state):
    now = clock()
    if not OPEN <= now.hour * 60 + now.minute < CLOSE:
        raise ValueError("不在封面接收时段")
    day = now.date().isoformat()
    db_file = state / "ledger.sqlite"
    if not db_file.is_file():
        raise ValueError("尚未备稿")
    with closing(
        sqlite3.connect(db_file.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        record = db.execute(
            """SELECT article, spec FROM issues JOIN brief_inputs USING(day)
          WHERE day=? AND status='ready' AND media IS NULL
          AND NOT EXISTS (SELECT 1 FROM broadcasts WHERE day=?)""",
            (day, day),
        ).fetchone()
    folder = state / "issues" / day
    if not record or not (folder / "cover.jpg").is_file():
        raise ValueError("当日选题尚未就绪或已提交")
    article, spec = map(json.loads, record)
    if spec["day"] != day or not spec["rows"]:
        raise ValueError("当日快照无效")
    title = article["title"]
    row = covers.lead_row(spec, title)
    job = sha256(
        json.dumps([day, title, spec], sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    brief = dict(
        day=day,
        job=job,
        title=title,
        subject=row.get("title") or row["name"],
        task=row.get("task", "")[:240],
        theme=covers.make_plan(spec, title)["theme"],
        installed=(folder / "fallback.jpg").exists(),
    )
    return folder, brief, spec


def validate_png(data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("插画为空或超过 12 MiB")
    with Image.open(BytesIO(data), formats=["PNG"]) as im:
        w, h = im.size
        if (
            min(w, h) < 512
            or max(w, h) > 3072
            or not (0.65 <= w / h <= 1.55 or 1.65 <= w / h <= 2.8)
            or im.is_animated
        ):
            raise ValueError("插画尺寸或帧数异常")
        im.verify()
    with Image.open(BytesIO(data), formats=["PNG"]) as im:
        im.load()
        if w / h >= 1.65:
            if (
                im.convert("RGBA").getchannel("A").getextrema()[0] < 240
                or len(set(im.convert("RGB").resize((64, 64)).getdata())) < 32
            ):
                raise ValueError("横图应为完整场景，不能透明或空白")
            return
        hist = im.convert("RGBA").getchannel("A").histogram()
        if sum(hist[:24]) < w * h * 0.04 or sum(hist[192:]) < w * h * 0.12:
            raise ValueError("需要透明底且主体清晰的 PNG")


def install(state, job, data):
    folder, brief, spec = current(state)
    if brief["job"] != job or brief["installed"]:
        raise ValueError("选题不匹配或已经安装")
    validate_png(data)
    with tempfile.TemporaryDirectory(dir=folder) as scratch:
        png = Path(scratch) / "art.png"
        png.write_bytes(data)
        candidate = Path(scratch) / "cover.jpg"
        covers.draw(covers.make_plan(spec, brief["title"]), candidate, artwork=png)
        with Image.open(candidate) as check:
            check.load()
            if check.size != (covers.W, covers.H):
                raise ValueError("封面尺寸错误")
        # Don't hold this lock during SSH transfer, validation or rendering.
        with (state / "daily.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _, latest, _ = current(state)
            if latest["job"] != job or latest["installed"]:
                raise ValueError("选题已变化或已经安装")
            target = folder / "cover.jpg"
            os.link(target, folder / "fallback.jpg")
            try:
                candidate.replace(target)
            except OSError:
                (folder / "fallback.jpg").unlink(missing_ok=True)
                raise
    return {"day": brief["day"], "job": job, "installed": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("brief", "install"))
    parser.add_argument("job", nargs="?")
    args = parser.parse_args()
    state = Path(os.getenv("BISAIGOU_STATE", Path.home() / ".local/share/bisaigou"))
    try:
        if args.action == "brief":
            result = current(state)[1]
        else:
            result = install(state, args.job, sys.stdin.buffer.read(MAX_BYTES + 1))
    except (ValueError, OSError, sqlite3.Error, Image.DecompressionBombError) as exc:
        raise SystemExit(
            str(exc) if type(exc) is ValueError else "封面任务失败，保留原图"
        ) from None
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
