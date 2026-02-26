#!/usr/bin/env python3
"""
Feishu document pull orchestrator.

Pulls documents from Feishu (single doc or full wiki space), caches
the raw block JSON, converts to Markdown, and writes an inspection
report.

Designed to work **two ways**:

1. **Imported by AI agent** — the agent calls helpers like
   ``pull_single_doc()`` / ``pull_wiki_space()`` after fetching
   blocks via MCP tools and passing them in.

2. **CLI with cached blocks** — re-convert previously cached JSON
   files without hitting the Feishu API::

       python feishu_puller.py convert <blocks_json> <title> [--node-token T]
       python feishu_puller.py convert-dir <json_dir> <manifest_json>
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from config import (
    BLOCKS_CACHE_DIR,
    IMAGES_DIR,
    INPUT_DIR,
    WIKI_BASE_URL,
    ensure_dirs,
    setup_logging,
)
from feishu_converter import AttachmentRef, ConversionResult, FeishuConverter, ImageRef, safe_filename
from inspection import save_report

log = logging.getLogger(__name__)

# ============================================================
# Core helpers
# ============================================================

def download_images(
    images: list[ImageRef],
    skip_existing: bool = True,
) -> list[Path]:
    """Download images referenced by a conversion result.

    Uses the Feishu API (requires a valid user token).
    Returns the list of successfully downloaded paths.
    """
    from feishu_api import download_image

    ensure_dirs()
    downloaded: list[Path] = []
    for img in images:
        dest = Path(img.local_path)
        if skip_existing and dest.exists() and dest.stat().st_size > 0:
            log.info("Image already cached: %s", dest)
            downloaded.append(dest)
            continue
        try:
            p = download_image(img.media_id, dest)
            if p.exists() and p.stat().st_size > 0:
                downloaded.append(p)
        except Exception as exc:
            log.warning("Failed to download image %s: %s", img.media_id, exc)
    return downloaded


def download_attachments(
    attachments: list[AttachmentRef],
    skip_existing: bool = True,
) -> list[Path]:
    """Download file attachments referenced by a conversion result."""
    from feishu_api import download_image  # same API endpoint works for files

    ensure_dirs()
    downloaded: list[Path] = []
    for att in attachments:
        dest = Path(att.local_path)
        if skip_existing and dest.exists() and dest.stat().st_size > 0:
            log.info("Attachment already cached: %s", dest)
            downloaded.append(dest)
            continue
        try:
            p = download_image(att.file_token, dest)
            if p.exists() and p.stat().st_size > 0:
                downloaded.append(p)
                log.info("Downloaded attachment %s -> %s", att.file_name, dest)
        except Exception as exc:
            log.warning("Failed to download attachment %s: %s", att.file_name, exc)
    return downloaded


def cache_blocks(obj_token: str, blocks_data: dict | list) -> Path:
    """Write raw blocks JSON to the cache directory and return the path."""
    ensure_dirs()
    dest = BLOCKS_CACHE_DIR / f"{obj_token}.json"
    dest.write_text(json.dumps(blocks_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Cached blocks for %s -> %s", obj_token, dest)
    return dest


def load_cached_blocks(obj_token: str) -> dict | list | None:
    """Load previously cached blocks, or *None* if not found."""
    p = BLOCKS_CACHE_DIR / f"{obj_token}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def pull_single_doc(
    blocks_data: dict | list,
    doc_title: str,
    obj_token: str = "",
    node_token: str = "",
    output_dir: Path | str | None = None,
    wiki_base_url: str | None = None,
    fetch_images: bool = False,
) -> ConversionResult:
    """Convert a single document's blocks to Markdown and save.

    Parameters
    ----------
    blocks_data
        Raw block structure (from MCP ``get_feishu_document_blocks``).
    doc_title
        Human-readable document title.
    obj_token
        Used for caching; can be empty if caching not needed.
    node_token
        Used to build the ``wiki_url`` back-link.
    output_dir
        Directory for the ``.md`` file.  Defaults to ``INPUT_DIR``.
    fetch_images
        If True, download referenced images via the Feishu API.
    """
    ensure_dirs()
    out = Path(output_dir) if output_dir else INPUT_DIR
    out.mkdir(parents=True, exist_ok=True)

    if obj_token:
        cache_blocks(obj_token, blocks_data)

    wiki_url = f"{wiki_base_url or WIKI_BASE_URL}/{node_token}" if node_token else ""
    fname = safe_filename(doc_title) + ".md"
    doc_path = str(out / fname)

    converter = FeishuConverter(wiki_base_url=wiki_base_url)
    result = converter.convert(blocks_data, doc_title, doc_path, wiki_url)

    dest = out / fname
    dest.write_text(result.markdown, encoding="utf-8")
    log.info("Wrote %s (%d inspection items)", dest, len(result.items))

    if fetch_images and result.images:
        downloaded = download_images(result.images)
        log.info("Downloaded %d/%d images", len(downloaded), len(result.images))

    if fetch_images and result.attachments:
        dl_att = download_attachments(result.attachments)
        log.info("Downloaded %d/%d attachments", len(dl_att), len(result.attachments))

    if result.items:
        report_path = out / f"{safe_filename(doc_title)}_inspection.md"
        save_report(result.items, report_path, result.stats, doc_count=1)
        log.info("Inspection report -> %s", report_path)

    return result


def pull_wiki_space(
    docs: list[dict],
    output_dir: Path | str | None = None,
    wiki_base_url: str | None = None,
) -> list[ConversionResult]:
    """Batch-convert a list of documents.

    Each entry in *docs* must contain::

        {
            "blocks_data": <blocks>,
            "title": "…",
            "obj_token": "…",
            "node_token": "…",
            "rel_path": "optional/sub/dir",   # sub-dir inside output_dir
        }

    Returns a list of ``ConversionResult`` objects and writes the
    inspection report to ``output_dir/inspection_report.md``.
    """
    ensure_dirs()
    out = Path(output_dir) if output_dir else INPUT_DIR
    results: list[ConversionResult] = []
    all_items = []
    merged_stats: dict[str, int] = {}

    for doc in docs:
        rel = doc.get("rel_path", "")
        dest = out / rel if rel else out
        r = pull_single_doc(
            blocks_data=doc["blocks_data"],
            doc_title=doc["title"],
            obj_token=doc.get("obj_token", ""),
            node_token=doc.get("node_token", ""),
            output_dir=dest,
            wiki_base_url=wiki_base_url,
        )
        results.append(r)
        all_items.extend(r.items)
        for k, v in r.stats.items():
            merged_stats[k] = merged_stats.get(k, 0) + v

    save_report(all_items, out / "inspection_report.md", merged_stats, len(docs))
    log.info("Inspection report saved to %s", out / "inspection_report.md")
    return results


# ============================================================
# CLI: re-convert from cached JSON
# ============================================================

def _cmd_convert(args: argparse.Namespace) -> None:
    blocks_path = Path(args.blocks_json)
    raw = json.loads(blocks_path.read_text(encoding="utf-8"))
    blocks = raw
    if isinstance(raw, dict) and "blocks" in raw:
        blocks = raw["blocks"]

    result = pull_single_doc(
        blocks_data=blocks,
        doc_title=args.title,
        node_token=args.node_token or "",
        output_dir=args.output or INPUT_DIR,
        fetch_images=args.fetch_images,
    )
    print(f"OK  {args.title}  ({len(result.items)} inspection items, {len(result.images)} images)")
    if result.items:
        save_report(result.items, Path(args.output or INPUT_DIR) / "inspection_report.md")


def _cmd_convert_dir(args: argparse.Namespace) -> None:
    """Re-convert every JSON in a directory, guided by a manifest file.

    Manifest format (JSON list)::

        [
            {"obj_token": "…", "title": "…", "node_token": "…", "rel_path": "…"},
            …
        ]
    """
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    json_dir = Path(args.json_dir)
    docs = []
    for entry in manifest:
        ot = entry["obj_token"]
        jp = json_dir / f"{ot}.json"
        if not jp.exists():
            log.warning("Missing JSON for %s (%s), skipping", entry["title"], ot)
            continue
        blocks = json.loads(jp.read_text(encoding="utf-8"))
        docs.append({**entry, "blocks_data": blocks})

    results = pull_wiki_space(docs, output_dir=args.output or INPUT_DIR)
    ok = sum(1 for r in results if not any(i.severity == "ERROR" for i in r.items))
    print(f"Done: {ok}/{len(results)} clean, {len(results) - ok} with errors")


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="Feishu document puller")
    sub = parser.add_subparsers(dest="command")

    p_conv = sub.add_parser("convert", help="Convert a single cached blocks JSON")
    p_conv.add_argument("blocks_json", help="Path to blocks JSON file")
    p_conv.add_argument("title", help="Document title")
    p_conv.add_argument("--node-token", default="")
    p_conv.add_argument("--output", default="")
    p_conv.add_argument("--fetch-images", action="store_true", help="Download referenced images")
    p_conv.set_defaults(func=_cmd_convert)

    p_dir = sub.add_parser("convert-dir", help="Batch convert from directory + manifest")
    p_dir.add_argument("json_dir", help="Directory containing <obj_token>.json files")
    p_dir.add_argument("manifest", help="Manifest JSON file")
    p_dir.add_argument("--output", default="")
    p_dir.set_defaults(func=_cmd_convert_dir)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)
    args.func(args)


if __name__ == "__main__":
    main()
