from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import os, tempfile, unittest, json, subprocess, sys
from unittest.mock import patch, Mock
from bs4 import BeautifulSoup
from PIL import Image
import bulletin, covers, daily, demo_data, headlines, wechat
from sources import CN
from web.build import render
from tools.check_public import scan


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 8, tzinfo=CN)
        self.spec = demo_data.edition(self.now)
        self.rows = self.spec["rows"]

    def test_cycle_is_deterministic(self):
        title = headlines.choose(self.rows, self.now)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cover.jpg"
            try:
                covers.font_path()
            except RuntimeError:
                self.skipTest("cover test requires CJK font")
            covers.render(self.spec, title, d)
            blob = f.read_bytes()
            with Image.open(f) as im:
                self.assertEqual(im.size, (1504, 640))
            covers.render(self.spec, title, d)
            self.assertEqual(blob, f.read_bytes())
            covers.render(dict(self.spec, day="2026-12-24"), title, d)
            self.assertNotEqual(blob, f.read_bytes())

    def test_cover_uses_one_event_not_another(self):
        chosen = dict(
            self.rows[0], name="试验黑客松", title="试验黑客松", section="new"
        )
        other = dict(
            self.rows[1],
            stage="",
            title="绘图",
            award="一等奖 25,000 元（税前）",
            task="根据 CAD 重建 BIM 模型。",
            tracks=["AI / 大模型"],
        )
        s = dict(self.spec, rows=[other, chosen])
        gpu = covers.make_plan(s, headlines.choose([chosen], self.now))
        self.assertEqual(gpu["theme"], "gpu")
        self.assertIn("8000", gpu["strap"])
        self.assertNotIn("2.5", gpu["strap"])
        house = covers.make_plan(s, headlines.choose([other], self.now))
        self.assertEqual(house["theme"], "build")
        self.assertIn("2.5 万", house["bottom"])
        self.assertNotIn("48GB", house["bottom"])

    def test_cover_uploads_are_content_addressed(self):
        with (
            tempfile.TemporaryDirectory() as d,
            closing(daily.database(":memory:")) as db,
        ):
            path = Path(d) / "cover.jpg"
            client = Mock()
            client.find.return_value = None
            client.cover.side_effect = ["cover-first", "cover-second"]
            client.call.side_effect = [{"media_id": str(i)} for i in range(3)]
            db.execute("INSERT INTO settings values ('cover','legacy-static-id')")
            with patch.object(wechat, "WeChat", return_value=client):
                for i, buf in enumerate([b"first", b"second", b"second"]):
                    path.write_bytes(buf)
                    day = "2027-02-0" + str(i + 1)
                    db.execute(
                        "INSERT INTO issues VALUES(?, '{}','ready',NULL)", (day,)
                    )
                    wechat.deliver(
                        db, day, dict(content="<p>demo</p>", title="demo"), path
                    )
            self.assertEqual(client.cover.call_count, 2)
            self.assertEqual(
                [
                    c.args[1]["articles"][0]["thumb_media_id"]
                    for c in client.call.call_args_list
                ],
                ["cover-first", "cover-second", "cover-second"],
            )

    def test_ongoing_summaries_and_limit(self):
        rows = {
            str(x): dict(
                self.rows[3],
                name=f"作品{x}",
                title=f"作品{x}",
                entry=f"https://example.org/c/{x}",
                task=f"搭建小车{x}。不展开第二句。",
            )
            for x in range(12)
        }
        output = bulletin.pick(rows, {}, self.now)
        self.assertEqual(len(output), 8)
        html = bulletin.cards(output, self.now)["content"]
        self.assertEqual(html.count("搭建小车"), 8)
        self.assertNotIn("不展开第二句", html)
        self.assertEqual(len(BeautifulSoup(html, "html.parser").select("img")), 8)

    def test_demo_urls_and_html_boundaries(self):
        data = {
            "results": [{"title": "</script><script>bad()</script>"}],
            "updated_at": self.now.isoformat(),
        }
        site = render(data)
        self.assertNotIn("<script>bad()", site)
        self.assertNotIn("__PUBLIC_FEED__", site)
        for url in [
            "http://example.org/",
            "https://example.org/?key=123",
            "https://" + "name:pw" + "@example.org/",
        ]:
            with self.assertRaises(ValueError):
                render(data, api=url)

    def test_git_boundaries(self):
        for path in [
            ".env",
            "studio/index.html",
            "work/publish.py",
            "output/article.html",
            "tests/secrets.json",
            "state/ledger.sqlite",
            "cover.jpg",
            "deploy/real.env",
            "private/mascot.png",
        ]:
            self.assertTrue(scan(path, b"sample"))
        self.assertTrue(scan("board.py", b"WECHAT_APPSECRET=" + b"x" * 32))
        self.assertTrue(scan("README.md", b"gh" + b"p_" + b"Z" * 36))
        self.assertTrue(scan("README.md", b"ms-" + b"1" * 32))
        self.assertFalse(
            scan(".env.example", b"WECHAT_APPSECRET=''\nBISAIGOU_MASS=disabled")
        )

    def test_lead_and_all_qr_codes_are_for_the_same_order(self):
        weak = dict(
            self.rows[1],
            title="参赛示例",
            name="参赛示例",
            section="new",
            editor_order=0,
            award="证书奖励",
            cash=False,
        )
        hero = dict(self.rows[0], editor_order=1)
        rows = {0: weak, 1: hero}
        title, ordered = bulletin.arrange(rows, self.now)
        self.assertEqual(ordered, [hero, weak])
        self.assertIn("48GB", title)
        soup = BeautifulSoup(bulletin.cards(rows, self.now)["content"], "html.parser")
        self.assertEqual(
            [i["src"] for i in soup.select("img")],
            [bulletin.artwork(r)[2] for r in ordered],
        )
        self.assertNotIn("banner", str(soup))
        self.assertEqual(
            covers.make_plan({"rows": ordered, "day": self.spec["day"]}, title)[
                "theme"
            ],
            "gpu",
        )

    def test_reuse_qr_on_next_day(self):
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / "issues" / "first"
            new = Path(d) / "issues" / "second"
            row = self.rows[0]
            bulletin.prepare([row], old)
            with patch.object(
                bulletin.subprocess,
                "run",
                side_effect=AssertionError("must reuse validated QR"),
            ):
                bulletin.prepare([row], new)
            file = bulletin.artwork(row)[2]
            self.assertEqual((old / file).read_bytes(), (new / file).read_bytes())
            self.assertEqual(len(list(new.rglob("*.jpg"))), 1)

    def test_ongoing_reward_uses_the_current_contest_and_separates_fees(self):
        r = dict(
            self.rows[3],
            section="ongoing",
            award="每赛道一等奖为价值 5,000 元的 Token，非现金",
            prize="一等奖为等值 5,000 元的 Token",
            venue="线上，费用 50 元/人",
        )
        for web in (False, True):
            html = BeautifulSoup(bulletin.card(r, web=web), "html.parser")
            rewards = html.select('p[style*="#b52b20"] strong')
            self.assertEqual(len(rewards), 1)
            self.assertEqual(rewards[0].text, "一等奖为等值 5,000 元的 Token（非现金）")
            self.assertNotIn("费用", rewards[0].text)
            self.assertIn("费用 50 元/人", html.get_text())
            self.assertEqual(len(html.select("img")), 1)
        self.assertEqual(bulletin.reward_line({"award": ""}), "")
        self.assertIn("代金券", bulletin.reward_line({"award": "获 100 元代金券"}))
        self.assertNotIn("<script>", bulletin.reward_line({"prize": "<script>"}))
