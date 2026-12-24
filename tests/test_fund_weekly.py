import hashlib
import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from bs4 import BeautifulSoup

import board, broadcast, bulletin, covers, daily, fund_sync, fund_weekly as fw, publisher, wechat
from sources import CN

NOW = datetime(2030, 1, 2, 8, 30, tzinfo=CN)
DAY = str(NOW.date())
SITE = "https://sample.example.net/"


def grant(seq=1, kind="cas", **kw):
    r = dict(
        id="item" + str(seq),
        type=kind,
        host="机构" + str(seq),
        title="光学课题" + str(seq),
        tags=["数理与光学"],
        end="2030-01-26",
        url=f"https://institute.example.org/apply/{seq}",
        checked=DAY,
        value="2万元",
        money="每项2万元",
        who="博士或中级职称",
        how="邮寄材料",
        props=[],
        editor=dict(
            short_host="实验室",
            task="光学研究。",
            prize="每项 2 万元",
            audience="博士或中级职称",
            icon="camera",
            rank=seq,
            headline="每项 2 万元！光学研究课题申报" + str(seq),
        ),
    )
    r.update(kw)
    return r


class Edition(TestCase):
    def test_independent_article_same_style(self):
        items = (
            [grant(i) for i in range(1, 6)]
            + [grant(i, "cn") for i in range(6, 12)]
            + [grant(i, "world") for i in range(12, 18)]
        )
        spec = fw.select(items[::-1], NOW, SITE)
        self.assertEqual(
            [r["id"] for r in spec["rows"]],
            ["item1", "item2", "item3", "item6", "item7", "item8", "item9", "item12"],
        )
        a = fw.article(spec)
        self.assertEqual(
            a["content_source_url"],
            SITE + "?picks=item1.item2.item3.item6.item7.item8.item9.item12",
        )
        self.assertEqual(a["pic_crop_1_1"], covers.CROP_FIELDS["pic_crop_1_1"])
        self.assertNotIn("报名", a["content"])
        self.assertNotIn("比赛</strong>", a["content"])
        doc = BeautifulSoup(a["content"], "html.parser")
        self.assertEqual(len(doc.select("table")), 8)
        self.assertEqual(len(doc.select('p[style*="#b52b20"]')), 8)
        self.assertFalse(doc.select("a"))
        publisher.verify_links(doc, spec["rows"])
        for x in spec["rows"]:
            self.assertIn(bulletin.card(x), a["content"])
        web = BeautifulSoup(fw.article(spec, web=True)["content"], "html.parser")
        self.assertEqual(
            [i["href"] for i in web.select("a[href]")],
            [r["official"] for r in spec["rows"]],
        )
        self.assertNotIn("entries/", a["digest"])

    def test_stale_future_urgent_and_unapproved_skip(self):
        self.assertIsNone(
            fw.select(
                [
                    grant(type="check"),
                    grant(2, start="2030-01-10"),
                    grant(3, checked="2030-01-01"),
                    grant(4, props=["先确认"]),
                    grant(5, end="2030-01-02"),
                    grant(6, editor=None),
                    grant(7, end="2030-01-02T08:15"),
                ],
                NOW,
                SITE,
            )
        )
        self.assertIsNone(fw.select([grant(1, "world")], NOW, SITE))

    def test_24h_and_china_time(self):
        r = grant(time24=True)
        self.assertEqual(str(fw.deadline(r)), "2030-01-27 00:00:00+08:00")
        a = fw.article(fw.select([r], NOW, SITE))
        self.assertIn("01/26 24:00", a["content"])
        tomorrow = grant(3, "world", stage="预申请", end="2030-01-15T00:00")
        self.assertIn(
            "预申请截止 · 01/15 00:00",
            fw.article(fw.select([r, tomorrow], NOW, SITE))["content"],
        )

    def test_rotation_and_no_duplicates(self):
        records = [grant(1), grant(2), grant(3, url=grant(1)["url"])]
        a = fw.select(records, NOW, SITE, {"item1": "2029-12-26"}, ["item1"])
        self.assertEqual(a["rows"][0]["id"], "item2")
        self.assertEqual(len(a["rows"]), 2)
        with self.assertRaises(ValueError):
            fw.issue_url([grant(1, id="?evil")], SITE)

    def test_midweek_and_same_week_fallback(self):
        db = daily.database(":memory:")
        self.addCleanup(db.close)
        with patch.dict(os.environ, BISAIGOU_FUND_WEEKDAY="3"):
            self.assertFalse(fw.offered(db, "2030-01-01"))
            self.assertTrue(fw.offered(db, DAY))
            self.assertTrue(fw.offered(db, "2030-01-03"))
            db.execute(
                "INSERT INTO weekly_issues VALUES(?,?,?,?)",
                (DAY, fw.week(DAY), "{}", "{}"),
            )
            self.assertFalse(fw.offered(db, "2030-01-03"))
            self.assertFalse(fw.offered(db, "2030-01-06"))
            self.assertTrue(fw.offered(db, "2030-01-09"))


