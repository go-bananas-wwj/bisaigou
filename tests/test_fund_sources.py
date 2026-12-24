from datetime import date, datetime, timedelta
import json, os
from pathlib import Path
import unittest
from unittest.mock import patch, Mock

from sources import CN
import fund_sources as fs
import fund_sync as sync
from fund_channels import CHANNELS

DATE = date(2030, 1, 2)
NOW = datetime(2030, 1, 2, 7, 40, tzinfo=CN)
INDEX = "https://institute.example.org/notices/"
URL = INDEX + "203001/guide.htm"
CHANNEL = ("cas", "示例研究所", INDEX)
TITLE = "示例技术全国重点实验室2030年度开放基金申请指南"
LIST = f'<a href="./203001/guide.htm">{TITLE}</a><a href="/news">新闻</a>'
TEXT = """现面向国内外科研人员开放课题申请。申请人须具有博士学位或中级及以上职称。每项课题资助金额为3-6万元。申请人须与实验室研究人员联合申请。申请人须在规定时间内下载并填写申请书，报所在单位同意，按要求签字盖章后提交电子版和纸质版。经费不外拨。研究期限为2030年3月1日至2031年2月28日。项目申请受理截止日期为2030年1月18日17:00。预计2030年2月8日前公布评审结果。"""
DOC = f"<h1>{TITLE}</h1><article>{TEXT}</article>"
LEAD = fs.Lead("cas", "示例研究所", URL, TITLE, INDEX)


