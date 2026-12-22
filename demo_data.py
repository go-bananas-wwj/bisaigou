"""Small artificial inputs. No real event data, host addresses or secrets."""

from datetime import timedelta
import board
from competition_profile import decorate


def edition(now):
    rows = []
    for i, (name, task, award, section) in enumerate(
        [
            (
                "示例云端黑客松",
                "用公开数据做一个辅助无障碍出行的小工具。",
                "第一名 8,000 元和显卡",
                "new",
            ),
            (
                "模拟编程赛",
                "编写一个能识别仪表读数的程序。",
                "一等奖 2000 元",
                "yesterday",
            ),
            (
                "样例创意设计赛",
                "设计一张城市慢行路线图。",
                "一等奖获证书",
                "ongoing",
            ),
            (
                "虚拟机器人赛",
                "编程控制小车绕开障碍并到达终点。",
                "一等奖 1000 元",
                "ongoing",
            ),
            (
                "示范算法挑战",
                "给机器人安排最短的配送路线。",
                "一等奖 3000 元",
                "ongoing",
            ),
        ]
    ):
        end = (
            (now + timedelta(days=7 + i))
            .replace(hour=18, minute=0, second=0, microsecond=0)
            .isoformat()
        )
        link = "https://example.org/contest/" + str(i + 1)
        row = decorate(
            dict(
                id="demo" + str(i),
                name=name,
                listing_only=False,
                task=task,
                award=award,
                organizer="示例组委会",
                source="演示数据",
                audience="演示用，非真实赛事",
                venue="线上",
                entry=link,
                official=link,
                index="",
                registration=end,
                submission="",
                final="",
                registration_open=True,
                status="可报名",
                next_at=end,
                next_kind="registration",
                stage="赛时每队独享 48GB 显存" if not i else "",
                section=section,
                first_verified=(now.date() - timedelta(days=i)).isoformat(),
            )
        )
        row["domestic"] = True
        rows.append(row)
    return dict(
        day=now.date().isoformat(),
        catalogue_url=board.PUBLIC_URL,
        rows=rows,
        edition=dict(lead="这是离线演示，所有项目均为虚构，不能报名。"),
    )