class Client(wechat.WeChat):
    def __init__(self):
        self.uploads = []
        self.drafts = []
        self.sent = []
        self.calls = []
        self.fail = None
        self.sent_failure = False
        self.assets = []
        self.published = False

    def call(self, ep, data=None, files=None):
        self.calls.append(ep)
        if ep == "account/getaccountbasicinfo":
            return {
                "nickname": "比赛狗",
                "appid": "test",
                "account_type": 1,
                "wx_verify_info": {"qualification_verify": True},
            }
        if ep == "message/mass/speed/get":
            return {}
        if ep == "draft/batchget":
            return {"item": [], "total_count": 0}
        if ep == "draft/add":
            if self.fail == "reject":
                self.fail = None
                raise wechat.WeChatRejected(ep, 45002, "文稿超限")
            self.drafts.append(data["articles"])
            if self.fail == "lost":
                raise wechat.WeChatError("timeout")
            return {"media_id": "media"}
        if ep == "draft/get":
            rects = [
                dict(ratio="2.35_1", x1="0", y1="0", x2="1", y2="1"),
                dict(ratio="1_1", x1="0.574468", y1="0", x2="1", y2="1"),
            ]
            return {
                "news_item": [
                    dict(a, cover_info={"crop_percent_list": rects})
                    for a in self.drafts[-1]
                ]
            }
        if ep == "freepublish/batchget":
            return {
                "item": (
                    [
                        dict(
                            create_time=NOW.timestamp(),
                            content={"news_item": self.drafts[0][1:]},
                        )
                    ]
                    if self.published
                    else []
                )
            }
        if ep == "openapi/quota/get":
            return dict(quota=dict(used=0, remain=100))
        if ep == "message/mass/sendall":
            self.sent.append(data)
            if self.sent_failure:
                raise wechat.WeChatError("模拟中断")
            return {"msg_id": 246}
        if ep == "message/mass/get":
            return dict(msg_id=246, msg_status="SEND_SUCCESS")
        raise AssertionError(ep)

    def cover(self, path):
        self.assets.append(path)
        return "cover" + str(len(self.assets))

    def upload_body_image(self, path):
        self.uploads.append(path)
        return "https://mmbiz.qpic.cn/mmbiz_jpg/" + path.stem + "/0"

    def follower_count(self):
        return 0


