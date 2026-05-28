# ai-feishu — 飞书笔记管理工具

通过 AI 辅助，从飞书拉取、整理、推送文档。使用 **[lark-cli](https://github.com/larksuite/cli)** 作为唯一后端。

## 概览

```
  飞书云端                     本地                      飞书云端
 ┌───────────┐  拉取/同步  ┌───────────┐    推送     ┌───────────┐
 │  知识库 /  │ ◄────────▶ │ Markdown  │ ─────────▶ │  在线文档   │
 │   文档     │  增量检测   │ Word/PDF  │  增量上传   │  电子表格   │
 └───────────┘             └─────┬─────┘            └───────────┘
                                │
                   整理 (AI 辅助) + 对比/管理
```

### 核心能力

1. **拉取 (Pull)** — 将飞书文档下载为 Markdown（通过 Block API）、Word 或 PDF（通过导出 API）。**支持增量拉取**——仅重新获取远端有变更的文档，跳过未变化的内容。自动生成质检报告。

2. **整理 (Organize)** — 在 AI 辅助下重组、充实、清理笔记。

3. **推送 (Push)** — 将 Markdown 上传为飞书在线文档。支持单文件推送和**整个空间批量增量推送**（仅上传本地有修改的文件），自动检测冲突。**本地 `.md` 互引自动解析为飞书链接**，并转换为 `mention_doc` 元素使飞书关系图谱生效。

4. **对比 & 管理** — 生成本地 vs 远端对比报告、查看同步状态、删除飞书文档（移入回收站并更新本地索引）。

---

## 快速开始

### 前置条件

- Python 3.10+
- Node.js 14+（用于 lark-cli）
- AI 编程工具（[Cursor](https://cursor.sh) / [Claude Code](https://docs.anthropic.com/en/docs/claude-code) / 其他）

### 安装 lark-cli

```bash
# 安装 CLI
npm install -g @larksuite/cli

# 安装 AI Agent Skills（可选，用于 AI agent 场景）
npx skills add larksuite/cli -y -g
```

### 配置与登录

```bash
# 配置应用凭证（首次，交互式引导）
lark-cli config init

# 登录（--recommend 自动选择常用权限范围）
lark-cli auth login --recommend

# 验证
lark-cli auth status
```

### 使用示例

```bash
# 知识库操作
lark-cli wiki +list-spaces              # 列出知识空间
lark-cli wiki +list-nodes --space-id xx  # 列出节点

# 文档操作
lark-cli docs +fetch --api-version v2 --doc xx  # 读取文档（原生 Markdown）
lark-cli docs +create --api-version v2 --title "周报" --markdown "# 进展\n- 完成 X"

# 日历、消息、任务等
lark-cli calendar +agenda
lark-cli im +messages-send --chat-id "oc_xxx" --text "Hello"

# 原始 API 调用（覆盖 2500+ API）
lark-cli api GET /open-apis/wiki/v2/spaces
```

> 详细用法参见 [lark-cli 官方文档](https://github.com/larksuite/cli)

---

## 一键使用（无需 AI）

支持拉取、推送、增量同步、对比管理，全部通过命令行完成。

### 1. 环境准备（首次）

```bash
# ① 安装 lark-cli（需要 Node.js 14+）
npm install -g @larksuite/cli

# ② 初始化配置（交互式，需填入飞书应用的 App ID 和 App Secret）
lark-cli config init --new

# ③ 登录（浏览器会弹出飞书授权页面，点击同意即可）
lark-cli auth login --recommend

# ④ 验证：看到 "authenticated" 就说明登录成功
lark-cli auth status
```

> **没有飞书应用？** 到 [飞书开放平台](https://open.feishu.cn/app) 创建一个企业自建应用，获取 App ID / App Secret，并在「权限管理」中开通 `wiki:wiki:readonly`、`docx:document:readonly`、`drive:drive:readonly` 等权限。

### 2. 拉取文档

```bash
cd scripts

# 拉取单篇文档
python feishu_wiki.py pull "https://my.feishu.cn/wiki/Bww8w..." --scope single

# 拉取文档及其所有子文档（递归）
python feishu_wiki.py pull "https://my.feishu.cn/wiki/Bww8w..." --scope tree

# 拉取整个知识库（从任意 wiki URL 自动提取 space_id）
python feishu_wiki.py pull "https://my.feishu.cn/wiki/Bww8w..." --scope space

# 跳过图片下载（默认会下载图片和附件）
python feishu_wiki.py pull "https://my.feishu.cn/wiki/Bww8w..." --scope tree --no-images

# 强制全量拉取（忽略增量清单，重新拉取所有文档）
python feishu_wiki.py pull "https://my.feishu.cn/wiki/Bww8w..." --scope space --full
```

**增量拉取**（默认行为）：首次拉取后，后续拉取自动对比远端 `edit_time`，仅重新获取有变更的文档，未变化的文档直接跳过。`--full` 可强制全量拉取。

自动完成全链路：解析 URL → 追溯 wiki 层级 → 增量对比 → 获取 blocks → 转为 Markdown → 下载图片/附件 → 按 wiki 层级落地到 `spaces/<空间名>/`。

### 3. 推送文档（Markdown → 飞书云文档）

```bash
cd scripts

# === 单文件推送 ===

# 修改已拉取的文件后直接回写（自动从文件头部检测源文档 URL）
python feishu_wiki.py push "spaces/知识库/子目录/文档.md"

# 在指定 wiki 节点下新建文档
python feishu_wiki.py push "path/to/doc.md" --parent "https://my.feishu.cn/wiki/xxx"

# 覆盖已有 wiki 文档的内容（保留文档 URL 不变）
python feishu_wiki.py push "path/to/doc.md" --update "https://my.feishu.cn/wiki/xxx"

# 自定义文档标题（默认使用文件名）
python feishu_wiki.py push "path/to/doc.md" --parent "https://my.feishu.cn/wiki/xxx" --title "周报"

# === 批量增量推送 ===

# 推送整个空间中本地有修改的文件
python feishu_wiki.py push --space "知识库名"

# 推送空间中指定子目录的修改
python feishu_wiki.py push --space "知识库名" --path "子目录/路径"

# 冲突时强制推送（覆盖远端变更）
python feishu_wiki.py push --space "知识库名" --force
```

**批量推送**会自动对比本地文件 MD5 与上次推送时的快照，仅上传有修改的文件。如果同时检测到远端也有变更（冲突），默认跳过并提示，`--force` 可强制覆盖。存在互引依赖时自动拓扑排序，被引用文件先推送；检测到循环引用时告警并继续。

**支持的内容转换：**

| 本地 Markdown | 飞书云文档 |
|---|---|
| 标题、正文、列表、代码块、引用、分割线、超链接 | 对应飞书富文本块 |
| 短表格（≤8 行） | 文档内嵌表格（富文本） |
| 长表格（>8 行） | 嵌入式电子表格（自动创建并写入数据） |
| 图片（本地路径） | 自动上传并插入文档末尾 |
| 本地 `.md` 引用（`[text](./file.md)`） | 飞书 `mention_doc`（关系图谱可见） |

**本地引用自动解析**：推送时本地相对路径引用 `[text](./other.md)` 自动替换为飞书 URL（从飞书原文头或 manifest 查找），本地文件保持相对引用不变。推送后还会自动将飞书链接转为 `mention_doc` 元素，使飞书的「本文引用 / 反向引用」关系图谱生效。

**自动检测源文档**：拉取的 Markdown 文件头部包含 `> 飞书原文: [title](url)`，push 时自动提取此 URL 作为更新目标，无需手动指定 `--update`。

### 4. 对比与管理

```bash
cd scripts

# 生成本地 vs 远端对比报告（输出到终端）
python feishu_wiki.py diff "知识库名"

# 将报告保存到文件
python feishu_wiki.py diff "知识库名" -o report.md

# 仅对比指定子目录范围（递归）
python feishu_wiki.py diff "知识库名" --path "子目录/路径"

# 查看空间同步状态（本地统计）
python feishu_wiki.py status "知识库名"

# 同时检查远端变更
python feishu_wiki.py status "知识库名" --check-remote

# 仅查看指定子目录的状态
python feishu_wiki.py status "知识库名" --path "子目录/路径" --check-remote

# 删除飞书文档（移入回收站，同步更新本地索引）
python feishu_wiki.py delete "https://my.feishu.cn/wiki/xxx" --space "知识库名"

# 批量删除多个文档
python feishu_wiki.py delete "https://my.feishu.cn/wiki/aaa" "https://my.feishu.cn/wiki/bbb" --space "知识库名"
```

**典型工作流**：先用 `diff` 生成对比报告，审查哪些文档需要处理，再根据报告选择性执行 `pull`（获取远端变更）或 `delete`（清理不需要的文档）。

> **删除权限**：删除操作需要 `drive:drive` 权限。如未授权，运行 `lark-cli auth login --scope "drive:drive"` 添加权限。

### 5. 增量同步机制

所有增量操作基于**同步清单**（`_meta/sync_manifest.json`），每个空间一份。清单记录了每个飞书文档的元数据：

```json
{
  "space_id": "7xxx",
  "nodes": {
    "node_token_1": {
      "obj_token": "xxx",
      "title": "文档标题",
      "obj_edit_time": "1711234567",
      "local_file": "子目录/文档标题.md",
      "local_md5": "d41d8cd98f00b204e9800998ecf8427e",
      "pulled_at": "2026-03-31T10:00:00+00:00"
    }
  }
}
```

| 字段 | 用途 |
|------|------|
| `obj_edit_time` | 远端最后编辑时间，增量拉取时与远端对比，不同则重新拉取 |
| `local_md5` | 本地文件 MD5，增量推送时与当前文件对比，不同则推送 |
| `local_file` | 本地相对路径，**反向索引**——通过 node_token 查找本地文件 |

**变更检测流程：**

```
拉取 (Pull)                                推送 (Push)
─────────────                              ─────────────
远端 edit_time  ──┐                        本地文件 MD5  ──┐
                  ├─▶ 与清单对比 → 变更列表                ├─▶ 与清单对比 → 变更列表
清单 edit_time  ──┘                        清单 MD5     ──┘
```

### 6. 典型增量同步工作流

```bash
cd scripts

# ① 首次全量拉取（建立同步清单）
python feishu_wiki.py pull "https://my.feishu.cn/wiki/xxx" --scope space

# ② 日常增量拉取（仅获取远端变更，自动跳过未修改文档）
python feishu_wiki.py pull "https://my.feishu.cn/wiki/xxx" --scope space

# ③ 本地修改文件后，增量推送（仅推送有修改的文件）
python feishu_wiki.py push --space "知识库名"

# ④ 查看同步状态（检查本地和远端变更）
python feishu_wiki.py status "知识库名" --check-remote

# ⑤ 生成对比报告（审查差异后选择性处理）
python feishu_wiki.py diff "知识库名" -o report.md
```

### 备选：拉取为 Word / PDF

```bash
cd scripts
python feishu_downloader.py <obj_token> "文档标题" --fmt docx
```

### 备选：重新转换已缓存的 blocks

```bash
cd scripts
python feishu_puller.py --space "知识库名" convert .cache/blocks/<obj_token>.json "标题"
```

---

## 通过 AI Agent 操作

除 CLI 外，也可通过 AI agent 调用 Python API 实现拉取/推送/同步：

```python
from feishu_wiki import pull
from wiki_push import push, push_space
from wiki_sync import diff_report, cmd_status, delete_wiki_nodes

# 拉取（增量）
pull("https://my.feishu.cn/wiki/xxx", scope="tree")

# 强制全量拉取
pull("https://my.feishu.cn/wiki/xxx", scope="space", full=True)

# 单文件推送
push("spaces/xxx/doc.md")
push("doc.md", parent_url="https://my.feishu.cn/wiki/xxx")
push("doc.md", target_url="https://my.feishu.cn/wiki/xxx", title="周报")

# 批量增量推送
push_space("知识库名")
push_space("知识库名", sub_path="子目录", force=True)

# 对比报告
report = diff_report("知识库名")

# 同步状态
cmd_status("知识库名", check_remote=True)

# 删除文档
delete_wiki_nodes(["https://my.feishu.cn/wiki/xxx"], space_name="知识库名")
```

---

## 脚本说明

| 脚本 | 功能 |
|------|------|
| `feishu_wiki.py` | **CLI 入口**：pull / push / diff / delete / status 五大命令 |
| `wiki_push.py` | 推送逻辑：单文件/批量推送、引用解析、依赖排序、mention_doc 转换 |
| `wiki_sync.py` | 同步管理：对比报告、同步状态、文档删除 |
| `sync_manifest.py` | 增量同步清单：变更检测、反向索引、冲突识别 |
| `config.py` | 共享路径、URL、lark-cli 检查、日志配置 |
| `feishu_api.py` | 飞书 Open API 调用（lark-cli 后端）+ 电子表格读取 + 导出 |
| `feishu_blocks.py` | Block 数据构建器 + 批量 block CRUD 操作 |
| `feishu_converter.py` | 飞书 blocks → Markdown（类实现，无全局状态） |
| `inspection.py` | 质检报告生成器（ERROR / WARNING / INFO） |
| `feishu_puller.py` | 拉取编排：获取 → 缓存 → 转换 → 报告 |
| `feishu_downloader.py` | Word / PDF 导出下载 |
| `feishu_uploader.py` | Markdown → 飞书 blocks + 上传 |

## 快捷命令（Makefile）

项目提供 Makefile 快捷方式，在项目根目录执行：

```bash
make help                                    # 查看所有命令

# ─── 拉取 ───
make pull URL="https://my.feishu.cn/wiki/xxx"          # 单篇
make pull-tree URL="https://my.feishu.cn/wiki/xxx"     # 递归拉取子文档
make pull-space URL="https://my.feishu.cn/wiki/xxx"    # 整个空间（增量）
make pull-full URL="https://my.feishu.cn/wiki/xxx"     # 整个空间（全量）

# ─── 推送 ───
make push SPACE="知识库名"                               # 批量增量推送
make push SPACE="知识库名" PATH="子目录"                  # 推送指定目录
make push-force SPACE="知识库名"                          # 强制推送（覆盖冲突）
make push-file FILE="spaces/知识库/文档.md"               # 推送单文件

# ─── 状态 ───
make status SPACE="知识库名"                              # 同步状态 + 远端检查
make diff SPACE="知识库名"                                # 对比报告

# ─── 认证 ───
make auth                                                # 检查登录状态
make login                                               # 登录飞书
```

## 原始命令速查

```bash
cd scripts

# 拉取
python feishu_wiki.py pull <url> --scope single|tree|space [--no-images] [--full]

# 推送
python feishu_wiki.py push <file.md> [--parent <url>] [--update <url>] [--title "标题"]
python feishu_wiki.py push --space "空间名" [--path "子目录"] [--force]

# 对比
python feishu_wiki.py diff "空间名" [--path "子目录"] [-o report.md]

# 状态
python feishu_wiki.py status "空间名" [--path "子目录"] [--check-remote]

# 删除
python feishu_wiki.py delete <url>... --space "空间名"
```

## 目录结构

按飞书知识库层级组织，最终笔记直接在空间根目录，工作区和资源分离：

```
ai-feishu/
├── .claude/CLAUDE.md                  ← AI 助手上下文（主文件）
├── .cursor/rules/feishu-notes.md      ← 指向 CLAUDE.md
├── README.md                          ← 本文件
├── scripts/                           ← 所有脚本代码
│   ├── feishu_wiki.py                 ← CLI 入口（pull/push/diff/delete/status）
│   ├── wiki_push.py                   ← 推送逻辑
│   ├── wiki_sync.py                   ← 同步管理（diff/delete/status）
│   ├── sync_manifest.py               ← 增量同步清单
│   └── ...                            ← 其他模块
└── spaces/                            ← 按知识库空间组织
    └── <知识库名>/
        ├── 文档A.md                   ← 最终笔记，直接在根
        ├── 子节点/                    ← 镜像飞书知识库层级
        │   └── 文档B.md
        ├── _assets/                   ← 图片、附件等资源
        │   ├── images/
        │   └── attachments/
        └── _meta/                     ← 工作区（gitignored）
            ├── sync_manifest.json     ← 增量同步清单（反向索引）
            ├── draft/                 ← 拉取的中间产物 + 质检报告
            └── cache/blocks/          ← blocks JSON 缓存
```

> 旧版 `input/` / `output/` / `data/` 目录仍然支持（向后兼容）。不传 `space_name` 时使用旧布局。

## 转换覆盖

拉取时通过 Block API 获取文档结构，Python 转换器负责将 blocks 转为 Markdown：

| 飞书 Block 类型 | Markdown 输出 | 处理方式 |
|---|---|---|
| 文本 | 纯文本 + **加粗**、*斜体*、`代码` 等 | 原生（blocks API） |
| 标题 1–9 | `# … #########` | 原生 |
| 无序/有序列表 | `- …` / `1. …`（支持嵌套） | 原生 |
| 代码块 | ` ```lang … ``` ` | 原生 |
| 引用 | `> …` | 原生 |
| 待办 | `- [ ]` / `- [x]` | 原生 |
| 分割线 | `---` | 原生 |
| 超链接 | `[text](url)` | 原生 |
| 表格 (type 19 & 31) | Markdown 表格 | Python 转换 |
| 内嵌电子表格 (type 30) | Markdown 表格（通过 Sheets API 读取内容） | Python 后处理 |
| 图片 (type 18/27) | 下载到 `_assets/images/`，生成本地路径引用 | Python 后处理 |
| 文件/附件 (type 23/28) | 下载到 `_assets/attachments/`，生成本地路径引用 | Python 后处理 |
| 高亮块 | `> emoji content` | Python 转换 |
| 折叠块 | `<details><summary>…</summary>…</details>` | Python 转换 |
| 多维表格 | 占位符（记录在质检报告中） | 质检报告 WARNING |
| 画板 | 占位符（记录在质检报告中） | 质检报告 WARNING |

## 格式保真度（Round-trip Fidelity）

拉取→本地编辑→推回飞书时，各格式的往返保真度：

| 飞书元素 | 拉取为 | 推回为 | 保真度 |
|---------|--------|--------|--------|
| 文本/标题/列表/代码块/引用/分割线 | 对应 Markdown | 原格式 | ✅ 无损 |
| 富文本表格 (grid) | `<!-- feishu:grid -->` + MD表格 | 富文本表格 | ✅ 无损 |
| 嵌入式电子表格 (sheet) | `<!-- feishu:sheet -->` + MD表格 | 嵌入式电子表格 | ✅ 无损 |
| 高亮块 (callout) | `<!-- feishu:callout -->` + 引用 | 高亮块 | ✅ 无损 |
| 折叠块 (toggle) | `<!-- feishu:toggle -->` + `<details>` | 折叠块 | ✅ 无损 |
| 图片 | 下载+本地路径 | 重新上传 | ✅ 内容无损 |
| 待办事项 | `- [ ]` / `- [x]` | 文本 | ⚠️ 格式降级 |
| 链接预览 | URL | 普通链接 | ⚠️ 格式降级 |
| 多维表格 (bitable) | `<!-- feishu:bitable DO_NOT_EDIT -->` 占位 | 跳过不推送 | 🔒 保护 |
| 画板 (whiteboard) | `<!-- feishu:whiteboard DO_NOT_EDIT -->` 占位 | 跳过不推送 | 🔒 保护 |
| 分栏布局 | 忽略容器 | ❌ | ❌ 丢失 |

### 元数据标注机制

拉取时自动在 Markdown 中插入不可见的 HTML comment 记录原始飞书 block 类型：

```markdown
<!-- feishu:grid rows=12 cols=3 -->
| 列1 | 列2 | 列3 |
| --- | --- | --- |
| ... | ... | ... |

<!-- feishu:callout icon=💡 color=blue -->
> 💡 这是一个高亮提示

<!-- feishu:toggle -->
<details>
<summary>点击展开</summary>
折叠内容...
</details>

<!-- feishu:bitable token=bascnXXX DO_NOT_EDIT -->
> ⚠️ [多维表格] 此内容仅在飞书中可用
```

推送时自动解析这些标注，恢复原始飞书格式。没有标注的新表格按行数规则处理（≤8行→富文本表格，>8行→电子表格）。

### AI Agent 编辑约束

使用 AI agent 整理文档时，agent 必须遵守：
- **不得删除** `<!-- feishu:... -->` 注释标记
- 可以自由编辑标记下方的内容（修改表格数据、改写文本等）
- 可以在标记块之间添加新内容
- **不得修改** `DO_NOT_EDIT` 标记的占位块

### AI 整理推荐工作流

```bash
# ① 增量拉取
python feishu_wiki.py pull "https://my.feishu.cn/wiki/xxx" --scope space

# ② 确认无冲突
python feishu_wiki.py status "知识库名" --check-remote

# ③ AI agent 整理本地 MD 文件（保留 feishu: 注释标记）

# ④ 推送前再次确认远端状态
python feishu_wiki.py status "知识库名" --check-remote

# ⑤ 增量推送
python feishu_wiki.py push --space "知识库名"

# ⑥ 验证结果
python feishu_wiki.py diff "知识库名"
```

## 备注

- **Token 类型**：`node_token` 用于 wiki URL，`obj_token` 用于 API 调用（Block API 等）
- **lark-cli token**：存储在 OS 钥匙链，由 `lark-cli auth` 管理，无需手动处理
- **用户 token 有效期**：OAuth 登录后约 2 小时有效，过期后运行 `lark-cli auth login --recommend` 重新登录
