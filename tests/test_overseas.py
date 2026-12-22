from datetime import datetime, timedelta
from pathlib import Path
import json
import tempfile
from unittest import TestCase
from unittest.mock import patch, Mock
from contextlib import closing

from bs4 import BeautifulSoup
import board, bulletin, daily, overseas, tech_events
from sources import CN


class OnlineReview(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 7, 40, tzinfo=CN)
        self.url = "https://example.devpost.com/"
        self.record = dict(
            entry=self.url,
            rules=self.url + "rules",
            name="Example Voice AI",
            organizer="Example",
            listed_award="现金奖项 1 项；平台标示总价值 $500（含非现金奖励时不等于现金总额）",
            task="开发一个线上智能助手。",
            audience="成年选手",
            prize="一等奖 500 美元",
            online=True,
            mainland_entry=True,
            mainland_prize=True,
            checked_at=(self.now - timedelta(hours=12)).isoformat(),
            submission="2026-12-26T17:00:00-05:00",
        )
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "overseas.json"
        p = patch.object(overseas, "review_path", return_value=self.path)
        p.start()
        self.addCleanup(p.stop)
        overseas.install([self.record], self.now)

    def feed(self, **change):
        row = dict(
            url=self.url,
            title=self.record["name"],
            invite_only=False,
            open_state="open",
            displayed_location=dict(location="Online"),
            start_a_submission_url=self.url + "submit",
            submission_period_dates="Dec 20 - 26, 2026",
            organization_name="Example",
            prize_amount="$500",
            prizes_counts=dict(cash=1),
        )
        row.update(change)
        r = Mock()
        r.json.return_value = dict(
            meta=dict(per_page=1, total_count=1), hackathons=[row]
        )
        with (
            patch("sources.get", return_value=r),
            closing(daily.database(":memory:")) as db,
        ):
            items = tech_events.directory(self.now)
            return board.active_rows(db, items.values(), self.now)

    def test_review_matched_against_feed(self):
        rows = self.feed()
        row = next(iter(rows.values()))
        self.assertTrue(row["overseas"] and row["domestic"] and row["cash"])
        self.assertFalse(row["listing_only"])
        self.assertEqual(row["next_at"], "2026-12-27T06:00:00+08:00")
        self.assertEqual(row["official"], self.url)
        self.assertEqual(row["proof"], self.url + "rules")
        picked = bulletin.pick(rows, rows, self.now)
        a = bulletin.cards(picked, self.now)
        self.assertIn("今日精选 · 海外线上 · 7 天内截止", a["content"])
        self.assertIn("500 美元", a["content"])
        self.assertIn("成年选手", a["content"])
        self.assertNotIn("请按官网 Rules", a["content"])
        self.assertNotIn("今日新增", a["content"])
        self.assertEqual(a["content"].count("<img "), 1)

    def test_changed_or_closed_platform_record(self):
        for diff in [
            dict(organization_name="new"),
            dict(prize_amount="$900"),
            dict(title="different"),
            dict(submission_period_dates="Dec 20 - 27, 2026"),
            dict(open_state="closed"),
            dict(invite_only=True),
            dict(displayed_location=dict(location="Tokyo")),
        ]:
            rows = self.feed(**diff)
            self.assertFalse(bulletin.pick(rows, rows, self.now))

    def test_bad_reviews_never_enable_a_listing(self):
        for diff in [
            dict(mainland_prize=False),
            dict(mainland_entry=False),
            dict(online=False),
            dict(checked_at=(self.now - timedelta(hours=73)).isoformat()),
            dict(submission="2026-12-26T17:00:00"),
            dict(rules="https://example.org/"),
        ]:
            self.path.write_text(json.dumps([dict(self.record, **diff)]))
            rows = self.feed()
            self.assertFalse(bulletin.pick(rows, rows, self.now))

    def test_no_new_still_has_a_lead_and_qrs_in_order(self):
        rows = self.feed()
        for i in range(12):
            rows[i] = dict(
                name=f"编程比赛{i}",
                entry=f"https://example.org/{i}",
                status="可报名",
                cash=True,
                domestic=True,
                task="开发一个小工具。",
                award="冠军 5000 元",
                next_kind="registration",
                next_at="2026-12-31T00:00:00+08:00",
            )
        picked = bulletin.pick(
            rows, {}, self.now, last_seen={rows[0]["entry"]: "2026-12-22"}
        )
        self.assertNotIn(0, picked)
        draft = bulletin.cards(picked, self.now)
        html = BeautifulSoup(draft["content"], "html.parser")
        self.assertIn("今日精选", html.text)
        self.assertIn("正在进行", html.text)
        self.assertIn("海外线上", html.text)
        for web in (True, False):
            content = bulletin.cards(picked, self.now, web=web)["content"]
            self.assertNotIn("请按官网 Rules", content)
            self.assertIn("成年选手", content)
        self.assertNotIn("暂无", html.text)
        self.assertNotIn("新增", html.text)
        title, ordered = bulletin.arrange(picked, self.now)
        self.assertEqual(title, draft["title"])
        self.assertEqual(
            [i["src"] for i in html.select("img")],
            [bulletin.artwork(r)[2] for r in ordered],
        )
        self.assertEqual(len(ordered), len(picked))
        self.assertLessEqual(len(ordered), 12)
