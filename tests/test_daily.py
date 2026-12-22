import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import board
import daily
import wechat
from sources import CN, Event, required


class DailyTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.cover = Path(scratch.name) / "mock.jpg"
        self.cover.write_bytes(b"synthetic")
        self.db = daily.database(":memory:")
        self.addCleanup(self.db.close)
        self.now = datetime(2026, 11, 26, 8, tzinfo=CN)
        self.day = self.now.date().isoformat()
        self.event = Event(
            "https://example.org/c",
            "高校赛",
            "算法任务",
            "学生",
            "线上",
            "组委会",
            "2026-11-25T18:00:00+08:00",
            "2026-11-30T17:00:00-08:00",
        )
        self.rows = board.active_rows(self.db, [self.event], self.now)
        self.draft = daily.article(self.rows, self.now)

    def test_ongoing_only_after_registration(self):
        record = next(iter(self.rows.values()))
        self.assertEqual(record["status"], "仅已报名")
        self.assertIn("2026-12-01T09:00", record["next_at"])
        self.assertFalse(board.new_items(self.db, self.rows, self.now))

    def test_defer_changed_evidence(self):
        with self.assertRaises(ValueError):
            required("作品延期至 12 月 15 日", ["11 月 30 日"])

    def test_two_days_and_no_repeat(self):
        event = Event(
            **dict(
                self.event.data(),
                url="https://example.org/new",
                name="另一场比赛",
                registration="",
                submission="2026-12-08T10:00:00+08:00",
            )
        )
        rows = board.active_rows(self.db, [event], self.now)
        self.assertEqual(
            len(board.new_items(self.db, rows, self.now + timedelta(days=1))), 1
        )
        self.assertFalse(board.new_items(self.db, rows, self.now + timedelta(days=2)))
        self.db.execute("UPDATE news_seen SET issue_day=?", (self.day,))
        self.assertFalse(board.new_items(self.db, rows, self.now + timedelta(days=1)))
        event.waiting = True
        self.assertFalse(board.active_rows(self.db, [event], self.now))
        event.result_url = event.url + "/winners"
        self.assertFalse(board.active_rows(self.db, [event], self.now))

    def test_duplicate_portals_and_old_deadline(self):
        other = Event(**dict(self.event.data(), url="https://example.org/mirror"))
        self.assertEqual(
            len(board.active_rows(self.db, [other, self.event], self.now)), 1
        )
        self.assertFalse(
            board.active_rows(
                self.db, [other, self.event], self.now + timedelta(days=30)
            )
        )

    def test_empty_news_has_directory_link(self):
        item = daily.article({}, self.now)
        self.assertIn("暂无", item["content"])
        self.assertEqual(item["content_source_url"], board.PUBLIC_URL)
        self.assertNotIn("<h2>", item["content"])

    def test_upgrade_keeps_baseline_out_of_news(self):
        self.db.execute(
            "INSERT INTO events VALUES(?,?,?,?)",
            (self.event.url, self.day, self.day, json.dumps(self.event.data())),
        )
        newcomer = Event(
            **dict(
                self.event.data(),
                url="https://example.org/fresh",
                name="新比赛",
                registration="",
            )
        )
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(daily, "STATE", Path(folder)),
        ):
            rows = daily.update_catalogue(self.db, [self.event, newcomer], self.now)
            selected = board.new_items(self.db, rows, self.now)
            self.assertEqual([r["name"] for r in selected.values()], ["新比赛"])
            self.assertEqual(len(rows), 2)
            before = (Path(folder) / "catalogue.json").read_bytes()
            with self.assertRaises(RuntimeError):
                daily.update_catalogue(self.db, [], self.now)
            self.assertEqual(before, (Path(folder) / "catalogue.json").read_bytes())

    def delivery(self, wx):
        patched = patch.object(wechat, "WeChat", return_value=wx)
        with patched:
            return wechat.deliver(self.db, self.day, self.draft, self.cover)

    def prepare(self):
        self.db.execute(
            "INSERT INTO issues VALUES(?,?,'ready',NULL)",
            (self.day, json.dumps(self.draft)),
        )
        wx = Mock()
        wx.find.return_value = None
        wx.cover.return_value = "cover-id"
        wx.call.return_value = {"media_id": "draft-id"}
        return wx

    def test_retry_after_success(self):
        wx = self.prepare()
        self.assertEqual(self.delivery(wx), "draft-id")
        self.assertEqual(self.delivery(wx), "draft-id")
        wx.call.assert_called_once()
        wx.verify.assert_called_once()

    def test_lost_response_then_reconcile(self):
        wx = self.prepare()
        wx.call.side_effect = wechat.WeChatError("通信异常")
        with self.assertRaises(wechat.WeChatError):
            self.delivery(wx)
        with self.assertRaises(wechat.WeChatError):
            self.delivery(wx)
        wx.find.return_value = "existing"
        self.assertEqual(self.delivery(wx), "existing")
        wx.call.assert_called_once()

    def test_resume_verification(self):
        wx = self.prepare()
        wx.verify.side_effect = [wechat.WeChatError("暂时无法读回"), None]
        with self.assertRaises(wechat.WeChatError):
            self.delivery(wx)
        self.assertEqual(self.delivery(wx), "draft-id")
        wx.call.assert_called_once()

    def test_one_snapshot_per_day_and_archive(self):
        event = Event(
            **dict(
                self.event.data(),
                submission=(datetime.now(CN) + timedelta(days=1)).isoformat(),
            )
        )
        today = datetime.now(CN).date().isoformat()
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(daily, "STATE", Path(folder)),
            patch.object(daily, "collect", return_value=([event], {}, [])) as source,
        ):
            daily.run(today, False)
            daily.run(today, False)
            source.assert_called_once()
            self.assertTrue((Path(folder) / "issues" / today / "index.html").is_file())
            with self.assertRaises(RuntimeError):
                daily.run("2020-01-01", False)


if __name__ == "__main__":
    unittest.main()
