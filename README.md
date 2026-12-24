# 比赛狗 · Bisaigou

一个用 Python 运行的赛事聚合器和微信公众号日报工具。它从公开来源寻找比赛，核对报名窗口和奖励规则，生成可筛选的网站、带报名二维码的图文和当期封面。

你可以只用它整理比赛，也可以部署一份自己的日报。**默认不群发，离线演示无需账号、密钥或大模型。**

## 快速体验

需要 Python 3.10 及以上版本和一款中文字体。推荐 Linux 或 macOS。在缺少中文字体的 Ubuntu 上，可安装 `fonts-noto-cjk`，或设置 `BISAIGOU_FONT` 为本机中文粗体字体的绝对路径。

```sh
git clone https://github.com/go-bananas-wwj/bisaigou.git
cd bisaigou
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
bisaigou demo
```

打开以下本地文件即可体验。演示数据是程序构造的虚构比赛，二维码指向示例域名。

| 文件 | 内容 |
| --- | --- |
| `demo-output/index.html` | 微信图文的浏览器预览 |
| `demo-output/cover.jpg` | 2.35:1 消息列表封面 |
| `demo-output/site/index.html` | 可按赛道、主办方和奖励筛选的赛事网站 |

## 从采集到日报

1. **寻找比赛**。读取魔搭、天池、AtomGit、赛氪、Devpost、黑客松.com 等来源。爬取失败或规则不清晰的条目保留在待核对记录中。
2. **核对资格**。区分报名截止、作品截止和赛程节点。公开投稿不代表任何地区都能参赛。仅有平台信息、未核对国内资格的条目不会进入微信选稿。
3. **分类与选赛**。支持 AI、黑客松、软件、算法、硬件、设计、教育、商业等方向。一场比赛可以有多个标签。优先呈现国内可参加、有明确现金奖励的技术赛事，区分单项奖金、总奖池、积分和模型额度。
4. **每日一篇**。所有比赛采用白底、细分隔线和统一的深色二维码，文字左上对齐，展示名称、简介、红色奖励、截止时间和二维码，空栏目自动隐藏。没有新增时，从仍开放的赛事中选一场当作「今日精选」，展示参赛条件、任务、红色奖励和截止时间，七天内截止会标明。其余在报赛事按奖金、技术方向、临近截止和上次入选日轮换。单篇最多 12 个入口，海外线上最多 3 个。报名费单独列出，积分与模型额度标明奖励形式。没有足够信息时不凑数。微信正文不展示长网址。手机可长按二维码，电脑端可点击文末「阅读原文」。赛事表用链接中的公开赛事 ID 按当期文章顺序列出仍开放的比赛，并提供官网按钮。网页版二维码下的「点击跳转」可直接访问同一官网。
5. **标题与封面**。每天从核验过的赛事中选一个主角。优先用可用的算力、具体挑战、个人参赛机会或单项奖金开头，用一个感叹号隔开亮点和结果。保留奖级、币种、税前和非现金条件，避免把不同赛事的奖金与截止日期拼在一起。对照最近七期标题减少重复，也降低最近三期相同开头的优先级。信息不足时用可靠的赛名和时间。封面使用与头条对应的无字全景插画。标题由微信显示，适应单篇图下标题和多篇图上标题。正文不再插入额外横幅，报名二维码按链接缓存。无插画时使用无字奖杯图。可通过 `BISAIGOU_ART_DIR` 指定私有目录，按需放入透明背景的 `gpu.png`、`build.png`、`code.png`、`trophy.png`。
6. **转发卡片**。从头条提取参赛条件和截止日期，附当期入口数。横版展示完整封面，聊天方图只截取右侧插画，两种尺寸共用一张上传素材。读回摘要和裁剪坐标，若不一致则暂停发送。栏目标题采用 20px，末场与阅读入口间留出 48px。来源和许可说明保留在「阅读原文」指向的赛事总表页脚。
7. **投递与回执**。先写入草稿并读回，再检查账号、文字、图片、二维码、日期和线上赛事表。提交前先在 SQLite 按日占位。已收到消息编号时只查询回执，网络结果不明时停止自动重发。

### Kaggle、创新创业及高校竞赛

扩展来源采用独立的核验记录，通过 `python opportunities.py list` 查看，使用 `python opportunities.py install < reviews.json` 更新。仅在核对官方原文后更新数据。来源记录位于运行目录，不入库。每次采集比对官网关键字段，超过 72 小时则失效。Kaggle 的公开摘要页通常只有赛名和赛题信息，日期、奖金与地区限制需另查比赛公告和 Rules。正文每天最多单列一条 Kaggle 赛讯，明确标注资格待核对，不当作已确认国内可领奖的比赛，也不选为头条。

每条 JSON 记录使用 `group`（Kaggle、创新创业或高校竞赛）、`entry`、`name`、`organizer`、`task`、`award`、`audience`、`venue`、`checked_at`、`deadline` 和 `checks`。时间必须包含时区。`checks` 把每个官方 HTTPS 地址映射到非空的核验词列表，包含入口本身。`kind` 默认为 registration，投稿可用 submission。只公布日期时填 `date_only: true`。选赛的内部参考可以用 `policy` 标明院校、届别、奖项认定条件，`proof` 对应院校官网细则，政策和相关细则链接只存内部核验文件，不进入公众号和公开赛事表。

