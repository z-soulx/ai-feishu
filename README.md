# ai-feishu — Feishu Notes Management Tool

Pull, organize, and push Feishu (飞书) documents with AI assistance.

## Overview

```
  Feishu Cloud                 Local                    Feishu Cloud
 ┌───────────┐    Pull     ┌───────────┐    Push     ┌───────────┐
 │  Wiki /   │ ─────────▶  │ Markdown  │ ─────────▶  │  Online   │
 │  Documents│             │ Word/PDF  │             │  Document │
 └───────────┘             └─────┬─────┘             └───────────┘
                                 │
                            Organize
                           (AI-assisted)
```

### Three Phases

1. **Pull** — Download Feishu documents as Markdown (via block API),
   Word, or PDF (via export API / browser). An inspection report
   flags images, attachments, and unconvertible content for manual
   review.

2. **Organize** — Restructure, enrich, and clean up notes with AI
   assistance. Input lives in `input/`, output goes to `output/`.

3. **Push** — Upload organized Markdown back to Feishu as a fully
   rendered online document (not a raw file upload). Tables become
   Feishu spreadsheets for easy filtering.

## Quick Start

### Prerequisites

- Python 3.10+
- [Cursor IDE](https://cursor.sh) with the **Feishu MCP** plugin enabled
- A Feishu account with document access

### Pull a Single Document

Through the AI agent in Cursor:

1. Provide the Feishu document URL or wiki `node_token`.
2. The agent calls MCP `get_feishu_document_info` to resolve tokens.
3. The agent calls MCP `get_feishu_document_blocks` to fetch content.
4. The agent passes the blocks to `feishu_puller.pull_single_doc()`.
5. Markdown appears in `input/`, inspection report alongside it.

### Pull as Word / PDF (fallback)

```bash
cd scripts
python feishu_downloader.py <obj_token> "Document Title" --fmt docx
```

Or let the AI agent use the browser to navigate and trigger
"下载为 → Word / PDF" from the Feishu UI.

### Re-convert Cached Blocks

```bash
cd scripts
python feishu_puller.py convert data/blocks/<obj_token>.json "Title" --node-token <token>
```

### Push Organized Notes

Through the AI agent:

1. Agent reads the organized `.md` from `output/`.
2. Agent calls `feishu_uploader.parse_markdown()` to prepare blocks.
3. Agent calls MCP `create_feishu_document` + `batch_create_feishu_blocks`.
4. For tables, agent calls MCP `create_feishu_table` (spreadsheet).
5. For hyperlinks, agent uses `feishu_api.create_blocks()` (direct API).

## Scripts

| Script | Description |
|--------|-------------|
| `config.py` | Shared paths, URLs, logging |
| `feishu_converter.py` | Feishu blocks → Markdown (class-based, no globals) |
| `feishu_api.py` | Direct Feishu Open API calls + block builders |
| `inspection.py` | Inspection report generator (ERROR / WARNING / INFO) |
| `feishu_puller.py` | Pull orchestrator: fetch → cache → convert → report |
| `feishu_downloader.py` | Word / PDF download via export API |
| `feishu_uploader.py` | Markdown → Feishu blocks + upload |

## Directory Layout

```
ai-feishu/
├── .cursor/rules/feishu-notes.md   # AI assistant context & rules
├── README.md                       # This file
├── scripts/                        # All executable code
├── data/blocks/                    # Cached block JSON (auto-created)
├── input/                          # Pulled documents (auto-created)
└── output/                         # Organized notes for upload
```

## Conversion Coverage

| Feishu Block | Markdown Output |
|---|---|
| Text | Plain text with **bold**, *italic*, `code`, etc. |
| Heading 1–9 | `# … #########` |
| Bullet / Ordered list | `- …` / `1. …` (nested) |
| Code block | ` ```lang … ``` ` |
| Quote | `> …` |
| Todo | `- [ ]` / `- [x]` |
| Divider | `---` |
| Table (type 19 & 31) | Markdown table |
| Image | `<!-- FEISHU_IMAGE -->` placeholder + media_id |
| File / Attachment | `<!-- FEISHU_ATTACHMENT -->` placeholder |
| Callout | `> emoji content` |
| Toggle / Details | `<details><summary>…</summary>…</details>` |
| Bitable | Placeholder (logged in inspection report) |
| Whiteboard | Placeholder (logged in inspection report) |

## Notes

- **Token types**: `node_token` for wiki URLs, `obj_token` for API calls.
- **MCP link limitation**: MCP strips `text_element_style.link`;
  use `feishu_api.create_blocks()` for hyperlinks.
- **User token**: Cached at `~/user_token_cache.json` (2h TTL),
  auto-refreshed by any MCP Feishu tool call.
