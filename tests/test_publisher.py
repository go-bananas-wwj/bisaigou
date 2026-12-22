from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock
import json, os, tempfile
import board, broadcast, daily, publisher, home_network
from sources import CN, Event
from wechat import WeChatError, WeChatRejected, WeChat


class Schedule(TestCase):
    def test_once_beijing(self):
        t = datetime(2026, 12, 23, tzinfo=CN)
        for m, expected in [
            (459, "status"),
            (460, "prepare"),
            (494, "prepare"),
            (495, "draft"),
            (509, "draft"),
            (510, "dispatch"),
            (524, "dispatch"),
            (525, "status"),
            (1077, "status"),
        ]:
            self.assertEqual(
                publisher.phase((t + timedelta(minutes=m)).astimezone(timezone.utc)),
                expected,
            )

    def test_cached_scan_does_not_collect_again(self):
        with closing(daily.database(":memory:")) as db:
            now = datetime.now(CN)
            event = Event(
                "https://example.org/e", "测试", "代码", "学生", "线上", "测试"
            )
            with patch.object(
                daily, "collect", return_value=([event], {}, [])
            ) as collect:
                self.assertEqual(daily.collect_for_issue(db, now), [event])
                self.assertEqual(daily.collect_for_issue(db, now), [event])
                self.assertEqual(collect.call_count, 1)
                db.execute("delete from source_checks")
                with self.assertRaises(RuntimeError):
                    daily.collect_for_issue(db, now)
                self.assertEqual(collect.call_count, 1)

    def test_bad_modes_are_never_sends(self):
        with (
            patch.object(publisher, "broadcast") as send,
            tempfile.TemporaryDirectory() as d,
            patch.object(daily, "STATE", Path(d)),
        ):
            with self.assertRaises(broadcast.Hold):
                publisher.run("send-now")
            with self.assertRaises(broadcast.Hold):
                publisher.run("dispatch")
            publisher.run("status")
            send.assert_not_called()

    def test_draft_change(self):
        client = object.__new__(WeChat)
        payload = dict(
            title="标题",
            author="比赛狗",
            digest="摘要",
            content="<p>正文</p>",
            thumb_media_id="thumb",
        )
        with patch.object(
            client,
            "call",
            return_value={
                "news_item": [dict(payload, content="<p>正文</p><p>追加内容</p>")]
            },
        ):
            with self.assertRaises(WeChatError):
                client.verify("m", payload, exact=True)

    def test_domain_resolver(self):
        result = Mock(
            returncode=0,
            stdout="api.weixin.qq.com: 1.1.1.1 -- link: wifi\n  8.8.8.8 -- link: wifi\n 127.0.0.1\n",
        )
        with patch.object(home_network.subprocess, "run", return_value=result):
            self.assertEqual(
                home_network._resolve("api.weixin.qq.com", 0),
                ("1.1.1.1", "8.8.8.8"),
            )


