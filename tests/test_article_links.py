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

    def test_anchors_and_plain_text_match_qr_order(self):
        codes = self.soup.select("img")
        self.assertEqual(len(codes), len(self.ordered))
        for code, r in zip(codes, self.ordered):
            a = code.find_parent("table").find_next_sibling("p").a
            self.assertEqual(a["href"], r["official"])
            self.assertEqual(a.text, r["official"])
            self.assertEqual(code["src"], bulletin.artwork(r)[2])
        publisher.verify_links(self.soup, self.ordered)
        for a in self.soup.select("a"):
            a.unwrap()
        publisher.verify_links(self.soup, self.ordered)
        with self.assertRaises(Hold):
            publisher.verify_links(self.soup, self.ordered[::-1])

    def test_substitution_extra_and_missing_address_are_blocked(self):
        for mutation in ("substitute", "add", "remove"):
            soup = BeautifulSoup(str(self.soup), "html.parser")
            if mutation == "substitute":
                soup.a["href"] = "https://example.org/other"
            elif mutation == "add":
                soup.append(soup.new_tag("a", href="https://example.org/other"))
            else:
                soup.a.decompose()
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
