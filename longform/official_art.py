"""Resolve one event illustration from the verified publisher's public material."""

from io import BytesIO
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from PIL import Image, ImageOps
import requests

# Only hosts used by the verified source adapters or their official image CDNs.
PUBLISHERS = (
    "devpost.com",
    "modelscope.cn",
    "cann-mfg.gccorg.com",
    "events.waytoagi.com",
    "competitions.atomgit.com",
    "cvaic.qyvtc.cn",
    "tianchi.aliyun.com",
    "new.saikr.com",
)
ASSETS = PUBLISHERS + (
    "d112y698adiu2z.cloudfront.net",
    "resources.modelscope.cn",
    "cdn-waic.waytoagi.com",
    "static.tianchi.aliyun.com",
    "publicqn.saikr.com",
    "img.alicdn.com",
    "cdn-news.gitcode.com",
)
LIMIT = 12_000_000


def allowed(url, hosts):
    p = urlsplit(url)
    return (
        p.scheme == "https"
        and p.hostname
        and (p.port in (None, 443))
        and not p.username
        and not p.password
        and any(p.hostname == h or p.hostname.endswith("." + h) for h in hosts)
    )


def fetch(url, hosts):
    for _ in range(4):
        if not allowed(url, hosts):
            raise ValueError("官网素材域名未匹配")
        with requests.get(
            url, stream=True, timeout=(5, 12), allow_redirects=False
        ) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers["Location"])
                continue
            r.raise_for_status()
            content = bytearray()
            for chunk in r.iter_content(65536):
                content.extend(chunk)
                if len(content) > LIMIT:
                    raise ValueError("官网素材超过读取上限")
            return bytes(content), url
    raise ValueError("官网素材重定向过多")


def extract(row, target, browser):
    page = row["entry"]
    candidates = [row.get("image_url", "")]
    markup = None
    page_url = page
    if not any(candidates):
        if re.fullmatch(r"https://modelscope\.cn/events/\d+", page):
            ident = page.rsplit("/", 1)[1]
            data = json.loads(
                fetch(
                    f"https://modelscope.cn/api/v1/competitions/{ident}/detail",
                    PUBLISHERS,
                )[0]
            )["Data"]
            candidates.extend(
                re.findall(
                    r'"src"\s*:\s*"(https://resources\.modelscope\.cn/race/image/[^"]+)"',
                    str(data.get("Content", "")),
                )[:2]
            )
        elif re.fullmatch(
            r"https://tianchi\.aliyun\.com/competition/entrance/\d+", page
        ):
            race = json.loads(
                fetch(
                    "https://tianchi.aliyun.com/competition/proxy/api/competition/api/race/getRaceDetail?raceId="
                    + page.rsplit("/", 1)[1],
                    PUBLISHERS,
                )[0]
            )["data"]["race"]
            intro = BeautifulSoup(race.get("introduction", ""), "html.parser")
            candidates.extend(i.get("src", "") for i in intro.select("img[src]")[:1])
        else:
            markup, page_url = fetch(page, PUBLISHERS)
            soup = BeautifulSoup(markup, "html.parser")
            for selector, attr in (
                ("h1 img[src]", "src"),
                ('meta[property="og:image"]', "content"),
            ):
                node = soup.select_one(selector)
                if node:
                    candidates.append(urljoin(page_url, node.get(attr, "")))
    for url in dict.fromkeys(candidates):
        if not url or re.search(
            "placeholder|avatar|qrcode|qr-code|default[_-]cover", url, re.I
        ):
            continue
        try:
            data, resolved = fetch(url, ASSETS)
            with Image.open(BytesIO(data)) as img:
                if (
                    img.width < 160
                    or img.height < 65
                    or img.width * img.height > 28_000_000
                ):
                    continue
                img = ImageOps.exif_transpose(img).convert("RGBA")
                img.thumbnail((1300, 850), Image.Resampling.LANCZOS)
                bg = Image.new("RGB", img.size, "white")
                bg.paste(img, mask=img.getchannel("A"))
                small = bg.resize((80, 50)).convert("L")
                dark = sum(small.histogram()[:35]) / 4000
                white = sum(small.histogram()[248:]) / 4000
                if dark > 0.62 or white > 0.97:
                    continue
                bg.save(target, "PNG")
            return {
                "image_url": page_url,
                "origin": resolved,
                "caption": f'{row["source"]} · 赛事官方配图',
            }
        except (ValueError, OSError, requests.RequestException):
            continue

    # When a site has no event artwork, retain its own published content and
    # structure in the screenshot. The extraction browser has no login state.
    url = row["official"] if allowed(row["official"], PUBLISHERS) else page
    if not allowed(url, PUBLISHERS):
        raise ValueError("无可读取的官方页面")
    ctx = browser.new_context(
        viewport={"width": 900, "height": 680},
        device_scale_factor=2,
        locale="zh-CN",
        service_workers="block",
        java_script_enabled=False,
    )
    try:
        ctx.route(
            "**/*",
            lambda route: (
                route.continue_()
                if allowed(route.request.url, ASSETS)
                else route.abort()
            ),
        )
        tab = ctx.new_page()
        # Reuse the exact successful official response when already collected.
        if markup is not None:
            soup = BeautifulSoup(markup, "html.parser")
            for tag in soup.select("script, iframe, object, embed, form, base"):
                tag.decompose()
            if soup.head:
                soup.head.insert(0, soup.new_tag("base", href=page_url))
            tab.set_content(str(soup), wait_until="domcontentloaded", timeout=18000)
            url = page_url
        else:
            tab.goto(url, wait_until="domcontentloaded", timeout=18000)
        if re.search(
            r"captcha|just a moment|请稍候|access denied|安全验证|not found",
            tab.title(),
            re.I,
        ):
            raise ValueError("官方截图页暂不可用")
        for selector in (
            "#challenge-requirements ol",
            "#challenge-requirements ul",
            "#challenge-requirements p",
            "#schedule article",
            "#top .blueprint",
            "main article table",
            "main table",
        ):
            loc = tab.locator(selector).first
            if loc.count() and loc.is_visible():
                rect = loc.bounding_box()
                if (
                    rect
                    and rect["width"] >= 120
                    and 22 <= rect["height"] <= 500
                    and len(loc.inner_text().strip()) >= 8
                ):
                    loc.screenshot(
                        path=str(target), timeout=8000, animations="disabled"
                    )
                    return {
                        "image_url": url,
                        "selector": selector,
                        "caption": f'{row["source"]} · 官方赛题页节选',
                    }
    finally:
        ctx.close()
    raise ValueError(f'{row["name"]}：未取得可核对的官方图或页面截图')
