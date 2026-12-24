import unittest
from datetime import datetime
from bs4 import BeautifulSoup
from bulletin import cards, preview
from sources import CN


class BulletinTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2027, 2, 1, tzinfo=CN)
        self.row = dict(
            name="创意赛",
            source="高校",
            task="画一幅画",
            audience="大学生",
            status="可报名",
            next_kind="registration",
            next_at="2027-02-04T00:00:00+08:00",
            date_only=True,
        )

    def test_order_and_missing_fields(self):
        later = dict(
            self.row,
            name="代码赛",
            next_at="2027-02-05T13:00:00+08:00",
            date_only=False,
        )
        a = cards({0: later, 1: self.row}, self.now)
        self.assertEqual(a, cards({1: self.row, 0: later}, self.now))
        self.assertIn("创意赛", a["title"])
        self.assertNotIn("新增", a["title"])
        self.assertNotIn("奖励规则", a["content"])
        self.assertIn("13:00", a["content"])
        self.assertNotIn("00:00", a["content"])
        self.assertNotIn("算子", a["content"])

    def test_single(self):
        a = cards(
            {0: dict(self.row, name="<script>" + "长" * 70, award="总奖金 10 万元")},
            self.now,
        )
        self.assertNotIn("<script>", a["content"])
        self.assertLessEqual(len(a["title"]), 60)
        self.assertNotIn("单题最高", a["title"])
        self.assertIn("总奖金 10 万元", a["content"])

    def test_empty(self):
        with self.assertRaises(ValueError):
            cards({}, self.now)

    def test_two_columns(self):
        from bulletin import pick

        a = dict(self.row, award="一等奖")
        b = dict(self.row, name="摄影赛", award="总冠军 500 美元")
        rows = pick({"a": a, "b": b, "c": self.row}, {"a": a}, self.now)
        self.assertEqual(list(rows), ["a", "b"])
        text = cards(rows, self.now)["content"]
        self.assertEqual(text.count("摄影赛"), 1)
        self.assertIn("今日精选", text)
        self.assertNotIn("正在进行", text)
        self.assertIn("今日新增", text)
        self.assertNotIn(
            "今日新增", cards(pick({"a": a}, {}, self.now), self.now)["content"]
        )

    def test_yesterday_keeps_previously_featured_and_excludes_closed(self):
        from bulletin import pick

        a = dict(
            self.row, name="今日代码赛", first_verified="2027-02-01", award="一等奖"
        )
        b = dict(
            a,
            name="昨日赛事",
            first_verified="2027-01-31",
            entry="https://example.org/y",
            task="昨天的简短介绍。后续细节不展开。",
        )
        c = dict(a, name="上周比赛", first_verified="2027-01-25")
        d = dict(b, name="已截止", next_at="2027-01-31T23:00:00+08:00")
        rows = pick(dict(a=a, b=b, c=c, d=d), {"a": a}, self.now, [b["entry"]])
        self.assertEqual(
            [r["section"] for r in rows.values()], ["new", "yesterday", "ongoing"]
        )
        a = cards(rows, self.now)
        text = a["content"]
        self.assertTrue(
            text.index("今日新增") < text.index("昨日新增比赛") < text.index("正在进行")
        )
        self.assertIn("昨天的简短介绍", text)
        self.assertNotIn("后续细节不展开", text)
        self.assertNotIn("已截止", text)
        self.assertIn("查看全部进行中的比赛", text)
        self.assertIn("昨日赛事", text)
        self.assertNotIn("暂无", text)
        self.assertIn("昨日赛事", cards({"b": rows["b"]}, self.now)["title"])
        self.assertNotIn("今日新增", cards({"b": rows["b"]}, self.now)["title"])

    def test_no_yesterday(self):
        text = cards({"x": self.row}, self.now)["content"]
        self.assertNotIn("昨日暂无", text)

    def test_catalogue_hint_aligns_with_native_link(self):
        article = cards({0: self.row}, self.now)
        spec = dict(day=self.now.date().isoformat(), rows=[self.row])
        for html in (article["content"], preview(spec)):
            page = BeautifulSoup(html, "html.parser")
            heading = page.find("strong", string="查看全部进行中的比赛").parent
            self.assertIn("font-size:22px", heading["style"])
            hint = heading.find_next_sibling("p")
            self.assertIn("text-align:left", heading["style"])
            self.assertIn("text-align:left", hint["style"])
            self.assertTrue(hint.text.startswith("↙"))
            self.assertIn("点击左下角「阅读原文」", hint.text)
            self.assertFalse(hint.parent.select("a"))
        link = page.find("a", string="阅读原文")
        self.assertIn("text-align:left", link["style"])
        self.assertEqual(link["href"], article["content_source_url"])

    def test_ongoing_headline_precedes_new_without_being_relabelled(self):
        import bulletin

        new = dict(self.row, section="new", name="新增设计赛", award="证书奖")
        old = dict(
            self.row,
            section="ongoing",
            name="UCM 算子挑战赛",
            task="为推理开发算子",
            award="每题奖励最优团队",
            cash=True,
            prize="单题最高 64,800 元（税前）",
        )
        rows = {0: new, 1: old}
        title, ordered = bulletin.arrange(rows, self.now)
        self.assertEqual(ordered, [old, new])
        self.assertIn("UCM", title)
        body = cards(rows, self.now)["content"]
        self.assertLess(body.index("UCM"), body.index("今日新增"))
        self.assertEqual(body.count("UCM"), 1)
        self.assertEqual(old["section"], "ongoing")
