"""
Feishu Open API helper — direct REST calls that bypass MCP limitations.

Covers:
  - Block builders (text, heading, list, divider, …) with hyperlink support
  - Batch block creation / update
  - Document export (create task -> poll -> download)
  - Generic ``feishu_api()`` wrapper for any endpoint
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path

from config import WIKI_BASE_URL, TOKEN_CACHE_PATH, FEISHU_OPEN_API

log = logging.getLogger(__name__)

# ============================================================
# Auth
# ============================================================

def get_user_access_token(cache_path: Path | str | None = None) -> str:
    """Read the user access token written by feishu-mcp."""
    p = Path(cache_path) if cache_path else TOKEN_CACHE_PATH
    if not p.exists():
        raise FileNotFoundError(
            f"Token cache not found at {p}. "
            "Trigger any Feishu MCP tool call to create it."
        )
    cache = json.loads(p.read_text())
    key = next(iter(cache))
    td = cache[key]["data"]
    if time.time() > td.get("expires_at", 0):
        raise RuntimeError(
            "Token expired. Call any Feishu MCP tool to refresh it."
        )
    return td["access_token"]


# ============================================================
# Low-level API call
# ============================================================

def feishu_api(
    method: str,
    endpoint: str,
    payload: dict | None = None,
    token: str | None = None,
) -> dict:
    """Call a Feishu Open API endpoint via curl and return the JSON response."""
    if token is None:
        token = get_user_access_token()

    url = f"{FEISHU_OPEN_API}{endpoint}"
    cmd = [
        "curl", "-s", "-X", method, url,
        "-H", f"Authorization: Bearer {token}",
        "-H", "Content-Type: application/json",
    ]
    if payload:
        cmd += ["-d", json.dumps(payload, ensure_ascii=False)]

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    resp = json.loads(result.stdout)
    if resp.get("code") != 0:
        raise RuntimeError(f"Feishu API error: {resp.get('msg', resp)}")
    return resp


# ============================================================
# Media / Image download
# ============================================================

def download_image(
    media_id: str,
    dest: Path | str,
    token: str | None = None,
) -> Path:
    """Download a media image from Feishu Drive and save to *dest*."""
    if token is None:
        token = get_user_access_token()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)

    url = f"{FEISHU_OPEN_API}/drive/v1/medias/{media_id}/download"
    cmd = [
        "curl", "-s", "-L", "-o", str(dest),
        "-H", f"Authorization: Bearer {token}",
        url,
    ]
    subprocess.run(cmd, capture_output=True, check=False)

    if dest.exists() and dest.stat().st_size > 0:
        log.info("Downloaded image %s -> %s", media_id, dest)
        return dest

    log.warning("Drive API download may have failed for %s, trying alternative endpoint", media_id)
    url_alt = f"{FEISHU_OPEN_API}/drive/v1/medias/{media_id}/download?extra=%7B%22bitablePerm%22%3A1%7D"
    cmd_alt = [
        "curl", "-s", "-L", "-o", str(dest),
        "-H", f"Authorization: Bearer {token}",
        url_alt,
    ]
    subprocess.run(cmd_alt, capture_output=True, check=False)
    if dest.exists() and dest.stat().st_size > 0:
        log.info("Downloaded image (alt) %s -> %s", media_id, dest)
    else:
        log.error("Failed to download image %s", media_id)
    return dest


# ============================================================
# Block builders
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
    if token is None:
        token = get_user_access_token()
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
    if token is None:
        token = get_user_access_token()
    endpoint = f"/docx/v1/documents/{doc_id}/blocks/{block_id}"
    return feishu_api("PATCH", endpoint, {"update_text_elements": {"elements": elements}}, token)


def delete_blocks(
    doc_id: str,
    parent_block_id: str,
    start_index: int,
    end_index: int,
    token: str | None = None,
) -> dict:
    """Delete consecutive blocks [start_index, end_index) under a parent."""
    if token is None:
        token = get_user_access_token()
    endpoint = f"/docx/v1/documents/{doc_id}/blocks/{parent_block_id}/children/batch_delete"
    return feishu_api("DELETE", endpoint, {
        "start_index": start_index, "end_index": end_index,
    }, token)


# ============================================================
# Spreadsheet reading
# ============================================================

def get_spreadsheet_meta(
    spreadsheet_token: str,
    token: str | None = None,
) -> dict:
    """Get spreadsheet metadata (sheets list, row/col counts)."""
    if token is None:
        token = get_user_access_token()
    return feishu_api("GET", f"/sheets/v2/spreadsheets/{spreadsheet_token}/metainfo", token=token)


def read_sheet_values(
    spreadsheet_token: str,
    sheet_id: str,
    row_count: int,
    col_count: int,
    token: str | None = None,
) -> list[list]:
    """Read all cell values from a sheet.  Returns a 2D list of rows."""
    if token is None:
        token = get_user_access_token()

    end_col = _col_letter(col_count)
    range_str = f"{sheet_id}!A1:{end_col}{row_count}"
    resp = feishu_api(
        "GET",
        f"/sheets/v2/spreadsheets/{spreadsheet_token}/values/{range_str}",
        token=token,
    )
    return resp.get("data", {}).get("valueRange", {}).get("values", [])


def read_spreadsheet_as_markdown(
    sheet_token_full: str,
    token: str | None = None,
) -> str:
    """Read an embedded spreadsheet and return Markdown tables.

    ``sheet_token_full`` is the token from the block's ``sheet.token``
    field, which may contain ``spreadsheetToken_sheetId``.
    """
    if token is None:
        token = get_user_access_token()

    parts = sheet_token_full.split("_", 1)
    ss_token = parts[0]
    target_sheet_id = parts[1] if len(parts) > 1 else None

    meta = get_spreadsheet_meta(ss_token, token)
    sheets = meta.get("data", {}).get("sheets", [])
    if not sheets:
        return f"<!-- FEISHU_SHEET: empty spreadsheet ({ss_token}) -->\n"

    md_parts: list[str] = []
    for sheet in sheets:
        sid = sheet["sheetId"]
        if target_sheet_id and sid != target_sheet_id:
            continue
        rows_count = sheet.get("rowCount", 0)
        cols_count = sheet.get("columnCount", 0)
        if rows_count == 0 or cols_count == 0:
            continue

        values = read_sheet_values(ss_token, sid, rows_count, cols_count, token)
        if not values:
            continue

        md_parts.append(_values_to_markdown_table(values))

    return "\n".join(md_parts) if md_parts else f"<!-- FEISHU_SHEET: no data ({ss_token}) -->\n"


def _col_letter(n: int) -> str:
    """Convert 1-based column number to Excel-style letter (1->A, 27->AA)."""
    result = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        result = chr(65 + r) + result
    return result


def _cell_to_str(cell) -> str:
    """Convert a Feishu sheet cell value to a plain string."""
    if cell is None:
        return ""
    if isinstance(cell, (int, float)):
        return str(cell)
    if isinstance(cell, str):
        return cell.strip()
    if isinstance(cell, list):
        # Rich text segments
        parts: list[str] = []
        for seg in cell:
            if isinstance(seg, dict):
                text = seg.get("text", "")
                link = seg.get("link", "")
                if link:
                    parts.append(f"[{text.strip()}]({link})")
                else:
                    parts.append(text.strip())
            else:
                parts.append(str(seg))
        return " ".join(p for p in parts if p)
    return str(cell)


def _values_to_markdown_table(values: list[list]) -> str:
    """Convert a 2D values list into a Markdown table string."""
    if not values:
        return ""

    # Find actual content bounds (skip trailing empty rows/cols)
    max_cols = max(len(row) for row in values) if values else 0
    rows: list[list[str]] = []
    for row in values:
        cells = [_cell_to_str(row[j]) if j < len(row) else "" for j in range(max_cols)]
        cells = [c.replace("|", "｜").replace("\n", " ") for c in cells]
        if any(c for c in cells):
            rows.append(cells)

    if not rows:
        return ""

    lines: list[str] = []
    lines.append("| " + " | ".join(rows[0]) + " |")
    lines.append("| " + " | ".join(["---"] * len(rows[0])) + " |")
    for row in rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


# ============================================================
# Document export (Word / PDF)
# ============================================================

def create_export_task(
    file_token: str,
    file_extension: str = "docx",
    token: str | None = None,
) -> str:
    """Start an async export task and return the *ticket*.

    ``file_extension``: ``docx`` | ``pdf`` | ``xlsx``
    """
    if token is None:
        token = get_user_access_token()
    resp = feishu_api("POST", "/drive/v1/export_tasks", {
        "file_extension": file_extension,
        "token": file_token,
        "type": "docx",
    }, token)
    return resp["data"]["ticket"]


def poll_export_task(
    ticket: str,
    file_token: str,
    token: str | None = None,
    timeout: int = 120,
    poll_interval: int = 3,
) -> str:
    """Poll until the export task finishes. Returns the download URL."""
    if token is None:
        token = get_user_access_token()
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = feishu_api(
            "GET",
            f"/drive/v1/export_tasks/{ticket}?token={file_token}",
            token=token,
        )
        status = resp["data"]["result"].get("job_status", 0)
        if status == 0:
            return resp["data"]["result"]["file_url"]
        if status == 2:
            raise RuntimeError(f"Export task failed: {resp}")
        time.sleep(poll_interval)
    raise TimeoutError(f"Export task {ticket} did not finish within {timeout}s")


def download_export(url: str, dest: Path | str, token: str | None = None) -> Path:
    """Download an exported file from the URL returned by ``poll_export_task``."""
    if token is None:
        token = get_user_access_token()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "curl", "-s", "-L", "-o", str(dest),
        "-H", f"Authorization: Bearer {token}",
        url,
    ]
    subprocess.run(cmd, check=True)
    log.info("Downloaded export to %s", dest)
    return dest


# ============================================================
# Quick export helper
# ============================================================

def export_document(
    file_token: str,
    dest: Path | str,
    fmt: str = "docx",
    token: str | None = None,
) -> Path:
    """One-shot: create task -> poll -> download."""
    if token is None:
        token = get_user_access_token()
    ticket = create_export_task(file_token, fmt, token)
    url = poll_export_task(ticket, file_token, token)
    return download_export(url, dest, token)
