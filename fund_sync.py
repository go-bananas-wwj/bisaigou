"""Collect and deploy only the fund Studio. No WeChat calls or message credentials."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import html
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime
from pathlib import Path

import requests
from sources import CN
import fund_sources
import home_network
import board

try:
    from bisaigou_site.build import ROOT as TEMPLATES, public
except ImportError:
    from web.build import ROOT as TEMPLATES, public

TAG = '<script id="fund-data" type="application/json">'
FILES = ("index.html", "funds.json", "README.md", "ICONS-LICENSE.txt")
PUBLIC_FIELDS = set("id type title host tags value money who how props url end".split())


def config():
    studio = os.getenv("BISAIGOU_FUND_STUDIO", "")
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", studio)
        or studio.lower() == os.getenv("BISAIGOU_STUDIO", "").lower()
    ):
        raise ValueError("请为基金指定独立的魔搭创空间")
    live = "https://" + studio.lower().replace("/", "-") + ".ms.show/"
    if live.rstrip("/") == board.PUBLIC_URL.rstrip("/"):
        raise ValueError("不可覆盖赛事站")
    return studio, live


def public_data(data):
    today = date.fromisoformat(data["updated"])
    seen = set()
    urls = set()
    rows = []
    for record in data["rows"]:
        if record["type"] == "check":
            continue
        if not PUBLIC_FIELDS <= record.keys() or record["type"] not in (
            "cn",
            "cas",
            "world",
        ):
            raise ValueError("基金记录不完整")
        r = {
            k: v
            for k, v in record.items()
            if k
            in PUBLIC_FIELDS
            | {
                "extra",
                "start",
                "checked",
                "first_seen",
                "time24",
                "local_date",
                "new_today",
                "retained",
            }
        }
        if (
            not re.fullmatch("[a-z0-9-]{1,32}", r["id"])
            or r["id"] in seen
            or r["url"] in urls
        ):
            raise ValueError("重复项目或无效编号")
        if not fund_sources.safe(r["url"]) or (
            "extra" in r and not fund_sources.safe(r["extra"])
        ):
            raise ValueError("基金指南网址不合规")
        if r.get("local_date") not in (None, "英国"):
            raise ValueError("未知原始时区")
        for key in ("start", "checked", "first_seen"):
            if key in r:
                date.fromisoformat(r[key])
        if not re.fullmatch(r"\d{4}-\d\d-\d\d(T\d\d:\d\d)?", r["end"]):
            raise ValueError("截止时间格式不正确")
        end = datetime.fromisoformat(r["end"]).date()
        if r.get("start", "") > r["end"] or r.get("checked", "") > str(today):
            raise ValueError("时间顺序异常")
        if end < today:
            continue
        seen.add(r["id"])
        urls.add(r["url"])
        rows.append(r)
    if not rows:
        raise ValueError("无可用基金项目")
    result = {"updated": str(today), "rows": rows}
    if "research" in data:
        import research_sources as feeds

        result["research"] = feeds.public_snapshot(data["research"], today)
    return result


def render_site(data, studio, live, contest):
    src = public_data(data)
    if not public(contest) or "example.org" in contest:
        raise ValueError("赛事广场链接未配置")
    snapshot = json.dumps(src, ensure_ascii=False, indent=2)
    page = (TEMPLATES / "funds.html").read_text()
    for key, value in (
        ("__CONTEST_SITE__", html.escape(contest)),
        ("__FUND_STUDIO__", "https://www.modelscope.cn/studios/" + studio),
        ("<!--STYLE-->", (TEMPLATES / "catalogue.css").read_text()),
        ("<!--ICONS-->", (TEMPLATES / "lucide.svg").read_text()),
        ("<!--JS-->", (TEMPLATES / "funds.js").read_text()),
        ("<!--DATA-->", snapshot.replace("<", r"\u003c")),
    ):
        if page.count(key) != 1:
            raise ValueError("缺少基金页模板标记")
        page = page.replace(key, value)
    readme = f"""---
license: apache-2.0
deployspec:
  entry_file: index.html
---
# 比赛狗 · 科研基金、期刊征稿与科教动态

[期刊征稿]({live}?view=calls) · [科教动态]({live}?view=news) · [开发者福利]({live}?view=benefits)

