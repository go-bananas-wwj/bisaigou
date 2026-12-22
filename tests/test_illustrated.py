from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import board
import daily
import illustrated
import wechat


class IllustratedTests(unittest.TestCase):
    def test_wechat_chinese_json_uses_utf8_in_both_directions(self):
        client = object.__new__(wechat.WeChat)
        response = Mock(
            content='{"title":"赛事日报"}'.encode("utf-8"), encoding="ISO-8859-1"
        )
        with patch.object(wechat.requests, "post", return_value=response) as post:
            result = client.call("draft/get", {"author": "比赛狗"})
        self.assertIn("比赛狗".encode("utf-8"), post.call_args.kwargs["data"])
        self.assertEqual(result["title"], "赛事日报")

    def test_frozen_inputs_survive_retry(self):
        with closing(daily.database(":memory:")) as db:
            illustrated.freeze(db, "2026-11-27", [{"entry": "https://example.org/a"}])
            original = db.execute("SELECT spec FROM brief_inputs").fetchone()
            illustrated.freeze(db, "2026-11-27", [{"entry": "https://example.org/b"}])
            self.assertEqual(
                original, db.execute("SELECT spec FROM brief_inputs").fetchone()
            )

    def test_upload_retry_and_exact_image_readback(self):
        article = {
            "title": "当日新增",
            "content_source_url": board.PUBLIC_URL,
            "content": '<p><img src="brief/page-01.jpg"></p><p><img src="brief/page-02.jpg"></p><p>赛事总表</p>',
        }
        day = "2026-11-27"
        with (
            tempfile.TemporaryDirectory() as folder,
            closing(daily.database(":memory:")) as db,
        ):
            root = Path(folder)
            (root / "cover").write_bytes(b"test")
            (root / "brief").mkdir()
            for n in (1, 2):
                (root / "brief" / f"page-{n:02d}.jpg").write_bytes(bytes([n]))
            db.execute("INSERT INTO issues VALUES(?,?,'ready',NULL)", (day, "{}"))
            wx = Mock(spec=wechat.WeChat)
            wx.find.return_value = None
            wx.cover.return_value = "cover"
            urls = [
                "https://mmbiz.qpic.cn/mmbiz_jpg/a/0",
                "https://mmbiz.qpic.cn/sz_mmbiz_jpg/b/0",
            ]
            wx.upload_body_image.side_effect = [
                urls[0],
                wechat.WeChatError("失去连接"),
                urls[1],
            ]
            wx.call.return_value = {"media_id": "draft"}
            with patch.object(wechat, "WeChat", return_value=wx):
                with self.assertRaises(wechat.WeChatError):
                    wechat.deliver(db, day, article, root / "cover", root)
                wx.call.assert_not_called()
                self.assertEqual(
                    wechat.deliver(db, day, article, root / "cover", root), "draft"
                )
            self.assertEqual(wx.upload_body_image.call_count, 3)
            endpoint, payload = wx.call.call_args.args
            self.assertEqual(endpoint, "draft/add")
            sent = payload["articles"][0]
            self.assertNotIn("brief/page-", sent["content"])
            for url in urls:
                self.assertIn(url, sent["content"])
            check = object.__new__(wechat.WeChat)
            shown = dict(
                sent,
                content=sent["content"]
                .replace('/0"', '/640"')
                .replace(" src=", " data-src="),
            )
            with patch.object(check, "call", return_value={"news_item": [shown]}):
                check.verify("draft", sent)
            broken = dict(sent, content=sent["content"].replace(urls[1], urls[0]))
            with patch.object(check, "call", return_value={"news_item": [broken]}):
                with self.assertRaisesRegex(wechat.WeChatError, "数量、顺序"):
                    check.verify("draft", sent)

    def test_non_local_images_never_enter_payload(self):
        with closing(daily.database(":memory:")) as db:
            with self.assertRaises(wechat.WeChatError):
                wechat.with_body_images(
                    db,
                    Mock(),
                    {"content": '<img src="https://outside.example/art.jpg">'},
                    Path("/tmp"),
                )
