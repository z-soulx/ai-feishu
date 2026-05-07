"""Sync operations: diff report, delete, status for Feishu wiki spaces."""

from __future__ import annotations

import logging
import subprocess as _sp
from pathlib import Path

from config import LARK_CLI_CMD, get_space_paths
from sync_manifest import SyncManifest

log = logging.getLogger(__name__)


def diff_report(space_name: str, output_path: str | None = None,
                sub_path: str = "") -> str:
    """Generate a diff report comparing local vs remote, return the report text.

    Args:
        sub_path: only report on nodes whose local_file starts with this prefix.
    """
    from feishu_wiki import collect_space_nodes

    sp = get_space_paths(space_name)
    manifest = SyncManifest.load(sp.manifest)

    remote_nodes = collect_space_nodes(manifest.space_id)

    scope_tokens: set[str] | None = None
    if sub_path:
        scope_tokens = {nt for nt, e in manifest.nodes.items()
                        if e.local_file.startswith(sub_path)}

    diff = manifest.diff(remote_nodes, scope_tokens=scope_tokens)
    local_changed = manifest.find_locally_changed(sp.root)
    conflicts = manifest.find_local_conflicts(remote_nodes, sp.root)
    if sub_path:
        local_changed = [(nt, e) for nt, e in local_changed if e.local_file.startswith(sub_path)]
        conflicts = [(nt, e) for nt, e in conflicts if e.local_file.startswith(sub_path)]
    conflict_tokens = {nt for nt, _ in conflicts}

    scope_label = f" (范围: {sub_path})" if sub_path else ""
    lines: list[str] = [
        f"# 同步对比报告: {space_name}{scope_label}",
        "",
        f"**空间**: {manifest.space_name} (`{manifest.space_id}`)",
        f"**上次全量同步**: {manifest.last_full_sync or '从未'}",
        f"**本地跟踪节点**: {len(manifest.nodes)}",
        f"**远端节点总数**: {len(remote_nodes)}",
        "",
    ]

    _append_deleted_section(lines, diff, manifest, sp)
    _append_conflict_section(lines, conflicts)
    _append_local_changed_section(lines, local_changed, conflict_tokens)
    _append_remote_changed_section(lines, diff, conflict_tokens)
    _append_new_section(lines, diff)

    if diff.unchanged:
        lines.append(f"## 未变化 ({len(diff.unchanged)} 个)")
        lines.append("")

    report = "\n".join(lines)
    dest = Path(output_path) if output_path else sp.meta / "diff_report.md"
    dest.write_text(report, encoding="utf-8")
    log.info("Diff report saved to %s", dest)
    return report


