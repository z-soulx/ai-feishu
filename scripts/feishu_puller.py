#!/usr/bin/env python3
"""
Feishu document pull orchestrator.

Pulls documents from Feishu (single doc or full wiki space), caches
the raw block JSON, converts to Markdown, and writes an inspection
report.

Supports two directory modes:

1. **Space-based (recommended)** — pass ``space_name`` to organize
   output under ``spaces/<name>/draft/`` with per-space cache.
2. **Legacy flat** — omit ``space_name`` to use the old ``input/``
   / ``data/`` layout.

Designed to work **two ways**:

1. **Imported by AI agent** — the agent calls helpers like
   ``pull_single_doc()`` / ``pull_wiki_space()`` after fetching
   blocks via MCP tools or lark-cli and passing them in.

2. **CLI with cached blocks** — re-convert previously cached JSON
   files without hitting the Feishu API::

       python feishu_puller.py convert <blocks_json> <title> [--space <name>]
       python feishu_puller.py convert-dir <json_dir> <manifest_json> [--space <name>]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from config import (
    ATTACHMENTS_DIR,
    BLOCKS_CACHE_DIR,
    IMAGES_DIR,
    INPUT_DIR,
    WIKI_BASE_URL,
    ensure_dirs,
    get_space_paths,
    setup_logging,
)
from feishu_converter import AttachmentRef, ConversionResult, FeishuConverter, ImageRef, safe_filename
from inspection import save_report

log = logging.getLogger(__name__)


# ============================================================
# Path resolution
# ============================================================

def _resolve_paths(
    space_name: str | None,
    output_dir: Path | str | None = None,
) -> tuple[Path, Path, Path, Path]:
    """Return (draft_dir, blocks_dir, images_dir, attachments_dir).

    If *space_name* is given, uses per-space layout.
    If *output_dir* is given, it overrides the draft directory.
    """
    if space_name:
        sp = get_space_paths(space_name)
        draft = Path(output_dir) if output_dir else sp.draft
        return draft, sp.blocks, sp.images, sp.attachments

    ensure_dirs()
    draft = Path(output_dir) if output_dir else INPUT_DIR
    return draft, BLOCKS_CACHE_DIR, IMAGES_DIR, ATTACHMENTS_DIR


# ============================================================
# Core helpers
# ============================================================

def download_images(
    images: list[ImageRef],
    skip_existing: bool = True,
) -> list[Path]:
    """Download images referenced by a conversion result."""
    from feishu_api import download_image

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
    from feishu_api import download_image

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


def cache_blocks(
    obj_token: str,
    blocks_data: dict | list,
    blocks_dir: Path | None = None,
) -> Path:
    """Write raw blocks JSON to the cache directory and return the path."""
    d = blocks_dir or BLOCKS_CACHE_DIR
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{obj_token}.json"
    dest.write_text(json.dumps(blocks_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Cached blocks for %s -> %s", obj_token, dest)
    return dest


def load_cached_blocks(
    obj_token: str,
    blocks_dir: Path | None = None,
) -> dict | list | None:
    """Load previously cached blocks, or *None* if not found."""
    d = blocks_dir or BLOCKS_CACHE_DIR
    p = d / f"{obj_token}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def pull_single_doc(
    blocks_data: dict | list,
    doc_title: str,
    obj_token: str = "",
    node_token: str = "",
    space_name: str | None = None,
    output_dir: Path | str | None = None,
    rel_path: str = "",
    wiki_base_url: str | None = None,
    fetch_images: bool = False,
) -> ConversionResult:
    """Convert a single document's blocks to Markdown and save.

    Parameters
    ----------
    space_name
        Knowledge space name. If given, organizes output per-space.
    rel_path
        Sub-directory path within the output dir (mirrors wiki hierarchy).
    """
    draft, blocks_dir, images_dir, attachments_dir = _resolve_paths(space_name, output_dir)

    out = draft / rel_path if rel_path else draft
    out.mkdir(parents=True, exist_ok=True)

    if obj_token:
        cache_blocks(obj_token, blocks_data, blocks_dir)

    wiki_url = f"{wiki_base_url or WIKI_BASE_URL}/{node_token}" if node_token else ""
    fname = safe_filename(doc_title) + ".md"
    doc_path = str(out / fname)

    converter = FeishuConverter(
        wiki_base_url=wiki_base_url,
        images_dir=str(images_dir),
        attachments_dir=str(attachments_dir),
    )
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
    space_name: str | None = None,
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
            "rel_path": "optional/sub/dir",   # mirrors wiki hierarchy
        }
    """
    draft, _, _, _ = _resolve_paths(space_name, output_dir)
    results: list[ConversionResult] = []
    all_items = []
    merged_stats: dict[str, int] = {}

    for doc in docs:
        r = pull_single_doc(
            blocks_data=doc["blocks_data"],
            doc_title=doc["title"],
            obj_token=doc.get("obj_token", ""),
            node_token=doc.get("node_token", ""),
            space_name=space_name,
            rel_path=doc.get("rel_path", ""),
            output_dir=output_dir,
            wiki_base_url=wiki_base_url,
        )
        results.append(r)
        all_items.extend(r.items)
        for k, v in r.stats.items():
            merged_stats[k] = merged_stats.get(k, 0) + v

    save_report(all_items, draft / "inspection_report.md", merged_stats, len(docs))
    log.info("Inspection report saved to %s", draft / "inspection_report.md")
    return results


