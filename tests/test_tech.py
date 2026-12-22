from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch
import sources, tech_events, board, daily, bulletin


class TechTests(TestCase):
    def test_dates(self):
        for dates in [
            "Dec 01 - 24, 2026",
            "Nov 20 - Dec 24, 2026",
            "Nov 20, 2025 - Dec 24, 2026",
        ]:
            self.assertEqual(tech_events.devpost_end(dates), datetime(2026, 12, 24))

    def test_platform(self):
        now = datetime(2026, 12, 22, tzinfo=sources.CN)
        row = dict(
            url="https://m.devpost.com/",
            title="Test hackathon",
            invite_only=False,
            open_state="open",
            displayed_location=dict(location="Online"),
            start_a_submission_url="https://m.devpost.com/submit",
            submission_period_dates="Dec 20 - 26, 2026",
            prizes_counts=dict(cash=1, other=0),
            prize_amount="$500",
        )

        def response(rows):
            r = Mock()
            r.json.return_value = dict(
                meta=dict(per_page=3, total_count=6), hackathons=rows
            )
            return r

        with patch(
            "sources.get",
            side_effect=[
                response(
                    [
                        dict(row, invite_only=True),
                        dict(row, open_state="closed"),
                        dict(row, prizes_counts={}),
                    ]
                ),
                response(
                    [
                        row,
                        dict(row, url="https://fake.com/"),
                        dict(row, submission_period_dates="Dec 01 - 20, 2026"),
                    ]
                ),
            ],
        ) as get:
            events = tech_events.directory(now)
            self.assertEqual(get.call_count, 2)
            self.assertEqual(list(events), [row["url"]])
            db = daily.database(":memory:")
            rows = board.active_rows(db, events.values(), now)
            self.assertEqual(len(rows), 1)
            self.assertFalse(bulletin.pick(rows, rows, now))
            db.close()

    def test_catalogue_filters_closed_and_unrewarded(self):
        import tempfile
        import json
        from pathlib import Path

        now = datetime(2026, 12, 22, tzinfo=sources.CN)
        db = daily.database(":memory:")
        self.addCleanup(db.close)

        def event(k, award, end):
            return sources.Event(
                "https://example.org/" + k,
                k,
                "代码",
                "学生",
                "线上",
                "测试",
                registration=end + "T18:00:00+08:00",
                registration_open=True,
                award=award,
                final="2027-02-01T00:00:00+08:00",
            )

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(daily, "STATE", Path(tmp)),
        ):
            daily.update_catalogue(
                db,
                [
                    event("closed", "一等奖", "2026-12-21"),
                    event("unpaid", "", "2027-01-01"),
                    event("open", "冠军奖杯", "2027-01-01"),
                ],
                now,
            )
            rows = json.loads((Path(tmp) / "catalogue.json").read_text())["results"]
            self.assertEqual([r["name"] for r in rows], ["open"])
