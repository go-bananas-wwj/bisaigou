"""Organizer-specific rules. Require agreement between timeline and public text."""

import json
import re
from datetime import datetime


def reviewed_atom(d, body, url, now):
    from sources import CN, Event, required

    ident = str(d["activity_id"])
    if ident not in {"2057085957316272129", "2130662551922257921"}:
        return None
    times = {}
    for row in json.loads(d["activity_time_line"])["activityTimeLine"]:
        key, value = row["timeName"], row["activityDate"]
        if key in times:
            raise ValueError("重复赛程节点")
        times[key] = datetime.strptime(
            value, "%Y/%m/%d %H:%M:%S" if ":" in value else "%Y/%m/%d"
        ).replace(tzinfo=CN)
    end = times["报名截止时间"]
    if not times["报名开始时间"] <= now < end:
        raise ValueError("不在报名窗口内")
    name = d["activity_name"]
    if ident == "2057085957316272129":
        required(name, ["CANN算子天梯赛"])
        required(
            body,
            [
                "面向全社会开发者",
                "每支队伍1-3人",
                "每月最后一天下午5:00",
                "CANN专属积分",
                "性能提升",
                "泛化",
                "长期有效",
            ],
        )
        if end != times["比赛结束时间"] or end.hour != 17:
            raise ValueError("天梯赛赛程变更")
        return Event(
            url,
            name,
            "在昇腾平台优化算子性能。代码要适配不同输入形状，通过精度检查后再比速度。",
            "面向全社会开发者，1–3 人，先报名再组队。",
            "在 AtomGit 提交代码并打榜。",
            "AtomGit",
            registration=end.isoformat(),
            registration_open=True,
            organizer=d["sponsor"],
            award="按月评选，达标选手可获 CANN 专属积分，用于兑换奖品。跨月赛题另有性能提升要求。",
            stage="每月最后一天 17:00 结算当月排名。下方日期为平台列出的报名截止时间。",
        )
    required(name, ["UCM算子挑战赛"])
    required(
        body,
        [
            "每队1–3人",
            "限报一个赛题",
            "NVIDIA GPU",
            "昇腾 A5",
            "最优团队独得",
            "税前",
            "合入",
            "队长报名账号",
            "Fork",
            "维护者",
        ],
    )
    for n, amount in zip("一二三四", [57600, 57600, 64800, 64800]):
        if not re.search(
            r"赛题" + n + r"\s*\|[^\n]*\|\s*" + str(amount) + r"\s*\|\s*1\s*\|", body
        ):
            raise ValueError("奖励规则变更")
    if end != times["截止提交时间"] or end.hour or end.minute:
        raise ValueError("报名与提交时间待复核")
    for label in ["截止报名时间", "截止提交时间"]:
        if not re.search(
            label + r"\s*\|\s*" + end.strftime("%Y/%m/%d") + r"\s*\|", body
        ):
            raise ValueError("官方日程冲突")
    return Event(
        url,
        name,
        "为大模型推理开发存储算子，解决数据传输、流量控制或连接调优问题。四道题选一道。",
        "每队 1–3 人。前两题需 NVIDIA GPU，后两题需昇腾 A5。",
        "在 AtomGit 上 Fork 仓库开发并验证。报名前请核对仓库授权和队长账号要求。",
        "AtomGit",
        registration=end.isoformat(),
        submission=end.isoformat(),
        registration_open=True,
        organizer=d["sponsor"],
        award="每题只奖励最优团队。前两题每题 5.76 万元，后两题每题 6.48 万元，均为税前金额，需配合完成 PR 合入。",
        stage="报名和作品同日截止，官方未注明具体时刻，建议提前一天提交。",
        date_only=True,
    )
