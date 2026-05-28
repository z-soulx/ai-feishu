"""
Feishu block data constructors and batch block CRUD operations.

Block builders produce dicts matching the Feishu docx block schema.
Batch operations use ``feishu_api()`` to create / update / delete blocks.
"""

from __future__ import annotations

import logging
import time

from config import WIKI_BASE_URL
from feishu_api import feishu_api

log = logging.getLogger(__name__)

# ============================================================
# Element builders
# ============================================================

def text_run(content: str, style: dict | None = None) -> dict:
    """Plain text element."""
    base = {
        "bold": False, "inline_code": False, "italic": False,
        "strikethrough": False, "underline": False,
    }
    if style:
        base.update(style)
    return {"text_run": {"content": content, "text_element_style": base}}


def link_text(content: str, node_token: str, bold: bool = True) -> dict:
    """Wiki hyperlink text element (clickable jump to wiki page)."""
    return {"text_run": {
        "content": content,
        "text_element_style": {
            "bold": bold, "inline_code": False, "italic": False,
            "strikethrough": False, "underline": False,
            "link": {"url": f"{WIKI_BASE_URL}/{node_token}"},
        },
    }}


def url_link_text(content: str, url: str, bold: bool = True) -> dict:
    """Arbitrary-URL hyperlink text element."""
    return {"text_run": {
        "content": content,
        "text_element_style": {
            "bold": bold, "inline_code": False, "italic": False,
            "strikethrough": False, "underline": False,
            "link": {"url": url},
        },
    }}


def separator() -> dict:
    """Pipe-separated text element ``" | "``."""
    return text_run("  |  ")


# ============================================================
# Block builders
# ============================================================

def text_block(elements: list[dict]) -> dict:
    return {"block_type": 2, "text": {
        "elements": elements, "style": {"align": 1, "folded": False},
    }}


def heading_block(level: int, content: str) -> dict:
    """Heading block (level 1-9)."""
    return {"block_type": 2 + level, f"heading{level}": {
        "elements": [text_run(content)],
        "style": {"align": 1, "folded": False},
    }}


def bullet_block(elements: list[dict]) -> dict:
    return {"block_type": 12, "bullet": {
        "elements": elements, "style": {"align": 1, "folded": False},
    }}


def ordered_block(elements: list[dict]) -> dict:
    return {"block_type": 13, "ordered": {
        "elements": elements, "style": {"align": 1, "folded": False},
    }}


def divider_block() -> dict:
    return {"block_type": 22, "divider": {}}


def callout_block(elements: list[dict], emoji_id: str = "", background_color: str = "") -> dict:
    return {
        "block_type": 19,
        "callout": {
            "emoji_id": emoji_id,
            "background_color": background_color or "grey",
            "elements": elements,
        },
    }


def toggle_block(elements: list[dict]) -> dict:
    return {
        "block_type": 24,
        "toggle_list": {"elements": elements},
    }


def empty_line() -> dict:
    return text_block([text_run(" ")])


def build_link_list(*items: tuple[str, str]) -> list[dict]:
    """Build a separator-joined list of wiki hyperlink elements.

    Each *item* is ``(display_text, node_token)``.
    """
    elems: list[dict] = []
    for i, (text, token) in enumerate(items):
        if i > 0:
            elems.append(separator())
        elems.append(link_text(text, token))
    return elems


# ============================================================
# Batch block operations
# ============================================================

def create_blocks(
    doc_id: str,
    parent_block_id: str,
    index: int,
    blocks: list[dict],
    token: str | None = None,
    batch_size: int = 50,
) -> list[dict]:
    """Create blocks under *parent_block_id*, batching at *batch_size*."""
    results: list[dict] = []
    for i in range(0, len(blocks), batch_size):
        batch = blocks[i:i + batch_size]
        endpoint = f"/docx/v1/documents/{doc_id}/blocks/{parent_block_id}/children"
        resp = feishu_api("POST", endpoint, {"children": batch, "index": i + index}, token)
        results.append(resp)
        if i + batch_size < len(blocks):
            time.sleep(0.5)
    return results


def update_block_text(
    doc_id: str,
    block_id: str,
    elements: list[dict],
    token: str | None = None,
) -> dict:
    """Replace the text content of an existing block."""
    endpoint = f"/docx/v1/documents/{doc_id}/blocks/{block_id}"
    return feishu_api("PATCH", endpoint, {"update_text_elements": {"elements": elements}}, token)


def delete_blocks(doc_id: str, parent_block_id: str,
                   start_index: int, end_index: int, token: str | None = None) -> dict:
    """Delete consecutive blocks [start_index, end_index) under a parent."""
    endpoint = f"/docx/v1/documents/{doc_id}/blocks/{parent_block_id}/children/batch_delete"
    return feishu_api("DELETE", endpoint, {
        "start_index": start_index, "end_index": end_index,
    }, token)
