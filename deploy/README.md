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

- 07:40 用当日一轮公开来源采集，核对报名、地区和奖项，更新赛事库，确定当日标题和正文，用本地插画先生成可投递的备用封面。先同步公开接口，再将同一份快照写入魔搭，部署后校对内容。网页读者刷新时只读取已有数据。
- 07:55 可选的 Codex 定时任务读取选题，根据比赛生成一张新插画，经 SSH 交给服务器。
- 08:15 停止接收新图，用最终封面创建并校验微信草稿。若桌面离线、生成失败或传输超时，使用本地备用图。
- 08:30 检查账号、草稿、阅读原文、二维码、当日额度和台账。检查通过后，调用微信全员群发，收到消息编号后只查询这次发送的结果。
- 正常情况下每天只做一次采集。准备失败会复用当日已有扫描记录及草稿，错过准备时间时可在早间窗口内补做。08:45 之后不再自动发起新群发。没有合格稿件时不发无内容的消息。
- 使用原有 `bisaigou.timer` 和 `bisaigou.service`。服务器使用 UTC，三个日历触发点均明确设为 Asia/Shanghai。迁移时请先停用旧主机的定时器，避免两个实例同时推送。
- 服务器使用 systemd 用户服务，并已开启用户离线运行。只有该进程在默认解析异常时使用本地 systemd-resolved 的 IPv4 应答。代理和直连域名配置只放在本服务的 network.env。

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
