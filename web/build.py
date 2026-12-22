"""Build the static catalogue using only public settings, never credentials."""

import argparse, html, json, os
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


def public(value):
    if not value:
        return ""
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or any(c in value for c in ("\n", "\r", "<", ">", '"', "'", "\\"))
    ):
        raise ValueError("公开网址须为 HTTPS 且不能包含凭据或查询参数")
    return value


def render(data, api="", live="", backup=""):
    api, live, backup = map(public, (api, live, backup))
    page = (ROOT / "layout.html").read_text(encoding="utf-8")
    js = (ROOT / "catalogue.js").read_text(encoding="utf-8")
    js = js.replace("'__PUBLIC_FEED__'", json.dumps(api)).replace(
        "'__STUDIO_URL__'", json.dumps(live) if live else 'location.href.split("?")[0]'
    )
    for key, value in [
        ("<!--ICONS-->", (ROOT / "lucide.svg").read_text()),
        ("/*STYLE*/", (ROOT / "catalogue.css").read_text()),
        ("/*SCRIPT*/", js),
        (
            "<!--BACKUP-->",
            (
                f'<a href="{html.escape(backup)}" target="_blank" rel="noopener noreferrer">备用赛事表 ↗</a>'
                if backup
                else ""
            ),
        ),
        (
            "<!--DATA-->",
            json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
                "<", r"\u003c"
            ),
        ),
    ]:
        if page.count(key) != 1:
            raise ValueError("网页模板缺少必要标记")
        page = page.replace(key, value)
    return page


def build(data, target, **urls):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    page = render(data, **urls)
    (target / "index.html").write_text(page, encoding="utf-8")
    (target / "catalogue.json").write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    (target / "ICONS-LICENSE.txt").write_bytes(
        (ROOT / "ICONS-LICENSE.txt").read_bytes()
    )
    (target / "README.md").write_text(
        "---\nlicense: apache-2.0\ndeployspec:\n  entry_file: index.html\n---\n# 比赛狗 · 赛事广场\n",
        encoding="utf-8",
    )
    return target / "index.html"


def main():
    parser = argparse.ArgumentParser(description="构建静态赛事库（不联网）")
    parser.add_argument("--source", type=Path, default=Path("studio/catalogue.json"))
    parser.add_argument("--out", type=Path, default=Path("studio"))
    args = parser.parse_args()
    print(
        build(
            json.loads(args.source.read_text()),
            args.out,
            api=os.getenv("BISAIGOU_CATALOG_API"),
            live=os.getenv("BISAIGOU_PUBLIC_URL"),
            backup=os.getenv("BISAIGOU_BACKUP_URL"),
        )
    )


if __name__ == "__main__":
    main()