# ============================================================
# Draft promotion (used by feishu_wiki.py pull flow)
# ============================================================

def promote_draft(space_name: str, rel_path: str, title: str) -> tuple[Path | None, str]:
    """Copy markdown from draft to space root, rewriting _assets/ paths.

    Returns (dest_path, md5_hash) — hash is empty string if no file produced.
    """
    from feishu_converter import safe_filename
    from sync_manifest import file_md5

    sp = get_space_paths(space_name)
    fname = safe_filename(title) + ".md"
    src = sp.draft / rel_path / fname if rel_path else sp.draft / fname
    if not src.exists():
        return None, ""
    content = src.read_text(encoding="utf-8")
    draft_depth = len(Path("_meta/draft", rel_path).parts) if rel_path else len(Path("_meta/draft").parts)
    final_depth = len(Path(rel_path).parts) if rel_path else 0
    old_prefix = "../" * draft_depth + "_assets/"
    new_prefix = "../" * final_depth + "_assets/" if final_depth > 0 else "_assets/"
    if old_prefix != new_prefix:
        content = content.replace(old_prefix, new_prefix)
    dest_dir = sp.root / rel_path if rel_path else sp.root
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / fname
    dest.write_text(content, encoding="utf-8")
    log.info("Promoted %s → %s", src.relative_to(sp.root), dest.relative_to(sp.root))
    return dest, file_md5(dest)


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
        space_name=args.space or None,
        output_dir=args.output or None,
        fetch_images=args.fetch_images,
    )
    out_dir = args.output or (get_space_paths(args.space).draft if args.space else INPUT_DIR)
    print(f"OK  {args.title}  ({len(result.items)} inspection items, {len(result.images)} images)")
    if result.items:
        save_report(result.items, Path(out_dir) / "inspection_report.md")


def _cmd_convert_dir(args: argparse.Namespace) -> None:
    """Re-convert every JSON in a directory, guided by a manifest file."""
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

    results = pull_wiki_space(
        docs,
        space_name=args.space or None,
        output_dir=args.output or None,
    )
    ok = sum(1 for r in results if not any(i.severity == "ERROR" for i in r.items))
    print(f"Done: {ok}/{len(results)} clean, {len(results) - ok} with errors")


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="Feishu document puller")
    parser.add_argument("--space", default="", help="Knowledge space name (enables per-space layout)")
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
