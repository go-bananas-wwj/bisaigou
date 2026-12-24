import hashlib
import json
import os
import re
from urllib.parse import urlsplit
from pathlib import Path

import requests
from bs4 import BeautifulSoup

API = "https://api.weixin.qq.com/cgi-bin/"


class WeChatError(Exception):
    pass


class WeChatRejected(WeChatError):
    """A structured negative acknowledgement, distinct from a lost response."""

    def __init__(self, endpoint, code, hint):
        self.code = code
        self.endpoint = endpoint
        super().__init__(f"{endpoint} 返回 {code}，{hint}")


class MissingWeChatSecret(WeChatError):
    """Local image proof is ready; wait for the account owner to configure the key."""


def verify_share_settings(article, actual):
    """New templates specify both crops. Keep archived drafts compatible."""
    crops = (article.get("pic_crop_235_1"), article.get("pic_crop_1_1"))
    if not any(crops):
        return
    if not article.get("digest") or article["digest"] != actual.get("digest"):
        raise WeChatError("转发摘要读回不一致")
    try:
        areas = actual["cover_info"]["crop_percent_list"]
        by_ratio = {item["ratio"]: item for item in areas}
        for ratio, crop in zip(("2.35_1", "1_1"), crops):
            box = by_ratio[ratio]
            observed = tuple(round(float(box[k]), 6) for k in ("x1", "y1", "x2", "y2"))
            if observed != tuple(map(float, crop.split("_"))):
                raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise WeChatError("微信读回的横版封面或方形转发图裁剪范围不符") from None


