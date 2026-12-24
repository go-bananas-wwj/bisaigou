from datetime import date, datetime, timedelta
from unittest import TestCase
from unittest.mock import patch

from bs4 import BeautifulSoup
import research_sources as src

NOW = datetime(2030, 1, 2, 8, 30, tzinfo=src.CN)
DAY = str(NOW.date())
CALL = "Distributed Intelligence and Collaborative Inference for Foundation Models over Wireless Edge"
NOTICE = "博士硕士学位授予点合格评估办法发布"
URL = "https://www.moe.gov.cn/test/203001/t20300102_123.html"
LINK = src.INDEXES["network"] + "/distributed-inference"


def html(body):
    return BeautifulSoup(body, "html.parser")


def paper():
    doc = html(
        f"<h1>{CALL}</h1>Submission Deadline: 7 March 2030. Final Manuscript: 1 May 2030."
    )
    return dict(
        src.confirm_call("network", LINK, CALL, date(2030, 3, 7), doc, NOW), first=DAY
    )


def news_doc(pub=DAY, title=NOTICE, sentence=""):
    return html(
        f'<meta name="PubDate" content="{pub}"><h1>{title}</h1><div class="TRS_Editor">{sentence}文件说明评估适用情形和组织安排。'
        + ("请以主管部门正式文件为准。" * 9)
        + "</div>"
    )


def report():
    return src.read_news(URL, NOTICE, news_doc(), NOW, {})


def section():
    return dict(
        checked_at=NOW.isoformat(), papers=[paper()], news=[report()], archive=[]
    )


