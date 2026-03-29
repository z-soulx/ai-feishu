# ai-feishu — 飞书笔记管理工具

通过 AI 辅助，从飞书拉取、整理、推送文档。支持 **Feishu MCP** 和 **[lark-cli](https://github.com/larksuite/cli)** 双后端。

## 概览

```
  飞书云端                     本地                      飞书云端
 ┌───────────┐    拉取     ┌───────────┐    推送     ┌───────────┐
 │  知识库 /  │ ─────────▶ │ Markdown  │ ─────────▶ │  在线文档   │
 │   文档     │            │ Word/PDF  │            │  电子表格   │
 └───────────┘             └─────┬─────┘            └───────────┘
                                 │
                              整理
                           (AI 辅助)
```

### 三阶段流程

1. **拉取 (Pull)** — 将飞书文档下载为 Markdown（通过 Block API）、Word 或 PDF（通过导出 API / 浏览器）。自动生成质检报告，标记图片、附件和不可转换内容。

2. **整理 (Organize)** — 在 AI 辅助下重组、充实、清理笔记。输入放在 `input/`，输出放在 `output/`。

3. **推送 (Push)** — 将整理好的 Markdown 上传为飞书在线文档（非原始文件上传）。表格自动转为飞书电子表格以支持筛选。

---

## 快速开始

### 前置条件

- Python 3.10+
- AI 编程工具（[Cursor](https://cursor.sh) / [Claude Code](https://docs.anthropic.com/en/docs/claude-code) / 其他）

### 方案选择

本项目支持两种 API 后端，可按需选择或混合使用：

| | **lark-cli（推荐）** | **Feishu MCP** |
|---|---|---|
| 适用工具 | 任意 AI agent（Claude Code、Cursor、终端等） | Cursor IDE（需 MCP 插件） |
| 覆盖范围 | 200+ 命令，11 个业务域（知识库、日历、邮件、任务…） | 文档/知识库基础操作（约 15 个工具） |
| 认证方式 | OAuth 交互登录，OS 钥匙链存储 | MCP 自动管理 token |
| 安装复杂度 | `npm install` 一键安装 | Cursor 插件市场启用 |
| AI 适配 | 19 个 Agent Skills，专为 AI 优化 | Cursor 原生 tool call |
| 超链接支持 | 完整支持 | 不支持（已知限制，需走 direct API） |

**推荐策略：**
- **新用户** → 直接使用 lark-cli，3 分钟可用，覆盖最广
- **已有 Cursor + MCP** → 保留 MCP 做交互式操作，加装 lark-cli 扩展能力
- **Claude Code 用户** → lark-cli 天然适配，Skills 直接集成
- **知识库（Wiki）管理** → lark-cli 的 `lark-wiki` Skill 是最佳选择

---

### 方案 A：lark-cli（推荐）

#### 安装

```bash
# 安装 CLI
npm install -g @larksuite/cli

# 安装 AI Agent Skills（必要）
npx skills add larksuite/cli -y -g
```

#### 配置与登录

```bash
# 配置应用凭证（首次，交互式引导）
lark-cli config init

# 登录（--recommend 自动选择常用权限范围）
lark-cli auth login --recommend

# 验证
lark-cli auth status
```

#### 使用示例

```bash
# 知识库操作
lark-cli wiki +list-spaces              # 列出知识空间
lark-cli wiki +list-nodes --space-id xx  # 列出节点

# 文档操作
lark-cli docs +read --document-id xx     # 读取文档
lark-cli docs +create --title "周报" --markdown "# 进展\n- 完成 X"

# 日历、消息、任务等
lark-cli calendar +agenda
lark-cli im +messages-send --chat-id "oc_xxx" --text "Hello"

# 原始 API 调用（覆盖 2500+ API）
lark-cli api GET /open-apis/wiki/v2/spaces
```

> 详细用法参见 [lark-cli 官方文档](https://github.com/larksuite/cli)

### 方案 B：Feishu MCP（Cursor 用户）

1. 在 Cursor 插件市场启用 **Feishu MCP** 插件
2. 使用飞书账号完成授权
3. 通过 Cursor 中的 AI agent 调用 MCP 工具

---

## 通过 AI Agent 操作

### 拉取文档

1. 向 AI agent 提供飞书文档 URL 或 wiki `node_token`，以及知识库名称
2. Agent 解析 token → 获取 block 结构 → 调用 `feishu_puller.pull_single_doc(space_name="知识库名")`
3. Markdown 输出到 `spaces/<知识库名>/_meta/draft/`，质检报告随附

### 拉取为 Word / PDF（备选）

```bash
cd scripts
python feishu_downloader.py <obj_token> "文档标题" --fmt docx
```

### 重新转换已缓存的 blocks

```bash
cd scripts
# 使用知识库空间模式
python feishu_puller.py --space "知识库名" convert .cache/blocks/<obj_token>.json "标题"

# 旧模式（向后兼容）
python feishu_puller.py convert data/blocks/<obj_token>.json "标题" --node-token <token>
```

### 推送整理后的笔记

1. Agent 读取 `spaces/<知识库名>/` 根目录中整理好的 `.md` 文件
2. 调用 `feishu_uploader.parse_markdown()` 准备 blocks
3. 通过 CLI 或 MCP 创建文档和 blocks
4. 表格走电子表格，超链接走 direct API

---

## 后端自动选择

脚本会自动检测可用的后端：

- 设置 `API_BACKEND=cli` 强制使用 lark-cli
- 设置 `API_BACKEND=mcp` 强制使用 MCP token + curl
- 默认 `auto`：检测到 lark-cli 已安装并认证时优先使用，否则回退到 MCP

```bash
# 环境变量方式
export API_BACKEND=cli
export LARK_CLI_CMD=lark-cli

# 或在脚本中
python -c "from config import resolve_backend; print(resolve_backend())"
```

---

## 脚本说明

| 脚本 | 功能 |
|------|------|
| `config.py` | 共享路径、URL、后端选择、日志配置 |
| `feishu_api.py` | 飞书 Open API 调用（自动选择 CLI / curl 后端）+ 电子表格读取 + 导出 |
| `feishu_blocks.py` | Block 数据构建器 + 批量 block CRUD 操作 |
| `feishu_converter.py` | 飞书 blocks → Markdown（类实现，无全局状态） |
| `inspection.py` | 质检报告生成器（ERROR / WARNING / INFO） |
| `feishu_puller.py` | 拉取编排：获取 → 缓存 → 转换 → 报告 |
| `feishu_downloader.py` | Word / PDF 导出下载 |
| `feishu_uploader.py` | Markdown → 飞书 blocks + 上传 |

## 目录结构

按飞书知识库层级组织，最终笔记直接在空间根目录，工作区和资源分离：

```
ai-feishu/
├── .claude/CLAUDE.md                  ← AI 助手上下文（主文件）
├── .cursor/rules/feishu-notes.md      ← 指向 CLAUDE.md
├── README.md                          ← 本文件
├── scripts/                           ← 所有脚本代码
└── spaces/                            ← 按知识库空间组织
    └── <知识库名>/
        ├── 文档A.md                   ← 最终笔记，直接在根
        ├── 子节点/                    ← 镜像飞书知识库层级
        │   └── 文档B.md
        ├── _assets/                   ← 图片、附件等资源
        │   ├── images/
        │   └── attachments/
        └── _meta/                     ← 工作区（gitignored）
            ├── draft/                 ← 拉取的中间产物 + 质检报告
            │   ├── 文档A.md
            │   └── 子节点/
            │       └── 文档B.md
            └── cache/                 ← blocks JSON 缓存
                └── blocks/
```

> 旧版 `input/` / `output/` / `data/` 目录仍然支持（向后兼容）。不传 `space_name` 时使用旧布局。

## 转换覆盖

| 飞书 Block 类型 | Markdown 输出 |
|---|---|
| 文本 | 纯文本 + **加粗**、*斜体*、`代码` 等 |
| 标题 1–9 | `# … #########` |
| 无序/有序列表 | `- …` / `1. …`（支持嵌套） |
| 代码块 | ` ```lang … ``` ` |
| 引用 | `> …` |
| 待办 | `- [ ]` / `- [x]` |
| 分割线 | `---` |
| 表格 (type 19 & 31) | Markdown 表格 |
| 图片 | `<!-- FEISHU_IMAGE -->` 占位符 + media_id |
| 文件/附件 | `<!-- FEISHU_ATTACHMENT -->` 占位符 |
| 高亮块 | `> emoji content` |
| 折叠块 | `<details><summary>…</summary>…</details>` |
| 多维表格 | 占位符（记录在质检报告中） |
| 画板 | 占位符（记录在质检报告中） |

## 备注

- **Token 类型**：`node_token` 用于 wiki URL，`obj_token` 用于 API 调用
- **MCP 超链接限制**：MCP 会剥离 `text_element_style.link`，需通过 `feishu_api.create_blocks()` 创建超链接
- **用户 token**：MCP 模式缓存于 `~/user_token_cache.json`（2 小时有效期），lark-cli 使用 OS 钥匙链存储
