"""Regression controls for classifying listings and editions."""

from datetime import datetime, timedelta
import json
import unittest
from pathlib import Path
from competition_profile import AI, DATA, DEV, UCM, TC, MS, decorate, tracks, is_cash
import board, bulletin, demo_data
from web.build import render
from sources import CN


class ProfileTests(unittest.TestCase):
    def test_eligible_does_not_mean_in_china(self):
        row = dict(
            entry="https://sample.devpost.com/",
            name="Online AI Design",
            organizer="Devpost",
            task="Web",
            source="Devpost",
            listing_only=True,
            award="现金奖项 1 项",
        )
        decorate(row)
        self.assertFalse(row["domestic"])
        self.assertFalse(row["cash"])
        self.assertEqual(row["organizer"], "")
        self.assertIn(DEV, row["tracks"])
        self.assertIn(AI, row["tracks"])

    def test_cash_is_not_value(self):
        for text in [
            "奖金待定",
            "20,000 元等值 Token",
            "价值 5000 元",
            "非现金奖项 12 项",
            "报名费 20 元",
            "无现金奖励",
            "5,000 元代币",
            "专属积分",
        ]:
            self.assertFalse(is_cash(text), text)
        for text in [
            "第一名 8000 元",
            "单题最高 6.48 万元（税前）",
            "含现金奖励",
            "5,000 美元",
        ]:
            self.assertTrue(is_cash(text), text)

    def test_not_every_ai_string_is_a_track(self):
        self.assertNotIn(AI, tracks("Chair Design", "Open ended"))
        self.assertIn(AI, tracks("模型开发", "Machine Learning/AI"))
        self.assertIn(DATA, tracks("体育数据分析", "统计"))
        self.assertIn(DEV, tracks("Open Source", "Coding"))

    def test_course_requirement_and_host_role(self):
        test = decorate(
            dict(entry=TC + "532510", name="表格识别", award="一等奖 6000 元")
        )
        self.assertEqual(test["host_label"], "赛题方")
        self.assertTrue(test["domestic"])
        for n in ["532537", "532538"]:
            test = decorate(
                dict(
                    entry=TC + n,
                    name="工程测试",
                    award="本赛题奖金池 5 万元，一等奖 25,000 元（税前）",
                )
            )
            self.assertIn("同济大学", test["organizer"])
            self.assertIn("25,000", test["prize"])
            self.assertNotIn("5 万", test["prize"])

    def test_live_snapshot_structure(self):
        point = datetime(2027, 2, 1, 10, tzinfo=CN)
        data = dict(
            updated_at=point.isoformat(), results=demo_data.edition(point)["rows"]
        )
        html = render(data)
        embedded = html.split(
            '<script id="initial-catalogue" type="application/json">'
        )[1].split("</script>")[0]
        self.assertEqual(data, json.loads(embedded))
        self.assertEqual(
            len(data["results"]), len(set(r["id"] for r in data["results"]))
        )
        for row in data["results"]:
            self.assertTrue(row["tracks"] and row["title"] and row["award"])
            self.assertTrue(board.safe_url(row["entry"]))
            self.assertFalse(row["listing_only"] and row["domestic"])
            self.assertEqual(row["tracks"], decorate(row.copy())["tracks"])

    def test_past_edition_recap(self):
        at = datetime(2026, 12, 23, 8, tzinfo=CN)

        def make(days, name):
            return dict(
                entry="https://example.org/" + name,
                first_verified=(at.date() - timedelta(days=days)).isoformat(),
                status="可报名",
                name=name,
                award="5000 元",
                next_at="2027-02-01T00:00:00+08:00",
                next_kind="registration",
                task="每个栏目都显示简介",
                domestic=True,
                cash=True,
            )

        rows = {k: make(i, k) for i, k in enumerate(["new", "recent", "old"])}
        picked = bulletin.pick(rows, {"new": 1, "recent": 1}, at, [])
        self.assertEqual(
            [r["section"] for r in picked.values()], ["new", "yesterday", "ongoing"]
        )
        html = bulletin.cards(picked, at, web=True)["content"]
        self.assertEqual(html.count("每个栏目都显示简介"), 3)
        self.assertEqual(html.count("点击跳转"), 3)
        for r in rows.values():
            self.assertEqual(html.count(r["entry"]), 1)

    def test_recap_uses_actual_yesterdays_edition(self):
        spec = demo_data.edition(datetime(2026, 12, 22, 8, tzinfo=CN))
        spec["rows"] = [r for r in spec["rows"] if r["section"] != "yesterday"]
        carried = [r["entry"] for r in spec["rows"] if r["section"] == "ongoing"]
        previous_new = [r["entry"] for r in spec["rows"] if r["section"] == "new"]
        rows = {r["id"]: r for r in spec["rows"]}
        at = datetime(2026, 12, 23, 8, tzinfo=CN)
        sel = bulletin.pick(rows, {}, at, previous_new)
        yesterday = [r["entry"] for r in sel.values() if r["section"] == "yesterday"]
        self.assertEqual(previous_new, yesterday)
        self.assertCountEqual(
            [r["entry"] for r in sel.values() if r["section"] == "ongoing"], carried
        )
        self.assertFalse(any(r["section"] == "new" for r in sel.values()))
        self.assertTrue(all(r["domestic"] for r in sel.values()))
