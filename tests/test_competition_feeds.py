from contextlib import closing
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

import competition_feeds as feeds
import daily
import sources


class CompetitionFeedsTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 26, 8, tzinfo=sources.CN)

    def test_aliases_and_identity_query(self):
        self.assertEqual(
            feeds.canonical("https://modelscope.cn/competition/393"),
            feeds.canonical("https://modelscope.cn/events/393/介绍?from=list"),
        )
        self.assertEqual(
            feeds.canonical("https://events.waytoagi.com/events/test-e_123"),
            "https://events.waytoagi.com/events/e_123",
        )
        self.assertEqual(
            feeds.canonical("https://example.org/signup?id=4&utm_source=abc#top"),
            "https://example.org/signup?id=4",
        )
        self.assertFalse(feeds.canonical("https://someone@example.org/"))
        self.assertFalse(feeds.canonical("http://example.org/"))

    def test_index_flags_are_discovery_only(self):
        sample = dict(
            name="高校 AI 黑客松",
            url="https://example.org/competition",
            id="hk-1",
            publish_ready=True,
            mode="online",
            lifecycle="recruiting",
            deadline_kind="platform_close",
            deadline="2026-12-01",
        )
        feed = {
            "updated_at": self.now.isoformat(),
            "results": [
                sample,
                dict(sample, publish_ready=False),
                dict(sample, lifecycle="ended", end="2024-01-01"),
            ],
        }
        with patch.object(feeds, "public_json", return_value=feed):
            leads = feeds.index_leads(self.now)
            self.assertEqual(len(leads), 1)
            self.assertEqual(leads[0].kind, "platform_close")
            self.assertIn("/e/hk-1", leads[0].reference)
            feed["updated_at"] = "2025-01-01T00:00:00+08:00"
            with self.assertRaises(ValueError):
                feeds.index_leads(self.now)

    def test_global_licence_is_not_global_eligibility(self):
        for text in (
            "Dates Eligibility Prizes",
            "Teams must be enrolled at the local university. Grant a worldwide licence.",
        ):
            with self.assertRaises(ValueError):
                sources.international_eligibility(text)
        sources.international_eligibility(
            "Participation is international subject to standard eligibility exceptions."
        )

    def test_calendar_end_requires_matching_submission_period(self):
        url = feeds.WAY + "/events/e_123"
        event = {
            "@type": "Event",
            "name": "AI 创作赛",
            "url": url,
            "startDate": "2026-11-01T00:00:00+08:00",
            "endDate": "2026-12-06T23:59:00+08:00",
            "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode",
            "eventStatus": "https://schema.org/EventScheduled",
            "organizer": {"name": "主办方"},
        }
        text = "活动介绍 个人或不超过 3 人的团队均可参赛。须以 A 为核心生成工具，提交图片、提示词和说明。投稿时间：2026.11.01—12.05"
        markup = (
            '<script type="application/ld+json">'
            + json.dumps(event)
            + "</script><p>"
            + text
            + "</p>"
        )
        with patch.object(
            sources, "soup", return_value=BeautifulSoup(markup, "html.parser")
        ):
            with self.assertRaisesRegex(ValueError, "投稿期"):
                sources.way_event(url, self.now)
        with patch.object(
            sources,
            "soup",
            return_value=BeautifulSoup(
                markup.replace("—12.05", "—12.06"), "html.parser"
            ),
        ):
            self.assertIn("核心生成工具", sources.way_event(url, self.now).task)

    def test_scan_only_preserves_issue_and_records_provenance(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(daily, "STATE", Path(folder)),
        ):
            path = Path(folder) / "ledger.sqlite"
            today = datetime.now(sources.CN).date().isoformat()
            with closing(daily.database(path)) as db, db:
                db.execute(
                    "INSERT INTO issues VALUES(?,?,'verified','keep')", (today, "{}")
                )
            url = "https://example.org/"

            def fake(now, tracked, provenance):
                provenance[url] = {
                    "黑客松.com": feeds.Lead(
                        url, "线索", "https://example.org/feed", "rolling", ""
                    )
                }
                return [], {url: ("线索", "尚待核验")}, []

            with (
                patch.object(daily, "collect", side_effect=fake),
                patch.object(daily, "deliver") as deliver,
            ):
                daily.run(today, False, scan_only=True)
                deliver.assert_not_called()
            with closing(daily.database(path)) as db:
                self.assertEqual(
                    db.execute("SELECT article,status,media FROM issues").fetchone(),
                    ("{}", "verified", "keep"),
                )
                self.assertEqual(
                    db.execute("SELECT deadline_kind,status FROM discovery").fetchone(),
                    ("rolling", "review"),
                )
                self.assertEqual(
                    db.execute("SELECT count(*) FROM events").fetchone()[0], 0
                )
