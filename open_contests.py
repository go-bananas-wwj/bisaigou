"""Non-technical contests, checked against current entry rules."""

import re
from datetime import datetime, timezone

SONY = "https://www.worldphoto.org/sony-world-photography-awards/single-image"


def photo(url, now):
    from sources import soup, flat, required, Event, CN

    t = flat(soup(url).get_text(" ", strip=True))
    required(
        t,
        [
            "Enter up to three single images for free",
            "Ten diverse categories to enter",
            "open to all members of the public",
            "Overall Winner Category Winner Shortlist Win $5,000 (USD)",
        ],
    )
    date = re.search(
        r"Entries must be submitted by (\d+ \w+, \d{4}) - (\d\d\.\d\d) GMT", t
    )
    year = re.search(r"single images taken in (20\d\d)", t)
    if not date or not year:
        raise ValueError("摄影奖投稿规则待核对")
    end = (
        datetime.strptime(" ".join(date.groups()), "%d %B, %Y %H.%M")
        .replace(tzinfo=timezone.utc)
        .astimezone(CN)
    )
    if now >= end or str(now.year) < year[1]:
        raise ValueError("摄影奖投稿期待核对")
    return Event(
        url,
        "索尼世界摄影大赛·单张组",
        "选一张 " + year[1] + " 年拍摄的照片，投到十个主题类别中的一个。",
        "面向公众，限 " + year[1] + " 年拍摄",
        "线上投稿，前 3 张免费",
        "世界摄影组织",
        submission=end.isoformat(),
        organizer="世界摄影组织",
        award="单张组总冠军 5,000 美元",
    )


def campus(d, text, start, end, now, url):
    from sources import Event

    if not start <= now < end:
        return
    body = re.sub(r"\s+", "", text)
    name = d["contest_name"]
    date = f"{end.year}年{end.month}月{end.day}日"
    if not re.search("报名时间[^。]{0,38}" + date, body) or "线下" in body:
        return
    if all(
        x in body
        for x in (
            "全国各高校的研究生及本、专科所有年级学生",
            "全国一等奖为排名前10%",
            "报名费50元",
            "线上参赛",
        )
    ):
        who, award, mode = "本专科生及研究生", "全国一等奖（前 10%）", "线上参赛"
    elif all(
        x in body
        for x in (
            "其他社会人员也可以报名参赛",
            "在校大学生及研究生",
            "线上闭卷考核",
            "一等奖：90分-100分",
            "报名及评审费用50元",
        )
    ):
        who, award, mode = "学生及社会人士", "90–100 分获一等奖", "线上闭卷考核"
    else:
        return
    task = name + "，采用" + mode + "形式。"
    if all(k in body for k in ("AI监管", "汉译英词条翻译", "汉译英段落翻译", "90分钟")):
        task = "围绕 AI 监管，90 分钟内完成客观题、词条和段落汉译英。"
    elif all(k in body for k in ("共50题", "单选题", "多选题", "判断题", "线上闭卷")):
        task = "在线闭卷答 50 道题，题型包括单选、多选和判断。"
    return Event(
        url,
        name,
        task,
        who,
        mode + "，费用 50 元/人",
        "赛氪",
        registration=end.isoformat(),
        registration_open=True,
        organizer="、".join(d.get("organiser") or []),
        award=award,
    )
