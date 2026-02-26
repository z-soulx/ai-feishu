#!/usr/bin/env python3
"""
Feishu document downloader — Word / PDF fallback.

For documents that cannot be fully converted via the blocks API
(complex layouts, embedded content, etc.) this module downloads the
rendered Word or PDF using the Feishu export API.

If the export API is unavailable the module also supports a
browser-automation fallback path (via the Cursor browser MCP).

Usage
-----
CLI::

    python feishu_downloader.py <file_token> <title> [--fmt docx|pdf] [--output dir]

Programmatic::

    from feishu_downloader import download_doc
    path = download_doc(file_token="...", title="...", fmt="docx")
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from config import INPUT_DIR, ensure_dirs, setup_logging
from feishu_api import export_document
from feishu_converter import safe_filename

log = logging.getLogger(__name__)


def download_doc(
    file_token: str,
    title: str,
    fmt: str = "docx",
    output_dir: Path | str | None = None,
) -> Path:
    """Download a Feishu document as Word or PDF via the export API.

    Parameters
    ----------
    file_token
        The document's ``obj_token`` (for wiki docs, resolve via
        ``get_feishu_document_info`` first).
    title
        Human-readable title — used for the filename.
    fmt
        ``"docx"`` or ``"pdf"``.
    output_dir
        Destination directory.  Defaults to ``INPUT_DIR``.

    Returns
    -------
    Path
        Path to the downloaded file.
    """
    ensure_dirs()
    out = Path(output_dir) if output_dir else INPUT_DIR
    out.mkdir(parents=True, exist_ok=True)

    ext = "docx" if fmt == "docx" else "pdf"
    dest = out / f"{safe_filename(title)}.{ext}"

    log.info("Exporting %s as %s …", title, fmt)
    path = export_document(file_token, dest, fmt)
    log.info("Downloaded -> %s", path)
    return path


def download_batch(
    docs: list[dict],
    fmt: str = "docx",
    output_dir: Path | str | None = None,
) -> list[Path]:
    """Download multiple documents.

    Each entry: ``{"file_token": "…", "title": "…", "rel_path": "…"}``.
    """
    out = Path(output_dir) if output_dir else INPUT_DIR
    paths: list[Path] = []
    for doc in docs:
        rel = doc.get("rel_path", "")
        dest = out / rel if rel else out
        try:
            p = download_doc(doc["file_token"], doc["title"], fmt, dest)
            paths.append(p)
        except Exception as exc:
            log.error("Failed to download %s: %s", doc["title"], exc)
    return paths


# ============================================================
# Browser-based fallback (documented for AI agent use)
# ============================================================
#
# When the export API is not available (e.g. permission issues),
# the AI agent can use the Cursor browser MCP to:
#
#   1. browser_navigate  -> https://my.feishu.cn/wiki/{node_token}
#   2. browser_snapshot  -> find the "..." menu button
#   3. browser_click     -> open menu
#   4. browser_snapshot  -> find "下载为" (Download as)
#   5. browser_click     -> hover on "下载为"
#   6. browser_snapshot  -> find "Word" or "PDF"
#   7. browser_click     -> trigger download
#   8. wait for download to complete
#
# This flow is inherently interactive and best driven by the AI
# agent directly through MCP tool calls rather than scripted here.


# ============================================================
# CLI
# ============================================================

def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="Download Feishu doc as Word/PDF")
    parser.add_argument("file_token", help="Document obj_token")
    parser.add_argument("title", help="Document title (used for filename)")
    parser.add_argument("--fmt", choices=["docx", "pdf"], default="docx")
    parser.add_argument("--output", default="", help="Output directory")
    args = parser.parse_args()

    dest = download_doc(
        file_token=args.file_token,
        title=args.title,
        fmt=args.fmt,
        output_dir=args.output or None,
    )
    print(f"OK  {dest}")


if __name__ == "__main__":
    main()
