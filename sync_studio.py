"""Refresh the ModelScope static snapshot from the server's verified public feed."""

from datetime import datetime, timedelta
import json, os, tempfile, time, io
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.request import urlopen
import requests, re
import board

ROOT = Path(__file__).resolve().parent
STUDIO = os.getenv("BISAIGOU_STUDIO", "")
LIVE = board.PUBLIC_URL
SOURCE = os.getenv("BISAIGOU_CATALOG_API", "")
MARK = '<script id="initial-catalogue" type="application/json">'


def snapshot(html):
    return json.loads(html.split(MARK, 1)[1].split("</script>", 1)[0])


def current(expected):
    try:
        with urlopen(LIVE, timeout=12) as r:
            return snapshot(r.read().decode()) == expected
    except (OSError, ValueError, IndexError):
        return False


def update_repository(data, obj, trial=False):
    # Use the same per-process resolver as the feed collector and WeChat.
    from dulwich import porcelain
    from urllib3 import PoolManager

    if not re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_.-]+", STUDIO):
        raise RuntimeError("请设置 BISAIGOU_STUDIO=账号/创空间名")
    repo_url = "https://www.modelscope.cn/studios/" + STUDIO + ".git"
    with tempfile.TemporaryDirectory() as tmp, porcelain.clone(
        repo_url,
        tmp,
        depth=1,
        errstream=io.BytesIO(),
        pool_manager=PoolManager(timeout=25),
    ) as repo:
        path = Path(tmp) / "index.html"
        html = path.read_text()
        previous = snapshot(html)
        if datetime.fromisoformat(previous["updated_at"]) > datetime.fromisoformat(
            obj["updated_at"]
        ):
            raise RuntimeError("拒绝回退魔搭快照")
        if previous == obj and not trial:
            return
        start = html.index(MARK) + len(MARK)
        html = (
            html[:start]
            + data.decode().replace("<", r"\u003c")
            + html[html.index("</script>", start) :]
        )
        if snapshot(html) != obj:
            raise RuntimeError("快照内容不一致")
        path.write_text(html)
        js = Path(tmp) / "catalogue.json"
        js.write_bytes(data)
        if trial:
            print("试运行，已核验魔搭页面和新快照，未推送")
            return
        porcelain.add(repo, paths=[str(path), str(js)])
        author = "比赛狗 <bisaigou@localhost>".encode()
        revision = porcelain.commit(
            repo,
            message=("更新已核验赛事 " + obj["updated_at"][:10]).encode(),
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
        if account["Username"].lower() != STUDIO.split("/")[0].lower():
            raise RuntimeError("魔搭账号不匹配")
        result = porcelain.push(
            repo,
            repo_url,
            refspecs="refs/heads/master:refs/heads/master",
            username=account["Username"],
            password=account["AccessToken"],
            pool_manager=PoolManager(timeout=45),
            errstream=io.BytesIO(),
            outstream=io.BytesIO(),
        )
        if any((result.ref_status or {}).values()):
            raise RuntimeError("魔搭仓库拒绝更新")
        print("魔搭快照已提交", revision[:9].decode())


def run():
    if not board.safe_url(LIVE) or not board.safe_url(SOURCE) or "example.org" in LIVE:
        raise RuntimeError("请先设置赛事表、创空间与数据接口")
    state = Path(os.getenv("BISAIGOU_STATE", Path.home() / ".local/share/bisaigou"))
    data = (state / "catalogue.json").read_bytes()
    obj = json.loads(data)
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    updated = datetime.fromisoformat(obj["updated_at"])
    if (
        updated.date() != now.date()
        or updated > now + timedelta(minutes=1)
        or not obj["results"]
    ):
        raise SystemExit("没有当天有效快照，保留已发布页面")
    with urlopen(SOURCE, timeout=15) as r:
        if json.load(r) != obj:
            raise SystemExit("公开数据与服务器不一致，请检查同步服务")
    print("数据核验", updated, len(obj["results"]), "场")
    if current(obj):
        print("线上快照已核验")
        return
    from modelscope_hub import HubApi, RepoType

    try:
        update_repository(data, obj)
        if current(obj):
            print("线上快照已核验")
            return
        api = HubApi(
            endpoint="https://modelscope.cn", token=os.environ["MODELSCOPE_API_TOKEN"]
        )
        api.deploy_repo(STUDIO, repo_type=RepoType.STUDIO)
    except Exception as error:
        raise RuntimeError("魔搭同步失败：" + type(error).__name__) from None
    for _ in range(30):
        time.sleep(10)
        if current(obj):
            print("部署后核验成功")
            return
    raise SystemExit("部署后线上快照仍未同步")


if __name__ == "__main__":
    from home_network import configure

    configure()
    run()
