# 贡献指南

请先运行离线演示和测试。添加来源时，为正常记录、结束报名、资格不明、校验冲突和无现金奖励分别准备小型虚构样例。不要提交从账号导出的响应或真实快照。

```sh
python -m pip install -e '.[studio]'
python -m unittest discover -s tests
bisaigou demo
git config core.hooksPath .githooks
git add <本次修改的源文件>
git diff --cached --stat
python tools/check_public.py
```

提交和推送钩子使用 Python 进行允许列表检查。若已安装 Gitleaks，还会对暂存区及 Git 历史进行额外扫描。请在公开首次提交、变更凭据处理或发布新版本时运行完整扫描。

```sh
gitleaks git --redact --no-banner .
```

请使用有含义的提交说明。仅源码变更时推送。生产环境不从远端自动执行未审查的最新代码，验证通过后再更新到指定提交。
