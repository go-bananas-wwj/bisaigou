import hashlib
import json
import os
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch
from bs4 import BeautifulSoup

import broadcast, covers, fund_sync, fund_weekly, publisher, research_daily as rd, wechat

try:
    from . import test_fund_weekly as weekly, test_research_sources as feeds
except ImportError:
    import test_fund_weekly as weekly, test_research_sources as feeds
from sources import CN

DAY = feeds.DAY
NOW = feeds.NOW
SITE = weekly.SITE


def data():
    return dict(
        updated=DAY,
        research=feeds.section(),
        rows=[weekly.grant(1), weekly.grant(2, "cn", props=["在读博士"])],
    )


class Daily(TestCase):
    def test_readers_get_two_distinct_articles(self):
        first, second = rd.select(data(), NOW, SITE)
        self.assertEqual([first["kind"], second["kind"]], ["research", "news"])
        self.assertIn("?view=research&papers=", first["url"])
        self.assertIn("&picks=item1.item2", first["url"])
        self.assertIn("?view=news&ids=", second["url"])
        self.assertIn("博士生", first["title"])
        self.assertNotIn("截止", rd.article(second)["content"])
        self.assertIn("2025 JCR", rd.article(first)["content"])
        self.assertIn("2025 中科院大类", rd.article(first)["content"])
        self.assertNotIn("征稿", rd.article(second)["content"])
        for spec in (first, second):
            doc = BeautifulSoup(rd.article(spec)["content"], "html.parser")
            self.assertNotIn("保研", doc.text)
            self.assertNotIn("推免", doc.text)
            publisher.verify_links(doc, spec["rows"])
            web = BeautifulSoup(rd.article(spec, web=True)["content"], "html.parser")
            self.assertEqual(
                [a["href"] for a in web.select("a[href]")],
                [r["official"] for r in spec["rows"]],
            )

    def test_no_filling_with_old_or_unverified_items(self):
        packet = data()
        with self.assertRaises(ValueError):
            rd.select(packet, NOW + timedelta(hours=5), SITE)
        for grant in packet["rows"]:
            grant["retained"] = True
        specs = rd.select(packet, NOW, SITE, {feeds.report()["id"]: DAY})
        self.assertEqual(len(specs), 1)
        self.assertEqual(specs[0]["funds"], [])
        self.assertNotIn("开放基金", rd.article(specs[0])["content"])
        self.assertNotIn("picks=", specs[0]["url"])
        packet["research"]["papers"] = []
        self.assertEqual(rd.select(packet, NOW, SITE, {}, [feeds.NOTICE]), [])

    def test_same_story_and_same_journal_appear_once(self):
        nt = feeds.report()
        other = dict(
            nt,
            original="教育部门解读《博士硕士学位授予点合格评估办法》",
            id="a",
            why="不同的解读",
        )
        self.assertEqual(len(rd.select_news([nt, other], NOW, {}, [])), 1)
        self.assertFalse(rd.select_news([nt], NOW + timedelta(days=3), {}, []))
        call = feeds.paper()
        another = dict(call, id="another", topic="边缘智能")
        self.assertEqual(
            rd.select_calls([call, another], NOW, {call["id"]: DAY}), [another]
        )

    def test_fund_eligibility_over_preference(self):
        specific = weekly.grant(2, props=["在读博士"])
        rows = [weekly.grant(i) for i in range(3, 9)]
        self.assertIn(specific, rd.select_grants(rows + [specific], NOW, {}))
        self.assertNotIn(
            dict(specific, retained=True),
            rd.select_grants(rows + [dict(specific, retained=True)], NOW, {}),
        )
        self.assertFalse(rd.select_grants([dict(specific, end=DAY)], NOW, {}))


class Trio(TestCase):
    setUpBase = weekly.Pair.setUp
    mock_qr = weekly.Pair.mock_qr
    draft = weekly.Pair.draft
    send = weekly.Pair.send

    def setUp(self):
        self.setUpBase()
        for p in [
            patch.dict(
                os.environ, BISAIGOU_RESEARCH="enabled", BISAIGOU_FUND_WEEKDAY="7"
            ),
            patch.object(rd, "datetime", fund_weekly.datetime),
        ]:
            p.start()
            self.addCleanup(p.stop)
        covers.draw.side_effect = lambda plan, path, **kw: path.write_bytes(
            plan["theme"].encode()
        )
        self.data = data()
        fund_sync.write(self.root / "funds" / "latest.json", self.data)
        page = fund_sync.render_site(
            self.data, *fund_sync.config(), "https://contest.example.net/"
        )["index.html"]
        (self.folder / "public" / "index.html").write_bytes(page)
        stamp = fund_sync.read(self.folder / "verified.json")
        fund_sync.write(
            self.folder / "verified.json",
            dict(stamp, sha256=hashlib.sha256(page).hexdigest()),
        )

    def test_single_media_and_claim_for_three(self):
        self.assertEqual(self.draft(), self.draft())
        self.assertEqual(len(self.wx.drafts), 1)
        self.assertEqual(len(self.wx.drafts[0]), 3)
        self.assertIsNone(fund_weekly.stored(self.db, DAY))
        self.assertEqual(len(rd.stored(self.db, DAY)), 2)
        self.assertFalse(rd.history(self.db, "2030-01-03")[0])
        self.assertEqual(self.send(True), "CHECKED")
        self.assertFalse(self.wx.sent)
        self.assertEqual(self.send(), "SEND_SUCCESS")
        self.assertEqual(self.send(), "SEND_SUCCESS")
        self.assertEqual(len(self.wx.sent), 1)
        self.assertEqual(publisher.verify_codes.call_count, 6)
        self.assertEqual(self.wx.sent[0]["clientmsgid"], "bisaigou-" + DAY)
        seen, news = rd.history(self.db, "2030-01-03")
        self.assertIn("item1", seen)
        self.assertEqual(news, [feeds.NOTICE])

    def test_wrong_order_missing_third_or_text_change_is_blocked(self):
        self.draft()
        original = self.wx.drafts[0]
        for edited in (
            original[:-1],
            [original[0], original[2], original[1]],
            original + [original[0]],
            original[:2] + [dict(original[2], content=original[2]["content"] + "追加")],
        ):
            self.wx.drafts[0] = edited
            with self.assertRaises(wechat.WeChatError):
                self.send()
        self.assertFalse(self.wx.sent)

    def test_changed_evidence_is_blocked(self):
        self.draft()
        self.data["research"]["news"][0]["headline"] = "核验记录变化"
        fund_sync.write(self.root / "funds" / "latest.json", self.data)
        with self.assertRaises(broadcast.Hold):
            self.send()
        self.assertFalse(self.wx.sent)

    def test_ambiguous_submission_never_recreated(self):
        self.wx.fail = "lost"
        with self.assertRaises(wechat.WeChatError):
            self.draft()
        with self.assertRaises(wechat.WeChatError):
            self.draft()
        self.assertEqual(len(self.wx.drafts), 1)
        with patch.object(self.wx, "find", return_value="media"):
            self.draft()
        self.wx.sent_failure = True
        for _ in range(2):
            with self.assertRaises(broadcast.Hold):
                self.send()
        self.assertEqual(len(self.wx.sent), 1)

    def test_no_material_downgrade_when_wechat_rejects(self):
        self.wx.fail = "reject"
        with self.assertRaises(wechat.WeChatRejected):
            self.draft()
        self.assertFalse(self.wx.drafts)
        self.assertEqual(len(rd.stored(self.db, DAY)), 2)
        self.draft()
        self.assertEqual(len(self.wx.drafts[0]), 3)
