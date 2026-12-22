# 可选的公开数据接口

从仓库根目录执行 `node worker/build.mjs demo-output/site` 可以用离线演示网站构建单文件 Worker，产物写入 `dist/server/index.js`。生产环境替换为自己的静态网站目录。产物属于运行数据，不提交。

绑定兼容 R2 的对象存储 `BUCKET`。将随机写入密钥的 SHA-256 十六进制摘要设置为 Worker 的私有环境变量 `CATALOG_WRITE_HASH`。将密钥原文仅存于采集机器的 `BISAIGOU_CATALOG_KEY`。不要把密钥写入命令行参数、前端模板、公开构建文件或仓库。

- `GET /api/catalogue` 读取公开赛事数据。
- `GET /api/catalogue/version` 读取快照的 SHA-256。
- `PUT /api/catalogue` 使用 HTTPS 和 Bearer 身份验证更新。过旧时间或并发冲突会被拒绝。

公开端只接收已核验的公开赛事字段。日志、微信数据、审核记录和个人资料只保存在本地。
