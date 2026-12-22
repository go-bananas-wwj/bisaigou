import unittest, json
from datetime import datetime, timedelta
from pathlib import Path
from bs4 import BeautifulSoup
import bulletin, headlines, illustrated, daily, demo_data
from web.build import render
from sources import CN
from contextlib import closing


class HeadlineTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 22, 9, tzinfo=CN)
        self.row = dict(
            name="开源黑客松",
            cash=True,
            domestic=True,
            section="new",
            award="第一名 8,000 元和显卡",
            task="开发应用",
            stage="赛时每队独享 48GB 显存",
            next_kind="registration",
            next_at="2027-01-05T00:00:00+08:00",
        )

    def test_award_and_resource(self):
        result = headlines.choose([self.row], self.now)
        for part in ("48GB", "8000 元", "显卡", "黑客松"):
            self.assertIn(part, result)
        self.assertNotIn("新增", result)
        self.assertNotIn("48GB", headlines.choose([dict(self.row, stage="")], self.now))
        self.assertNotIn(
            "显卡",
            headlines.choose(
                [dict(self.row, award="第一名 8,000 元；第二名显卡")], self.now
            ),
        )

    def test_never_sum_pool_or_credits(self):
        for award in (
            "一等奖等值 5000 元 Token",
            "价值 5000 元的代金券",
            "报名费 5000 元",
            "5000 元非现金奖品",
        ):
            self.assertNotIn(
                "5000", headlines.choose([dict(self.row, award=award)], self.now)
            )
        result = headlines.choose(
            [dict(self.row, award="总奖金池 5 万元；一等奖 25,000 元（税前）")],
            self.now,
        )
        self.assertIn("2.5 万元（税前）", result)
        self.assertNotIn("奖金池", result)
        result = headlines.choose([dict(self.row, award="总奖金池 5 万元")], self.now)
        self.assertIn("总奖金池", result)
        self.assertNotIn("冠军", result)
        self.assertEqual(headlines.format_amount("12,345 元"), "12345 元")

    def test_no_cross_event_mix_and_no_repeat(self):
        a = dict(self.row, stage="")
        b = dict(self.row, name="程序设计大赛", award="一等奖 900 元")
        result = headlines.choose([a, b], self.now)
        self.assertNotIn("48GB", result)
        self.assertNotIn("900", result)
        self.assertNotEqual(result, headlines.choose([a, b], self.now, [result]))
        self.assertNotIn(
            "8000", headlines.choose([dict(a, section="ongoing"), b], self.now)
        )

    def test_new_unknown_contest_works_without_specific_template(self):
        r = dict(
            self.row,
            name="新作品挑战",
            task="用代码还原老照片。",
            award="一等奖 6000 元",
        )
        self.assertEqual(
            headlines.choose([r], self.now), "用代码还原老照片，一等奖 6000 元"
        )
        self.assertNotIn(
            "8000", headlines.choose([dict(self.row, listing_only=True), r], self.now)
        )
        self.assertNotIn(
            "8000",
            headlines.choose(
                [dict(self.row, next_at=self.now.isoformat()), r], self.now
            ),
        )

    def test_preview_matches_frozen_issue(self):
        spec = demo_data.edition(self.now)
        s = BeautifulSoup(bulletin.preview(spec), "html.parser")
        title = bulletin.cards(
            dict(enumerate(spec["rows"])), self.now, edition=spec["edition"]
        )["title"]
        self.assertEqual(s.h1.get_text(), title)
        self.assertNotIn("新增", title)
        self.assertIn("今日新增", s.main.get_text())
        self.assertIn(
            "21px",
            s.find("strong", string="示例云端黑客松").parent["style"],
        )
        self.assertIn(
            "12px",
            s.find("p", string=lambda text: text and "主办 · 示例组委会" in text)[
                "style"
            ],
        )
        self.assertLessEqual(len(title), 42)
        with closing(daily.database(":memory:")) as db:
            illustrated.freeze(
                db, "2026-12-22", spec["rows"], edition={"recent_titles": [title]}
            )
            a = json.loads(db.execute("select spec from brief_inputs").fetchone()[0])
            self.assertNotEqual(
                title,
                BeautifulSoup(bulletin.preview(a), "html.parser").title.get_text(),
            )

    def test_built_catalogue_never_fetches_hero_art(self):
        site = render(dict(updated_at=self.now.isoformat(), results=[]))
        self.assertNotRegex(
            site, r"<img\b|tech-panorama|spotlight\(|\.featured\b|精选比赛"
        )
        self.assertIn("eventList", site)
        self.assertIn("选择赛道", site)

    def test_rotate_story_even_when_other_titles_are_available(self):
        fresh = dict(self.row, name="开发者黑客松", section="new")
        alternate = dict(
            self.row,
            name="机器人碰撞赛",
            section="new",
            award="一等奖 3000 元",
            stage="",
            task="机器人避障",
        )
        first = headlines.choose([fresh, alternate], self.now)
        second = headlines.choose([fresh, alternate], self.now, [first])
        self.assertIn("开发者黑客松", first)
        self.assertIn("机器人碰撞赛", second)
        # Today's verified story is still preferred to an old event.
        again = headlines.choose(
            [fresh, dict(alternate, section="ongoing")], self.now, [first]
        )
        self.assertIn("开发者黑客松", again)
        self.assertNotEqual(again, first)

    def test_heat_does_not_invent_a_cutoff_or_prize(self):
        no_offer = dict(
            self.row, award="非现金奖项", stage="", task="开放主题", date_only=True
        )
        line = headlines.choose([no_offer], self.now)
        self.assertNotIn("00:00", line)
        self.assertNotIn("24:00", line)
        self.assertNotIn("8000", line)
        self.assertIn("1 月 5 日", line)
        other = dict(no_offer, name="A" * 150)
        self.assertLessEqual(len(headlines.choose([other], self.now)), headlines.LIMIT)