def _append_deleted_section(lines, diff, manifest, sp):
    if not diff.deleted:
        return
    lines.append(f"## 远端已删除 ({len(diff.deleted)} 个)")
    lines.append("")
    lines.append("| # | 标题 | 本地文件 | node_token | 操作建议 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for i, nt in enumerate(diff.deleted, 1):
        entry = manifest.nodes.get(nt)
        title = entry.title if entry else "未知"
        local = entry.local_file if entry else ""
        local_exists = "✓" if (entry and (sp.root / entry.local_file).exists()) else "✗"
        lines.append(f"| {i} | {title} | {local} ({local_exists}) | `{nt}` | 可删除本地文件 |")
    lines.append("")


def _append_conflict_section(lines, conflicts):
    if not conflicts:
        return
    lines.append(f"## 冲突（本地和远端同时修改）({len(conflicts)} 个)")
    lines.append("")
    lines.append("| # | 标题 | 本地文件 | node_token | 操作建议 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for i, (nt, entry) in enumerate(conflicts, 1):
        lines.append(f"| {i} | {entry.title} | {entry.local_file} | `{nt}` | 手动合并 |")
    lines.append("")


def _append_local_changed_section(lines, local_changed, conflict_tokens):
    local_only = [(nt, e) for nt, e in local_changed if nt not in conflict_tokens]
    if not local_only:
        return
    lines.append(f"## 仅本地修改 ({len(local_only)} 个)")
    lines.append("")
    lines.append("| # | 标题 | 本地文件 | node_token | 操作建议 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for i, (nt, entry) in enumerate(local_only, 1):
        lines.append(f"| {i} | {entry.title} | {entry.local_file} | `{nt}` | 可推送到飞书 |")
    lines.append("")


def _append_remote_changed_section(lines, diff, conflict_tokens):
    changed_only = {nt: n for nt, n in diff.changed.items() if nt not in conflict_tokens}
    if not changed_only:
        return
    lines.append(f"## 仅远端修改 ({len(changed_only)} 个)")
    lines.append("")
    lines.append("| # | 标题 | node_token | 操作建议 |")
    lines.append("| --- | --- | --- | --- |")
    for i, (nt, node) in enumerate(changed_only.items(), 1):
        lines.append(f"| {i} | {node['title']} | `{nt}` | 可拉取更新 |")
    lines.append("")


def _append_new_section(lines, diff):
    if not diff.new:
        return
    lines.append(f"## 远端新增（未跟踪）({len(diff.new)} 个)")
    lines.append("")
    lines.append("| # | 标题 | node_token | 类型 |")
    lines.append("| --- | --- | --- | --- |")
    for i, (nt, node) in enumerate(diff.new.items(), 1):
        lines.append(f"| {i} | {node['title']} | `{nt}` | {node.get('obj_type', '?')} |")
    lines.append("")


def _check_delete_permission() -> bool:
    r = _sp.run([LARK_CLI_CMD, "auth", "check", "--scope", "drive:drive"],
                capture_output=True, text=True, timeout=10, check=False)
    if r.returncode == 0:
        return True
    log.warning("缺少删除权限 drive:drive, 请运行: lark-cli auth login --scope \"drive:drive\"")
    return False


def delete_wiki_nodes(urls_or_tokens: list[str], space_name: str | None = None) -> None:
    """Delete wiki nodes from Feishu (move to trash via drive API).

    Requires ``drive:drive`` scope.
    """
    from feishu_api import _call_via_curl, get_user_access_token
    from feishu_wiki import parse_wiki_url, get_wiki_node

    if not _check_delete_permission():
        print("需要先授权删除权限: lark-cli auth login --scope \"drive:drive\"")
        return

    sp = get_space_paths(space_name) if space_name else None
    manifest = SyncManifest.load(sp.manifest) if sp else None

    deleted_count = 0
    for url_or_token in urls_or_tokens:
        node_token = parse_wiki_url(url_or_token)
        try:
            node = get_wiki_node(node_token)
            obj_token = node["obj_token"]
            title = node["title"]
            file_type = node.get("obj_type", "docx")

            token = get_user_access_token()
            resp = _call_via_curl("DELETE", f"/drive/v1/files/{obj_token}?type={file_type}", token=token)
            if resp.get("code") == 0:
                log.info("已删除(移入回收站): %s (%s)", title, node_token)
                if manifest and node_token in manifest.nodes:
                    entry = manifest.nodes[node_token]
                    if entry.local_file and sp:
                        local = sp.root / entry.local_file
                        if local.exists():
                            log.info("  本地文件保留: %s", local)
                    del manifest.nodes[node_token]
                deleted_count += 1
            else:
                log.error("删除失败: %s — code=%d, msg=%s",
                          title, resp.get("code", -1), resp.get("msg", "unknown"))
        except Exception as exc:
            log.error("删除失败: %s — %s", url_or_token, exc)

    if manifest:
        manifest.save()
    print(f"\n删除完成: {deleted_count}/{len(urls_or_tokens)} 成功（已移入飞书回收站）")


def cmd_status(space_name: str, check_remote: bool = False,
               sub_path: str = "") -> None:
    """Display sync status for a space.

    Args:
        sub_path: only show nodes whose local_file starts with this prefix.
    """
    from feishu_wiki import collect_space_nodes

    sp = get_space_paths(space_name)
    manifest = SyncManifest.load(sp.manifest)
    if not manifest.nodes:
        print(f"No manifest for space '{space_name}'. Run pull first.")
        return

    scope_label = f" (范围: {sub_path})" if sub_path else ""
    print(f"Space: {manifest.space_name} ({manifest.space_id}){scope_label}")
    print(f"Last full sync: {manifest.last_full_sync or 'never'}")
    print(f"Tracked nodes: {len(manifest.nodes)}")

    local_changed = manifest.find_locally_changed(sp.root)
    untracked = manifest.find_untracked(sp.root)
    if sub_path:
        local_changed = [(nt, e) for nt, e in local_changed if e.local_file.startswith(sub_path)]
        untracked = [f for f in untracked if f.startswith(sub_path)]
    if local_changed:
        print(f"\nLocally modified ({len(local_changed)}):")
        for _, entry in local_changed:
            print(f"  M {entry.local_file}")
    if untracked:
        print(f"\nUntracked ({len(untracked)}):")
        for f in untracked:
            parent_nt = manifest.find_parent_token(str(Path(f).parent))
            marker = "→ parent found" if parent_nt else "⚠ no parent"
            print(f"  ? {f}  ({marker})")

    if check_remote:
        remote_nodes = collect_space_nodes(manifest.space_id)
        scope_tokens: set[str] | None = None
        if sub_path:
            scope_tokens = {nt for nt, e in manifest.nodes.items()
                            if e.local_file.startswith(sub_path)}
        diff = manifest.diff(remote_nodes, scope_tokens=scope_tokens)

        if sub_path:
            scoped_changed = {nt: n for nt, n in diff.changed.items()
                              if nt in manifest.nodes and manifest.nodes[nt].local_file.startswith(sub_path)}
            print(f"\nRemote changes (scoped): {len(scoped_changed)} changed, {len(diff.deleted)} deleted")
            for nt, node in scoped_changed.items():
                print(f"  ~ {node['title']}")
        else:
            print(f"\nRemote changes: {len(diff.new)} new, {len(diff.changed)} changed, {len(diff.deleted)} deleted")
            for nt, node in diff.new.items():
                print(f"  + {node['title']}")
            for nt, node in diff.changed.items():
                print(f"  ~ {node['title']}")
        for nt in diff.deleted:
            entry = manifest.nodes.get(nt)
            print(f"  - {entry.title if entry else nt}")
