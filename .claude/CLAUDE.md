# ai-feishu — 飞书笔记工具上下文

> **本文件是项目的持久化上下文。每次规则变更后必须渐进式更新。**
> AI 助手每次进入本项目时应加载此文件。
> `.cursor/rules/feishu-notes.md` 是本文件的符号链接。

---

## 1. 项目目的

一个**通用**的飞书（Feishu）笔记管理工具包：

1. **拉取 (Pull)** — 下载飞书文档（知识库或独立文档）为 Markdown、Word 或 PDF，支持**增量拉取**（仅重新获取远端有变更的文档）。
2. **整理 (Organize)** — 在 AI 辅助下重组和充实笔记。
3. **推送 (Push)** — 将整理后的笔记上传回飞书作为在线文档，支持**批量增量推送**（仅上传本地有修改的文件，自动检测冲突）。
4. **对比 & 管理** — 生成本地 vs 远端对比报告（`diff`）、查看同步状态（`status`）、删除飞书文档（`delete`）。

---

## 2. 核心原则

### 2.1 记录保真

- SQL、配置项、枚举值、连接字符串、cron 表达式等属于**记录**——必须 1:1 保留。
- **可以**：添加分类、表头、格式改进。
- **不可以**：改写原始措辞、删除参数、简化细节。

### 2.2 隔离性

- 逻辑独立的条目必须保持分离。
- 判断标准：不同数据源、不同职责、不同维护人 → 隔离。

### 2.3 表格治理

维护表格时：
- 每个治理表至少包含**状态列**和**分类列**以支持筛选。
- 优先用**一张大表 + 列筛选**，而非按类型拆分多张小表。
- 根据表格领域主动建议有用的表头列。

### 2.4 渐进式规则更新

用户同意的结构性或规则变更后，**更新本文件**以便后续会话继承该决策。

### 2.5 质检驱动

每次拉取操作都会在转换文档旁生成质检报告，不会静默丢失任何内容：
- **ERROR** — 数据丢失（未知 block 类型、转换失败）
- **WARNING** — 部分转换（文件、画板、sheet 读取失败）
- **INFO** — 占位符（带 media_id 的图片、已成功解析的 sheet）

用户必须审查 ERROR / WARNING 级别的条目。

---

## 3. 工具后端：MCP 与 CLI

项目支持两种 API 后端，脚本层自动选择。

### 3.1 后端选择策略

| 场景 | 推荐后端 | 原因 |
|------|----------|------|
| 新项目首次搭建 | **lark-cli** | 覆盖广、安装简单、适配任意 AI 工具 |
| Cursor 内交互式操作 | **Feishu MCP** | 原生 tool call 体验好 |
| 知识库（Wiki）管理 | **lark-cli** | `lark-wiki` Skill 专门优化 |
| 日历/邮件/任务等扩展操作 | **lark-cli** | MCP 不覆盖这些领域 |
| 超链接创建 | **direct API**（`feishu_api.create_blocks()`） | MCP 会剥离 link 属性 |

### 3.2 lark-cli 参考

