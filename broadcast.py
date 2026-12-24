"""Single-authority WeChat sender. A submission and a receipt are separate events."""

from datetime import datetime
import json
import os
from sources import CN
import opportunities as extra
from wechat import WeChat, WeChatError, WeChatRejected, with_body_images


class Pending(WeChatError):
    """A message ID exists, so only status checks are allowed."""


class Hold(WeChatError):
    """A negative or ambiguous response needs review, never blind replay."""


def init(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS broadcasts(day TEXT PRIMARY KEY,msg TEXT,status TEXT)"
    )


def previous(db, day):
    init(db)
    return db.execute(
        "SELECT msg,status FROM broadcasts WHERE day=?", (day,)
    ).fetchone()


def issue(db, day, now):
    record = db.execute(
        "SELECT article,media,spec FROM issues JOIN brief_inputs USING(day) WHERE day=? AND status='verified'",
        (day,),
    ).fetchone()
    if not record or not record[1]:
        raise WeChatError("缺少已核验的微信草稿")
    article, media, spec = record
    rows = json.loads(spec)["rows"]
    if not rows or any(
        datetime.fromisoformat(r["next_at"]) <= now
        or r["status"] not in ("可报名", "可投稿")
        or r.get("listing_only")
        or (
            not extra.kaggle_notice(r, now)
            if r.get("source") == extra.KAGGLE
            else r.get("domestic") is False
        )
        for r in rows
    ):
        raise Hold("空稿、过期、未确认国内资格或不可报名，已拦截")
    return json.loads(article), media, rows


def check_account(wx):
    account = wx.call("account/getaccountbasicinfo", {})
    if (
        account.get("nickname") != os.getenv("WECHAT_ACCOUNT_NAME", "比赛狗")
        or account.get("account_type", 1) != 1
        or not os.getenv("WECHAT_APPID")
        or account.get("appid") != os.getenv("WECHAT_APPID")
        or not account.get("wx_verify_info", {}).get("qualification_verify")
    ):
        raise Hold("账号、类型或认证未通过核验")
    wx.call("message/mass/speed/get", {})


def receipt(db, day, wx=None):
    prior = previous(db, day)
    if not prior:
        return None
    msg, status = prior
    if status == "SEND_SUCCESS":
        return status
    if not msg or status in ("SEND_FAIL", "DELETE") or status.startswith("REJECTED"):
        raise Hold("已有群发记录，禁止再次提交：" + status)
    result = (wx or WeChat()).call("message/mass/get", {"msg_id": msg})
    if "msg_id" in result and str(result["msg_id"]) != msg:
        raise Hold("微信回执编号不符")
    status = result.get("msg_status", "unknown")
    with db:
        db.execute(
            "UPDATE broadcasts SET status=? WHERE day=? AND msg=?", (status, day, msg)
        )
    if status in ("SEND_FAIL", "DELETE"):
        raise Hold("微信返回 " + status + "，未重发")
    if status != "SEND_SUCCESS":
        raise Pending("等待微信最终回执：" + status)
    print("微信确认群发成功", day)
    return status


def broadcast(db, day, *, guard=None, check=False, window=None):
    if not check and os.environ.get("BISAIGOU_MASS") != "enabled":
        return None
    if previous(db, day):
        return receipt(db, day)
    now = datetime.now(CN)
    if day != now.date().isoformat():
        raise Hold("拒绝发送往期稿件")
    article, media, rows = issue(db, day, now)
    wx = WeChat()
    check_account(wx)
    if "entries/" in article.get("content", ""):
        from daily import STATE

        article = with_body_images(
            db, wx, article, STATE / "issues" / day, read_only=True
        )
    cover = db.execute(
        "SELECT value FROM settings WHERE key=?", ("sent-cover:" + day,)
    ).fetchone()
    if cover:
        article = dict(article, thumb_media_id=cover[0])
    elif guard and "entries/" in article.get("content", ""):
        raise Hold("未确认本期封面，停止群发")
    import fund_weekly

    import research_daily

    extra = fund_weekly.stored(db, day)
    bundle = research_daily.stored(db, day)
    if bundle:
        if not guard or extra:
            raise Hold("组合稿缺少校验或存在冲突")
        verified = wx.verify(
            media, [article] + [x["payload"] for x in bundle], exact=True
        )
        guard(db, day, wx, article, verified[0], rows, features=(bundle, verified[1:]))
    elif extra:
        if not guard:
            raise Hold("双篇投递需要完整核验")
        spec, payload = extra
        actual, weekly = wx.verify(media, [article, payload], exact=True)
        guard(db, day, wx, article, actual, rows, weekly=(spec, payload, weekly))
    else:
        actual = wx.verify(media, article, exact=True)
        if guard:
            guard(db, day, wx, article, actual, rows)
    if check:
        print("只读检查通过，未提交群发")
        return "CHECKED"
    now = datetime.now(CN)
    if day != now.date().isoformat() or (window and not window(now)):
        raise Hold("已离开发送时间窗口")
    issue(db, day, now)
    if extra and (
        fund_weekly.stored(db, day) != extra
        or any(fund_weekly.deadline(r) <= now for r in extra[0]["records"])
    ):
        raise Hold("基金期稿变动或已截止")
    if bundle != research_daily.stored(db, day):
        raise Hold("本期附文在提交前变动")
    # Durable claim before any network send. A timeout may mean we already sent.
    with db:
        claimed = db.execute(
            "INSERT OR IGNORE INTO broadcasts VALUES(?,NULL,'pending')", (day,)
        ).rowcount
    if not claimed:
        return receipt(db, day, wx)
    try:
        result = wx.call(
            "message/mass/sendall",
            {
                "filter": {"is_to_all": True},
                "mpnews": {"media_id": media},
                "msgtype": "mpnews",
                "send_ignore_reprint": 0,
                "clientmsgid": "bisaigou-" + day,
            },
        )
    except WeChatRejected as e:
        with db:
            db.execute(
                "UPDATE broadcasts SET status=? WHERE day=?",
                ("REJECTED:" + str(e.code), day),
            )
        raise Hold(str(e)) from None
    except WeChatError:
        raise Hold("微信群发响应不明，不会再次提交，请查后台") from None
    if not result.get("msg_id"):
        raise Hold("微信未返回群发编号，不会再次提交")
    msg = str(result["msg_id"])
    with db:
        db.execute(
            "UPDATE broadcasts SET msg=?,status='SENDING' WHERE day=?", (msg, day)
        )
    print("微信已接收任务，等待回执", day, flush=True)
    return receipt(db, day, wx)
