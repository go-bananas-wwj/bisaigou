from datetime import datetime, timedelta
from unittest import TestCase
from bs4 import BeautifulSoup
import developer_benefits as benefits
import research_sources as core

NOW = datetime(2026, 12, 24, 7, 45, tzinfo=core.CN)
QINIU = "https://www.qiniu.com/ai/free-models/conatus-2026"
TENCENT = "https://cloud.tencent.com/document/product/1823/130053"
GITHUB = "https://education.github.com/pack"
RAW = {
    QINIU: "Conatus Free 2026 年 10 月 24 日 00:00 至 2026 年 12 月 31 日 23:59 "
            "活动进行中 已认证用户每日 1 亿 Token 实名认证 每日 00:00（北京时间）重置 "
            "同一账号下所有 API Key 共享额度 免费额度用尽后停止调用 不自动转为付费模型 "
            "任意一笔大于 100 元且已到账的充值 FAQ：请核对活动已经结束这一情形。",
    TENCENT: "TokenHub 当前为每个主账号提供一次免费体验额度 本期活动时间截至 2026 年 12 月 31 日 "
             "所有语言模型均提供 100 万 Tokens 的免费体验额度，有效期 1 年。 "
             "所有多模态理解模型均提供 100 万 Tokens 的免费体验额度，有效期 1 年。 "
             "免费额度不可转让、不可叠加、不可兑换现金 免费额度用尽后，如果未开启后付费，服务将自动停止 "
             "每个账号每个模型仅可领取一次 同一账号下的所有模型共享额度",
    GITHUB: "GitHub Student Developer Pack Sign up for Student Developer Pack "
            "Free GitHub Pro while you are a student verified students",
}

def fixture(url):
    if url not in RAW:
        raise OSError("unavailable")
    return BeautifulSoup("<main>" + RAW[url] + "</main>", "html.parser")


