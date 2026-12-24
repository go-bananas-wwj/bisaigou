"""Layout checks for the two-line native WeChat feed title and read count."""

from datetime import datetime
from pathlib import Path
import os
import tempfile
from unittest import TestCase
from unittest.mock import patch

from PIL import Image, ImageDraw

import covers
import demo_data
from sources import CN


class CoverLayout(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.plan = dict(
            day="2026-12-23",
            theme="build",
            tag="国际工程智能大赛",
            top="CAD → BIM",
            bottom="一等奖 2.5 万元",
            strap="报名截止",
        )

    def test_cover_has_no_baked_in_type(self):
        with (
            patch.dict(os.environ, {"BISAIGOU_ART_DIR": str(self.root)}),
            patch.object(
                ImageDraw.ImageDraw, "text", side_effect=AssertionError("text on cover")
            ),
        ):
            covers.draw(self.plan, self.root / "offline.jpg")
            Image.new("RGBA", (600, 600), (255, 0, 0, 255)).save(
                self.root / "build.png"
            )
            covers.draw(self.plan, self.root / "local.jpg")
            self.assertEqual(
                (self.root / "local.jpg").read_bytes(),
                covers.draw(
                    dict(
                        self.plan, top="禁止叠字", bottom="不显示金额", tag="不显示标签"
                    ),
                    self.root / "again.jpg",
                ).read_bytes(),
            )

    def test_landscape_fills_single_article_cover(self):
        art = self.root / "scene.png"
        im = Image.new("RGB", (1504, 640), (200, 200, 200))
        im.paste((160, 40, 20), (1050, 60, 1350, 440))
        im.save(art)
        with patch.object(
            ImageDraw.ImageDraw, "text", side_effect=AssertionError("text on cover")
        ):
            path = covers.draw(self.plan, self.root / "out.jpg", artwork=art)
        with Image.open(path) as cover:
            self.assertEqual(cover.size, (1504, 640))
            self.assertGreater(cover.getpixel((20, 560))[0], 120)
            self.assertGreater(cover.getpixel((1150, 220))[0], 140)
            self.assertLess(cover.getpixel((1150, 220))[1], 65)

    def test_short_subjects_stand_alone(self):
        spec = demo_data.edition(datetime(2026, 12, 23, 8, tzinfo=CN))
        hero = spec["rows"][0]
        for task, expected in [
            ("用 CAD 图纸重建 BIM 模型。", "CAD → BIM"),
            ("从 PNG 重建 SVG 矢量图。", "PNG → SVG"),
        ]:
            row = dict(hero, stage="", task=task, title="国际工程智能大赛 · 赛题")
            plan = covers.make_plan(dict(spec, rows=[row]), row["title"])
            self.assertEqual(plan["top"], expected)
            self.assertEqual(plan["tag"], "国际工程智能大赛")
        self.assertEqual(
            covers.make_plan(dict(spec, rows=[hero]), hero["title"])["top"], "48GB 显存"
        )