### 海外线上赛的规则复核

Devpost 目录中的公开线上赛默认只进网站。审核者可用 `python overseas.py candidates` 读取最近一次采集的现金奖候选。查验赛事页和 Rules 的参赛、领奖地区、年龄、学生身份、参赛成本及投稿时间后，用 `python overseas.py < reviews.json` 在服务器更新独立的核验文件。文件存放于运行数据目录，导入会替换旧列表。文件和每日产物不提交 Git。

输入为 JSON 数组。每条保留候选的 `entry`、`rules`、`name`、`organizer`、`listed_award` 原值。补充中文任务 `task`、资格限制 `audience` 和现金奖 `prize`（写明币种及奖项）。`submission` 用主办方原时区、`checked_at` 用实际核验时刻，均为带偏移的 ISO 8601 时间。仅在明确支持线上参赛且中国大陆未受参赛或领奖地区限制时，才可将 `online`、`mainland_entry`、`mainland_prize` 设为 true。

每天由服务器再次比对开放状态、名称、主办方、平台奖项与截止日期。核验超过 72 小时或对不上时，条目只保留为目录线索。无新增时继续发精选。若整轮没有任何可信、仍开放的赛事，停止发送并检查服务日志，避免推送空稿、过期赛事或编造信息。

## 常用命令

| 命令 | 行为 |
| --- | --- |
| `bisaigou demo --out /tmp/contest-demo` | 生成离线示例 |
| `bisaigou-search "AI"` | 从公开索引查询赛事线索 |
| `bisaigou preview` | 联网采集并在独立目录生成本地预览，不上传 |
| `bisaigou-site --source preview-output/catalogue.json --out studio` | 构建静态网站 |
| `bisaigou cover path/to/input.json --out /tmp/cover` | 按已有选赛快照重新排封面 |
| `bisaigou draft` | 使用配置好的账号写入草稿，可能同步已配置的赛事表，不群发 |
| `bisaigou check` | 核对当天草稿或已有发送回执，不发新消息 |
| `bisaigou status` | 查询当日发送状态 |

真实采集结果受平台接口和公开规则变化影响。首次建立索引会把已有比赛当作基线，避免把全量库存算成当日新增。预览和正式运行分开存储。同一天再次执行时优先复用已冻结的内容。

## 部署自己的实例

[Linux 部署手册](deploy/README.md) · [赛事网站](web/README.md) · [可选数据服务](worker/README.md)

- 使用 `python -m pip install -e '.[studio]'` 安装魔搭同步依赖。旧版长图、PDF 工具依赖可用 `.[print]` 单独安装，另需 Chromium。默认日报不依赖浏览器。
- 参考 [.env.example](.env.example) 在项目外配置自己的账号和公开网址。脚本不会自动读取项目中的 `.env`。
- 示例定时器使用北京时间 07:40 采集一次并生成备用封面，08:15 写入微信草稿，08:30 发稿。可选的 Codex 任务在 07:55 读取当天头条，生成一张新插画，通过 SSH 交给服务器排版。详见[每日封面交接](deploy/README.md#每日封面交接)。只有配置了微信权限、公开赛事表、魔搭和群发开关后才可自动群发。
- 只运行一份生产任务。部署前先测试草稿。不要让自动化进程拥有 GitHub 写权限。

## 项目结构

| 目录或模块 | 用途 |
| --- | --- |
| `sources.py`、`competition_feeds.py`、`*_events.py`、`atom_rules.py`、`open_contests.py` | 来源与规则解析 |
| `competition_profile.py`、`board.py` | 赛事标签、资格、去重与快照 |
| `daily.py`、`headlines.py`、`bulletin.py` | 日报、标题选择和图文排版 |
| `covers.py`、`entry_art.py` | 动态封面、二维码生成和校验 |
| `wechat.py`、`broadcast.py`、`publisher.py` | 草稿、群发和防重复提交 |
| `web/`、`worker/`、`sync_studio.py` | 网站模板、数据接口和魔搭同步 |
| `longform/` | 可选的长图和 PDF 渲染工具 |
| `tests/`、`deploy/` | 测试和部署配置 |

## 开发与数据边界

```sh
python -m unittest discover -s tests
git config core.hooksPath .githooks
python tools/check_public.py
```

详见 [贡献指南](CONTRIBUTING.md) 和 [安全说明](SECURITY.md)。本仓库只管理程序、模板、测试和文档。运行数据、私有素材、每日封面、二维码、微信文章、线上快照、服务器凭据及提交密钥均不应提交到 GitHub。魔搭的数据更新与本项目源码版本相互独立。

## 许可与来源

程序使用 [Apache-2.0](LICENSE)。[Lucide 图标许可](web/ICONS-LICENSE.txt) 单独保留。部分候选线索来自[黑客松.com 的公开索引](https://xn--ubtw9y6z8b.com/api/search.json)，使用时应保留 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 署名与修改说明。各赛事标识、图文及规则归原权利人所有。请遵守来源的使用条款和访问频率限制。