class Sources(unittest.TestCase):
    def test_stable_registry(self):
        self.assertEqual(len(CHANNELS), len({u for _, _, u in CHANNELS}))
        self.assertGreaterEqual(sum(k == "cas" for k, _, _ in CHANNELS), 100)
        for k, n, u in CHANNELS:
            self.assertTrue(n and fs.safe(u), u)
            self.assertIn(k, {"cas", "world", "nsfc", "cn"})

    def test_dates(self):
        for text, expected in [
            ("年度申报截止日期为2030年1月5日。", (None, "2030-01-05", False, False)),
            (
                "请于2030年1月10日24：00前报送电子申请书。",
                (None, "2030-01-10", False, True),
            ),
            (
                "申请人须于2030年1月15日下午3时前将申请书发送至指定邮箱。",
                (None, "2030-01-15T15:00", False, False),
            ),
            (
                "提交时间：2030年1月7日至2030年1月17日。",
                ("2030-01-07", "2030-01-17", False, False),
            ),
            ("2030年1月19日前邮寄申请书。", (None, "2030-01-19", True, False)),
            (
                "截止时间为2030年1月5日17时00分。",
                (None, "2030-01-05T17:00", False, False),
            ),
            (
                "请在2030年1月20日17:30前，发送电子版申请书。",
                (None, "2030-01-20T17:30", False, False),
            ),
            (
                "申报截止时间：2030-02-05 16:30。",
                (None, "2030-02-05T16:30", False, False),
            ),
        ]:
            with self.subTest(text=text):
                self.assertEqual(fs.time_window(fs.compact(text), DATE), expected)

    def test_dates_require_evidence(self):
        for s in (
            "申请截止日期为2029年12月1日。",
            "本次研究期限为2030年1月1日至2030年12月31日。",
            "项目结题截止时间为2030年2月15日。",
            "受理截止日期为2030年2月30日。",
            "受理截止日期为2030年2月18日。电子版申报截止2030年2月16日。",
            "提交截止时间为2030年1月19日25:00。",
            "评审结果于2030年1月18日前公布。",
            "电子版申请截止时间为伦敦时间2030年1月20日16:00。",
        ):
            with self.subTest(s=s), self.assertRaises(ValueError):
                fs.time_window(fs.compact(s), DATE)

    def test_index_boundaries(self):
        bad = [
            "javascript:void(0)",
            "https://other.example.org/",
            "//localhost/",
            "//user:pass@institute.example.org/x",
            "/foo.pdf",
            "/link?next=https://example.org",
            "/x?credential=123",
        ]
        page = LIST + "".join(f'<a href="{url}">{TITLE}</a>' for url in bad)
        page += '<a href="other.htm">重点实验室开放基金申请指南建议征集</a>'
        page += '<a href="results.htm">示例开放课题申报结果公示</a>'
        page += '<a href="./203001/guide.htm#part">新一轮开放基金申请指南</a>'
        self.assertEqual(fs.links(CHANNEL, fs.soup_for(page), DATE), [LEAD])

    def test_new_auto_record(self):
        r = fs.extract(LEAD, fs.soup_for(DOC), DATE)
        self.assertEqual(r["value"], "3-6万元")
        self.assertEqual(r["end"], "2030-01-18T17:00")
        self.assertEqual(set(r["props"]), {"合作", "报销"})
        self.assertEqual(r["url"], URL)
        self.assertIn("博士", r["who"])
        self.assertIn("editor", r)

    def test_subject_excludes_closed_or_internal(self):
        for added in [
            "本次申报取消",
            "本次仅面向本校员工",
            "本项目为自筹经费课题",
            "项目申请截止时间为2030年1月12日",
        ]:
            with self.subTest(added=added), self.assertRaises(ValueError):
                fs.extract(
                    LEAD, fs.soup_for("<article>" + TEXT + added + "</article>"), DATE
                )

    def test_two_funding_levels_are_not_merged(self):
        r = fs.extract(
            LEAD,
            fs.soup_for(DOC.replace("3-6万元", "3-6万元。重点项目另有20万元")),
            DATE,
        )
        self.assertEqual(r["value"], "额度见指南")
        self.assertNotIn("editor", r)

    def test_defer_withheld_and_unchanged(self):
        seed = dict(
            rows=[
                dict(
                    type="check",
                    id="test",
                    host="示例",
                    title=TITLE,
                    url=URL,
                    end="2030-01-18",
                )
            ]
        )
        pages = {INDEX: LIST, URL: DOC}
        with self.assertRaises(RuntimeError):
            fs.scan(seed, NOW, channels=[CHANNEL], fetch=pages.__getitem__)
        data, report = fs.scan(
            dict(rows=[]), NOW, channels=[CHANNEL], fetch=pages.__getitem__
        )
        self.assertEqual(report["verified"], 1)
        self.assertEqual(data["rows"][0]["first_seen"], "2030-01-02")
        pages[INDEX] = '<a href="1">新闻</a><a href="2">通知</a>'
        tomorrow = NOW + timedelta(days=1)
        new, _ = fs.scan(
            dict(rows=[]), tomorrow, data, channels=[CHANNEL], fetch=pages.__getitem__
        )
        self.assertEqual(new["rows"][0]["checked"], "2030-01-03")
        self.assertEqual(new["rows"][0]["first_seen"], "2030-01-02")
        pages[URL] = DOC.replace("3-6万元", "5万元")
        modified, _ = fs.scan(
            dict(rows=[]), tomorrow, data, channels=[CHANNEL], fetch=pages.__getitem__
        )
        self.assertEqual(modified["rows"][0]["value"], "5万元")
        pages[URL] = "本次申报取消"
        with self.assertRaises(RuntimeError):
            fs.scan(
                dict(rows=[]),
                tomorrow,
                data,
                channels=[CHANNEL],
                fetch=pages.__getitem__,
            )

    def test_attachment_and_eligibility_change(self):
        r = dict(
            checks=["博士", "示例技术", "2030年1月18日"],
            url=URL,
            attachments=[{"url": URL}],
        )
        with self.assertRaises(ValueError):
            fs.reviewed(r, DOC, None, lambda *a: False, DATE)
        with self.assertRaises(ValueError):
            fs.reviewed(r, DOC.replace("博士", "中级"), None, lambda *a: True, DATE)

    def test_cannot_redirect_off_host(self):
        response = Mock(
            is_redirect=True, headers={"Location": "https://other.example.org/"}
        )
        client = Mock()
        client.get.return_value.__enter__ = Mock(return_value=response)
        client.get.return_value.__exit__ = Mock(return_value=False)
        with self.assertRaises(ValueError):
            fs._get(client, URL)
        self.assertEqual(client.get.call_count, 1)


class Studio(unittest.TestCase):
    def test_no_private_export(self):
        r = fs.extract(LEAD, fs.soup_for(DOC), DATE)
        r.update(
            title="</script><script>bad()</script>",
            checks=["private fact"],
            private="hidden",
        )
        files = sync.render_site(
            dict(updated=str(DATE), rows=[r]),
            "owner/funds",
            "https://funds.example.net/",
            "https://contests.example.net/",
        )
        page = files["index.html"].decode()
        self.assertNotIn("</script><script>bad", page)
        self.assertNotIn("private fact", page)
        data = json.loads(files["funds.json"])
        self.assertEqual(sync.snapshot(page), data)
        self.assertNotIn("editor", data["rows"][0])
        self.assertTrue("本期开放基金" in page)
        self.assertEqual(set(files), set(sync.FILES))

    def test_never_overwrite_competitions(self):
        with patch.dict(
            os.environ,
            dict(BISAIGOU_STUDIO="owner/main", BISAIGOU_FUND_STUDIO="OWNER/main"),
        ):
            with self.assertRaises(ValueError):
                sync.config()

    def test_empty_or_unsafe_stops_before_publish(self):
        r = fs.extract(LEAD, fs.soup_for(DOC), DATE)
        for rows in (
            [],
            [r, r],
            [dict(r, url="http://example.org/")],
            [dict(r, type="check")],
            [dict(r, url="https://example.org/?secret=value")],
        ):
            with self.assertRaises(ValueError):
                sync.public_data({"updated": str(DATE), "rows": rows})

    def test_schedule_filters_secrets(self):
        with (
            patch.dict(
                os.environ,
                dict(
                    WECHAT_APPSECRET="private",
                    BISAIGOU_CATALOG_KEY="private",
                    BISAIGOU_FUNDS="enabled",
                ),
            ),
            patch.object(sync, "datetime") as clock,
            patch.object(sync.subprocess, "run") as cmd,
        ):
            clock.now.return_value = NOW
            sync.scheduled(Path("/tmp/state"))
            self.assertNotIn("WECHAT_APPSECRET", cmd.call_args.kwargs["env"])
            self.assertNotIn("BISAIGOU_CATALOG_KEY", cmd.call_args.kwargs["env"])


