import json, unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from daily import database, CN
from broadcast import broadcast, WeChatError


class Broadcast(unittest.TestCase):
    def setUp(self):
        self.db = database(":memory:")
        self.addCleanup(self.db.close)
        now = datetime.now(CN)
        self.day = now.date().isoformat()
        self.db.execute(
            "INSERT INTO issues VALUES(?, '{}','verified','test')", (self.day,)
        )
        self.db.execute(
            "INSERT INTO brief_inputs VALUES(?,?)",
            (
                self.day,
                json.dumps(
                    dict(
                        rows=[
                            dict(
                                status="可报名",
                                next_at=(now + timedelta(days=1)).isoformat(),
                            )
                        ]
                    )
                ),
            ),
        )
        self.db.commit()
        env = patch.dict(
            "os.environ", {"BISAIGOU_MASS": "enabled", "WECHAT_APPID": "test-app"}
        )
        env.start()
        self.addCleanup(env.stop)
        client = patch("broadcast.WeChat")
        self.wx = client.start().return_value
        self.addCleanup(client.stop)
        self.identity = dict(
            nickname="比赛狗",
            appid="test-app",
            wx_verify_info=dict(qualification_verify=True),
        )

    def run_day(self):
        broadcast(self.db, self.day)

    def test_once(self):
        self.wx.call.side_effect = [
            self.identity,
            {},
            dict(msg_id=42),
            dict(msg_status="SENDING"),
            dict(msg_status="SEND_SUCCESS"),
        ]
        self.assertRaises(WeChatError, self.run_day)
        self.run_day()
        self.run_day()
        self.assertEqual(
            sum(
                c.args[0] == "message/mass/sendall" for c in self.wx.call.call_args_list
            ),
            1,
        )

    def test_timeout(self):
        self.wx.call.side_effect = [self.identity, {}, WeChatError("timeout")]
        for _ in range(2):
            self.assertRaises(WeChatError, self.run_day)
        self.assertEqual(self.wx.call.call_count, 3)

    def test_denied(self):
        self.wx.call.return_value = {}
        self.assertRaises(WeChatError, self.run_day)
        self.assertEqual(self.wx.call.call_count, 1)

    def test_disabled(self):
        with patch.dict("os.environ", {"BISAIGOU_MASS": ""}):
            self.run_day()
        self.wx.call.assert_not_called()

    def test_empty(self):
        self.db.execute("UPDATE brief_inputs SET spec=?", ('{"rows":[]}',))
        self.assertRaises(WeChatError, self.run_day)
        self.wx.call.assert_not_called()
