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
        try:
            covers.font_path()
        except RuntimeError:
            self.skipTest("cover test requires a CJK font")

    def test_native_title_area_is_dark_even_with_white_art(self):
        art = self.root / "bright.png"
        Image.new("RGB", (768, 768), "white").save(art)
        for day in range(22, 22 + len(covers.PALETTES)):
            path = covers.draw(
                dict(self.plan, day=f"2026-12-{day}"),
                self.root / "out.jpg",
                artwork=art,
            )
            with Image.open(path) as cover:
                self.assertEqual(cover.size, (1504, 640))
                self.assertGreater(min(cover.getpixel((1120, 80))), 240)
                lower = cover.crop((0, covers.OVERLAY_TOP, covers.W, covers.H)).convert(
                    "L"
                )
                self.assertLessEqual(lower.getextrema()[1], 110)

    def test_text_is_confined_to_header_and_awards_do_not_repeat(self):
        calls = []
        original = ImageDraw.ImageDraw.text

        def record(draw, xy, text, *args, **kwargs):
            box = draw.textbbox(
                xy,
                text,
                font=kwargs["font"],
                stroke_width=kwargs.get("stroke_width", 0),
            )
            calls.append((text, box))
            return original(draw, xy, text, *args, **kwargs)

        with (
            patch.dict(os.environ, {"BISAIGOU_ART_DIR": str(self.root)}),
            patch.object(ImageDraw.ImageDraw, "text", record),
        ):
            covers.draw(
                dict(self.plan, top="国际工程智能挑战赛开发者创新赛题"),
                self.root / "offline.jpg",
            )
            Image.new("RGBA", (600, 600), (255, 0, 0, 255)).save(
                self.root / "build.png"
            )
            covers.draw(self.plan, self.root / "local.jpg")
        self.assertIn("CAD → BIM", [t for t, _ in calls])
        self.assertLessEqual(covers.TYPE_BOTTOM, covers.H * 0.4)
        for text, (_, _, x, y) in calls:
            self.assertLessEqual(x, covers.SQUARE_LEFT)
            self.assertLessEqual(y, covers.TYPE_BOTTOM)
            self.assertNotIn("一等奖", text)
            self.assertNotIn("截止", text)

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
