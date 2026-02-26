# ai-feishu — Feishu Notes Tool Context

> **本文件是项目的持久化上下文。每次规则变更后必须渐进式更新。**
> AI 助手每次进入本项目时应加载此文件。
> `.cursor/rules/feishu-notes.md` 是本文件的符号链接。

---

## 1. Project Purpose

A **generic** toolkit for managing Feishu (飞书) notes:

1. **Pull** — download Feishu documents (wiki or standalone) as Markdown,
   Word, or PDF with full data-fidelity checks.
2. **Organize** — restructure and enrich notes with AI assistance.
3. **Push** — upload organized notes back to Feishu as online documents
   (not raw file uploads).

---

## 2. Core Principles

### 2.1 Record Fidelity

- SQL, config items, enumerations, connection strings, cron schedules,
  etc. are **records** — preserve them 1:1.
- You **may**: add categories, table headers, formatting improvements.
- You **must not**: rephrase original wording, drop parameters, or
  simplify away details.

### 2.2 Isolation

- Logically independent items must stay separate.
- Criterion: different data source, different responsibility, or
  different maintainer → isolate.

### 2.3 Table Governance

When maintaining tables:

- Every governance table should include at least a **status** column
  and a **category** column for filtering.
- Prefer **one big table + column-based filtering** over many small
  tables split by type.
- Actively suggest useful header columns based on the table's domain.

### 2.4 Incremental Rule Updates

After any structural or rule-level change the user agrees to,
**update this file** so future sessions inherit the decision.

### 2.5 Inspection-Driven Quality

Every pull operation generates an inspection report alongside the
converted document.  Nothing is silently lost:

- **ERROR** — data loss (unknown block types, conversion failures)
- **WARNING** — partial conversion (files, whiteboards, failed sheet reads)
- **INFO** — placeholders (images with media_id, successfully resolved sheets)

The user must review items with ERROR/WARNING severity.

---

## 3. Three-Phase Workflow

### Phase 1 — Pull

| Step | Tool / Script | Notes |
|------|---------------|-------|
| Resolve URL/token | MCP `get_feishu_document_info` | Convert wiki URL → `obj_token` + `node_token` |
| Fetch blocks | MCP `get_feishu_document_blocks` | Returns full block tree |
| Cache blocks | `feishu_puller.cache_blocks()` | Saves JSON to `data/blocks/` |
| Convert to Markdown | `feishu_converter.FeishuConverter.convert()` | Class-based, no global state; resolves embedded sheets via Sheets API |
| Generate report | `inspection.save_report()` | Per-document `*_inspection.md` + batch `inspection_report.md` |
| Fallback download | `feishu_downloader.download_doc()` | Word/PDF via Feishu export API |
| Browser fallback | Cursor browser MCP | Navigate → menu → "下载为" → Word/PDF |

### Phase 2 — Organize

Done manually or with AI assistance.  The organized notes live in
`output/`.

### Phase 3 — Push

| Step | Tool / Script | Notes |
|------|---------------|-------|
| Parse Markdown | `feishu_uploader.parse_markdown()` | Returns `UploadPlan` |
| Create document | MCP `create_feishu_document` | In wiki space or Drive folder |
| Create blocks | MCP `batch_create_feishu_blocks` | Text, headings, lists, code |
| Create tables | MCP `create_feishu_table` | Prefer 电子表格 (spreadsheet) for tables |
| Hyperlinks | `feishu_api.create_blocks()` | Direct API — MCP strips `link` from style |
| Upload images | MCP `upload_and_bind_image_to_block` | After creating image block placeholders |

---

## 4. Scripts Reference

| Script | Role |
|--------|------|
| `config.py` | Shared paths, URLs, logging setup |
| `feishu_converter.py` | Block → Markdown (class `FeishuConverter`); resolves embedded sheets |
| `feishu_api.py` | Direct Feishu Open API calls + block builders + spreadsheet reader |
| `inspection.py` | Inspection report generator (ERROR / WARNING / INFO) |
| `feishu_puller.py` | Pull orchestrator: fetch → cache → convert → per-doc report |
| `feishu_downloader.py` | Word/PDF export via Feishu API |
| `feishu_uploader.py` | Markdown → Feishu blocks + upload |

---

## 5. MCP Tool Capabilities & Limitations

### Available Feishu MCP Tools

- `get_feishu_root_folder_info` — root folder + wiki spaces
- `get_feishu_folder_files` — list files in folder or wiki node
- `get_feishu_document_info` — metadata, resolve wiki URL → tokens
- `get_feishu_document_blocks` — full block structure
- `search_feishu_documents` — keyword search
- `create_feishu_document` — new doc in wiki or Drive
- `batch_create_feishu_blocks` — create text/heading/list/code/image blocks
- `create_feishu_table` — create table block with cell content
- `update_feishu_block_text` — update existing block text
- `delete_feishu_document_blocks` — delete blocks
- `upload_and_bind_image_to_block` — upload image + bind to block
- `get_feishu_image_resource` — download image by media_id
- `fill_whiteboard_with_plantuml` — fill whiteboard with diagrams

### Known MCP Limitation

The MCP `text_element_style` schema (zod) **strips the `link`
property**.  Any block needing clickable hyperlinks must be created
via `feishu_api.create_blocks()` (direct API) instead of the MCP
`batch_create_feishu_blocks` tool.

### Token Notes

- `node_token` — used in wiki URLs: `https://my.feishu.cn/wiki/{node_token}`
- `obj_token` — used to fetch blocks: `get_feishu_document_blocks(documentId=obj_token)`
- User access token cached at `~/user_token_cache.json`, valid 2 hours,
  auto-refreshed by any MCP Feishu tool call.

---

## 6. Directory Layout

```
ai-feishu/
├── .claude/CLAUDE.md                  ← 本文件 (primary)
├── .cursor/rules/feishu-notes.md      ← symlink → ../../.claude/CLAUDE.md
├── README.md
├── scripts/                           ← all executable code
│   ├── config.py
│   ├── feishu_converter.py
│   ├── feishu_api.py
│   ├── inspection.py
│   ├── feishu_puller.py
│   ├── feishu_downloader.py
│   └── feishu_uploader.py
├── data/blocks/                       ← cached block JSON
├── input/                             ← pulled documents (md/word/pdf)
│   └── *_inspection.md                ← per-document inspection reports
└── output/                            ← organized notes ready for push
```

---

## 7. Decision Log

| Date | Decision | Reason |
|------|----------|--------|
| 2026-02-26 | Refactored from single-space exporter to generic tool | Support any Feishu wiki space / document |
| 2026-02-26 | Class-based converter (no global state) | Allow concurrent / repeated conversions |
| 2026-02-26 | MCP-first, direct-API-fallback | MCP handles auth; API only for unsupported features |
| 2026-02-26 | Tables → 电子表格 (spreadsheet) on upload | User preference for filterable spreadsheets |
| 2026-02-26 | Inspection report with severity levels | Nothing silently lost; user reviews ERROR/WARNING items |
| 2026-02-26 | Embedded sheets resolved via Sheets API | Spreadsheet content now included inline as Markdown tables |
| 2026-02-26 | Per-document inspection reports | Each pull generates `*_inspection.md` alongside the .md file |
| 2026-02-26 | `.claude/CLAUDE.md` as primary, `.cursor/rules/` as symlink | Compatible with both Claude and Cursor |
