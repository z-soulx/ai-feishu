"""
Feishu Open API helper — supports both lark-cli and MCP token backends.

Covers:
  - Generic ``feishu_api()`` wrapper for any endpoint
  - Media / image download
  - Spreadsheet reading
  - Document export (create task -> poll -> download)
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path

from config import (
    FEISHU_OPEN_API,
    LARK_CLI_CMD,
    TOKEN_CACHE_PATH,
    ApiBackend,
    resolve_backend,
)

log = logging.getLogger(__name__)

# ============================================================
# Auth (MCP token path)
# ============================================================

def get_user_access_token(cache_path: Path | str | None = None) -> str:
    """Read the user access token written by feishu-mcp."""
    p = Path(cache_path) if cache_path else TOKEN_CACHE_PATH
    if not p.exists():
        raise FileNotFoundError(
            f"Token cache not found at {p}. "
            "Run any Feishu MCP tool call or use lark-cli auth login."
        )
    cache = json.loads(p.read_text())
    key = next(iter(cache))
    td = cache[key]["data"]
    if time.time() > td.get("expires_at", 0):
        raise RuntimeError(
            "Token expired. Call any Feishu MCP tool or run: lark-cli auth login --recommend"
        )
    return td["access_token"]


# ============================================================
# Low-level API call
# ============================================================

def _call_via_cli(method: str, endpoint: str, payload: dict | None = None) -> dict:
    """Call Feishu Open API via lark-cli.

    Query parameters embedded in *endpoint* (``?key=val&…``) are
    automatically extracted and passed via ``--params``.
    """
    from urllib.parse import urlparse, parse_qs

    parsed = urlparse(endpoint)
    api_path = f"/open-apis{parsed.path}"
    cmd = [LARK_CLI_CMD, "api", method, api_path, "--format", "json"]

    if parsed.query:
        params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        cmd += ["--params", json.dumps(params, ensure_ascii=False)]
    if payload:
        cmd += ["--data", json.dumps(payload, ensure_ascii=False)]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"lark-cli error (exit {result.returncode}): {result.stderr.strip()}")
    resp = json.loads(result.stdout)
    if resp.get("code") != 0:
        raise RuntimeError(f"Feishu API error: {resp.get('msg', resp)}")
    return resp


def _call_via_curl(method: str, endpoint: str, payload: dict | None = None, token: str | None = None) -> dict:
    """Call Feishu Open API via curl + MCP token."""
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


def feishu_api(
    method: str,
    endpoint: str,
    payload: dict | None = None,
    token: str | None = None,
) -> dict:
    """Call a Feishu Open API endpoint, auto-selecting backend."""
    backend = resolve_backend()
    if backend == ApiBackend.CLI and token is None:
        return _call_via_cli(method, endpoint, payload)
    return _call_via_curl(method, endpoint, payload, token)


# ============================================================
# Media / Image download
# ============================================================

def _download_binary_via_cli(api_path: str, dest: Path) -> bool:
    """Download a binary resource via lark-cli api.

    lark-cli requires --output to be a relative path, so we ``cwd``
    into the parent directory and pass just the filename.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [LARK_CLI_CMD, "api", "GET", f"/open-apis{api_path}", "--output", dest.name]
    r = subprocess.run(cmd, capture_output=True, timeout=120, check=False, cwd=str(dest.parent))
    return r.returncode == 0 and dest.exists() and dest.stat().st_size > 0


def _download_binary_via_curl(url: str, dest: Path, token: str) -> bool:
    cmd = [
        "curl", "-s", "-L", "-o", str(dest),
        "-H", f"Authorization: Bearer {token}",
        url,
    ]
    subprocess.run(cmd, capture_output=True, check=False)
    return dest.exists() and dest.stat().st_size > 0


def download_image(
    media_id: str,
    dest: Path | str,
    token: str | None = None,
) -> Path:
    """Download a media image from Feishu Drive and save to *dest*."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    api_path = f"/drive/v1/medias/{media_id}/download"

    backend = resolve_backend()
    if backend == ApiBackend.CLI and token is None:
        if _download_binary_via_cli(api_path, dest):
            log.info("Downloaded image %s -> %s (cli)", media_id, dest)
            return dest
        log.warning("CLI download failed for %s, falling back to curl", media_id)

    if token is None:
        token = get_user_access_token()

    url = f"{FEISHU_OPEN_API}{api_path}"
    if _download_binary_via_curl(url, dest, token):
        log.info("Downloaded image %s -> %s", media_id, dest)
        return dest

    url_alt = f"{url}?extra=%7B%22bitablePerm%22%3A1%7D"
    if _download_binary_via_curl(url_alt, dest, token):
        log.info("Downloaded image (alt) %s -> %s", media_id, dest)
    else:
        log.error("Failed to download image %s", media_id)
    return dest




# ============================================================
# Spreadsheet reading
# ============================================================

def get_spreadsheet_meta(spreadsheet_token: str, token: str | None = None) -> dict:
    """Get spreadsheet metadata (sheets list, row/col counts)."""
    return feishu_api("GET", f"/sheets/v2/spreadsheets/{spreadsheet_token}/metainfo", token=token)


def read_sheet_values(spreadsheet_token: str, sheet_id: str,
                      row_count: int, col_count: int, token: str | None = None) -> list[list]:
    """Read all cell values from a sheet, return 2D list."""
    end_col = _col_letter(col_count)
    range_str = f"{sheet_id}!A1:{end_col}{row_count}"
    resp = feishu_api(
        "GET",
        f"/sheets/v2/spreadsheets/{spreadsheet_token}/values/{range_str}",
        token=token,
    )
    return resp.get("data", {}).get("valueRange", {}).get("values", [])


def read_spreadsheet_as_markdown(sheet_token_full: str, token: str | None = None) -> str:
    """Read an embedded spreadsheet and return Markdown tables."""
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

def create_export_task(file_token: str, file_extension: str = "docx",
                       doc_type: str = "docx", token: str | None = None) -> str:
    """Start an async export task (docx/pdf/xlsx) and return the ticket."""
    resp = feishu_api("POST", "/drive/v1/export_tasks", {
        "file_extension": file_extension,
        "token": file_token,
        "type": doc_type,
    }, token)
    return resp["data"]["ticket"]


def poll_export_task(ticket: str, file_token: str, token: str | None = None,
                     timeout: int = 120, poll_interval: int = 3) -> str:
    """Poll until the export task finishes, return download URL."""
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
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if token is None and resolve_backend() == ApiBackend.CLI:
        cmd = [LARK_CLI_CMD, "api", "GET", url, "--output", str(dest)]
        r = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
        if r.returncode == 0 and dest.exists():
            log.info("Downloaded export to %s (cli)", dest)
            return dest
        log.warning("CLI download failed, falling back to curl")
    if token is None:
        token = get_user_access_token()
    cmd = [
        "curl", "-s", "-L", "-o", str(dest),
        "-H", f"Authorization: Bearer {token}",
        url,
    ]
    subprocess.run(cmd, check=True)
    log.info("Downloaded export to %s", dest)
    return dest


def export_document(file_token: str, dest: Path | str, fmt: str = "docx",
                    token: str | None = None) -> Path:
    """One-shot: create export task → poll → download."""
    ticket = create_export_task(file_token, fmt, token)
    url = poll_export_task(ticket, file_token, token)
    return download_export(url, dest, token)