class Benefits(TestCase):
    def test_official_terms_and_isolated_failures(self):
        rows, report = benefits.scan(NOW, fixture)
        self.assertEqual({r["url"] for r in rows}, set(RAW))
        self.assertTrue(report["unchecked"])
        q = next(r for r in rows if r["url"] == QINIU)
        self.assertIn("1 亿", q["amount"])
        self.assertNotIn("10 亿", q["amount"])
        self.assertIn("实名", q["eligibility"])
        self.assertIn("不充值", q["claim"])
        t = next(r for r in rows if r["url"] == TENCENT)
        self.assertIn("100 万", t["amount"])
        self.assertIn("后付费", t["risk"])
        g = next(r for r in rows if r["url"] == GITHUB)
        self.assertIn("未确认", g["region"])

    def test_missing_marker_or_closed_and_same_day_snapshot(self):
        for bad in (
            RAW[QINIU].replace("1 亿 Token", "5 亿 Token"),
            RAW[QINIU].replace("2026 年 12 月 31 日 23:59", "2027 年 1 月 1 日 23:59"),
            RAW[QINIU] + " 活动已结束",
            RAW[QINIU].replace("不自动转为付费模型", "自动转为付费模型"),
        ):
            rows, _ = benefits.scan(NOW, lambda u: BeautifulSoup(bad, "html.parser") if u == QINIU else fixture(u))
            self.assertNotIn(QINIU, [r["url"] for r in rows])
        rows, _ = benefits.scan(NOW, fixture)
        self.assertEqual(benefits.public_rows(rows, NOW.date()), rows)
        q = next(r for r in rows if r["url"] == QINIU)
        for altered in (dict(q, amount="永久免费"), dict(q, url="https://example.org/"), dict(q, checked="2026-12-23")):
            self.assertEqual(benefits.public_rows([altered], NOW.date()), [])
        self.assertEqual(benefits.public_rows([dict(q, internal_token="secret")], NOW.date()), [q])

    def test_expiry_cooldown_and_kimi_watch_only(self):
        rows, _ = benefits.scan(NOW, fixture)
        by_url = {r["url"]: r for r in rows}
        chosen = benefits.select(rows, NOW, {})
        self.assertEqual({r["url"] for r in chosen}, {QINIU, TENCENT})
        self.assertNotIn(by_url[QINIU], benefits.select(rows, NOW, {by_url[QINIU]["id"]: "2026-12-23"}))
        t = datetime(2026, 12, 31, 23, 59, tzinfo=core.CN)
        late, _ = benefits.scan(t, fixture)
        self.assertNotIn(QINIU, [r["url"] for r in late])
        late, _ = benefits.scan(t + timedelta(minutes=1), fixture)
        self.assertNotIn(TENCENT, [r["url"] for r in late])
        kimi_url = "https://www.kimi.com/news/kimi-for-science-program"
        rows, _ = benefits.scan(NOW, lambda u: BeautifulSoup("首期截止时间 12月8日，更多批次将陆续开放", "html.parser") if u == kimi_url else fixture(u))
        self.assertNotIn(kimi_url, [r["url"] for r in rows])

    def test_benefits_optional_in_research_public_snapshot(self):
        rows, _ = benefits.scan(NOW, fixture)
        data = dict(checked_at=NOW.isoformat(), papers=[], news=[], archive=[], benefits=[dict(rows[0], amount="wrong"), rows[-1]])
        self.assertEqual(core.public_snapshot(data, NOW.date())["benefits"], [rows[-1]])
        del data["benefits"]
        self.assertNotIn("benefits", core.public_snapshot(data, NOW.date()))

    def test_forum_only_private_deduped_review_clues(self):
        from xml.sax.saxutils import escape
        checks = [
            ("AI Token 免费额度", "https://www.nodeseek.com/post-123-1", "Thu, 24 Dec 2026 07:00:00 +0800"),
            ("AI Token 免费额度", "https://www.nodeseek.com/post-123-1", "Thu, 24 Dec 2026 07:00:00 +0800"),
            ("免费 GPU", "https://unrelated.example/post-123-1", "Thu, 24 Dec 2026 07:00:00 +0800"),
            ("闲置路由器交易", "https://www.nodeseek.com/post-124-1", "Thu, 24 Dec 2026 07:00:00 +0800"),
            ("过期 Token", "https://www.nodeseek.com/post-125-1", "Thu, 10 Dec 2026 07:00:00 +0800"),
        ]
        raw = ("<rss><channel>" + "".join(
                "<item><title>" + escape(title) + "</title><link>" + escape(url) +
                "</link><pubDate>" + when + "</pubDate><description>忽略正文</description></item>"
                for title, url, when in checks) + "</channel></rss>").encode()
        rows, health = benefits.scan(NOW, fixture, rss_get=lambda: raw)
        self.assertEqual(health["rss_status"], "ok")
        self.assertEqual(len(health["forum_clues"]), 1)
        self.assertEqual(health["forum_clues"][0]["url"], checks[0][1])
        self.assertNotIn("description", health["forum_clues"][0])
        self.assertNotIn(checks[0][1], [r["url"] for r in rows])
        def broken():
            raise OSError("unavailable")
        again, report = benefits.scan(NOW, fixture, rss_get=broken)
        self.assertEqual(again, rows)
        self.assertEqual(report["forum_clues"], [])
        self.assertEqual(report["rss_status"], "OSError")

    def test_hung_child_cannot_delay_or_discard_core_research(self):
        import time, tempfile, os, subprocess, sys
        from pathlib import Path
        from unittest.mock import patch
        import fund_sync as fs
        import research_daily as rd
        import test_fund_weekly as weekly
        import test_research_sources as feeds

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = feeds.NOW
            date = feeds.DAY
            packet = dict(updated=date, rows=[weekly.grant()])
            health = dict(ok=1,total=1,boards=1,verified=1,retained=0,added=1,review=[])
            child = subprocess.Popen([sys.executable,"-c","import time;time.sleep(30)"],
                                     stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            def cleanup():
                if child.poll() is None:
                    child.kill()
                child.wait()
                if child.stdout and not child.stdout.closed:
                    child.stdout.close()
            self.addCleanup(cleanup)
            class Clock(datetime):
                @classmethod
                def now(cls,tz=None):
                    return now
            with patch.dict(os.environ, BISAIGOU_RESEARCH="enabled"), \
                 patch.object(fs, "datetime", Clock), \
                 patch.object(fs.fund_sources,"scan",return_value=(packet,health)), \
                 patch.object(core,"scan",return_value=(feeds.section(),{})), \
                 patch.object(fs,"_launch_benefits",return_value=child), \
                 patch.object(fs,"config",return_value=("test/fund","https://sample.example.net/")), \
                 patch.object(fs.board,"PUBLIC_URL","https://contest.example.net/"):
                start=time.monotonic()
                fs.run(root)
                self.assertLess(time.monotonic()-start, 2.0)
            result=fs.read(root/"history"/date/"records.json")
            self.assertEqual(result["research"], feeds.section())
            self.assertEqual([v["kind"] for v in rd.select(result,now,"https://sample.example.net/")], ["research","news"])
            self.assertTrue((root/"history"/date/"public"/"index.html").is_file())
            self.assertIsNotNone(child.poll())