[lark-cli](https://github.com/larksuite/cli)（MIT 协议）是飞书开放平台官方 CLI 工具，覆盖 11 个业务域、200+ 命令。

**安装与认证：**

```bash
npm install -g @larksuite/cli
npx skills add larksuite/cli -y -g
lark-cli config init          # 配置应用凭证
lark-cli auth login --recommend  # OAuth 登录
```

**三层命令体系：**

| 层级 | 示例 | 说明 |
|------|------|------|
| Shortcuts (`+`) | `lark-cli docs +read --document-id xx` | 人类 & AI 友好，智能默认值 |
| API Commands | `lark-cli calendar events instance_view --params '{...}'` | 1:1 映射平台端点 |
| Raw API | `lark-cli api GET /open-apis/wiki/v2/spaces` | 覆盖 2500+ API |

**本项目相关的 CLI 操作：**

```bash
# 知识库
lark-cli wiki +list-spaces
lark-cli wiki +list-nodes --space-id <id>

# 文档
lark-cli docs +read --document-id <id>
lark-cli docs +create --title "标题" --markdown "# 内容"

# 电子表格
lark-cli sheets +read --spreadsheet-token <token>

# 云空间
lark-cli drive +upload --file ./report.pdf --folder-token <token>
lark-cli drive +download --file-token <token> --output ./file.pdf
```

**Agent Skills（19 个）：**

`lark-shared` / `lark-calendar` / `lark-im` / `lark-doc` / `lark-drive` / `lark-sheets` / `lark-base` / `lark-task` / `lark-mail` / `lark-contact` / `lark-wiki` / `lark-event` / `lark-vc` / `lark-whiteboard` / `lark-minutes` / `lark-openapi-explorer` / `lark-skill-maker` / `lark-workflow-meeting-summary` / `lark-workflow-standup-report`

### 3.3 Feishu MCP 工具列表

- `get_feishu_root_folder_info` — 根文件夹 + 知识空间
- `get_feishu_folder_files` — 列出文件夹或知识库节点中的文件
- `get_feishu_document_info` — 元数据，解析 wiki URL → tokens
- `get_feishu_document_blocks` — 完整 block 结构
- `search_feishu_documents` — 关键词搜索
- `create_feishu_document` — 在知识库或云空间创建新文档
- `batch_create_feishu_blocks` — 创建 text/heading/list/code/image blocks
- `create_feishu_table` — 创建表格 block
- `update_feishu_block_text` — 更新已有 block 文本
- `delete_feishu_document_blocks` — 删除 blocks
- `upload_and_bind_image_to_block` — 上传图片并绑定到 block
- `get_feishu_image_resource` — 通过 media_id 下载图片
- `fill_whiteboard_with_plantuml` — 填充画板

### 3.4 已知限制

- **MCP 超链接**：MCP 的 `text_element_style` schema 会**剥离 `link` 属性**。需要超链接的 block 必须通过 `feishu_api.create_blocks()`（direct API）创建。
- **MCP 覆盖范围**：仅文档/知识库基础操作；日历、邮件、任务等不在 MCP 能力范围内。

### 3.5 Token 说明

- `node_token` — 用于 wiki URL：`https://my.feishu.cn/wiki/{node_token}`
- `obj_token` — 用于获取 blocks：`get_feishu_document_blocks(documentId=obj_token)`
- MCP 用户 token 缓存于 `~/user_token_cache.json`，2 小时有效，MCP 工具调用自动刷新
- lark-cli token 存储在 OS 钥匙链，由 `lark-cli auth` 管理

---

## 4. 工作流与命令

### 4.1 CLI 命令总览

```bash
cd scripts

# 拉取（增量，默认行为；--full 强制全量）
python feishu_wiki.py pull <url> --scope single|tree|space [--no-images] [--full]

# 推送（单文件 或 批量增量）
python feishu_wiki.py push <file.md> [--parent <url>] [--update <url>] [--title "标题"]
python feishu_wiki.py push --space "空间名" [--path "子目录"] [--force]

# 对比报告
python feishu_wiki.py diff "空间名" [--path "子目录"] [-o report.md]

# 同步状态
python feishu_wiki.py status "空间名" [--path "子目录"] [--check-remote]

# 删除飞书文档（移入回收站）
python feishu_wiki.py delete <url>... --space "空间名"
```

### 4.2 增量同步机制

所有增量操作基于**同步清单**（`_meta/sync_manifest.json`），每个空间一份，由 `sync_manifest.py` 管理。

**清单结构**：每个 node_token 对应一条记录，包含 `obj_token`、`title`、`obj_edit_time`（远端编辑时间）、`local_file`（本地路径=反向索引）、`local_md5`（本地 MD5）、`pulled_at`、`pushed_at`。

**变更检测**：
- **拉取**：对比远端 `obj_edit_time` 与清单记录，不同则重新拉取
- **推送**：对比本地文件当前 MD5 与清单记录，不同则推送
- **冲突**：远端和本地同时有变更时标记冲突，默认跳过，`--force` 可强制覆盖

### 4.3 Phase 1 — 拉取

| 步骤 | 工具 / 脚本 | 说明 |
|------|-------------|------|
| **一键拉取** | `feishu_wiki.py pull <url> --scope single｜tree｜space` | 增量拉取（对比 edit_time，跳过未变更文档） |
| **强制全量** | `feishu_wiki.py pull <url> --scope space --full` | 忽略清单，重新拉取所有文档 |
| 解析 URL/token | MCP `get_feishu_document_info` 或 `lark-cli docs +read` | 解析 wiki URL → `obj_token` + `node_token` |
| 获取 blocks | `get_doc_blocks()` | 分页获取完整 block 树 |
| 缓存 blocks | `feishu_puller.cache_blocks()` | 保存 JSON 到 `spaces/<名>/_meta/cache/blocks/` |
| 转换为 Markdown | `feishu_converter.FeishuConverter.convert()` | 类实现，无全局状态；通过 Sheets API 解析内嵌表格 |
| 生成报告 | `inspection.save_report()` | 逐文档 `*_inspection.md` |
| 备选下载 | `feishu_downloader.download_doc()` | Word/PDF，通过飞书导出 API |

### 4.4 Phase 2 — 整理

人工或 AI 辅助完成。从 `spaces/<名>/_meta/draft/` 读取，整理后放入 `spaces/<名>/`（空间根目录，镜像飞书层级）。

### 4.5 Phase 3 — 推送

| 步骤 | 工具 / 脚本 | 说明 |
|------|-------------|------|
| 单文件推送 | `wiki_push.push()` | 自动检测源 URL、创建/更新飞书文档 |
| 批量增量推送 | `wiki_push.push_space()` | 对比本地 MD5，仅推送变更文件，检测冲突 |
| Markdown 预处理 | `wiki_push._preprocess_md()` | 长表格 → 嵌入式电子表格，图片收集 |
| 创建 blocks | `lark-cli docs +update` | 文本、标题、列表、代码 |
| 上传图片 | `lark-cli docs +media-insert` | 自动上传本地图片到飞书文档 |

### 4.6 Phase 4 — 对比 & 管理

| 步骤 | 工具 / 脚本 | 说明 |
|------|-------------|------|
| 对比报告 | `wiki_sync.diff_report()` | 分类输出：新增/变更/删除/冲突 |
| 同步状态 | `wiki_sync.cmd_status()` | 本地统计 + 可选远端检查 |
| 删除文档 | `wiki_sync.delete_wiki_nodes()` | 调用 Drive API 移入回收站，需 `drive:drive` 权限 |

---

## 5. 脚本索引

| 脚本 | 职责 |
|------|------|
| `feishu_wiki.py` | **CLI 入口**：pull / push / diff / delete / status 五大命令 + Wiki API helpers + 增量拉取逻辑 |
| `wiki_push.py` | 推送逻辑：单文件/批量推送、引用解析（本地→飞书 URL）、依赖排序、mention_doc 转换、MD 预处理 |
| `wiki_sync.py` | 同步管理：对比报告（`diff_report`）、同步状态（`cmd_status`）、文档删除（`delete_wiki_nodes`） |
| `sync_manifest.py` | 增量同步清单：`SyncManifest` 类、`NodeEntry` 数据类、变更检测、反向索引、冲突识别 |
| `config.py` | 共享路径（`SpacePaths` 含 `manifest` 路径）、URL、后端选择（auto/cli/mcp）、日志配置 |
| `feishu_api.py` | 通用 `feishu_api()` 封装（CLI/curl 双后端）+ 电子表格读取 + 文档导出 |
| `feishu_blocks.py` | Block 数据构建器 + 批量 block CRUD 操作 |
| `feishu_converter.py` | Block → Markdown（类 `FeishuConverter`）；解析内嵌电子表格 |
| `inspection.py` | 质检报告生成器（ERROR / WARNING / INFO） |
| `feishu_puller.py` | 拉取编排：获取 → 缓存 → 转换 → 逐文档报告（`promote_draft` 返回 MD5） |
| `feishu_downloader.py` | Word/PDF 导出 |
| `feishu_uploader.py` | Markdown → 飞书 blocks + 上传 |

---

## 6. 目录结构

按飞书知识库层级组织，最终笔记在空间根，工作区和资源分离：

```
ai-feishu/
├── .claude/CLAUDE.md                  ← 本文件（主文件）
├── .cursor/rules/feishu-notes.md      ← 指向 ../../.claude/CLAUDE.md
├── README.md
├── scripts/                           ← 所有脚本代码
│   ├── feishu_wiki.py                 ← CLI 入口（pull/push/diff/delete/status）
│   ├── wiki_push.py                   ← 推送逻辑（引用解析 + mention_doc + 批量增量）
│   ├── wiki_sync.py                   ← 同步管理（diff/delete/status）
│   ├── sync_manifest.py               ← 增量同步清单
│   ├── config.py                      ← 路径、后端选择、SpacePaths
│   ├── feishu_api.py                  ← API 调用（CLI/curl 双后端）
│   ├── feishu_blocks.py               ← Block 构建器 + 批量 CRUD
│   ├── feishu_converter.py            ← Block → Markdown
│   ├── inspection.py                  ← 质检报告
│   ├── feishu_puller.py               ← 拉取编排
│   ├── feishu_downloader.py           ← Word/PDF 导出
│   └── feishu_uploader.py             ← Markdown → 飞书上传
└── spaces/                            ← 按知识库空间组织
    └── <知识库名>/
        ├── (笔记 & 子目录)            ← 最终结果，直接镜像飞书层级
        ├── _assets/                   ← 图片、附件等资源
        │   ├── images/
        │   └── attachments/
        └── _meta/                     ← 工作区（gitignored）
            ├── sync_manifest.json     ← 增量同步清单（反向索引）
            ├── draft/                 ← 拉取的中间产物 + 质检报告
            └── cache/blocks/          ← blocks JSON 缓存
```

> 旧版 `input/` / `output/` / `data/` 仍然支持。不传 `space_name` 时使用旧布局。

---

## 7. 决策日志

| 日期 | 决策 | 原因 |
|------|------|------|
| 2026-02-26 | 从单空间导出重构为通用工具 | 支持任意飞书知识库/文档 |
| 2026-02-26 | 类实现的转换器（无全局状态） | 支持并发/重复转换 |
| 2026-02-26 | MCP 优先，direct API 兜底 | MCP 处理认证；API 仅用于 MCP 不支持的功能 |
| 2026-02-26 | 表格 → 电子表格（spreadsheet）上传 | 用户偏好可筛选的电子表格 |
| 2026-02-26 | 带严重级别的质检报告 | 不静默丢失任何内容；用户审查 ERROR/WARNING 条目 |
| 2026-02-26 | 内嵌电子表格通过 Sheets API 解析 | 表格内容现在以 Markdown 表格形式内联 |
| 2026-02-26 | 逐文档质检报告 | 每次拉取在 .md 文件旁生成 `*_inspection.md` |
| 2026-02-26 | `.claude/CLAUDE.md` 为主，`.cursor/rules/` 为链接 | 兼容 Claude 和 Cursor |
| 2026-03-29 | 新增 lark-cli 作为替代后端 | 覆盖更广（200+ 命令，11 业务域），支持 Cursor 之外的 AI 工具 |
| 2026-03-29 | `feishu_api()` 自动选择 CLI / curl 后端 | 用户无需改代码即可切换后端 |
| 2026-03-29 | 文档全面中文化 | 面向中文用户的项目 |
| 2026-03-29 | 按知识库空间组织目录结构 | 最终笔记在空间根、_meta/ 存工作区、_assets/ 存资源 |
| 2026-03-29 | 从 feishu_api.py 拆分 feishu_blocks.py | 单文件不超 400 行 |
| 2026-03-30 | 新增 feishu_wiki.py（一键 wiki 拉取 & 推送 CLI） | pull: URL → Markdown（single/tree/space）；push: Markdown → 飞书云文档（--parent 新建 / --update 覆盖） |
| 2026-03-30 | `_call_via_cli` 自动提取 URL query params 为 `--params` | lark-cli 不支持 URL 内嵌 query string |
| 2026-03-30 | `_download_binary_via_cli` 用 `cwd` + 相对文件名 | lark-cli 安全策略要求 `--output` 为相对路径 |
| 2026-03-30 | `_promote_draft` 自动修正 `_assets/` 相对路径 | draft 目录比最终位置多两层，promote 时路径深度需调整 |
| 2026-03-30 | `_pull_one` 添加 try/except 错误容错 | 单文档失败不中断批量拉取 |
| 2026-03-30 | `--fetch-images` 默认开启 | 图片和附件是文档不可分割的部分 |
| 2026-03-31 | 增量同步：基于 `sync_manifest.json` 的 `obj_edit_time` + `local_md5` | 避免全量拉取/推送，性能提升 ~73%（185 文档空间实测） |
| 2026-03-31 | 反向索引：manifest 中 node_token ⟷ local_file 双向映射 | 支持从 token 查本地文件，从本地文件查 token |
| 2026-03-31 | 拆分 feishu_wiki.py → wiki_push.py + wiki_sync.py | 单文件不超 400 行，职责单一：拉取/推送/同步管理 |
| 2026-03-31 | 新增 diff / status / delete 命令 | 支持对比报告审查、同步状态查看、选择性删除 |
| 2026-03-31 | 删除操作通过 Drive API + curl 实现 | lark-cli DELETE 存在静默失败问题，curl 更可靠 |
| 2026-03-31 | 冲突检测：远端和本地同时变更时标记冲突 | 防止意外覆盖，`--force` 可强制推送 |
| 2026-04-01 | 推送时自动解析本地 `.md` 互引为飞书 URL | 本地保持相对引用（便于编辑），仅推送内容中替换 |
| 2026-04-01 | 推送依赖拓扑排序 + 环检测 | Kahn 算法确保被引用文件先推送，循环引用告警并继续 |
| 2026-04-01 | 推送后自动将飞书链接转为 `mention_doc` 元素 | 使飞书「本文引用/反向引用」关系图谱生效 |
| 2026-04-01 | pull 冲突时自动创建 `.md.local` 备份 | 防止远端拉取覆盖本地修改 |
| 2026-04-01 | Makefile 快捷命令 | 降低使用门槛，无需记忆完整命令 |
