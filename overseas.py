"""Short-lived organizer rule reviews, matched to today's open Devpost feed."""

from datetime import datetime, timedelta
from pathlib import Path
import json
import os
import re
import sys
import sqlite3
from contextlib import closing
import tempfile


def review_path():
    return (
        Path(os.getenv("BISAIGOU_STATE", Path.home() / ".local/share/bisaigou"))
        / "overseas.json"
    )


def validate(r, now):
    if not isinstance(r, dict) or not re.fullmatch(
        r"https://[a-z0-9-]+\.devpost\.com/", r["entry"]
    ):
        raise ValueError("海外赛事入口格式错误")
    if r["rules"] != r["entry"] + "rules" or not all(
        r[k] is True for k in ("online", "mainland_entry", "mainland_prize")
    ):
        raise ValueError("缺少线上参赛、地区或领奖核验")
    for k, limit in (
        ("name", 180),
        ("organizer", 100),
        ("listed_award", 180),
        ("task", 80),
        ("audience", 54),
        ("prize", 40),
    ):
        text = r[k]
        if (
            not isinstance(text, str)
            or not 1 <= len(text.strip()) <= limit
            or re.search(r"[<>\x00-\x1f]|https?://", text)
        ):
            raise ValueError("海外赛事文案格式错误")
    checked = datetime.fromisoformat(r["checked_at"])
    end = datetime.fromisoformat(r["submission"])
    if (
        not checked.tzinfo
        or not end.tzinfo
        or not timedelta(0) <= now - checked <= timedelta(hours=72)
        or end <= now
    ):
        raise ValueError("海外规则核验或投稿已过期")
    if not re.search(r"[1-9][\d,.]*\s*(?:美元|欧元|英镑|加元|澳元|日元)", r["prize"]):
        raise ValueError("缺少可核验的金额与币种")
    return end


def load(now, warnings=None):
    path = review_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, list):
            raise ValueError
    except (OSError, ValueError):
        if warnings is not None:
            warnings.append("海外核验文件不可用，保留目录")
        return {}
    out = {}
    for row in data:
        try:
            validate(row, now)
            out[row["entry"]] = row
        except (ValueError, KeyError, TypeError):
            if warnings is not None:
                warnings.append("海外核验过期或缺少必填信息，保留目录")
    return out


def match(event, review, now):
    """This is called only after live open, public, online and award checks."""
    if not review or event.source != "Devpost" or not event.listing_only:
        return
    end = validate(review, now)
    if (
        event.url,
        event.name,
        event.organizer,
        event.award,
        datetime.fromisoformat(event.submission).date(),
    ) != (
        review["entry"],
        review["name"],
        review["organizer"],
        review["listed_award"],
        end.date(),
    ):
        return
    event.platform_award = event.award
    event.reviewed_at = review["checked_at"]
    event.rules = review["rules"]
    event.submission = end.isoformat()
    event.task = review["task"]
    event.audience = review["audience"]
    event.award = review["prize"]
    event.stage = "海外线上 · 参赛及领奖须满足官方地区与身份要求"
    event.date_only = event.listing_only = False


def install(data, now):
    if not isinstance(data, list) or len(data) > 20:
        raise ValueError("请提供至多 20 条核验记录")
    for row in data:
        validate(row, now)
    if len({r["entry"] for r in data}) != len(data):
        raise ValueError("入口重复")
    path = review_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False)
    os.replace(tmp.name, path)
    print("已保存海外核验记录", len(data))


def candidates(now):
    """Read only the most recent public directory fields, never account data."""
    path = review_path().with_name("ledger.sqlite")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        batch = db.execute("SELECT at FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if not batch or not timedelta(0) <= now - datetime.fromisoformat(
            batch[0]
        ) <= timedelta(hours=24):
            raise ValueError("缺少最新目录")
        for (raw,) in db.execute(
            "SELECT data FROM source_checks WHERE checked=?", (batch[0],)
        ):
            row = json.loads(raw)
            if row.get("source") != "Devpost" or not (
                row.get("listing_only") or row.get("reviewed_at")
            ):
                continue
            url = row["url"]
            award = row.get("platform_award") or row["award"]
            if re.search(r"(?<!非)现金奖项 [1-9]", award):
                print(
                    json.dumps(
                        dict(
                            entry=url,
                            rules=url + "rules",
                            name=row["name"],
                            organizer=row["organizer"],
                            listed_award=award,
                        ),
                        ensure_ascii=False,
                    )
                )


if __name__ == "__main__":
    from sources import CN

    if sys.argv[1:] == ["candidates"]:
        candidates(datetime.now(CN))
    elif not sys.argv[1:]:
        install(json.load(sys.stdin), datetime.now(CN))
    else:
        raise SystemExit("用法：overseas.py [candidates]")
