from datetime import datetime
from unittest import TestCase
from unittest.mock import patch
from bs4 import BeautifulSoup
import bulletin, covers, demo_data, wechat
from sources import CN


class SharingTest(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 7, 40, tzinfo=CN)
        self.rows = demo_data.edition(self.now)["rows"]
        self.rows[0].update(
            index="https://example.org/source",
            audience="面向全社会，1–5 人组队",
            next_at="2027-02-15T23:59:59+08:00",
        )
        self.draft = bulletin.cards(dict(enumerate(self.rows)), self.now)

    def test_digest_and_crops(self):
        self.assertEqual(
            self.draft["digest"], "1–5 人组队，2 月 15 日报名截止。附 5 个参赛入口。"
        )
        self.assertEqual(self.draft["pic_crop_235_1"], "0_0_1_1")
        x, y, right, bottom = map(float, self.draft["pic_crop_1_1"].split("_"))
        self.assertEqual((y, right, bottom), (0, 1, 1))
        self.assertEqual(round((right - x) * covers.W), covers.H)
        lock = dict(
            self.rows[0],
            next_at="2027-01-05T00:00:00+08:00",
            venue="线上，1 月 4 日结束时锁队",
        )
        self.assertIn("1 月 4 日锁队", bulletin.share_digest(lock, 12))
        self.assertIn(
            "1 月 5 日报名截止",
            bulletin.share_digest(dict(lock, venue="线上", date_only=True), 1),
        )

    def test_layout(self):
        for groups in (self.rows, self.rows[1:]):
            result = bulletin.cards(dict(enumerate(groups)), self.now)
            page = BeautifulSoup(result["content"], "html.parser")
            self.assertNotIn("黑客松.com", page.text)
            self.assertNotIn("CC BY", page.text)
            sections = page.select('section[style*="border-left"]')
            self.assertGreaterEqual(len(sections), 2)
            for section in sections:
                self.assertIn("font-size:20px", section["style"])
            end = page.find("strong", string="查看全部进行中的比赛").find_parent(
                "section"
            )
            self.assertIn("margin:48px", end["style"])
            self.assertIsNotNone(end.find_previous_sibling().find("table"))

    def test_wechat_readback(self):
        wx = object.__new__(wechat.WeChat)
        expected = dict(self.draft, thumb_media_id="demo")
        rects = [
            dict(ratio="2.35_1", x1="0", y1="0", x2="1", y2="1"),
            dict(ratio="1_1", x1="0.574468", y1="0", x2="1", y2="1"),
        ]
        actual = dict(expected, cover_info={"crop_percent_list": rects[::-1]})
        with patch.object(wx, "call", return_value={"news_item": [actual]}):
            wx.verify("demo", expected, exact=True)
            for key, val in (("digest", "已改变"), ("cover_info", {})):
                with (
                    patch.dict(actual, {key: val}),
                    self.assertRaises(wechat.WeChatError),
                ):
                    wx.verify("demo", expected)
            rects[1]["x1"] = "0.25"
            with self.assertRaises(wechat.WeChatError):
                wx.verify("demo", expected)