class Pair(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = daily.database(self.root / "ledger.sqlite")
        self.addCleanup(self.db.close)
        db = self.db
        self.wx = Client()

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW

        env = dict(
            WECHAT_APPID="test",
            BISAIGOU_MASS="enabled",
            BISAIGOU_FUNDS="enabled",
            BISAIGOU_FUND_WEEKDAY="3",
            BISAIGOU_FUND_STUDIO="sample/funding",
        )
        for target in [
            patch.dict(os.environ, env),
            patch.object(daily, "STATE", self.root),
            patch.object(wechat, "WeChat", return_value=self.wx),
            patch.object(broadcast, "WeChat", return_value=self.wx),
            patch.object(broadcast, "datetime", Clock),
            patch.object(fw, "datetime", Clock),
            patch.object(publisher, "datetime", Clock),
            patch.object(fund_sync, "current", return_value=True),
            patch.object(publisher.sync_studio, "current", return_value=True),
            patch.object(publisher, "verify_codes"),
            patch.object(
                covers, "draw", side_effect=lambda plan, path: path.write_bytes(b"fund")
            ),
            patch.object(bulletin, "prepare", side_effect=self.mock_qr),
        ]:
            target.start()
            self.addCleanup(target.stop)
        self.item = dict(
            id="0" * 20,
            name="赛题",
            entry="https://example.org/apply",
            official="https://example.org/apply",
            award="一等奖 1 万元",
            next_at="2030-02-05T18:00+08:00",
            domestic=True,
            status="可报名",
        )
        self.article = dict(
            content="<p>赛事日报</p>",
            title="赛事头条",
            author="比赛狗",
            digest="一场",
            content_source_url=board.issue_url([self.item]),
        )
        self.cover = self.root / "cover.jpg"
        self.cover.write_bytes(b"contest")
        with db:
            db.execute(
                "INSERT INTO issues VALUES(?,?,'ready',NULL)",
                (DAY, json.dumps(self.article)),
            )
            db.execute(
                "INSERT INTO brief_inputs VALUES(?,?)",
                (DAY, json.dumps({"rows": [self.item]})),
            )
        board.save_snapshot(self.root / "catalogue.json", {"one": self.item}, NOW)
        self.folder = self.root / "funds" / "history" / DAY
        self.data = dict(
            updated=DAY, rows=[grant(1), grant(2, "cn"), grant(3, "world")]
        )
        fund_sync.write(self.root / "funds" / "latest.json", self.data)
        files = fund_sync.render_site(
            self.data, *fund_sync.config(), "https://contest.example.net/"
        )
        (self.folder / "public").mkdir(parents=True)
        (self.folder / "public" / "index.html").write_bytes(files["index.html"])
        fund_sync.write(
            self.folder / "verified.json",
            dict(
                day=DAY,
                site=env["BISAIGOU_FUND_STUDIO"],
                at=NOW.isoformat(),
                sha256=hashlib.sha256(files["index.html"]).hexdigest(),
            ),
        )

    def mock_qr(self, rows, folder):
        for r in rows:
            p = folder / bulletin.artwork(r)[2]
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(r["official"].encode())

    def draft(self):
        return wechat.deliver(
            self.db, DAY, self.article, self.cover, weekly_state=self.root
        )

    def send(self, check=False):
        return broadcast.broadcast(
            self.db,
            DAY,
            guard=publisher.guard,
            window=publisher.send_window,
            check=check,
        )

    def test_exactly_one_submission(self):
        self.draft()
        self.draft()
        self.assertEqual(len(self.wx.drafts), 1)
        first, second = self.wx.drafts[0]
        self.assertEqual(first["title"], "赛事头条")
        self.assertIn("光学研究", second["title"])
        self.assertNotEqual(first["thumb_media_id"], second["thumb_media_id"])
        self.assertEqual(self.send(check=True), "CHECKED")
        self.assertFalse(self.wx.sent)
        self.assertEqual(self.send(), "SEND_SUCCESS")
        self.assertEqual(self.send(), "SEND_SUCCESS")
        self.assertEqual(len(self.wx.sent), 1)
        self.assertEqual(self.wx.sent[0]["mpnews"]["media_id"], "media")
        self.assertEqual(self.wx.sent[0]["clientmsgid"], "bisaigou-" + DAY)
        self.assertEqual(publisher.verify_codes.call_count, 4)

    def test_unverified_site_before_upload_only_daily(self):
        (self.folder / "verified.json").unlink()
        self.draft()
        self.assertEqual(len(self.wx.drafts[0]), 1)
        self.assertIsNone(fw.stored(self.db, DAY))
        self.assertEqual(self.send(), "SEND_SUCCESS")

    def test_credential_switch(self):
        with patch.dict(os.environ, BISAIGOU_FUNDS="disabled"):
            self.draft()
        self.assertEqual(len(self.wx.drafts[0]), 1)

    def test_changed_secondary_or_order_never_sends(self):
        self.draft()
        first, second = self.wx.drafts[0]
        for items in (
            [first],
            [second, first],
            [first, dict(second, title="已改")],
            [first, dict(second, content_source_url=first["content_source_url"])],
            [first, dict(second, content=second["content"] + "改")],
            [first, dict(second, thumb_media_id=first["thumb_media_id"])],
            [first, second, first],
        ):
            self.wx.drafts[-1] = items
            with self.assertRaises(wechat.WeChatError):
                self.send()
        self.assertFalse(self.wx.sent)

    def test_confirmed_rejection_can_revert_to_one(self):
        self.wx.fail = "reject"
        self.draft()
        self.assertEqual(len(self.wx.drafts[0]), 1)
        self.assertEqual(self.wx.calls.count("draft/add"), 2)
        self.assertIsNone(fw.stored(self.db, DAY))
        self.assertEqual(self.send(), "SEND_SUCCESS")

    def test_lost_draft_response_never_adds_a_second_draft(self):
        self.wx.fail = "lost"
        with self.assertRaises(wechat.WeChatError):
            self.draft()
        with self.assertRaises(wechat.WeChatError):
            self.draft()
        self.assertEqual(self.wx.calls.count("draft/add"), 1)
        with patch.object(self.wx, "find", return_value="media"):
            self.assertEqual(self.draft(), "media")
        self.assertEqual(self.send(), "SEND_SUCCESS")

    def test_ambiguous_mass_is_not_replayed(self):
        self.draft()
        self.wx.sent_failure = True
        for _ in range(2):
            with self.assertRaises(broadcast.Hold):
                self.send()
        self.assertEqual(len(self.wx.sent), 1)

    def test_duplicate_weekly_title_blocked(self):
        self.draft()
        self.wx.published = True
        with self.assertRaises(broadcast.Hold):
            self.send()
        self.assertFalse(self.wx.sent)

    def test_modified_snapshot_after_draft_blocked(self):
        self.draft()
        self.data["rows"][0]["value"] = "金额变动"
        fund_sync.write(self.root / "funds" / "latest.json", self.data)
        with self.assertRaises(broadcast.Hold):
            self.send()
        self.assertFalse(self.wx.sent)