class Sources(TestCase):
    def test_initial_deadline_not_camera_ready_date(self):
        self.assertEqual(paper()["end"], "2030-03-07")
        for suffix in (
            "Submission Deadline: 8 March 2030",
            "Final Manuscript: 7 March 2030",
            "Submission Deadline: 7 March 2030. By invitation only.",
        ):
            doc = html("<h1>" + CALL + "</h1>" + suffix)
            self.assertIsNone(
                src.confirm_call("network", LINK, CALL, date(2030, 3, 7), doc, NOW)
            )
        self.assertIsNone(src.track("Invited papers only " + CALL))

    def test_no_external_redirects_or_tracking(self):
        for u in [
            "https://unrelated.invalid/x",
            "//other.example.org/a",
            "/a?token=1",
            "/a#b",
            "/a b",
            "javascript:void(0)",
        ]:
            self.assertFalse(src.https(LINK, u))
        self.assertEqual(src.https(LINK, "/a"), "https://www.comsoc.org/a")

    def test_rank_sources_and_private_fields(self):
        section_data = section()
        p = section_data["papers"][0]
        p["private_review"] = "no"
        public = src.public_snapshot(section_data, NOW.date())
        self.assertNotIn("private_review", str(public))
        self.assertIn("JCR Q1", public["papers"][0]["rank"])
        self.assertEqual(public["papers"][0]["year"], 2025)
        for k, v in [
            ("year", 2026),
            ("rank", "SJR Q1"),
            ("ranking", "https://example.com"),
            ("id", "fake"),
            ("title", "<script>"),
            ("end", DAY),
            ("cas", "其他分区"),
            ("scope", "推免政策"),
        ]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                src.public_snapshot(
                    dict(section_data, papers=[dict(p, **{k: v})]), NOW.date()
                )

    def test_cannot_fabricate_a_news_date_from_url(self):
        self.assertTrue(report())
        for stamp in (
            "",
            "2029-12-28",
            "2030-01-04",
            "2030-01-02 20:10:00",
            "2030-01-01 08时",
        ):
            self.assertIsNone(src.read_news(URL, NOTICE, news_doc(stamp), NOW, {}))
        self.assertFalse(src.read_news(URL, "教育部另有科技动态", news_doc(), NOW, {}))
        self.assertFalse(
            src.read_news(URL, NOTICE, news_doc(title="高校推免政策"), NOW, {})
        )
        for topic in (
            "高校保研加分办法",
            "高校招生简章",
            "创业大赛广告",
            "博士招聘通告",
        ):
            self.assertFalse(src.beat(topic))

    def test_editorial_note_bound_to_evidence(self):
        note = dict(
            markers=["评估适用情形"],
            headline="学位点合格评估有何变化？",
            summary="可阅读本次评估的适用情形和组织安排。",
            why="需留意执行时间和适用对象。",
        )
        r = src.read_news(URL, NOTICE, news_doc(), NOW, {URL: note})
        self.assertTrue(r["reviewed"])
        for field, value in [
            ("markers", ["不存在的事实"]),
            ("headline", "<b>篡改标题</b>"),
            ("why", "错误的保研加分解读"),
        ]:
            changed = src.read_news(
                URL, NOTICE, news_doc(), NOW, {URL: dict(note, **{field: value})}
            )
            self.assertFalse(changed["reviewed"])
        r = src.read_news(
            URL,
            NOTICE,
            news_doc(
                sentence="二是落实《中华人民共和国学位法》要求。研究工作得到中国科学院等的支持。"
            ),
            NOW,
            {},
        )
        self.assertNotIn("二是", r["summary"])
        self.assertNotIn("得到中国科学院", r["summary"])

    def test_failure_isolated_and_no_stale_republication(self):
        def fetch(url):
            if url == src.INDEXES["network"]:
                return html(
                    f'<table><tr><td><a href="{LINK}">{CALL}</a></td><td>draft</td><td>7 March 2030</td></tr></table>'
                )
            if url == LINK:
                return html(f"<h1>{CALL}</h1>Submission Deadline: 7 March 2030")
            raise OSError("no connection")

        data, stats = src.scan(NOW, previous=section(), get=fetch)
        self.assertTrue(stats["failed"])
        self.assertEqual(len(data["papers"]), 1)
        self.assertEqual(len(data["news"]), 0)
        self.assertEqual(data["archive"][0]["id"], src.unique(URL))
        self.assertEqual(src.public_snapshot(data, NOW.date())["news"], [])
        after, _ = src.scan(NOW + timedelta(days=15), data, get=fetch)
        self.assertEqual(after["archive"], [])

    def test_future_topics_match_directions_without_reusing_a_different_description(
        self,
    ):
        title = "Edge Computing and Learning Analytics for Higher Education"
        tags, scope, priority = src.track(title)
        self.assertIn("教育研究", tags)
        self.assertEqual(scope, title)
        self.assertIsNone(src.track("Selected papers on Artificial Intelligence"))
        self.assertIsNone(src.track("Journal office opening hours"))
        d = html(f"<h1>{title}</h1>Submission Deadline: 9 March 2030.")
        self.assertEqual(
            src.confirm_call("network", LINK, title, date(2030, 3, 9), d, NOW)["scope"],
            title,
        )
        closed = html(
            f"<h1>{title}</h1>Submission Deadline: 9 March 2030. Call is closed."
        )
        self.assertIsNone(
            src.confirm_call("network", LINK, title, date(2030, 3, 9), closed, NOW)
        )

    def test_official_policy_has_host_date_and_issuer(self):
        title = "关于开展数据赋能服务业扩能提质行动的通知"
        url = (
            "https://www.nda.gov.cn/sjj/zwgk/zcfb/0101/20300101000000000000000_pc.html"
        )
        doc = html(
            f'<meta name="PubDate" content="2030.01.01"><meta name="ArticleTitle" content="{title}"><meta name="ContentSource" content="国家数据局"><div class="detail"><div class="article">'
            + ("这是专用于测试的示例通知。" * 12)
            + "</div></div>"
        )
        r = src.read_news(url, title, doc, NOW, {})
        self.assertEqual(r["published"], "2030-01-01")
        self.assertEqual(r["topic"], "技术政策")
        doc.find("meta", attrs={"name": "ContentSource"})["content"] = "未核实来源"
        self.assertIsNone(src.read_news(url, title, doc, NOW, {}))
