#!/usr/bin/env python3
"""
Feishu document uploader — Markdown → Feishu blocks.

Key functions:
- ``parse_markdown(md_text)`` → ``UploadPlan`` with blocks, tables, images
- ``upload_blocks(doc_id, plan)`` → create blocks via API (for AI agent)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from feishu_blocks import (
    create_blocks,
    heading_block,
    text_run,
    text_block,
    bullet_block,
    ordered_block,
    divider_block,
    link_text,
    url_link_text,
)

log = logging.getLogger(__name__)


# ============================================================
# Data structures
# ============================================================

@dataclass
class ParsedTable:
    """A markdown table extracted during parsing."""
    headers: list[str]
    rows: list[list[str]]
    prefer_spreadsheet: bool = True
    feishu_type: str = ""       # "grid" or "sheet" or "" (auto-detect)
    feishu_token: str = ""      # original sheet token if type=sheet


@dataclass
class ImageUploadRef:
    """An image that needs to be uploaded and bound to a Feishu image block."""
    block_index: int       # index of the image block placeholder in blocks list
    local_path: str        # absolute or relative path to the image file
    alt_text: str = ""

@dataclass
class UploadPlan:
    """The output of ``parse_markdown`` — everything needed to upload."""
    blocks: list[dict]
    tables: list[ParsedTable] = field(default_factory=list)
    images: list[ImageUploadRef] = field(default_factory=list)
    has_links: bool = False


# ============================================================
# Markdown -> Feishu blocks
# ============================================================

_HEADING_RE = re.compile(r"^(#{1,9})\s+(.*)")
_BULLET_RE = re.compile(r"^(\s*)[-*]\s+(.*)")
_ORDERED_RE = re.compile(r"^(\s*)\d+\.\s+(.*)")
_TODO_RE = re.compile(r"^(\s*)- \[([ xX])\]\s+(.*)")
_CODE_FENCE_RE = re.compile(r"^```(\w*)")
_TABLE_SEP_RE = re.compile(r"^\|[\s\-:|]+\|$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_IMAGE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)")
_FEISHU_IMAGE_COMMENT_RE = re.compile(r"^<!-- FEISHU_IMAGE:.*media_id:\s*(\S+)\s*-->$")
_DIVIDER_RE = re.compile(r"^-{3,}$")
_BLOCKQUOTE_RE = re.compile(r"^>\s?(.*)")
_FEISHU_META_RE = re.compile(r"^<!-- feishu:(\w+)\s*(.*?) -->$")
_DETAILS_OPEN_RE = re.compile(r"^<details>")
_DETAILS_CLOSE_RE = re.compile(r"^</details>")
_SUMMARY_RE = re.compile(r"^<summary>(.*?)</summary>")


def parse_markdown(md_text: str) -> UploadPlan:
    """Parse a Markdown string into Feishu-ready block structures.

    Returns an ``UploadPlan`` containing:
    - ``blocks``: list of block dicts for ``batch_create_feishu_blocks``
      or ``feishu_api.create_blocks``.
    - ``tables``: list of ``ParsedTable`` objects for tables that
      should become Feishu spreadsheets.
    - ``has_links``: whether any block contains hyperlinks (requiring
      direct API calls for correct link rendering).
    """
    lines = md_text.split("\n")
    blocks: list[dict] = []
    tables: list[ParsedTable] = []
    image_refs: list[ImageUploadRef] = []
    has_links = False
    i = 0
    pending_meta: dict | None = None  # feishu metadata for next block

    while i < len(lines):
        line = lines[i]

        # skip metadata header (> 飞书原文: …)
        if line.startswith("> ") and "飞书原文" in line:
            i += 1
            continue

        # feishu metadata comment — store for next block
        m = _FEISHU_META_RE.match(line.strip())
        if m:
            meta_type = m.group(1)
            meta_attrs = m.group(2).strip()
            if "DO_NOT_EDIT" in meta_attrs:
                # skip this block and its content (next non-empty line)
                i += 1
                while i < len(lines) and lines[i].strip():
                    i += 1
                pending_meta = None
                continue
            attrs = {}
            for pair in re.findall(r"(\w+)=(\S+)", meta_attrs):
                attrs[pair[0]] = pair[1]
            pending_meta = {"type": meta_type, **attrs}
            i += 1
            continue

        # skip FEISHU_IMAGE HTML comments (the image line follows)
        if _FEISHU_IMAGE_COMMENT_RE.match(line.strip()):
            i += 1
            continue

        # image: ![alt](path)
        m = _IMAGE_RE.match(line.strip())
        if m:
            alt_text = m.group(1)
            img_path = m.group(2)
            blocks.append({"blockType": "image"})
            image_refs.append(ImageUploadRef(
                block_index=len(blocks) - 1,
                local_path=img_path,
                alt_text=alt_text,
            ))
            i += 1
            continue

        # empty line
        if not line.strip():
            i += 1
            continue

        # divider
        if _DIVIDER_RE.match(line.strip()):
            blocks.append(divider_block())
            i += 1
            continue

        # code fence
        m = _CODE_FENCE_RE.match(line.strip())
        if m:
            lang = m.group(1) or "plaintext"
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # skip closing ```
            blocks.append({
                "blockType": "code",
                "options": {"language": lang, "text": "\n".join(code_lines)},
            })
            continue

        # heading
        m = _HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            text = m.group(2).strip()
            if _LINK_RE.search(text):
                has_links = True
            blocks.append(heading_block(level, _strip_md_links(text)))
            i += 1
            continue

        # todo
        m = _TODO_RE.match(line)
        if m:
            done = m.group(2).lower() == "x"
            text = m.group(3)
            blocks.append({
                "blockType": "text",
                "options": {"text": f"{'[x]' if done else '[ ]'} {_strip_md_links(text)}"},
            })
            i += 1
            continue

        # bullet list
        m = _BULLET_RE.match(line)
        if m:
            text = m.group(2)
            if _LINK_RE.search(text):
                has_links = True
            elems = _text_to_elements(text)
            blocks.append(bullet_block(elems))
            i += 1
            continue

        # ordered list
        m = _ORDERED_RE.match(line)
        if m:
            text = m.group(2)
            if _LINK_RE.search(text):
                has_links = True
            elems = _text_to_elements(text)
            blocks.append(ordered_block(elems))
            i += 1
            continue

        # table
        if line.strip().startswith("|"):
            table_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i])
                i += 1
            t = _parse_md_table(table_lines)
            if t:
                if pending_meta and pending_meta["type"] in ("grid", "sheet"):
                    t.feishu_type = pending_meta["type"]
                    t.feishu_token = pending_meta.get("token", "")
                    if pending_meta["type"] == "grid":
                        t.prefer_spreadsheet = False
                pending_meta = None
                tables.append(t)
                blocks.append({"_table_index": len(tables) - 1})
            continue

        # blockquote (or callout if preceded by feishu:callout meta)
        m = _BLOCKQUOTE_RE.match(line)
        if m:
            quote_parts: list[str] = []
            while i < len(lines):
                qm = _BLOCKQUOTE_RE.match(lines[i])
                if qm:
                    quote_parts.append(qm.group(1))
                    i += 1
                else:
                    break
            if pending_meta and pending_meta["type"] == "callout":
                emoji = pending_meta.get("icon", "")
                color = pending_meta.get("color", "")
                blocks.append({
                    "blockType": "callout",
                    "options": {
                        "emoji_id": emoji,
                        "background_color": color,
                        "text": "\n".join(quote_parts),
                    },
                })
                pending_meta = None
            else:
                blocks.append(text_block([text_run("> " + "\n> ".join(quote_parts))]))
                pending_meta = None
            continue

        # toggle block (<details> preceded by feishu:toggle meta)
        if pending_meta and pending_meta["type"] == "toggle" and _DETAILS_OPEN_RE.match(line.strip()):
            i += 1
            summary_text = ""
            if i < len(lines):
                sm = _SUMMARY_RE.match(lines[i].strip())
                if sm:
                    summary_text = sm.group(1)
                    i += 1
            toggle_content: list[str] = []
            while i < len(lines) and not _DETAILS_CLOSE_RE.match(lines[i].strip()):
                toggle_content.append(lines[i])
                i += 1
            if i < len(lines):
                i += 1  # skip </details>
            blocks.append({
                "blockType": "toggle",
                "options": {
                    "summary": summary_text,
                    "content": "\n".join(toggle_content).strip(),
                },
            })
            pending_meta = None
            continue

        # plain text
        if _LINK_RE.search(line):
            has_links = True
        elems = _text_to_elements(line)
        blocks.append(text_block(elems))
        pending_meta = None
        i += 1

    return UploadPlan(blocks=blocks, tables=tables, images=image_refs, has_links=has_links)


# ============================================================
# Text -> element helpers
# ============================================================

def _text_to_elements(text: str) -> list[dict]:
    """Convert a markdown text fragment into Feishu text_run elements,
    resolving ``[text](url)`` into hyperlink elements."""
    elements: list[dict] = []
    last = 0
    for m in _LINK_RE.finditer(text):
        if m.start() > last:
            elements.append(text_run(text[last:m.start()]))
        elements.append(url_link_text(m.group(1), m.group(2), bold=False))
        last = m.end()
    if last < len(text):
        elements.append(text_run(text[last:]))
    if not elements:
        elements.append(text_run(text))
    return elements


def _strip_md_links(text: str) -> str:
    """Remove markdown link syntax, keeping only the display text."""
    return _LINK_RE.sub(r"\1", text)


def _parse_md_table(lines: list[str]) -> ParsedTable | None:
    """Parse markdown table lines into a ``ParsedTable``."""
    if len(lines) < 2:
        return None
    rows: list[list[str]] = []
    for line in lines:
        if _TABLE_SEP_RE.match(line.strip()):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)
    if not rows:
        return None
    return ParsedTable(headers=rows[0], rows=rows[1:])


# ============================================================
# Upload via direct API (for blocks with hyperlinks)
# ============================================================

def upload_blocks(
    doc_id: str,
    plan: UploadPlan,
    parent_block_id: str | None = None,
    index: int = 0,
) -> dict:
    """Upload parsed blocks to an existing Feishu document.

    For tables in ``plan.tables``, this creates placeholder text blocks.
    For images in ``plan.images``, this creates empty image blocks.

    Returns a dict with ``image_blocks``: a list of
    ``{"block_id": ..., "local_path": ..., "alt_text": ...}`` entries
    for the AI agent to upload via ``lark-cli docs +media-insert``.
    """
    if parent_block_id is None:
        parent_block_id = doc_id

    image_block_indices: list[int] = []
    real_blocks: list[dict] = []
    for i, b in enumerate(plan.blocks):
        if "_table_index" in b:
            t = plan.tables[b["_table_index"]]
            real_blocks.append(
                text_block([text_run(f"[TABLE: {len(t.headers)} cols x {len(t.rows)} rows]")])
            )
        elif b.get("blockType") == "image":
            real_blocks.append({"block_type": 27, "image": {}})
            image_block_indices.append(len(real_blocks) - 1)
        else:
            real_blocks.append(b)

    results = create_blocks(doc_id, parent_block_id, index, real_blocks)
    log.info("Uploaded %d blocks to doc %s", len(real_blocks), doc_id)

    image_upload_tasks: list[dict] = []
    if plan.images and results:
        created_ids = []
        for r in results:
            for child in r.get("data", {}).get("children", []):
                created_ids.append(child.get("block_id", ""))

        for img_ref in plan.images:
            if img_ref.block_index < len(created_ids):
                image_upload_tasks.append({
                    "block_id": created_ids[img_ref.block_index],
                    "local_path": img_ref.local_path,
                    "alt_text": img_ref.alt_text,
                })

    return {"image_blocks": image_upload_tasks}
