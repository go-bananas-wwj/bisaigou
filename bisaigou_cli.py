"""Local entry points. Nothing publishes by default."""

import argparse, json, os
from datetime import datetime
from pathlib import Path


def demo(target):
    import board, bulletin, covers, demo_data
    from sources import CN

    try:
        from bisaigou_site.build import build
    except ImportError:
        from web.build import build
    now = datetime.now(CN)
    spec = demo_data.edition(now)
    rows = spec["rows"]
    target.mkdir(parents=True, exist_ok=True)
    bulletin.prepare(rows, target)
    article = bulletin.cards(dict(enumerate(rows)), now, edition=spec["edition"])
    covers.render(spec, article["title"], target)
    (target / "index.html").write_text(bulletin.preview(spec), encoding="utf-8")
    build({"updated_at": now.isoformat(), "results": rows}, target / "site")
    print("离线演示，无微信或发布操作")
    for name in ["index.html", "cover.jpg", "site/index.html"]:
        print((target / name).resolve())


def main():
    p = argparse.ArgumentParser(
        prog="bisaigou", description="比赛狗 · 赛事采集、选赛、微信排版与投递"
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="离线生成虚构示例，无需账号")
    d.add_argument("--out", type=Path, default=Path("demo-output"))
    c = sub.add_parser("cover", help="从选赛快照生成封面")
    c.add_argument("snapshot", type=Path)
    c.add_argument("--out", type=Path, default=Path("demo-output"))
    sub.add_parser("preview", help="采集并生成本地预览，不调用微信，不同步外部网站")
    sub.add_parser("draft", help="生成并写入微信草稿，不群发")
    sub.add_parser("check", help="仅核对今天的微信草稿或已有回执")
    sub.add_parser("status", help="查询群发回执，不提交消息")
    args = p.parse_args()
    if args.cmd == "demo":
        return demo(args.out)
    if args.cmd == "cover":
        import covers, bulletin
        from sources import CN

        spec = json.loads(args.snapshot.read_text())
        now = datetime.fromisoformat(spec["day"]).replace(tzinfo=CN)
        title = bulletin.cards(
            dict(enumerate(spec["rows"])), now, edition=spec.get("edition")
        )["title"]
        print(covers.render(spec, title, args.out))
        return
    import home_network

    home_network.configure()
    if args.cmd in ("preview", "draft"):
        if args.cmd == "preview":
            os.environ.pop("BISAIGOU_CATALOG_API", None)
            os.environ["BISAIGOU_STATE"] = os.getenv(
                "BISAIGOU_PREVIEW_STATE", "preview-output"
            )
        import daily

        return daily.run(datetime.now(daily.CN).date().isoformat(), args.cmd == "draft")
    import publisher

    return publisher.run(args.cmd)


if __name__ == "__main__":
    main()
