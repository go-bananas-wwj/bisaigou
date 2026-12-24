# 比赛狗赛事广场

页面可以独立打开，也可以作为魔搭静态创空间部署。先展示内置快照和本机缓存，再按需请求公开数据接口。

## 科研站

`funds.html` 和 `funds.js` 使用赛事站的样式与图标。由 `fund_sync.py` 写入独立创空间，读取受理中、即将开放及已过期的状态。用 `?view=calls` 查征稿，`?view=research&papers=…&picks=…` 按期刊、基金顺序展示本期记录，`?view=news&ids=…` 查看科教早报来源。参数只接受站内记录编号，失效条目不提供跳转。近期新闻保留 14 天供往期文章查阅，超过 72 小时的消息不进入当天稿。旧版 `?picks=` 仍可打开基金列表。详细流程见[基金部署及复核](../deploy/README.md#科研基金)。

## 修改页面

安装依赖后，在项目根目录执行以下命令。

```sh
bisaigou demo
python3 web/build.py --source demo-output/site/catalogue.json --out studio
node --check web/catalogue.js
python3 -m unittest discover -s tests
```

源文件为 `web/layout.html`、`web/catalogue.css`、`web/catalogue.js` 与 `web/lucide.svg`。构建会读取 `studio/catalogue.json`，生成 `studio/index.html`，保留同步程序使用的 `initial-catalogue` 标签。所有赛事统一使用分类列表，无需配图。图标授权保存在 `studio/ICONS-LICENSE.txt`。上传前先拉取魔搭最新的 catalogue.json，避免旧快照覆盖线上数据。页面代码修改需要同步仓库并重新部署。仅对比数据的每日服务不负责识别纯样式变更。

## 更新数据

- `competition_profile.py` 给现有赛事补充主办方、搜索短名、赛道、报名地区与奖励属性。只有核实过国内参赛条件的条目才能加入国内筛选。Devpost 目录条目不进入公众号稿件。主办方未标明时保留空值，界面展示待核实。
- `board.py` 在生成总表时应用资料，`daily.py` 负责获取本次通过核验的赛事。混合奖励按细则区分实物、代金券、算力额度与现金。
- `bulletin.py` 按北京时间和首次核验日期区分今日与昨日。有昨天的期稿时，先回顾其中新增且仍可参加的赛事。昨日回顾保留入口，进行中赛事最多八场并附一句任务说明。选赛输入保存在本地台账，不进入源码仓库。
- Linux 上的 `bisaigou.timer` 负责编排每天一次的采集与网站同步、独立时段的微信群发。运行说明见 [部署手册](../deploy/README.md)。每日模板修改后，需确保服务目录中的代码与本地一致。切勿将微信或魔搭凭据提交进创空间。

## 公众号标题和字号

`headlines.py` 给本期候选赛事评分，只选一个主角生成标题和消息封面。近期新增、技术类比赛与明确现金奖励有加分。优先采用同一场比赛内已经核实的资源、参赛任务、奖金和报名门槛。奖池不作为单人奖金，积分和模型额度不当作现金。缺少足够证据时使用报名或投稿时间，不把参赛数量拼进标题。

程序比较最近七期标题，如果存在其他合适的角度则避免复用。最近两期已出现在标题里的比赛会降低优先级。历史标题随当期选赛输入一起保存，同一期重试时不会重新抽选。比赛名称 21px 加粗，主办方 12px，简介 15px，奖金 16px 加粗。昨日回顾保留名称和入口，正在进行的赛事各有一句介绍。网页保留可点击链接，微信正文保留扫码入口。

## 构建生产网站

先在项目外设置 BISAIGOU_PUBLIC_URL 和 BISAIGOU_CATALOG_API，确保两者都是不含令牌的 HTTPS 公开地址。BISAIGOU_BACKUP_URL 可选。不要将写入密钥作为 URL 的一部分。首次发布可以先执行 `bisaigou preview`，再执行 `bisaigou-site --source preview-output/catalogue.json --out studio`。把输出目录的 index.html、catalogue.json、README.md 和图标许可放到自己的魔搭静态仓库。构建后的文件不放入 GitHub 源码仓库。
