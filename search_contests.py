"""按关键词查询黑客松.com 的公开索引，供比赛狗编辑找主办方线索。"""

import argparse
import sys

import requests

from competition_feeds import INDEX, INDEX_SITE, public_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="赛事名称、主办方或标签；空格分隔多个必含词")
    parser.add_argument("--limit", type=int, default=10, help="最多显示多少条，默认 10")
    args = parser.parse_args()
    terms = args.query.casefold().split()
    if not terms or args.limit < 1:
        parser.error("请提供关键词，且 --limit 至少为 1")
    try:
        feed = public_json(INDEX)
        rows = feed["results"]
        if not isinstance(rows, list):
            raise ValueError("results 字段格式变化")
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        sys.exit(f"索引暂不可读：{error}")

    print("黑客松.com｜候选线索｜上游更新时间", feed.get("updated_at") or "未注明")
    print("数据来源", INDEX_SITE, "（CC BY 4.0）")
    count = 0
    for row in rows:
        fields = (
            row.get("name"),
            row.get("organizer"),
            row.get("tags"),
            row.get("domains"),
        )
        searchable = " ".join(str(field) for field in fields if field).casefold()
        if all(term in searchable for term in terms):
            count += 1
            print(f"{count}. {row.get('name') or '未命名赛事'}")
            print(
                "   索引状态",
                row.get("lifecycle") or "未注明",
                "｜日期类型",
                row.get("deadline_kind") or "未注明",
                "｜日期",
                row.get("deadline") or "未注明",
            )
            print(
                "   待核验入口", row.get("url") or row.get("register_url") or "未提供"
            )
            if count == args.limit:
                break
    if not count:
        print("本索引未命中。")


if __name__ == "__main__":
    main()