class CrossCheck(unittest.TestCase):
    def setUp(self):
        self.scheme = (
            "Sino-British Fellowship Trust for researchers in China. "
            "New research collaborations. PhD or have equivalent research experience. "
            "Fixed or permanent contract. Natural sciences. Up to £3,000, up to £6,000, up to £12,000. "
            "Global Round 1 Open date 14 January 2030 Close date 11 March 2030."
        )
        self.calendar = "<table><tr><td>International Exchanges Global Round 1</td><td>14 January 2030</td><td>11 March 2030</td><td>2 June 2030</td></tr></table>"

    def test_preannouncement_two_sources(self):
        cache = {fs.ROYAL: "Status: Closed " + self.scheme, fs.CALENDAR: self.calendar}
        r = fs.royal_exchange(cache, DATE)
        self.assertEqual((r["start"], r["end"]), ("2030-01-14", "2030-03-11"))
        self.assertEqual(r["local_date"], "英国")
        self.assertNotIn("editor", r)
        with self.assertRaises(ValueError):
            fs.royal_exchange(cache, date(2030, 1, 16))
        cache[fs.ROYAL] = "Status: Open " + self.scheme
        self.assertEqual(fs.royal_exchange(cache, date(2030, 1, 17))["type"], "world")
        with self.assertRaises(ValueError):
            fs.royal_exchange(cache, date(2030, 3, 12))
        cache[fs.CALENDAR] = self.calendar.replace("11 March", "12 March")
        with self.assertRaises(ValueError):
            fs.royal_exchange(cache, DATE)

    def test_region_required(self):
        cache = {
            fs.ROYAL: self.scheme.replace("China", "Country"),
            fs.CALENDAR: self.calendar,
        }
        with self.assertRaises(ValueError):
            fs.royal_exchange(cache, DATE)

    def test_withdrawn_or_extended_even_with_original_terms(self):
        r = dict(checks=["博士", "示例技术", "2030年1月18日"], url=URL)
        for label in [
            "现申请截止时间延期至2030年1月28日。",
            "本通知作废",
            "本次申报取消",
        ]:
            with self.assertRaises(ValueError):
                fs.reviewed(r, DOC + label, None, None, DATE)

    def test_cas_quorum(self):
        channels = [
            ("cas", "研究所" + str(i), "https://lab" + str(i) + ".example.net/")
            for i in range(4)
        ]

        def unavailable(url):
            if url == channels[0][2]:
                return LIST
            raise TimeoutError()

        with self.assertRaisesRegex(RuntimeError, "来源过少"):
            fs.scan({"rows": []}, NOW, channels=channels, fetch=unavailable)

    def test_explicit_no_cooperation(self):
        r = fs.extract(
            LEAD,
            fs.soup_for(
                DOC.replace(
                    "须与实验室研究人员联合申请", "无须与实验室研究人员合作或联合申请"
                )
            ),
            DATE,
        )
        self.assertNotIn("合作", r["props"])

    def test_limit_and_annual_budget(self):
        r = fs.extract(
            LEAD, fs.soup_for(DOC.replace("3-6万元", "每年不超过10万元/年")), DATE
        )
        self.assertEqual(r["value"], "额度见指南")
        self.assertNotIn("editor", r)