class Delivery(TestCase):
    def setUp(self):
        self.db = daily.database(":memory:")
        self.addCleanup(self.db.close)
        self.now = datetime.now(CN)
        self.day = str(self.now.date())
        self.row = dict(
            entry="https://example.org/x",
            official="https://example.org/x",
            name="赛题",
            award="一等奖5000元",
            next_at=(self.now + timedelta(days=2)).isoformat(),
            domestic=True,
            status="可报名",
        )
        self.item = dict(
            title="稿件",
            author="比赛狗",
            content="内容",
            content_source_url=board.PUBLIC_URL,
        )
        self.db.execute(
            "insert into issues values(?,?,'verified','draft')",
            (self.day, json.dumps(self.item)),
        )
        self.db.execute(
            "insert into brief_inputs values(?,?)",
            (self.day, json.dumps({"rows": [self.row]})),
        )
        self.db.commit()
        self.calls = []
        self.wx = Mock()
        self.wx.call.side_effect = self.call
        self.wx.follower_count.return_value = 10
        self.submit_result = {"msg_id": 12345678}
        self.status = "SEND_SUCCESS"
        self.used = 0
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        for p in [
            patch.dict(
                os.environ, {"BISAIGOU_MASS": "enabled", "WECHAT_APPID": "test-app"}
            ),
            patch.object(daily, "STATE", Path(self.d.name)),
            patch.object(broadcast, "WeChat", return_value=self.wx),
            patch.object(publisher.sync_studio, "current", return_value=True),
            patch.object(publisher, "verify_codes"),
        ]:
            p.start()
            self.addCleanup(p.stop)
        self.snapshot()

    def snapshot(self):
        board.save_snapshot(
            Path(self.d.name) / "catalogue.json", {"one": self.row}, self.now
        )

    def call(self, ep, payload):
        self.calls.append(ep)
        if ep == "account/getaccountbasicinfo":
            return dict(
                nickname="比赛狗",
                appid="test-app",
                account_type=1,
                wx_verify_info={"qualification_verify": True},
            )
        if ep == "message/mass/speed/get":
            return {"speed": 1}
        if ep == "freepublish/batchget":
            return {"item": []}
        if ep == "openapi/quota/get":
            return {"quota": dict(used=self.used, remain=100 - self.used)}
        if ep == "message/mass/sendall":
            self.assertTrue(payload["filter"]["is_to_all"])
            self.assertEqual(payload["mpnews"]["media_id"], "draft")
            self.assertEqual(payload["clientmsgid"], "bisaigou-" + self.day)
            if isinstance(self.submit_result, Exception):
                raise self.submit_result
            return self.submit_result
        if ep == "message/mass/get":
            return {"msg_id": 12345678, "msg_status": self.status}
        self.fail(ep)

    def send(self, **kwargs):
        return broadcast.broadcast(self.db, self.day, guard=publisher.guard, **kwargs)

    def test_dry_run(self):
        self.assertEqual(self.send(check=True), "CHECKED")
        self.assertIsNone(broadcast.previous(self.db, self.day))
        self.assertNotIn("message/mass/sendall", self.calls)

    def test_published(self):
        self.assertEqual(self.send(), "SEND_SUCCESS")
        self.assertEqual(self.send(), "SEND_SUCCESS")
        self.assertEqual(self.calls.count("message/mass/sendall"), 1)

    def test_rejected(self):
        self.submit_result = WeChatRejected("message/mass/sendall", 45028, "quota")
        for _ in range(2):
            with self.assertRaises(broadcast.Hold):
                self.send()
        self.assertEqual(self.calls.count("message/mass/sendall"), 1)
        self.assertEqual(broadcast.previous(self.db, self.day)[1], "REJECTED:45028")

    def test_sending_then_failure(self):
        self.status = "SENDING"
        with self.assertRaises(broadcast.Pending):
            self.send()
        self.status = "SEND_FAIL"
        for _ in range(2):
            with self.assertRaises(broadcast.Hold):
                self.send()
        self.assertEqual(self.calls.count("message/mass/sendall"), 1)

    def test_send_lost(self):
        self.submit_result = WeChatError("timeout")
        for _ in range(2):
            with self.assertRaises(broadcast.Hold):
                self.send()
        self.assertEqual(self.calls.count("message/mass/sendall"), 1)

    def test_hold_for_nonzero_calls_and_unknown_status(self):
        self.used = 1
        with self.assertRaises(broadcast.Hold):
            self.send()
        self.assertNotIn("message/mass/sendall", self.calls)

    def test_expired_window(self):
        with self.assertRaises(broadcast.Hold):
            self.send(window=lambda now: False)
        self.assertNotIn("message/mass/sendall", self.calls)

    def test_stale_data(self):
        self.row["award"] = "已经变更"
        self.snapshot()
        with self.assertRaises(broadcast.Hold):
            self.send()
        self.assertNotIn("message/mass/sendall", self.calls)
