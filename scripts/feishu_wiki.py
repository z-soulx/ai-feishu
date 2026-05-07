#!/usr/bin/env python3
"""Wiki pull & push — fetch / upload Feishu wiki docs via API.

Supports incremental sync via a per-space sync manifest that tracks
remote edit_time and local file hashes.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys

from config import get_space_paths, setup_logging
from feishu_api import feishu_api
from feishu_converter import safe_filename
from feishu_puller import promote_draft, pull_single_doc
from sync_manifest import NodeEntry, SyncManifest, file_md5, now_iso

log = logging.getLogger(__name__)

# ============================================================
# Wiki API helpers
# ============================================================

def parse_wiki_url(url_or_token: str) -> str:
    m = re.search(r"/wiki/([A-Za-z0-9]+)", url_or_token)
    return m.group(1) if m else url_or_token.split("?")[0].strip("/").rsplit("/", 1)[-1]

def get_wiki_node(node_token: str) -> dict:
    return feishu_api("GET", f"/wiki/v2/spaces/get_node?token={node_token}")["data"]["node"]

def get_space_info(space_id: str) -> dict:
    return feishu_api("GET", f"/wiki/v2/spaces/{space_id}")["data"]["space"]

def get_doc_blocks(obj_token: str) -> list[dict]:
    blocks: list[dict] = []
    page_token = ""
    while True:
        qs = f"?page_size=500{'&page_token=' + page_token if page_token else ''}"
        data = feishu_api("GET", f"/docx/v1/documents/{obj_token}/blocks{qs}").get("data", {})
        blocks.extend(data.get("items", []))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
    return blocks

def list_child_nodes(space_id: str, parent_node_token: str = "") -> list[dict]:
    children: list[dict] = []
    page_token = ""
    while True:
        params = ["page_size=50"]
        if parent_node_token:
            params.append(f"parent_node_token={parent_node_token}")
        if page_token:
            params.append(f"page_token={page_token}")
        data = feishu_api("GET", f"/wiki/v2/spaces/{space_id}/nodes?{'&'.join(params)}").get("data", {})
        children.extend(data.get("items", []))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
    return children

# ============================================================
# Hierarchy resolution & node collection
# ============================================================

_node_cache: dict[str, dict] = {}

def get_node_cached(node_token: str) -> dict:
    if node_token not in _node_cache:
        _node_cache[node_token] = get_wiki_node(node_token)
    return _node_cache[node_token]

def build_rel_path(node_token: str) -> str:
    segments: list[str] = []
    current = get_node_cached(node_token)
    parent_token = current.get("parent_node_token", "")
    while parent_token:
        parent = get_node_cached(parent_token)
        segments.append(safe_filename(parent["title"]))
        parent_token = parent.get("parent_node_token", "")
    segments.reverse()
    return "/".join(segments)


def collect_space_nodes(space_id: str) -> dict[str, dict]:
    """Recursively collect all nodes in a space. Returns {node_token: node_dict}."""
    result: dict[str, dict] = {}

    def _walk(parent_token: str, parent_rel: str) -> None:
        for child in list_child_nodes(space_id, parent_token):
            nt = child["node_token"]
            _node_cache[nt] = child
            safe_title = safe_filename(child["title"])
            rel = f"{parent_rel}/{safe_title}" if parent_rel else safe_title
            child["_rel_path"] = parent_rel
            child["_tree_path"] = rel
            result[nt] = child
            if child.get("has_child"):
                _walk(nt, rel)

    for rn in list_child_nodes(space_id):
        nt = rn["node_token"]
        _node_cache[nt] = rn
        safe_title = safe_filename(rn["title"])
        rn["_rel_path"] = ""
        rn["_tree_path"] = safe_title
        result[nt] = rn
        if rn.get("has_child"):
            _walk(nt, safe_title)

    return result


def _collect_tree_nodes(space_id: str, root_node_token: str, root_rel_path: str) -> dict[str, dict]:
    result: dict[str, dict] = {}
    root = get_node_cached(root_node_token)
    root["_rel_path"] = root_rel_path
    safe_root = safe_filename(root["title"])
    root["_tree_path"] = f"{root_rel_path}/{safe_root}" if root_rel_path else safe_root
    result[root_node_token] = root

    def _walk(parent_token: str, parent_rel: str) -> None:
        for child in list_child_nodes(space_id, parent_token):
            nt = child["node_token"]
            _node_cache[nt] = child
            safe_title = safe_filename(child["title"])
            child["_rel_path"] = parent_rel
            child["_tree_path"] = f"{parent_rel}/{safe_title}" if parent_rel else safe_title
            result[nt] = child
            if child.get("has_child"):
                _walk(nt, child["_tree_path"])

    if root.get("has_child"):
        _walk(root_node_token, root["_tree_path"])
    return result

# ============================================================
# Pull orchestration (with incremental support)
# ============================================================

def _manifest_descendants(manifest: SyncManifest, root_token: str) -> set[str]:
    result = {root_token}
    changed = True
    while changed:
        changed = False
        for nt, entry in manifest.nodes.items():
            if nt not in result and entry.parent_node_token in result:
                result.add(nt)
                changed = True
    return result


def _backup_if_locally_modified(nt: str, manifest: SyncManifest,
                                space_root: "Path") -> None:
    """If the local file has been modified since last sync, create a .local backup."""
    from pathlib import Path
    entry = manifest.nodes.get(nt)
    if not entry or not entry.local_file or not entry.local_md5:
        return
    local = space_root / entry.local_file
    if not local.exists():
        return
    if file_md5(local) != entry.local_md5:
        backup = local.with_suffix(".md.local")
        backup.write_bytes(local.read_bytes())
        log.warning("Local changes backed up: %s → %s", entry.local_file, backup.name)


def _pull_one_node(node: dict, space_name: str, fetch_images: bool) -> tuple[bool, str]:
    title = node["title"]
    rel_path = node.get("_rel_path", "")

    if node.get("obj_type") != "docx":
        log.warning("Skipping non-docx node: %s (type=%s)", title, node.get("obj_type"))
        return False, ""

    try:
        blocks = get_doc_blocks(node["obj_token"])
        if not blocks:
            log.warning("No blocks for %s, skipping", title)
            return False, ""
        result = pull_single_doc(
            blocks_data=blocks, doc_title=title, obj_token=node["obj_token"],
            node_token=node["node_token"], space_name=space_name,
            rel_path=rel_path, fetch_images=fetch_images,
        )
        _, md5 = promote_draft(space_name, rel_path, title)
        errs = sum(1 for i in result.items if i.severity == "ERROR")
        log.info("%s  %s  (errors=%d, images=%d)",
                 "OK" if errs == 0 else "ERR", title, errs, len(result.images))
        return errs == 0, md5
    except Exception as exc:
        log.error("FAIL  %s: %s", title, exc)
        return False, ""


def _build_node_entry(node: dict, md5: str) -> NodeEntry:
    rel_path = node.get("_rel_path", "")
    fname = safe_filename(node["title"]) + ".md"
    local_file = f"{rel_path}/{fname}" if rel_path else fname
    return NodeEntry(
        obj_token=node["obj_token"], title=node["title"],
        obj_type=node.get("obj_type", "docx"),
        parent_node_token=node.get("parent_node_token", ""),
        rel_path=rel_path, local_file=local_file,
        obj_edit_time=node.get("obj_edit_time", ""),
        pulled_at=now_iso(), local_md5=md5,
        has_child=node.get("has_child", False),
    )


def pull(url_or_token: str, scope: str = "single",
         fetch_images: bool = False, full: bool = False) -> None:
    node_token = parse_wiki_url(url_or_token)
    node = get_node_cached(node_token)
    space_id = node["space_id"]
    space_name = get_space_info(space_id)["name"]

    sp = get_space_paths(space_name)
    manifest = SyncManifest.load(sp.manifest)
    manifest.space_id = space_id
    manifest.space_name = space_name
    is_incremental = bool(manifest.nodes) and not full

    log.info("Space: %s | Node: %s | Scope: %s | Mode: %s",
             space_name, node["title"], scope, "incremental" if is_incremental else "full")

    stats = {"total": 0, "ok": 0, "err": 0, "skipped": 0}

    if scope == "single":
        _pull_single_scope(node, space_name, manifest, fetch_images, stats)
    else:
        remote_nodes = (
            collect_space_nodes(space_id) if scope == "space"
            else _collect_tree_nodes(space_id, node_token, build_rel_path(node_token))
        )
        scope_tokens = (
            set(remote_nodes) | _manifest_descendants(manifest, node_token)
            if scope == "tree" else None
        )
        if is_incremental:
            _pull_incremental(remote_nodes, space_name, manifest, fetch_images, stats, scope_tokens)
        else:
            _pull_full(remote_nodes, space_name, manifest, fetch_images, stats)
            manifest.last_full_sync = now_iso()

    manifest.save()
    print(f"\nDone: {stats['ok']}/{stats['total']} clean, "
          f"{stats['err']} errors, {stats['skipped']} skipped (unchanged)")


def _pull_single_scope(node, space_name, manifest, fetch_images, stats):
    sp = get_space_paths(space_name)
    _backup_if_locally_modified(node["node_token"], manifest, sp.root)
    rel_path = build_rel_path(node["node_token"])
    node["_rel_path"] = rel_path
    ok, md5 = _pull_one_node(node, space_name, fetch_images)
    stats["total"] += 1
    stats["ok" if ok else "err"] += 1
    manifest.upsert_node(node["node_token"], _build_node_entry(node, md5))


def _pull_full(remote_nodes, space_name, manifest, fetch_images, stats):
    sp = get_space_paths(space_name)
    for nt, node in remote_nodes.items():
        if node.get("obj_type") != "docx":
            continue
        _backup_if_locally_modified(nt, manifest, sp.root)
        ok, md5 = _pull_one_node(node, space_name, fetch_images)
        stats["total"] += 1
        stats["ok" if ok else "err"] += 1
        manifest.upsert_node(nt, _build_node_entry(node, md5))


def _pull_incremental(remote_nodes, space_name, manifest, fetch_images, stats, scope_tokens=None):
    diff = manifest.diff(remote_nodes, scope_tokens=scope_tokens)
    log.info("Incremental diff: %d new, %d changed, %d unchanged, %d deleted",
             len(diff.new), len(diff.changed), len(diff.unchanged), len(diff.deleted))

    sp = get_space_paths(space_name)
    for nt, node in {**diff.new, **diff.changed}.items():
        if node.get("obj_type") != "docx":
            continue
        _backup_if_locally_modified(nt, manifest, sp.root)
        log.info("[%s] %s", "NEW" if nt in diff.new else "UPD", node["title"])
        ok, md5 = _pull_one_node(node, space_name, fetch_images)
        stats["total"] += 1
        stats["ok" if ok else "err"] += 1
        manifest.upsert_node(nt, _build_node_entry(node, md5))

    stats["skipped"] = len(diff.unchanged)
    for nt in diff.unchanged:
        existing = manifest.nodes.get(nt)
        if existing and nt in remote_nodes:
            existing.obj_edit_time = remote_nodes[nt].get("obj_edit_time", existing.obj_edit_time)

    if diff.deleted:
        sp = get_space_paths(space_name)
        for nt in diff.deleted:
            entry = manifest.nodes.get(nt)
            if entry:
                log.warning("Remote deleted: %s (%s)", entry.title, entry.local_file)
                local = sp.root / entry.local_file if entry.local_file else None
                if local and local.exists():
                    log.info("  Local file still exists: %s (not auto-deleted)", local)
                del manifest.nodes[nt]

# ============================================================
# CLI
# ============================================================

def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="Feishu wiki pull & push")
    sub = parser.add_subparsers(dest="command")

    p_pull = sub.add_parser("pull", help="拉取 wiki 文档")
    p_pull.add_argument("url", help="飞书 wiki URL 或 node_token")
    p_pull.add_argument("--scope", choices=["single", "tree", "space"], default="single")
    p_pull.add_argument("--fetch-images", action="store_true", default=True)
    p_pull.add_argument("--no-images", dest="fetch_images", action="store_false")
    p_pull.add_argument("--full", action="store_true", help="强制全量拉取（忽略增量清单）")

    p_push = sub.add_parser("push", help="上传 Markdown 到飞书知识库")
    p_push.add_argument("file", nargs="?", help="本地 .md 文件路径（单文件模式）")
    p_push.add_argument("--space", help="空间名称（批量推送模式）")
    p_push.add_argument("--path", default="", help="子目录路径（仅批量推送时生效）")
    p_push.add_argument("--force", action="store_true", help="冲突时强制推送")
    target = p_push.add_mutually_exclusive_group()
    target.add_argument("--parent", help="父节点 wiki URL（新建）")
    target.add_argument("--update", help="目标 wiki URL（覆盖，省略时自动从文件头部提取）")
    p_push.add_argument("--title", help="文档标题（默认使用文件名）")

    p_diff = sub.add_parser("diff", help="生成本地 vs 远端对比报告")
    p_diff.add_argument("space", help="空间名称")
    p_diff.add_argument("--path", default="", help="子目录路径（仅对比指定范围）")
    p_diff.add_argument("--output", "-o", help="报告输出路径")

    p_delete = sub.add_parser("delete", help="删除飞书知识库文档（移入回收站）")
    p_delete.add_argument("urls", nargs="+", help="飞书 wiki URL 或 node_token")
    p_delete.add_argument("--space", help="空间名称（同步更新 manifest）")

    p_status = sub.add_parser("status", help="显示空间同步状态")
    p_status.add_argument("space", help="空间名称")
    p_status.add_argument("--path", default="", help="子目录路径（仅显示指定范围）")
    p_status.add_argument("--check-remote", action="store_true", help="同时检查远端变更")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == "pull":
        pull(args.url, scope=args.scope, fetch_images=args.fetch_images, full=args.full)
    elif args.command == "push":
        from wiki_push import push as push_file, push_space
        if args.space:
            push_space(args.space, sub_path=args.path, force=args.force)
        elif args.file:
            url = push_file(args.file, target_url=args.update, parent_url=args.parent, title=args.title)
            print(f"\n文档地址: {url}")
        else:
            print("请指定文件路径或 --space 参数")
            sys.exit(1)
    elif args.command == "diff":
        from wiki_sync import diff_report
        print(diff_report(args.space, output_path=args.output, sub_path=args.path))
    elif args.command == "delete":
        from wiki_sync import delete_wiki_nodes
        delete_wiki_nodes(args.urls, space_name=args.space)
    elif args.command == "status":
        from wiki_sync import cmd_status
        cmd_status(args.space, check_remote=args.check_remote, sub_path=args.path)


if __name__ == "__main__":
    main()
