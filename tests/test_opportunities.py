from datetime import datetime, timedelta
from contextlib import closing
from unittest import TestCase
from unittest.mock import patch
from bs4 import BeautifulSoup
from io import BytesIO
from PIL import Image
import artwork_job, opportunities as op, board, bulletin, daily, demo_data


class Supplement(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 24, 8, tzinfo=op.CN)
        self.url = "https://www.kaggle.com/competitions/demo-a"
        self.k = dict(
            group="Kaggle",
            name="Kaggle · 样例",
            entry=self.url,
            organizer="Example",
            task="学习数据分析。",
            award="一等奖 100 美元",
            audience=op.NOTICE,
            venue="线上",
            deadline="2027-01-03T23:59:00+00:00",
            checked_at=self.now.isoformat(),
            checks={self.url: ["Kaggle", "Demo"]},
        )

    def row(self, rec):
        with patch.object(op, "check_page"), closing(daily.database(":memory:")) as db:
            return next(
                iter(
                    board.active_rows(db, [op.event(rec, self.now)], self.now).values()
                )
            )

    def test_kaggle_separate_from_eligible_leads(self):
        kg = self.row(self.k)
        self.assertFalse(kg["domestic"])
        self.assertTrue(op.kaggle_notice(kg, self.now))
        self.assertEqual(kg["next_at"], "2027-01-04T07:59:00+08:00")
        self.assertFalse(bulletin.pick({0: kg}, {}, self.now))
        local = demo_data.edition(self.now)["rows"][0]
        rows = bulletin.pick(
            {0: kg, 1: local, 2: dict(kg, id="other")}, {1: local}, self.now
        )
        article = bulletin.cards(rows, self.now)
        self.assertEqual(article["content"].count(op.NOTICE), 1)
        self.assertNotIn("Kaggle", article["title"])
        self.assertFalse(op.kaggle_notice(dict(kg, proof=""), self.now))
        self.assertFalse(op.kaggle_notice(kg, self.now + timedelta(hours=73)))
        self.assertNotIn(
            0,
            bulletin.pick(
                {0: kg, 1: local}, {}, self.now + timedelta(hours=71, minutes=58)
            ),
        )

    def test_review_and_school_scope(self):
        entry = "https://example.edu.cn/contest"
        proof = "https://example.edu.cn/policy"
        record = dict(
            self.k,
            group=op.CAMPUS,
            name="大学生设计赛",
            entry=entry,
            audience="在校生",
            policy="推免参考 · 示例大学设计学院 2027 届仅限国赛一等奖",
            proof=proof,
            checks={entry: ["设计赛"], proof: ["推免"]},
        )
        r = self.row(record)
        self.assertTrue(r["domestic"])
        self.assertFalse(r["proof"])
        self.assertEqual(r["official"], entry)
        self.assertNotIn("推免", str(r))
        self.assertNotIn(proof, str(r))
        for web in (False, True):
            old = dict(r, stage=record["policy"], proof=proof)
            self.assertNotIn(record["policy"], bulletin.card(old, web))
            self.assertIn("在校生", bulletin.card(old, web))
        for kw in [
            dict(policy="推免保证加分"),
            dict(task="推免加分案例"),
            dict(proof=""),
            dict(checked_at="2026-12-11T08:00:00+08:00"),
            dict(entry="https://example.org/x"),
            dict(award="未公布"),
        ]:
            with self.assertRaises(ValueError):
                op.validate(dict(record, **kw), self.now)
        with (
            patch.object(op, "check_page", side_effect=ValueError),
            patch.object(op, "read", return_value=[self.k]),
        ):
            self.assertFalse(op.collect(self.now, []))

    def test_neutral_rows(self):
        spec = demo_data.edition(self.now)
        doc = BeautifulSoup(
            bulletin.cards(dict(enumerate(spec["rows"])), self.now)["content"],
            "html.parser",
        )
        for table in doc.select("table"):
            self.assertIn("background:#ffffff", table.parent["style"])
            self.assertIn("border-bottom:1px solid", table.parent["style"])
        self.assertEqual(
            len({s["style"] for s in doc.select('section[style*="border-left"]')}), 1
        )

    def test_wide_scene(self):
        scene = Image.linear_gradient("L").resize((1536, 656)).convert("RGB")
        for image, ok in [
            (scene, True),
            (Image.new("RGB", scene.size, "black"), False),
        ]:
            data = BytesIO()
            image.save(data, "PNG")
            if ok:
                artwork_job.validate_png(data.getvalue())
            else:
                with self.assertRaises(ValueError):
                    artwork_job.validate_png(data.getvalue())