class WeChat:
    def __init__(self):
        appid = os.getenv("WECHAT_APPID", "")
        secret = os.getenv("WECHAT_APPSECRET")
        if not appid or not secret:
            raise MissingWeChatSecret(
                "缺少微信 AppID 或 AppSecret，图文已备好，尚未写入草稿箱"
            )
        self.token = self.call(
            "stable_token",
            {"grant_type": "client_credential", "appid": appid, "secret": secret},
        )["access_token"]

    def call(self, endpoint, data=None, files=None):
        # Never include HTTP exceptions, request URLs, or secrets in logs.
        try:
            response = requests.post(
                API + endpoint,
                params={"access_token": self.token} if hasattr(self, "token") else {},
                data=(
                    json.dumps(data, ensure_ascii=False).encode("utf-8")
                    if data is not None
                    else None
                ),
                headers=(
                    {"Content-Type": "application/json; charset=utf-8"}
                    if data is not None
                    else None
                ),
                files=files,
                timeout=(6, 30),
                allow_redirects=False,
            )
            response.raise_for_status()
            result = json.loads(response.content)
        except (requests.RequestException, ValueError):
            raise WeChatError("微信接口通信异常：" + endpoint) from None
        if result.get("errcode", 0):
            code = result["errcode"]
            hint = {
                40164: "请将服务器实际出口 IP 加入微信白名单",
                40125: "请检查重置后的 AppSecret",
                48001: "账号未获接口权限",
                45009: "已达接口额度",
                45028: "已达到可用群发次数上限",
                40059: "未查到该群发任务",
                40007: "素材不存在或已失效",
            }.get(code, "请在开发者平台查询错误码")
            raise WeChatRejected(endpoint, code, hint)
        return result

    def follower_count(self):
        # Discard subscriber identifiers. Only the aggregate is used.
        try:
            r = requests.get(
                API + "user/get",
                params={"access_token": self.token},
                timeout=(6, 15),
                allow_redirects=False,
            )
            r.raise_for_status()
            count = r.json().get("total")
            if type(count) is int and count >= 0:
                return count
        except (requests.RequestException, ValueError):
            pass
        raise WeChatError("未能核对关注人数")

    def cover(self, path):
        with Path(path).open("rb") as f:
            try:
                r = requests.post(
                    API + "material/add_material",
                    params={"access_token": self.token, "type": "image"},
                    files={"media": ("cover.jpg", f, "image/jpeg")},
                    timeout=(6, 30),
                    allow_redirects=False,
                )
                r.raise_for_status()
                result = json.loads(r.content)
            except (requests.RequestException, ValueError):
                raise WeChatError("永久封面上传通信异常") from None
        if not result.get("media_id"):
            raise WeChatError(
                "永久封面上传失败，微信错误码 " + str(result.get("errcode"))
            )
        return result["media_id"]

    def upload_body_image(self, path):
        with path.open("rb") as f:
            data = self.call(
                "media/uploadimg", files={"media": (path.name, f, "image/jpeg")}
            )
        url = data.get("url", "")
        parsed = urlsplit(url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or not parsed.hostname.endswith((".qpic.cn", ".qlogo.cn"))
        ):
            raise WeChatError("正文图片上传未返回微信素材地址")
        return url

    def find(self, title):
        offset = 0
        found = []
        while True:
            batch = self.call(
                "draft/batchget", {"offset": offset, "count": 20, "no_content": 0}
            )
            items = batch["item"]
            for item in items:
                if any(a.get("title") == title for a in item["content"]["news_item"]):
                    found.append(item["media_id"])
            offset += len(items)
            if not items or offset >= batch["total_count"]:
                break
        if len(found) > 1:
            raise WeChatError("草稿箱存在同名日报，需核对")
        return found[0] if found else None

    def verify(self, media_id, article, *, exact=False):
        items = self.call("draft/get", {"media_id": media_id})["news_item"]
        paired = isinstance(article, list)
        expected = article if paired else [article]
        if len(items) != len(expected) or not 1 <= len(items) <= 3:
            raise WeChatError("微信草稿篇数与当期记录不符")
        for wanted, item in zip(expected, items):
            self.verify_article(wanted, item, exact=exact)
        return items if paired else items[0]

    @staticmethod
    def verify_article(article, item, *, exact=False):
        if item.get("title") != article["title"]:
            raise WeChatError("微信草稿标题与预览不符")
        if (
            article.get("content_source_url")
            and item.get("content_source_url") != article["content_source_url"]
        ):
            raise WeChatError("微信草稿的阅读原文入口未通过读回校验")
        verify_share_settings(article, item)
        expected_html = BeautifulSoup(article["content"], "html.parser")
        actual_html = BeautifulSoup(item["content"], "html.parser")

        def image_ids(soup):
            urls = [
                im.get("data-src") or im.get("src", "") for im in soup.select("img")
            ]
            ids = []
            for u in urls:
                parsed = urlsplit(u)
                path = parsed.path
                # WeChat serves its uploaded image /0 as the /640 display variant.
                if parsed.hostname == "mmbiz.qpic.cn":
                    path = re.sub(
                        r"^(/(?:sz_)?mmbiz_[a-z]+/[^/]+)/(?:0|640)$", r"\1", path
                    )
                ids.append((parsed.hostname, path))
            return ids

        if image_ids(expected_html) != image_ids(actual_html):
            raise WeChatError("微信读回的正文图片数量、顺序或素材地址不一致")
        expected = expected_html.stripped_strings
        actual = "".join(BeautifulSoup(item["content"], "html.parser").stripped_strings)
        if not all(text in actual for text in expected) or not item.get(
            "thumb_media_id"
        ):
            raise WeChatError("微信草稿正文或封面未通过读回校验")
        if article.get("thumb_media_id") and article["thumb_media_id"] != item.get(
            "thumb_media_id"
        ):
            raise WeChatError("封面与当日选题不一致")
        if exact:
            if any(
                item.get(k) != article.get(k) for k in ("author", "digest")
            ) or "".join(actual.split()) != "".join(
                "".join(expected_html.stripped_strings).split()
            ):
                raise WeChatError("微信原稿文字、作者或摘要有变动，已停止发送")
        return item


def with_body_images(db, wx, article, asset_root, *, read_only=False):
    soup = BeautifulSoup(article["content"], "html.parser")
    images = soup.select("img")
    if not images:
        return article
    appid = os.getenv("WECHAT_APPID", "")
    for image in images:
        local = image.get("src", "")
        if not asset_root or not re.fullmatch(
            r"(?:brief/page-[0-9]{2,}|entries/[a-f0-9]{20})\.jpg", local
        ):
            raise WeChatError("正文图片缺少已核验的本地文件")
        path = asset_root / local
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        saved = db.execute(
            "SELECT url FROM wx_body_assets WHERE appid=? AND sha256=?", (appid, digest)
        ).fetchone()
        if saved:
            url = saved[0]
        else:
            if read_only:
                raise WeChatError("缺少已核验的微信正文素材")
            url = wx.upload_body_image(path)
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO wx_body_assets VALUES(?,?,?)",
                    (appid, digest, url),
                )
        image["src"] = url
    return dict(article, content=str(soup))


