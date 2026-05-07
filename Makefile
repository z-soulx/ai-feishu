# ai-feishu 快捷命令
# 用法: make <命令> [SPACE="空间名"] [URL="wiki链接"] [PATH="子目录"] [FILE="文件路径"]
#
# 示例:
#   make pull-space URL="https://my.feishu.cn/wiki/xxx"
#   make push SPACE="同程酒店直连业务"
#   make status SPACE="同程酒店直连业务"

SCRIPTS := scripts
PYTHON  := python

.PHONY: help pull pull-tree pull-space push push-file status diff auth login

help: ## 显示所有可用命令
	@echo "━━━ ai-feishu 快捷命令 ━━━"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36mmake %-14s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "参数: SPACE=\"空间名\"  URL=\"wiki链接\"  PATH=\"子目录\"  FILE=\"文件.md\""

# ─── 拉取 ───

pull: ## 拉取单篇文档                    URL=...
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py pull "$(URL)" --scope single

pull-tree: ## 拉取文档及子文档（递归）      URL=...
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py pull "$(URL)" --scope tree

pull-space: ## 拉取整个空间（增量）          URL=...
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py pull "$(URL)" --scope space

pull-full: ## 拉取整个空间（全量覆盖）      URL=...
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py pull "$(URL)" --scope space --full

# ─── 推送 ───

push: ## 批量增量推送空间               SPACE=... [PATH=...]
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py push --space "$(SPACE)" $(if $(PATH),--path "$(PATH)")

push-force: ## 批量推送（强制覆盖冲突）     SPACE=... [PATH=...]
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py push --space "$(SPACE)" $(if $(PATH),--path "$(PATH)") --force

push-file: ## 推送单个文件                  FILE=...
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py push "$(FILE)"

# ─── 状态与对比 ───

status: ## 查看同步状态                   SPACE=... [PATH=...]
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py status "$(SPACE)" $(if $(PATH),--path "$(PATH)") --check-remote

diff: ## 生成对比报告                     SPACE=... [PATH=...]
	$(PYTHON) $(SCRIPTS)/feishu_wiki.py diff "$(SPACE)" $(if $(PATH),--path "$(PATH)")

# ─── 认证 ───

auth: ## 检查 lark-cli 登录状态
	lark-cli auth check

login: ## 登录飞书（浏览器授权）
	lark-cli auth login --recommend
