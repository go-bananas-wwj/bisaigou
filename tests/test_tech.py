from datetime import datetime
from unittest import TestCase
from unittest.mock import Mock, patch
import sources, tech_events, board, daily, bulletin


class TechTests(TestCase):
    def test_registration_is_not_the_submission_cutoff(self):
        url = sources.TC + "entrance/532510"
        labels = [
            "不允许多人组队",
            "通义千问",
            "一等奖1个，6000元",
            "不具备获奖资格",
            "实名认证",
            "赛季提交截止时间一般为最后一日中午12点",
            "选手需观看完课程后再行参赛",
            "仅能使用阿里云“通义千问”",
        ]
        registration = "2030-03-31T23:59:59+08:00"
        item = tech_events.tianchi(
            url, "532510", "测试赛", "。".join(labels), registration
        )
        for section in ("new", "yesterday", "ongoing"):
            html = bulletin.card(
                dict(
                    name="测试赛",
                    section=section,
                    next_at=registration,
                    next_kind="registration",
                    stage=item.stage,
                )
            )
            self.assertIn("报名截止 · 03/31 23:59", html)
            self.assertIn("赛季提交通常在最后一天中午截止", html)
            self.assertNotIn("03/31 12:00", html)
        with self.assertRaises(ValueError):
            tech_events.tianchi(
                url, "532510", "测试赛", "。".join(labels[:5]), registration
            )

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