def cover_id(db, wx, cover_path, *, upload):
    # Scope the permanent asset to this account and actual JPEG, not a
    # single forever-cached cover ID. Same-day retries re-use the same asset.
    appid = os.getenv("WECHAT_APPID", "")
    digest = hashlib.sha256(Path(cover_path).read_bytes()).hexdigest()
    key = f"cover-v2:{appid}:{digest}"
    saved = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    cover = saved[0] if saved else None
    if upload and not cover:
        cover = wx.cover(cover_path)
        with db:
            db.execute("INSERT INTO settings VALUES(?,?)", (key, cover))
    return cover


def deliver(db, day, article, cover_path, asset_root=None, *, weekly_state=None):
    import research_daily
    from fund_weekly import propose, stored

    row = db.execute("SELECT status,media FROM issues WHERE day=?", (day,)).fetchone()
    if row[0] == "verified":
        return row[1]
    extra = stored(db, day)
    bundle = research_daily.stored(db, day)
    if bundle and extra:
        raise WeChatError("同日存在两套附文，已停止")
    wx = WeChat()
    media = row[1] or wx.find(article["title"])
    if not media and row[0] == "submitting":
        raise WeChatError(
            "上次新增请求结果不明，草稿箱暂未找到。保留现场，防止重复新增"
        )
    original = article
    article = with_body_images(db, wx, article, asset_root)
    cover = cover_id(db, wx, cover_path, upload=not media)
    if cover:
        article = dict(article, thumb_media_id=cover)
    if not media:
        if (
            not bundle
            and not extra
            and weekly_state is not None
            and research_daily.enabled()
        ):
            bundle = research_daily.propose(db, day, weekly_state, wx)
        elif not bundle and not extra and weekly_state is not None:
            try:
                extra = propose(db, day, weekly_state, wx)
            except Exception as error:
                # No remote draft has been created yet. A bad weekly cannot block the daily.
                print(
                    "基金稿未通过备稿检查，本次仅保留赛事",
                    type(error).__name__,
                    flush=True,
                )
        with db:
            if bundle:
                db.execute(
                    "INSERT OR IGNORE INTO daily_features VALUES(?,?)",
                    (day, json.dumps(bundle, ensure_ascii=False)),
                )
                if research_daily.stored(db, day) != bundle:
                    raise WeChatError("系列稿件记录冲突")
            if extra:
                from fund_weekly import week

                db.execute(
                    "INSERT OR IGNORE INTO weekly_issues VALUES(?,?,?,?)",
                    (
                        day,
                        week(day),
                        json.dumps(extra[0], ensure_ascii=False),
                        json.dumps(extra[1], ensure_ascii=False),
                    ),
                )
                if stored(db, day) != extra:
                    raise WeChatError("基金周刊已占用或待核对")
            db.execute("UPDATE issues SET status='submitting' WHERE day=?", (day,))
        try:
            result = wx.call(
                "draft/add",
                {
                    "articles": (
                        [article, extra[1]]
                        if extra
                        else [article] + [x["payload"] for x in bundle]
                    )
                },
            )
        except WeChatRejected as error:
            # Only a definitive material/content rejection permits a single-article draft.
            fallback = extra is not None and error.code in (
                40007,
                44002,
                45002,
                45003,
                45004,
                45008,
                45010,
                45110,
            )
            with db:
                db.execute("UPDATE issues SET status='ready' WHERE day=?", (day,))
                if fallback:
                    db.execute("DELETE FROM weekly_issues WHERE day=?", (day,))
            if fallback:
                print("微信拒绝组合稿，退回单篇赛事草稿", error.code, flush=True)
                return deliver(db, day, original, cover_path, asset_root)
            raise
        media = result.get("media_id")
        if not media:
            raise WeChatError("新增草稿响应缺少编号，不自动重建")
    with db:
        db.execute(
            "UPDATE issues SET media=?,status='checking' WHERE day=?", (media, day)
        )
    if bundle:
        wx.verify(media, [article] + [x["payload"] for x in bundle], exact=True)
    elif extra:
        wx.verify(media, [article, extra[1]], exact=True)
    else:
        wx.verify(media, article)
    with db:
        if cover:
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES(?,?)",
                ("sent-cover:" + day, cover),
            )
        db.execute("UPDATE issues SET status='verified' WHERE day=?", (day,))
    return media
