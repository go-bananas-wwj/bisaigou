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
            headlines.choose([r], self.now), "用代码还原老照片！一等奖 6000 元"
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

    def test_one_hook_for_sglang_and_cover(self):
        import covers

        hero = dict(
            self.row,
            name="Build on SGLang 线上黑客松",
            award="第一名 8,000 元及 AMD Radeon RX 9070 XT 显卡",
        )
        second = dict(
            self.row,
            name="高德个人赛",
            task="用地图做 AI 应用",
            audience="个人赛",
            award="其他首席各获 5,000 元",
            stage="",
        )
        rows = [second, hero]
        line = headlines.choose(rows, self.now)
        self.assertEqual(line, "每队独享 48GB 显存！SGLang 黑客松冠军拿 8000 元和显卡")
        self.assertNotIn("高德", line)
        self.assertNotIn("截止", line)
        plan = covers.make_plan(dict(day="2026-12-22", rows=rows), line)
        self.assertIn("48GB", plan["bottom"])
        self.assertIn("8000", plan["strap"])
        self.assertIn("高德", headlines.choose(rows, self.now, [line]))

    def test_international_and_pool_hooks(self):
        item = dict(
            self.row,
            name="Cloud9 x JetBrains",
            task="用 JetBrains 开发电竞应用",
            award="三个赛道的一等奖各含 6,000 美元现金",
            stage="",
            section="overseas",
        )
        title = headlines.choose([item], self.now)
        self.assertEqual(title, "用 JetBrains 做电竞应用！三个赛道一等奖各拿 6000 美元")
        for amount in ("500 加元", "600 欧元", "800 英镑"):
            title = headlines.choose([dict(item, award="一等奖含 " + amount)], self.now)
            self.assertIn(amount, title)
            self.assertEqual(title.count("！"), 1)
        self.assertTrue(
            headlines.choose(
                [dict(item, award="总奖金池 5 万元")], self.now
            ).startswith("总奖金池 5 万元！")
        )

    def test_different_prize_tiers_do_not_share_a_gpu(self):
        import covers

        for sep in ["；", "，", "及"]:
            row = dict(self.row, award="第一名 8,000 元" + sep + "第二名显卡")
            line = headlines.choose([row], self.now)
            plan = covers.make_plan(dict(day="2026-12-22", rows=[row]), line)
            self.assertNotIn("显卡", line + plan["bottom"] + plan["strap"])

    def test_new_contest_reward_without_hype(self):
        row = dict(
            self.row,
            name="城市创意赛",
            stage="",
            task="作品需满足主办方要求。",
            award="一等奖 6000 元（税前）",
        )
        line = headlines.choose([row], self.now)
        self.assertEqual(line, "一等奖 6000 元（税前）！城市创意赛开放报名")
        self.assertNotIn(
            "报名", headlines.choose([dict(row, next_kind="submission")], self.now)
        )
        self.assertNotIn("6000", headlines.choose([dict(row, cash=False)], self.now))
