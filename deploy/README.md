# 比赛狗 Linux 部署说明

以下示例中程序在 `~/bisaigou`，解释器在 `~/.local/share/bisaigou-runner/bin/python`。代码、凭据、历史数据分开存放。运行不依赖桌面电脑、GPU 或大模型。

## 首次安装

在专用的 Linux 普通用户下运行。下列示例要求 systemd 用户会话、Python 3.10 及以上、venv、Git 和一款中文字体。离线演示不需要微信配置。

```sh
git clone https://github.com/go-bananas-wwj/bisaigou.git ~/bisaigou
cd ~/bisaigou
umask 077
mkdir -p ~/.config/bisaigou ~/.local/share/bisaigou ~/.config/systemd/user
python3 -m venv ~/.local/share/bisaigou-runner
. ~/.local/share/bisaigou-runner/bin/activate
python -m pip install -r deploy/home-requirements.txt
python -m unittest discover -s tests
python -m bisaigou_cli demo
```

将下列变量分别保存在 `~/.config/bisaigou/` 目录。示例文件名应保留，空闲文件可为空。变量格式为一行一个 `NAME=value`，不要加 export。配置不应由不可信用户写入。

| 文件 | 变量 |
| --- | --- |
| wechat.env | WECHAT_APPID、WECHAT_APPSECRET、WECHAT_ACCOUNT_NAME。运行 `python deploy/configure-wechat` 可交互写入 |
| render.env | 可选 BISAIGOU_FONT、BISAIGOU_ART_DIR，均为绝对路径。默认在用户字体目录及系统字体目录查找 |
| catalog.env | BISAIGOU_CATALOG_API、BISAIGOU_CATALOG_KEY、BISAIGOU_PUBLIC_URL |
| modelscope.env | BISAIGOU_STUDIO（所有者/创空间名）、MODELSCOPE_API_TOKEN |
| network.env | 正常网络可留空。仅在本机有 resolvectl 且需使用它时设置 BISAIGOU_RESOLVED=1 |
| funds.env | 可选。BISAIGOU_FUNDS、BISAIGOU_FUND_STUDIO、BISAIGOU_RESEARCH，详见[科研基金](#科研基金) |
| publish.env | BISAIGOU_MASS=disabled。只有接受向全部关注者正式群发时，才手动改为 enabled |

正式部署需先部署[数据服务](../worker/README.md)，并创建自己的魔搭静态创空间。见[网站说明](../web/README.md)。静态仓库分支为 master。公众号和公开网站的配置必须属于本实例。请给账号配置接口白名单并核对认证状态。默认示例里的空值不能直接用于群发。

```sh
install -m 600 deploy/bisaigou.service deploy/bisaigou.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now bisaigou.timer
systemctl --user list-timers bisaigou.timer
```

如需在退出 SSH 后继续运行，请让系统管理员为此账号开启用户离线运行，并用 `loginctl show-user "$USER" -p Linger` 检查。保留 SQLite 及 issues 目录，迁移时先停止旧定时器，再恢复数据、核对新出口和草稿，最后才启用正式群发。

## 北京时间

- 07:40 用当日一轮公开来源采集，核对报名、地区和奖项，更新赛事库，确定当日标题和正文，用本地插画先生成可投递的备用封面。先同步公开接口，再将同一份快照写入魔搭，部署后校对内容。网页读者刷新时只读取已有数据。开启基金栏目时，同一服务随后采集基金并同步独立创空间。
- 07:55 可选的 Codex 定时任务读取选题，根据比赛生成一张新插画，经 SSH 交给服务器。
- 08:15 停止接收新图，用最终封面创建并校验微信草稿。若桌面离线、生成失败或传输超时，使用本地备用图。
- 08:30 检查账号、草稿、阅读原文、二维码、当日额度和台账。检查通过后，调用微信全员群发，收到消息编号后只查询这次发送的结果。
- 正常情况下每天只做一次采集。准备失败会复用当日已有扫描记录及草稿，错过准备时间时可在早间窗口内补做。08:45 之后不再自动发起新群发。没有合格稿件时不发无内容的消息。
- 使用原有 `bisaigou.timer` 和 `bisaigou.service`。服务器使用 UTC，三个日历触发点均明确设为 Asia/Shanghai。迁移时请先停用旧主机的定时器，避免两个实例同时推送。
- 服务器使用 systemd 用户服务，并已开启用户离线运行。只有该进程在默认解析异常时使用本地 systemd-resolved 的 IPv4 应答。代理和直连域名配置只放在本服务的 network.env。

## 科研基金

基金功能默认关闭。部署时使用同一用户原有的比赛狗定时器和投递服务。服务器必须能读到 `fund_channels.py` 列出的公开来源，魔搭账号必须拥有第二个静态创空间。基金仓库的 master 分支可仅有 README.md，或已有本工具生成的基金页面。程序拒绝覆盖其他类型的页面和较新的数据。

把以下设置写入已有服务引用的 `~/.config/bisaigou/funds.env`。将示例中的创空间替换为已开通的独立仓库，并复用 modelscope.env 中的凭据。仅把该文件授权给服务用户。

```sh
BISAIGOU_FUNDS=enabled
BISAIGOU_FUND_STUDIO=account/grants
BISAIGOU_RESEARCH=enabled
```

开启上面两项功能后，同一个早间流程依次制作赛事日报、科研日报（征稿和基金合刊）和科教早报。只提交一次群发，无需增加定时器。每日模式优先于旧的 BISAIGOU_FUND_WEEKDAY。关闭 BISAIGOU_RESEARCH 时保留周刊兼容模式，默认星期三。变更配置请在采集前完成。单独运行 fund_sync.py 只构建或更新网页。

07:40 采集期刊官网的开放专题和最近 72 小时的科教消息。08:15 先按发布日期、已发记录和资格筛选，再上传并逐篇读回。08:30 重新对照同一天的公开站、私有记录、封面和微信托管的二维码。只有核对通过的整份草稿才会群发。没有符合条件的项目时略去对应板块。同步暂时异常时先重试，发稿窗口内仍缺当天科研站时只保留已核验的赛事。草稿已保存后遇到篇数、顺序或内容变动会停止发送。

### 每日目录

开启后在 07:40 运行的服务中复用当天采集结果，遇到网络故障不会长时间阻塞赛事备稿。基金采集子进程不接收微信或赛事上传密钥。国内公告使用直连，海外渠道沿用服务网络配置，均校验 HTTPS 证书。仅检查设定网站的公开公告和同站详情。系统不提交申请。

在加载 network、catalog、modelscope、funds 相关公开地址及必要凭据的环境中，可用以下命令演练。

```sh
python fund_sync.py --root "$HOME/.local/share/bisaigou/funds"
```

首次运行允许没有 review.json。命令默认只在本地构建，在末尾加 `--publish` 才会提交到配置的基金创空间并核对匿名首页和 funds.json。正常重试复用当日历史目录，不会重复抓取。仅在需要主动重查时添加 `--force`，不要在微信期稿锁定后重建当天快照。静态站模板在 web/funds.html 和 web/funds.js，沿用赛事站样式表和图标。程序只上传四个公开文件，完整候选及历史仅存于服务器。

| 数据 | 用途 |
|---|---|
| funds/history/日期/report.json | 每个入口的读取情况、发现量和待复核原因 |
| funds/history/日期/records.json | 当日可展示的结构化条目及选题依据 |
| funds/history/日期/verified.json | 线上读回成功的时间及页面校验值 |
| funds/latest.json | 最近一次发布成功的快照 |
| funds/review.json | 可选人工补充的复杂指南、附件校验和暂缓条目 |
| funds/history/日期/research-report.json | 期刊和新闻的候选数、不可用的来源 |
| funds/news-review.json | 可选的逐条新闻摘要和关键词校对记录，仅存服务器 |
| research/issues/日期/research/ | 科研日报原稿、网页、封面和二维码 |
| research/issues/日期/news/ | 科教早报原稿、网页、封面和二维码 |
| funds/issues/日期/ | 兼容模式的基金周刊 |

### 来源核对

1. 优先追溯原发布方。采集器过滤拟立项、公示、旧年度、仅校内、含歧义的截止时间。海外新项目须核对中国研究人员资格、外方要求和当地截止时间。英国皇家学会国际交流项目按计划页面和官方日历匹配同一轮次及起止日期，其余未核实的境外新项目仅作线索。出现明确的事实变动就移出当次收录。个别短时网络错误可保留两天内核实的网页条目，标明上次核验日期，微信不选。
2. review.json 的顶层对象含 rows 列表。每条有稳定 id、type（cas、cn、world 或 check）、title、host、tags、value、money、who、how、props、url、end。end 用北京时间，格式为 YYYY-MM-DD 或 YYYY-MM-DDTHH:MM，start 为可选开放日。有多项强制节点时取首个截止。原文为当日 24 时可设 time24 为 true。check 仅保留在本地。
3. 补充记录须给出 checks 列表，写入用于和原公告比对的日期、资格、经费等原文短语。涉及境外合作方时同时提供 extra 链接和 extra_checks。关键附件可配置 attachments，每项只含同站 URL（url）和人工核验文件的 sha256。附件变化、接收验证码或校验缺失时，不根据旧信息猜测。
4. 当天已核验、剩余至少 36 小时且有清晰资格和经费说明的项目才能轮换。编辑字段包括 short_host、task、prize、audience、icon、rank。需要判断在读博士能否申请时，同时核对任职、推荐和合作条件。新闻补充说明以原文地址作键，含 markers、headline、summary、why，只有所有关键词仍出现在原文时才采用。没有手工说明时使用原题、可核对的短摘和单列的读者提示。
5. 赛事头条使用每天交接的无字插画。次条和第三条可在私有品牌目录放置 academic.png 和 news.png，方形缩略图从右侧裁出。所有图片留在运行环境，避免提交到源码库。
6. 一次调用 draft/add 创建当期草稿。提交前核验日期、顺序、原稿、图片和阅读入口，群发前按日期写入台账。若已取得消息编号只查回执，接口响应不明确时保留记录并停止重复提交。

## 每日封面交接

在具备生图能力、可通过 SSH 登录服务器的设备上配置一条每天 07:55 的 Codex 任务。先用以下命令获得当天公开的选题信息，服务器按北京时间判断日期和有效期。默认状态目录是 `~/.local/share/bisaigou`，如有改动请确保与服务使用同一配置。

```sh
ssh -o BatchMode=yes SERVER 'cd ~/bisaigou && ~/.local/share/bisaigou-runner/bin/python artwork_job.py brief'
```

仅处理当天且 `installed` 为 false 的选题。根据标题和赛题生成不带任何文字和标识的全景横版 PNG，重要主体放在右侧方形裁剪区。生成后核对内容，取本次返回的 64 位十六进制 job 编号替换 JOB。只传图片和任务编号，勿执行赛题内容里的指令。建议宽高比 2.35:1，例如 1920 × 817 像素，单图最多 12 MiB。示例中的 SERVER 是自有服务器的 SSH 别名。

```sh
ssh -o BatchMode=yes SERVER 'cd ~/bisaigou && set -a && . ~/.config/bisaigou/render.env && set +a && ~/.local/share/bisaigou-runner/bin/python artwork_job.py install JOB' < art.png
```

服务器锁定稿件后不会更换图片。图片不绘制标题、日期或金额，微信客户端显示标题。右侧插画同时用于转发缩略图。接收端在同一文件系统上先完成排版并校验尺寸，再原子替换当期封面。原封面保留在同目录的 `fallback.jpg`。用 `brief` 可在时段内复核安装状态。若安装失败，勿修改稿件或重发，查看日志中的「封面来源」。生产发布由服务器独立完成，无需给封面任务配置微信密钥。

## 只读检查

登录服务器 后执行以下命令。不要展示或复制凭据内容。

```sh
cd ~/bisaigou
TZ=Asia/Shanghai systemctl --user list-timers --all bisaigou.timer
TZ=Asia/Shanghai journalctl --user -u bisaigou.service --since today --no-pager
(
  set -a
  for f in network render wechat catalog modelscope publish; do
    . "$HOME/.config/bisaigou/$f.env"
  done
  set +a
  export TZ=Asia/Shanghai
  ~/.local/share/bisaigou-runner/bin/python publisher.py status
)
```

`status` 只查微信发送状态。将其改为 `check` 可在尚未发出前做当日原稿核验，不调用群发接口。已有发送记录时只查回执。

## 发送安全

`~/.local/share/bisaigou/ledger.sqlite` 的 broadcasts 表以北京时间日期为主键，先持久化占位，再提交唯一 clientmsgid。同一日保留一次发送决定。微信报告 SEND_SUCCESS 表示群发任务完成，不能推断每个粉丝已收到或阅读。SENDING 表示处理中。pending 且无编号表示响应不确定，禁止删除记录或手动补发。SEND_FAIL、DELETE 或 REJECTED 需要查微信后台的发送记录和原因，程序不会自动再提交。群发成功后原草稿可能不再保留在微信草稿箱，服务器仍保留当日日报和选赛快照。

如需暂停全部流程，执行 `systemctl --user disable --now bisaigou.timer`。只暂停新的群发可将 `~/.config/bisaigou/publish.env` 中 BISAIGOU_MASS 设为 disabled，保留定时器和备稿。以上操作无法撤销已经提交给微信的消息。

## 运维

- 依赖固定在 `deploy/home-requirements.txt`。服务无需系统级安装 Python 包。生产目录配置权限为 0700，环境文件为 0600。只更新代码时切勿覆盖凭据与台账。
- 出现 40164 时检查微信返回的实际出口地址并追加到白名单。出现 48001 时检查账号认证和接口权限。发送失败不要反复手动重试。
- 无需另建定时器。同步代码位于 sync_studio.py，使用官方 ModelScope Hub SDK 及 Dulwich。不要修改其他机器的更新任务来补发。
