"""
Inspection report generator.

Produces a human-readable Markdown checklist from the
``InspectionItem`` list collected during conversion so the user can
review images, attachments, and other non-convertible content.
"""

from __future__ import annotations

import time
from pathlib import Path

from feishu_converter import InspectionItem


# ============================================================
# Report generation
# ============================================================

def generate_report(
    items: list[InspectionItem],
    stats: dict[str, int] | None = None,
    doc_count: int = 0,
) -> str:
    """Return a Markdown inspection report."""
    stats = stats or {}
    md = "# Inspection Report\n\n"
    md += f"> Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n\n"

    # summary table
    md += "## Summary\n\n"
    md += "| Metric | Count |\n|---|---|\n"
    md += f"| Documents converted | {doc_count} |\n"
    md += f"| Images | {stats.get('total_images', 0)} |\n"
    md += f"| Files / attachments | {stats.get('total_files', 0)} |\n"
    md += f"| Whiteboards | {stats.get('total_whiteboards', 0)} |\n"
    errors = [i for i in items if i.severity == "ERROR"]
    warnings = [i for i in items if i.severity == "WARNING"]
    infos = [i for i in items if i.severity == "INFO"]
    md += f"| Errors | {len(errors)} |\n"
    md += f"| Warnings | {len(warnings)} |\n"
    md += f"| Info | {len(infos)} |\n\n"

    # errors
    if errors:
        md += "## Errors (possible data loss)\n\n"
        md += _items_table(errors)

    # warnings
    if warnings:
        md += "## Warnings (partial conversion)\n\n"
        md += _items_table(warnings)

    # info (images etc.)
    if infos:
        md += "## Info (placeholders)\n\n"
        md += _items_table(infos)

    return md


def _items_table(items: list[InspectionItem]) -> str:
    md = "| # | Type | Description | Document | Path | media_id |\n"
    md += "|---|------|-------------|----------|------|----------|\n"
    for i, it in enumerate(items, 1):
        link = f"[{it.doc_title}]({it.wiki_url})" if it.wiki_url else it.doc_title
        mid = f"`{it.media_id}`" if it.media_id else ""
        md += f"| {i} | {it.item_type} | {it.description} | {link} | `{it.doc_path}` | {mid} |\n"
    return md + "\n"


def save_report(
    items: list[InspectionItem],
    dest: Path | str,
    stats: dict[str, int] | None = None,
    doc_count: int = 0,
) -> Path:
    """Generate and write the report to *dest*."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(generate_report(items, stats, doc_count), encoding="utf-8")
    return dest