[浏览全部]({live}) · [中科院]({live}?scope=cas) · [国内]({live}?scope=cn) · [海外与国际合作]({live}?scope=world) · [在读博士]({live}?phd=1)

每天核对中科院研究所、高校、实验室、野外站和国内外资助机构的申报通知。只汇总公开信息，申请、时间及资格以官网最新指南为准。点击项目查看条件和原始通知。收藏仅保存在当前浏览器。

[赛事广场]({contest}) 单独维护。图标许可见 ICONS-LICENSE.txt。本站代码采用 Apache-2.0，相关公告权利归原发布方。
"""
    files = {
        "index.html": page.encode(),
        "funds.json": (snapshot + "\n").encode(),
        "README.md": readme.encode(),
        "ICONS-LICENSE.txt": (TEMPLATES / "ICONS-LICENSE.txt").read_bytes(),
    }
    for raw in files.values():
        if re.search(
            rb"ms-[a-f0-9-]{32,}|AccessToken|BEGIN PRIVATE KEY|/Users/|file://|/home/|WECHAT_APPSECRET|MODELSCOPE_API_TOKEN",
            raw,
            re.I,
        ):
            raise ValueError("公开基金文件含私有信息")
    return files


def snapshot(page):
    return json.loads(page.split(TAG, 1)[1].split("</script>", 1)[0])


def current(live, expected, *, verify_page=None):
    # Reuse the TLS connection for the HTML and JSON. Retry transport failures
    # on this read-only origin; never turn a semantic mismatch into a pass.
    with requests.Session() as session:
        for filename in ("", "funds.json"):
            for attempt in range(3):
                try:
                    with session.get(
                        live + filename, timeout=(5, 11), allow_redirects=False
                    ) as res:
                        if res.status_code != 200:
                            return False
                        if not filename:
                            if verify_page is not None and res.content != verify_page:
                                return False
                            if snapshot(res.content.decode("utf8")) != expected:
                                return False
                        elif res.json() != expected:
                            return False
                    break
                except (ValueError, IndexError, requests.exceptions.SSLError):
                    return False
                except requests.RequestException:
                    if attempt == 2:
                        return False
                    time.sleep(1 + attempt)
        return True


def push(studio, files):
    """Isolate the second Studio. Never replace unrelated files or update an older day."""
    from dulwich import porcelain
    from urllib3 import PoolManager

    if studio != config()[0] or set(files) != set(FILES):
        raise ValueError("创空间或文件清单不符")
    repo_url = "https://www.modelscope.cn/studios/" + studio + ".git"
    with (
        tempfile.TemporaryDirectory() as tmp,
        porcelain.clone(
            repo_url,
            tmp,
            depth=1,
            errstream=io.BytesIO(),
            pool_manager=PoolManager(timeout=25),
        ) as repo,
    ):
        root = Path(tmp)
        old = root / "index.html"
        if old.is_symlink() or (old.exists() and TAG not in old.read_text()):
            raise ValueError("远端不是基金站模板")
        if (
            old.exists()
            and snapshot(old.read_text())["updated"]
            > snapshot(files["index.html"].decode())["updated"]
        ):
            raise ValueError("线上基金数据更新，拒绝回退")
        changes = []
        for name, raw in files.items():
            p = root / name
            if p.is_symlink() or p.resolve().parent != root.resolve():
                raise ValueError("意外的远端文件类型")
            if not p.is_file() or p.read_bytes() != raw:
                p.write_bytes(raw)
                changes.append(str(p))
        if not changes:
            return
        porcelain.add(repo, paths=changes)
        author = "比赛狗 <bisaigou@localhost>".encode()
        day = json.loads(files["funds.json"])["updated"]
        rev = porcelain.commit(
            repo,
            message=("更新科研基金申报指南 " + day).encode(),
            author=author,
            committer=author,
        )
        response = requests.post(
            "https://www.modelscope.cn/api/v1/login",
            json={"AccessToken": os.environ["MODELSCOPE_API_TOKEN"]},
            timeout=20,
            allow_redirects=False,
        )
        response.raise_for_status()
        account = response.json()["Data"]
        if account["Username"].lower() != studio.split("/")[0].lower():
            raise RuntimeError("魔搭账号不匹配")
        res = porcelain.push(
            repo,
            repo_url,
            refspecs="refs/heads/master:refs/heads/master",
            username=account["Username"],
            password=account["AccessToken"],
            pool_manager=PoolManager(timeout=40),
            errstream=io.BytesIO(),
            outstream=io.BytesIO(),
        )
        if any((res.ref_status or {}).values()):
            raise RuntimeError("魔搭拒绝更新基金站")
        print("基金站已提交", rev[:9].decode(), flush=True)


def _deploy(studio):
    from modelscope_hub import HubApi, RepoType

    auth = os.environ["MODELSCOPE_API_TOKEN"]
    api = HubApi(endpoint="https://modelscope.cn", token=auth)
    api.deploy_repo(studio, repo_type=RepoType.STUDIO)


def sync(files):
    """A retry always checks the public site and reclones before any write.
    Only the static site is retried; these operations have no WeChat client.
    """
    from urllib3.exceptions import HTTPError as PoolError

    studio, live = config()
    data = json.loads(files["funds.json"])

    def matches():
        return current(live, data, verify_page=files["index.html"])

    for attempt in range(3):
        if matches():
            break
        try:
            # push() compares every file. After a lost push acknowledgement this
            # will see the same remote commit and will not submit it twice.
            push(studio, files)
            if matches():
                break
            _deploy(studio)
        except (requests.exceptions.SSLError, requests.HTTPError):
            raise
        except (requests.Timeout, requests.ConnectionError, PoolError, OSError) as exc:
            if attempt == 2:
                raise
            print("魔搭连接中断，稍后重查基金站", type(exc).__name__, flush=True)
            time.sleep(5 * (attempt + 1))
            continue
        # ModelScope may be serving the previous revision while building. Once
        # accepted, wait for this deployment and never submit it again here.
        for _ in range(24):
            time.sleep(8)
            if matches():
                break
        else:
            raise RuntimeError("基金站尚未发布新快照")
        break
    print("基金创空间首页和数据已通过匿名读回", len(data["rows"]), flush=True)


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2).encode())
    Path(f.name).replace(path)


def read(path):
    return json.loads(path.read_text())


def _launch_benefits():
    """Isolated, bounded enrichment. Never hand the Studio token to the child."""
    allow = {"HOME", "PATH", "LANG", "TZ", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE",
             "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "BISAIGOU_RESOLVED"}
    try:
        return subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).with_name("developer_benefits.py"))],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            env={k: v for k, v in os.environ.items() if k in allow},
        )
    except OSError:
        return None


def _take_benefits(child, day):
    """Collect a completed child only; never wait on an optional source."""
    if child is None:
        return [], {"status": "unavailable"}
    try:
        if child.poll() is None:
            child.kill()
            return [], {"status": "not_ready"}
        if child.returncode:
            return [], {"status": "unavailable"}
        raw, _ = child.communicate(timeout=0.1)
        if not raw or len(raw) > 100_000:
            return [], {"status": "invalid"}
        result = json.loads(raw)
        import developer_benefits
        return developer_benefits.public_rows(result["rows"], day), result["health"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return [], {"status": "unavailable"}
    finally:
        if child.poll() is None:
            child.kill()
        # Reap only a promptly terminating child; no network or wait on its
        # worker threads is part of the critical path.
        try:
            child.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            pass
        if child.stdout:
            child.stdout.close()


def run(root, *, publish=False, force=False):
    home_network.configure()
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "funds.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        now = datetime.now(CN)
        day = now.date().isoformat()
        folder = root / "history" / day
        previous = (
            read(root / "latest.json") if (root / "latest.json").is_file() else None
        )
        cached = folder / "records.json"
        if force or not cached.is_file():
            seed = (
                read(root / "review.json")
                if (root / "review.json").is_file()
                else {"rows": []}
            )
            data, report = fund_sources.scan(seed, now, previous)
            for r in data["rows"]:
                if (
                    previous
                    and not r.get("retained")
                    and previous["updated"] != day
                    and r["first_seen"] == day
                ):
                    r["new_today"] = True
            write(folder / "report.json", report)
            write(cached, data)
        else:
            data = read(cached)
            report = read(folder / "report.json")
        if data["updated"] != day:
            raise ValueError("非今日基金快照")
        print(
            "基金采集",
            day,
            "读取公告栏",
            report["ok"],
            "/",
            report["total"],
            report["boards"],
            "已核对",
            report["verified"],
            "条，保留历史核验",
            report["retained"],
            "条，新收录",
            report["added"],
            "条，待核",
            len(report["review"]),
            flush=True,
        )
        if os.getenv("BISAIGOU_RESEARCH") == "enabled" and "research" not in data:
            # The core collection remains the critical path. Start optional
            # benefits in parallel and never wait for them at the publish gate.
            child = _launch_benefits()
            try:
                import research_sources as feeds

                notes = (
                    read(root / "news-review.json")
                    if (root / "news-review.json").is_file()
                    else {}
                )
                section, health = feeds.scan(
                    datetime.now(CN), (previous or {}).get("research"), notes
                )
                feeds.public_snapshot(section, now.date())
                data["research"] = section
                # Persist the core snapshot first, even if enrichment hangs,
                # is killed, or the parent reaches the morning hard deadline.
                write(cached, data)
                write(folder / "research-report.json", health)
                rows, benefit_health = _take_benefits(child, now.date())
                child = None
                if rows:
                    section["benefits"] = rows
                    write(cached, data)
                write(folder / "research-report.json", dict(health, benefits=benefit_health))
                print(
                    "学术快讯",
                    len(section["papers"]),
                    "项征稿",
                    len(section["news"]),
                    "条新闻",
                    flush=True,
                )
            except Exception as error:
                print(
                    "征稿和资讯采集异常",
                    type(error).__name__,
                    file=sys.stderr,
                    flush=True,
                )
            finally:
                if child is not None:
                    _take_benefits(child, now.date())
        files = render_site(data, *config(), board.PUBLIC_URL)
        for name, raw in files.items():
            path = folder / "public" / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            path.write_bytes(raw)
        if publish:
            sync(files)
            if datetime.now(CN).date().isoformat() != day:
                raise RuntimeError("日期已变，跳过当期")
            write(root / "latest.json", data)
            write(
                folder / "verified.json",
                dict(
                    day=day,
                    site=config()[0],
                    at=datetime.now(CN).isoformat(),
                    sha256=hashlib.sha256(files["index.html"]).hexdigest(),
                ),
            )


def scheduled(state):
    """Invoked only by the existing morning collector. No additional timer."""
    if os.getenv("BISAIGOU_FUNDS") != "enabled":
        return
    # No WeChat or data API credentials in the collection subprocess.
    allow = {
        "HOME",
        "PATH",
        "LANG",
        "TZ",
        "SSL_CERT_FILE",
        "REQUESTS_CA_BUNDLE",
        "PYTHONPATH",
        "PYTHONDONTWRITEBYTECODE",
        "BISAIGOU_RESOLVED",
        "BISAIGOU_PUBLIC_URL",
        "BISAIGOU_STUDIO",
        "BISAIGOU_FUND_STUDIO",
        "BISAIGOU_RESEARCH",
        "MODELSCOPE_API_TOKEN",
    }
    env = {
        k: v
        for k, v in os.environ.items()
        if k in allow
        or k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
    }
    now = datetime.now(CN)
    room = (
        now.replace(hour=8, minute=12, second=0, microsecond=0) - now
    ).total_seconds()
    if room < 75:
        print("临近备稿时间，跳过本次补采")
        return
    try:
        subprocess.run(
            [
                sys.executable,
                "-u",
                str(Path(__file__).resolve()),
                "--root",
                str(state / "funds"),
                "--publish",
            ],
            check=True,
            env=env,
            timeout=min(room, 900),
        )
    except (subprocess.SubprocessError, OSError) as e:
        print("基金未同步，赛事独立继续", type(e).__name__, file=sys.stderr, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="每日公开基金采集与魔搭更新，不投递微信")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--publish", action="store_true")
    p.add_argument(
        "--force", action="store_true", help="重新读取官网，通常只需复用当日结果"
    )
    a = p.parse_args()
    try:
        run(a.root, publish=a.publish, force=a.force)
    except Exception as exc:
        print(
            "基金同步中止",
            type(exc).__name__,
            str(exc) if type(exc) in (ValueError, RuntimeError) else "",
            file=sys.stderr,
        )
        sys.exit(1)