class TransientFailure(unittest.TestCase):
    def test_retry_only_failed_host_and_preserve_input_order(self):
        visits = {}

        def visit(url):
            visits[url] = visits.get(url, 0) + 1
            if url.endswith("failed") and visits[url] == 1:
                raise fs.requests.ConnectTimeout()
            if url.endswith("bad"):
                raise ValueError("条件不明")
            return "ok"

        pages = [INDEX + "failed", INDEX + "stable", INDEX + "bad"]
        attempts = {}
        with patch.object(fs.time, "sleep"):
            results = list(fs.parallel(pages, visit, attempts=attempts))
        self.assertEqual([r[0] for r in results], pages)
        self.assertEqual(list(visits.values()), [2, 1, 1])
        self.assertEqual(attempts, visits)
        self.assertEqual(results[0][1], "ok")
        self.assertEqual(results[2][2], "条件不明")

    def test_same_day_failed_refresh_never_counts_as_new_verification(self):
        import fund_weekly

        a = fs.extract(LEAD, fs.soup_for(DOC), DATE)
        b = dict(a, url=INDEX + "other.htm", id="other", title="第二实验室")
        seed = {
            "rows": [
                dict(x, checks=["示例技术", "博士", "2030年1月18日"]) for x in (a, b)
            ]
        }

        def fetch(url):
            if url == b["url"]:
                raise fs.requests.ConnectTimeout()
            return LIST if url == INDEX else DOC

        with patch.object(fs.time, "sleep"):
            data, report = fs.scan(
                seed, NOW, {"rows": [a, b]}, channels=[CHANNEL], fetch=fetch
            )
        self.assertEqual(report["verified"], 1)
        self.assertEqual(report["retained"], 1)
        old = next(x for x in data["rows"] if x["id"] == "other")
        self.assertFalse(fund_weekly.eligible(old, NOW))
        self.assertTrue(old.get("retained"))

    def test_unreachable_stale_record_expires(self):
        a = fs.extract(LEAD, fs.soup_for(DOC), DATE)
        b = dict(
            a,
            url=INDEX + "expired.htm",
            id="other",
            title="过期记录",
            checked="2029-12-29",
        )
        seed = {
            "rows": [
                dict(x, checks=["示例技术", "博士", "2030年1月18日"]) for x in (a, b)
            ]
        }

        def fetch(url):
            if url == b["url"]:
                raise fs.requests.ConnectTimeout()
            return LIST if url == INDEX else DOC

        with patch.object(fs.time, "sleep"):
            data, report = fs.scan(
                seed, NOW, {"rows": [a, b]}, channels=[CHANNEL], fetch=fetch
            )
        self.assertEqual(report["retained"], 0)
        self.assertEqual([x["id"] for x in data["rows"]], [a["id"]])

    def test_validation_retries_only_transient_get(self):
        from unittest.mock import MagicMock

        page = (sync.TAG + '{"rows":[]}</script>').encode()
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 200
        response.content = page
        response.json.return_value = {"rows": []}
        with (
            patch.object(sync.requests, "Session") as client,
            patch.object(sync.time, "sleep"),
        ):
            get = client.return_value.__enter__.return_value.get
            get.side_effect = [fs.requests.ConnectTimeout(), response, response]
            self.assertTrue(
                sync.current(
                    "https://sample.example.org/", {"rows": []}, verify_page=page
                )
            )
            self.assertEqual(get.call_count, 3)
            get.reset_mock()
            get.side_effect = [response]
            self.assertFalse(
                sync.current(
                    "https://sample.example.org/",
                    {"rows": ["unexpected"]},
                    verify_page=page,
                )
            )
            self.assertEqual(get.call_count, 1)


class RecoverPublication(unittest.TestCase):
    files = {"funds.json": b'{"rows":[{}]}', "index.html": b"body"}

    def test_lost_response_readback_first(self):
        with (
            patch.object(
                sync,
                "config",
                return_value=("test/weekly", "https://sample.example.org/"),
            ),
            patch.object(sync, "current", side_effect=[False, True]) as current,
            patch.object(
                sync, "push", side_effect=sync.requests.ConnectTimeout()
            ) as push,
            patch.object(sync, "_deploy") as deploy,
            patch.object(sync.time, "sleep"),
        ):
            sync.sync(self.files)
            self.assertEqual(current.call_count, 2)
            push.assert_called_once()
            deploy.assert_not_called()

    def test_transient_network_error_then_push_once(self):
        with (
            patch.object(
                sync,
                "config",
                return_value=("test/weekly", "https://sample.example.org/"),
            ),
            patch.object(sync, "current", side_effect=[False, False, False, True]),
            patch.object(
                sync, "push", side_effect=[sync.requests.ConnectTimeout(), None]
            ) as push,
            patch.object(sync, "_deploy") as deploy,
            patch.object(sync.time, "sleep"),
        ):
            sync.sync(self.files)
            self.assertEqual(push.call_count, 2)
            deploy.assert_called_once()

    def test_semantic_errors_fail_closed(self):
        with (
            patch.object(
                sync,
                "config",
                return_value=("test/weekly", "https://sample.example.org/"),
            ),
            patch.object(sync, "current", return_value=False),
            patch.object(sync, "push", side_effect=ValueError("远端较新")) as push,
            patch.object(sync, "_deploy") as deploy,
            patch.object(sync.time, "sleep"),
        ):
            with self.assertRaises(ValueError):
                sync.sync(self.files)
            push.assert_called_once()
            deploy.assert_not_called()
