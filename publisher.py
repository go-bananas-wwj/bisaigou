"""Bisaigou: one morning collection and one guarded delivery per Beijing day."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta
import fcntl, json, os, sys, time
from pathlib import Path
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
import requests
import home_network
import board, daily, sync_studio, artwork_job
from broadcast import broadcast, previous, receipt, Pending, Hold
from wechat import WeChatError
from sources import CN
import opportunities as extra


def minute(now):
    local = now.astimezone(CN)
    return local.hour * 60 + local.minute


def send_window(now):
    return 510 <= minute(now) < 525


def phase(now):
    if artwork_job.OPEN <= minute(now) < artwork_job.CLOSE:
        return "prepare"
    if artwork_job.CLOSE <= minute(now) < 510:
        return "draft"
    if send_window(now):
        return "dispatch"
    return "status"


def verify_links(soup, rows):
    # WeChat strips off-site anchors. The verified QR and the ordered
    # native source link are the only destinations in the WeChat edition.
    if soup.select("a[href]") or any(
        "https://" in t or "http://" in t or "点击跳转" in t
        for t in soup.stripped_strings
    ):
        raise Hold("微信正文出现额外链接、裸网址或无效跳转提示")
    if sum(text == "长按识别" for text in soup.stripped_strings) != len(rows):
        raise Hold("微信正文缺少二维码识别提示")


def verify_codes(actual, rows):
    import zxingcpp
    from io import BytesIO
    from PIL import Image

    soup = BeautifulSoup(actual["content"], "html.parser")
    imgs = soup.select("img")
    if len(imgs) != len(rows):
        raise Hold("微信正文图片数异常")
    verify_links(soup, rows)
    # All QR images use the same trusted WeChat host. This adapter is local
    # to these GETs, never shared with a draft or mass-send client.
    with requests.Session() as session:
        session.mount(
            "https://mmbiz.qpic.cn/", requests.adapters.HTTPAdapter(max_retries=2)
        )
        for img, row in zip(imgs, rows):
            u = urlsplit(img.get("data-src") or img.get("src", ""))
            if u.hostname != "mmbiz.qpic.cn":
                raise Hold("二维码未托管在微信")
            try:
                with session.get(
                    "https://mmbiz.qpic.cn" + u.path,
                    timeout=(5, 10),
                    allow_redirects=False,
                    stream=True,
                ) as res:
                    if res.status_code != 200:
                        raise WeChatError(f"微信图片状态异常 {res.status_code}")
                    buf = res.raw.read(2000001)
                if len(buf) > 2000000:
                    raise Hold("微信二维码过大")
                with Image.open(BytesIO(buf)) as im:
                    if im.width * im.height > 3000000:
                        raise Hold("意外的二维码尺寸")
                    code = zxingcpp.read_barcode(im)
                if not code or code.text != row["official"]:
                    raise Hold("微信二维码与官方入口不符")
            except requests.RequestException:
                raise WeChatError("微信二维码读取失败") from None
    print("微信端二维码已核验", len(rows), "个")


def guard(db, day, wx, article, actual, rows, *, weekly=None, features=None):
    now = datetime.now(CN)
    if article.get("author") != "比赛狗" or article.get(
        "content_source_url"
    ) != board.issue_url(rows):
        raise Hold("公众号署名或阅读原文不匹配")
    if (
        not article.get("title")
        or len(article["title"]) > 64
        or not article.get("content")
    ):
        raise Hold("标题或正文为空或超长")
    data = json.loads((daily.STATE / "catalogue.json").read_text())
    updated = datetime.fromisoformat(data["updated_at"])
    if updated.astimezone(CN).date().isoformat() != day or not timedelta(
        minutes=-1
    ) <= now - updated <= timedelta(hours=4):
        raise Hold("总表不是今天的新快照")
    by_url = {r["entry"]: r for r in data["results"]}
    if len({r["entry"] for r in rows}) != len(rows):
        raise Hold("本期存在重复参赛入口")
    for r in rows:
        live = by_url.get(r["entry"])
        if r.get("source") in {extra.STARTUP, extra.CAMPUS, extra.KAGGLE}:
            if (
                not live
                or not extra.recent(r.get("reviewed_at"), now)
                or any(
                    live.get(k) != r.get(k)
                    for k in (
                        "source",
                        "reviewed_at",
                        "audience",
                        "task",
                        "prize",
                        "stage",
                        "proof",
                        "domestic",
                    )
                )
            ):
                raise Hold("扩展赛讯已过期或与当日核验不符")
            if r.get("source") == extra.KAGGLE and (
                not extra.kaggle_notice(r, now)
                or extra.NOTICE not in article["content"]
            ):
                raise Hold("Kaggle 赛讯缺少资格说明")
        if r.get("source") == "Devpost" or (live and live.get("source") == "Devpost"):
            if (
                not live
                or not live.get("overseas")
                or not r.get("overseas")
                or not r.get("reviewed_at")
                or not timedelta(0)
                <= now - datetime.fromisoformat(r["reviewed_at"])
                <= timedelta(hours=72)
                or any(
                    live.get(k) != r.get(k)
                    for k in ("reviewed_at", "audience", "task", "prize", "proof")
                )
            ):
                raise Hold("海外线上比赛的资格或奖励核验已失效")
        if (
            not live
            or (not live.get("domestic") and not extra.kaggle_notice(live, now))
            or live.get("listing_only")
            or not live.get("award")
            or not board.safe_url(live.get("official"))
            or any(
                live.get(k) != r.get(k)
                for k in ("id", "name", "official", "award", "next_at", "status")
            )
        ):
            raise Hold("赛事与今日总表不一致或未确认国内参赛资格")
    if not sync_studio.current(data):
        raise WeChatError("阅读原文的线上快照尚未通过核验")
    print("总表、当日稿、参赛条件和时限通过", article["title"])
    verify_codes(actual, rows)
    titles = {article["title"]}
    if features:
        import research_daily

        bundle, observed = features
        if weekly or len(bundle) != len(observed):
            raise Hold("附文数量冲突")
        try:
            research_daily.validate(db, day, daily.STATE, wx, bundle, datetime.now(CN))
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise Hold("科研日报或科教早报与当期核验结果不符") from exc
        for entry, item in zip(bundle, observed):
            spec = entry["spec"]
            if spec["title"] in titles:
                raise Hold("当期出现同名文章")
            verify_codes(item, spec["rows"])
            titles.add(spec["title"])
            print(
                "当日附文与原始来源、阅读原文和微信稿件一致", spec["title"], flush=True
            )
    if weekly:
        import fund_weekly

        spec, payload, observed = weekly
        try:
            fund_weekly.validate(
                db, day, daily.STATE, wx, spec, payload, datetime.now(CN)
            )
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise Hold("基金周刊与当日快照不符，停止提交") from exc
        verify_codes(observed, spec["rows"])
        titles.add(payload["title"])
        print(
            "基金次条与官网入口、基金创空间、当日草稿一致", payload["title"], flush=True
        )
    recent = wx.call("freepublish/batchget", dict(offset=0, count=10, no_content=0))
    for item in recent.get("item", []):
        created = item.get("create_time") or item.get("update_time")
        if created and datetime.fromtimestamp(int(created), CN).date() == now.date():
            if any(i.get("title") in titles for i in item["content"]["news_item"]):
                raise Hold("今天已发表过同名文章")
    quota = wx.call(
        "openapi/quota/get", {"cgi_path": "/cgi-bin/message/mass/sendall"}
    ).get("quota", {})
    if quota.get("used") != 0 or quota.get("remain", 0) <= 0:
        raise Hold("微信有当日群发调用记录或无剩余接口调用额度，停止自动提交")
    followers = wx.follower_count()
    print(
        "微信关注者",
        followers,
        "人；今日群发接口已调用",
        quota["used"],
        "次",
        flush=True,
    )


def prepare(day, *, defer_draft=False):
    with closing(daily.database(daily.STATE / "ledger.sqlite")) as db:
        if previous(db, day):
            print("本期已有群发记录，不再采集")
            return
    daily.run(day, True, defer_draft=defer_draft)
    path = daily.STATE / "catalogue.json"
    if not path.is_file() or not json.loads(path.read_text())["updated_at"].startswith(
        day
    ):
        raise Hold("今天没有可同步的有效数据")
    sync_studio.run()


def run(action, expected_day=None):
    if action not in ("auto", "check", "status", "send-now"):
        raise Hold("未知操作")
    home_network.configure()
    daily.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (daily.STATE / "publisher.lock").open("a") as job:
        fcntl.flock(job, fcntl.LOCK_EX)
        now = datetime.now(CN)
        day = now.date().isoformat()
        if expected_day and day != expected_day:
            raise Hold("日期已变化，拒绝执行")
        if action == "send-now" and not expected_day:
            raise Hold("即时群发必须显式指定当日日期")
        if action == "auto":
            action = phase(now)
        with closing(daily.database(daily.STATE / "ledger.sqlite")) as db:
            prior = previous(db, day)
            if action == "status" and not prior:
                print("今天还未提交群发")
                return
            if not prior and action in ("prepare", "draft", "dispatch"):
                record = db.execute(
                    "SELECT status FROM issues WHERE day=?", (day,)
                ).fetchone()
                if action == "prepare":
                    try:
                        prepare(day, defer_draft=True)
                    finally:
                        if os.getenv("BISAIGOU_FUNDS") == "enabled":
                            from fund_sync import scheduled

                            scheduled(daily.STATE)
                    return
                path = daily.STATE / "catalogue.json"
                if not record or not path.is_file():
                    prepare(day)
                else:
                    data = json.loads(path.read_text())
                    if not data["updated_at"].startswith(day):
                        raise Hold("总表不是当日快照")
                    if not sync_studio.current(data):
                        prepare(day)
                    elif record[0] != "verified":
                        daily.run(day, True, synced=True)
                if action == "draft":
                    return
                if not send_window(datetime.now(CN)):
                    raise Hold("已超出自动发送窗口")
            if (
                action in ("dispatch", "send-now")
                and os.environ.get("BISAIGOU_MASS") != "enabled"
            ):
                raise Hold("正式群发开关未启用")
            with (daily.STATE / "daily.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    if prior:
                        status = receipt(db, day)
                    else:
                        status = broadcast(
                            db,
                            day,
                            guard=guard,
                            check=action == "check",
                            window=send_window if action == "dispatch" else None,
                        )
                except Pending:
                    for wait in (3, 7, 15, 30, 60):
                        time.sleep(wait)
                        try:
                            status = receipt(db, day)
                            break
                        except Pending:
                            continue
                    else:
                        raise Pending("群发仍处理中，后续仅查回执")
                print("本期状态", day, status, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="比赛狗日报 · 北京时间")
    parser.add_argument("mode", choices=["auto", "check", "status", "send-now"])
    parser.add_argument("--day", help="仅即时操作，必须为今天 YYYY-MM-DD")
    args = parser.parse_args()
    try:
        run(args.mode, args.day)
    except Hold as error:
        print("停止自动提交", error, file=sys.stderr)
        sys.exit(78)
    except (WeChatError, RuntimeError) as error:
        print("运行异常", error, file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print("执行失败", type(error).__name__, file=sys.stderr)
        sys.exit(1)
