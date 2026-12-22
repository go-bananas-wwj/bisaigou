from datetime import datetime
from unittest import TestCase

from bs4 import BeautifulSoup

import board, bulletin, demo_data, publisher
from broadcast import Hold
from sources import CN


class ArticleLinks(TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 23, 8, tzinfo=CN)
        self.spec = demo_data.edition(self.now)
        for i, row in enumerate(self.spec["rows"]):
            row["id"] = f"{i:020x}"
            row["official"] = row["entry"] + "?a=1&b=2"
        self.spec["rows"].reverse()
        self.rows = dict(enumerate(self.spec["rows"]))
        self.ordered = bulletin.arrange(self.rows, self.now)[1]
        self.article = bulletin.cards(self.rows, self.now)
        self.soup = BeautifulSoup(self.article["content"], "html.parser")

    def test_shared_card_layout_and_links(self):
        for web in (False, True):
            page = BeautifulSoup(
                bulletin.cards(self.rows, self.now, web=web)["content"], "html.parser"
            )
            self.assertNotIn("https://", page.get_text())
            self.assertNotIn("复制", page.get_text())
            codes = page.select("img")
            self.assertEqual(len(codes), len(self.ordered))
            for code, r in zip(codes, self.ordered):
                left, right = code.find_parent("tr").select("td")
                self.assertIn("text-align:left", left["style"])
                for cell in (left, right):
                    self.assertIn("vertical-align:top", cell["style"])
                self.assertIn(bulletin.one_sentence(r), left.text)
                self.assertIn("截止", left.text)
                self.assertIn(r["prize"], left.select_one('p[style*="#b52b20"]').text)
                self.assertEqual(code["src"], bulletin.artwork(r)[2])
                if web:
                    link = right.select_one("img + p a")
                    self.assertEqual(link["href"], r["official"])
                    self.assertEqual(link.text, "点击跳转 ↗")
                else:
                    self.assertIn("长按识别", right.text)
                    self.assertFalse(right.select("a"))
            if not web:
                publisher.verify_links(page, self.ordered)

    def test_wechat_blocks_unexpected_links_and_empty_buttons(self):
        for markup in (
            '<a href="https://example.org">恶意替换</a>',
            "<p>https://example.org</p>",
            "<p>点击跳转 ↗</p>",
            "",
        ):
            soup = BeautifulSoup(str(self.soup) + markup, "html.parser")
            if not markup:
                soup.find(string="长按识别").extract()
            with self.assertRaises(Hold):
                publisher.verify_links(soup, self.ordered)

    def test_reader_link_uses_ordered_ids_only(self):
        url = self.article["content_source_url"]
        expected = ".".join(r["id"] for r in self.ordered)
        self.assertEqual(url, board.PUBLIC_URL + "?picks=" + expected)
        preview = BeautifulSoup(bulletin.preview(self.spec), "html.parser")
        self.assertEqual(preview.find("a", string="阅读原文")["href"], url)
        self.assertEqual(
            [im.find_next_sibling("p").a["href"] for im in preview.select("img")],
            [r["official"] for r in self.ordered],
        )
        self.assertEqual(
            board.issue_url([{"id": "https://example.org/"}]), board.PUBLIC_URL
        )
        self.assertFalse(board.safe_url("https://a.org/\\bad"))
        self.assertFalse(board.safe_url("https://a.org/\nother"))
