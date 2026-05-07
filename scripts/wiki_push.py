"""Push local Markdown to Feishu wiki documents (via lark-cli)."""

from __future__ import annotations

import json as _json
import logging
import re
import subprocess as _sp
import urllib.parse as _urlparse
from pathlib import Path

from collections import deque
from dataclasses import dataclass

from config import LARK_CLI_CMD, get_space_paths
from feishu_api import feishu_api
from sync_manifest import SyncManifest, NodeEntry, file_md5, now_iso

log = logging.getLogger(__name__)

_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)")
_TABLE_SEP_RE = re.compile(r"^\|[\s\-:|]+\|$")
_SOURCE_URL_RE = re.compile(r">\s*飞书原文.*?\((.+?)\)")
_LOCAL_MD_REF_RE = re.compile(
    r'(?<!!)\[([^\]]+)\]\(((?:\./|(?!https?://|//|#|mailto:))[^)\s#]*\.md)(?:#[^)]+)?\)')
_WIKI_URL_RE = re.compile(r"https://my\.feishu\.cn/wiki/(\w+)")
_BIG_TABLE_THRESHOLD = 8


def _inject_source_header(local: Path, title: str, wiki_url: str) -> None:
    """Insert ``> 飞书原文: [title](url)`` after the first heading if absent."""
    text = local.read_text(encoding="utf-8")
    if _SOURCE_URL_RE.search(text[:500]):
        return
    header = f"\n> 飞书原文: [{title}]({wiki_url})\n"
    lines = text.split("\n", 1)
    if lines[0].startswith("# "):
        updated = lines[0] + "\n" + header + (lines[1] if len(lines) > 1 else "")
    else:
        updated = header.lstrip("\n") + "\n" + text
    local.write_text(updated, encoding="utf-8")
    log.info("Injected source header: %s", local.name)


def _patch_mention_refs(obj_token: str, manifest: SyncManifest) -> int:
    """Post-push: convert Feishu wiki URL links to mention_doc elements.

    This makes cross-references visible in Feishu's relationship graph
    (反向引用 / 本文引用).  Returns the number of blocks patched.
    """
    from feishu_wiki import get_doc_blocks

    blocks = get_doc_blocks(obj_token)
    text_block_types = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13}
    requests: list[dict] = []

    for blk in blocks:
        if blk.get("block_type") not in text_block_types:
            continue
        elements = blk.get("text", {}).get("elements", [])
        new_elements: list[dict] = []
        changed = False
        for elem in elements:
            tr = elem.get("text_run")
            if tr:
                raw_url = tr.get("text_element_style", {}).get("link", {}).get("url", "")
                decoded = _urlparse.unquote(raw_url) if raw_url else ""
                m = _WIKI_URL_RE.search(decoded)
                if m:
                    ref_nt = m.group(1)
                    ref_entry = manifest.nodes.get(ref_nt)
                    if ref_entry:
                        new_elements.append({
                            "mention_doc": {
                                "token": ref_entry.obj_token,
                                "obj_type": 22,
                                "url": _urlparse.quote(
                                    f"https://my.feishu.cn/wiki/{ref_nt}", safe=""),
                            }
                        })
                        changed = True
                        continue
            new_elements.append(elem)
        if changed:
            requests.append({
                "block_id": blk["block_id"],
                "update_text_elements": {"elements": new_elements},
            })

    if not requests:
        return 0
    feishu_api("PATCH",
               f"/docx/v1/documents/{obj_token}/blocks/batch_update"
               "?document_revision_id=-1",
               {"requests": requests})
    log.info("Patched %d block(s) with mention_doc refs", len(requests))
    return len(requests)


def _resolve_local_refs(md_text: str, md_dir: Path,
                        space_root: Path, manifest: SyncManifest) -> str:
    """Replace local .md refs with Feishu wiki URLs (push content only)."""
    space_root = space_root.resolve()

    def _repl(m: re.Match) -> str:
        display, ref = m.group(1), m.group(2)
        target = (md_dir / ref).resolve()
        if not target.exists():
            return m.group(0)
        try:
            rel = str(target.relative_to(space_root))
        except ValueError:
            return m.group(0)
        txt = target.read_text(encoding="utf-8")
        src = _SOURCE_URL_RE.search(txt[:500])
        if src:
            return f"[{display}]({src.group(1)})"
        found = manifest.get_by_local_file(rel)
        if found:
            return f"[{display}](https://my.feishu.cn/wiki/{found[0]})"
        log.warning("Unresolved local ref: %s → %s", ref, rel)
        return m.group(0)
    return _LOCAL_MD_REF_RE.sub(_repl, md_text)


def _sort_by_ref_deps(rel_files: list[str], space_root: Path,
                      manifest: SyncManifest) -> list[str]:
    """Topological sort: push dependencies before dependents.

    If circular refs are detected, warns and appends the cycle items last.
    """
    if len(rel_files) <= 1:
        return rel_files
    space_root = space_root.resolve()
    idx = {f: i for i, f in enumerate(rel_files)}
    n = len(rel_files)
    adj: list[list[int]] = [[] for _ in range(n)]
    in_deg = [0] * n
    for i, rel in enumerate(rel_files):
        local = space_root / rel
        if not local.exists():
            continue
        for m in _LOCAL_MD_REF_RE.finditer(local.read_text(encoding="utf-8")):
            target = (local.parent / m.group(2)).resolve()
            try:
                t_rel = str(target.relative_to(space_root))
            except ValueError:
                continue
            if t_rel in idx and t_rel != rel:
                adj[idx[t_rel]].append(i)
                in_deg[i] += 1
    queue = deque(i for i in range(n) if in_deg[i] == 0)
    order: list[int] = []
    while queue:
        nd = queue.popleft()
        order.append(nd)
        for nb in adj[nd]:
            in_deg[nb] -= 1
            if in_deg[nb] == 0:
                queue.append(nb)
    if len(order) < n:
        cycle = [rel_files[i] for i in range(n) if i not in set(order)]
        log.warning("Circular refs detected: %s — pushing with unresolved refs", cycle)
        order.extend(i for i in range(n) if i not in set(order))
    return [rel_files[i] for i in order]


def _create_wiki_node(space_id: str, parent_node_token: str, title: str) -> dict:
    resp = feishu_api("POST", f"/wiki/v2/spaces/{space_id}/nodes", {
        "obj_type": "docx", "node_type": "origin",
        "parent_node_token": parent_node_token, "title": title,
    })
    return resp["data"]["node"]


def _cli_docs_update(doc_id: str, markdown: str, mode: str = "overwrite") -> bool:
    import time as _t
    cmd = [LARK_CLI_CMD, "docs", "+update", "--doc", doc_id,
           "--mode", mode, "--markdown", markdown]
    r = _sp.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    if r.returncode != 0:
        log.error("docs +update 失败: %s", r.stderr or r.stdout)
        return False
    try:
        data = _json.loads(r.stdout).get("data", {})
        if data.get("status") == "running":
            log.info("后台任务 %s, 等待…", data["task_id"])
            for _ in range(30):
                _t.sleep(2)
                r2 = _sp.run(cmd, capture_output=True, text=True, timeout=120, check=False)
                if _json.loads(r2.stdout).get("data", {}).get("success"):
                    break
    except (_json.JSONDecodeError, KeyError):
        pass
    return True


def _cli_media_insert(doc_id: str, file_path: Path) -> bool:
    cmd = [LARK_CLI_CMD, "docs", "+media-insert", "--doc", doc_id,
           "--file", file_path.name, "--type", "image"]
    r = _sp.run(cmd, capture_output=True, text=True, timeout=120, check=False,
                cwd=str(file_path.parent))
    if r.returncode != 0:
        log.error("media-insert 失败 (%s): %s", file_path.name, r.stderr or r.stdout)
        return False
    log.info("图片已插入: %s", file_path.name)
    return True


def _collect_image_refs(md_text: str, md_dir: Path) -> list[tuple[str, Path]]:
    refs: list[tuple[str, Path]] = []
    for line in md_text.split("\n"):
        m = _IMAGE_LINE_RE.match(line.strip())
        if m:
            local = (md_dir / m.group(2)).resolve()
            if local.exists():
                refs.append((m.group(1), local))
            else:
                log.warning("图片不存在: %s", local)
    return refs


def push(md_path: str, target_url: str | None = None,
         parent_url: str | None = None, title: str | None = None,
         md_content: str | None = None) -> str:
    """Push local markdown to Feishu wiki (single file).

    If *md_content* is provided, it is used instead of reading the file
    (useful when local refs have been pre-resolved).
    """
    from feishu_wiki import parse_wiki_url, get_wiki_node, get_node_cached, get_doc_blocks

    path = Path(md_path)
    if not path.exists():
        raise FileNotFoundError(f"文件不存在: {md_path}")
    md_text = md_content if md_content is not None else path.read_text(encoding="utf-8")
    doc_title = title or path.stem

    if not target_url and not parent_url:
        m = _SOURCE_URL_RE.search(md_text[:500])
        if m:
            target_url = m.group(1)
            log.info("自动检测到源文档: %s", target_url)

    if target_url:
        nt = parse_wiki_url(target_url)
        obj_token = get_wiki_node(nt)["obj_token"]
    elif parent_url:
        pt = parse_wiki_url(parent_url)
        pnode = get_node_cached(pt)
        new_node = _create_wiki_node(pnode["space_id"], pt, doc_title)
        obj_token, nt = new_node["obj_token"], new_node["node_token"]
    else:
        raise ValueError("必须提供 --update 或 --parent，或文件中包含飞书原文链接")

    image_refs = _collect_image_refs(md_text, path.parent)
    md_for_push, big_tables = _preprocess_md(md_text)

    if md_for_push.strip():
        log.info("推送文本内容…")
        _cli_docs_update(obj_token, md_for_push, mode="overwrite")
    if big_tables:
        log.info("写入 %d 个嵌入式电子表格数据…", len(big_tables))
        _write_to_embedded_sheets(obj_token, big_tables, get_doc_blocks)
    for alt, img_path in image_refs:
        log.info("插入图片: %s (%s)", alt or img_path.name, img_path.name)
        _cli_media_insert(obj_token, img_path)

    wiki_url = f"https://my.feishu.cn/wiki/{nt}"
    log.info("%s: %s → %s (图片 %d)", "已更新" if target_url else "已创建",
             path.name, wiki_url, len(image_refs))
    return wiki_url


@dataclass
class _PushItem:
    rel_file: str
    tracked: bool
    nt: str = ""
    entry: NodeEntry | None = None


def push_space(space_name: str, sub_path: str = "", force: bool = False) -> None:
    """Batch push locally changed and untracked files, resolving local refs."""
    from feishu_wiki import collect_space_nodes, parse_wiki_url, get_wiki_node

    sp = get_space_paths(space_name)
    manifest = SyncManifest.load(sp.manifest)
    if not manifest.nodes:
        log.error("No manifest found for space '%s'. Run pull first.", space_name)
        return

    changed = manifest.find_locally_changed(sp.root)
    untracked = manifest.find_untracked(sp.root)
    if sub_path:
        changed = [(nt, e) for nt, e in changed if e.local_file.startswith(sub_path)]
        untracked = [f for f in untracked if f.startswith(sub_path)]

    if not changed and not untracked:
        print("No locally changed or new files to push.")
        return

    remote_nodes = collect_space_nodes(manifest.space_id)
    conflicts = manifest.find_local_conflicts(remote_nodes, sp.root)
    conflict_tokens = {nt for nt, _ in conflicts}

    stats = {"pushed": 0, "conflict": 0, "new": 0, "err": 0}
    items: list[_PushItem] = []
    for nt, entry in changed:
        if nt in conflict_tokens and not force:
            log.warning("CONFLICT: %s — local + remote both changed. "
                        "--force to overwrite remote, or pull first "
                        "(local changes auto-backed up as .local)", entry.title)
            stats["conflict"] += 1
            continue
        items.append(_PushItem(entry.local_file, True, nt, entry))
    for rel in untracked:
        items.append(_PushItem(rel, False))

    if not items:
        if stats["conflict"]:
            print(f"\nPush done: {stats['conflict']} conflicts (use --force)")
        return

    sorted_rels = _sort_by_ref_deps([it.rel_file for it in items], sp.root, manifest)
    item_map = {it.rel_file: it for it in items}
    items = [item_map[r] for r in sorted_rels]

    for item in items:
        local = sp.root / item.rel_file
        md_text = local.read_text(encoding="utf-8")
        resolved = _resolve_local_refs(md_text, local.parent, sp.root, manifest)
        try:
            if item.tracked:
                wiki_url = f"https://my.feishu.cn/wiki/{item.nt}"
                log.info("Pushing: %s → %s", item.rel_file, wiki_url)
                push(str(local), target_url=wiki_url, md_content=resolved)
                if _WIKI_URL_RE.search(resolved):
                    _patch_mention_refs(item.entry.obj_token, manifest)
                item.entry.pushed_at = now_iso()
                item.entry.local_md5 = file_md5(local)
                if item.nt in remote_nodes:
                    item.entry.obj_edit_time = remote_nodes[item.nt].get(
                        "obj_edit_time", item.entry.obj_edit_time)
                stats["pushed"] += 1
            else:
                _push_untracked(item.rel_file, local, md_text, resolved,
                                manifest, stats, parse_wiki_url, get_wiki_node)
        except Exception as exc:
            log.error("Failed to push %s: %s", item.rel_file, exc)
            stats["err"] += 1

    manifest.save()
    parts = [f"{stats['pushed']} updated", f"{stats['new']} new"]
    if stats["conflict"]:
        parts.append(f"{stats['conflict']} conflicts")
    if stats["err"]:
        parts.append(f"{stats['err']} errors")
    print(f"\nPush done: {', '.join(parts)}")


def _push_untracked(
    rel_file: str, local: Path, md_text: str, resolved: str,
    manifest: SyncManifest, stats: dict, parse_wiki_url, get_wiki_node,
) -> None:
    """Push a single untracked file (create new or update existing)."""
    source_match = _SOURCE_URL_RE.search(md_text[:500])
    parent_dir = str(Path(rel_file).parent)
    parent_nt = manifest.find_parent_token(parent_dir) if parent_dir != "." else None

    if source_match:
        log.info("Pushing untracked (has source URL): %s", rel_file)
        url = push(str(local), md_content=resolved)
        nt = parse_wiki_url(url)
    elif parent_nt:
        parent_url = f"https://my.feishu.cn/wiki/{parent_nt}"
        log.info("Creating new: %s (parent: %s)", rel_file, parent_nt)
        url = push(str(local), parent_url=parent_url, title=local.stem,
                    md_content=resolved)
        nt = parse_wiki_url(url)
    else:
        log.warning("Skipped (no source URL, no parent found): %s", rel_file)
        return

    node = get_wiki_node(nt)
    if _WIKI_URL_RE.search(resolved):
        _patch_mention_refs(node["obj_token"], manifest)
    _inject_source_header(local, node["title"], f"https://my.feishu.cn/wiki/{nt}")
    manifest.upsert_node(nt, NodeEntry(
        obj_token=node["obj_token"], title=node["title"],
        obj_type=node.get("obj_type", "docx"),
        parent_node_token=node.get("parent_node_token", ""),
        rel_path=parent_dir if parent_dir != "." else "",
        local_file=rel_file,
        obj_edit_time=node.get("obj_edit_time", ""),
        pushed_at=now_iso(), local_md5=file_md5(local),
        has_child=node.get("has_child", False),
    ))
    stats["new"] += 1


# ============================================================
# Markdown preprocessing
# ============================================================

def _preprocess_md(md_text: str) -> tuple[str, list[list[list[str]]]]:
    lines = md_text.split("\n")
    out: list[str] = []
    big_tables: list[list[list[str]]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("> ") and "飞书原文" in line:
            i += 1; continue
        if _IMAGE_LINE_RE.match(line.strip()):
            i += 1; continue
        if line.strip().startswith("<!-- FEISHU_IMAGE"):
            i += 1; continue
        if line.strip().startswith("|") and _is_single_col_table(lines, i):
            out.extend(["```", line.strip().strip("|").strip(), "```"])
            i += 2; continue
        if line.strip().startswith("|"):
            tbl, i = _consume_table(lines, i)
            data_rows = [l for l in tbl if not _TABLE_SEP_RE.match(l.strip())]
            if len(data_rows) > _BIG_TABLE_THRESHOLD:
                rows = _parse_table_rows(tbl)
                if rows:
                    big_tables.append(rows)
                    out.append("<sheet/>")
                    continue
            out.extend(tbl)
            continue
        out.append(line)
        i += 1
    return "\n".join(out), big_tables


def _consume_table(lines: list[str], start: int) -> tuple[list[str], int]:
    i = start
    tbl: list[str] = []
    while i < len(lines) and lines[i].strip().startswith("|"):
        tbl.append(lines[i])
        i += 1
    return tbl, i


def _is_single_col_table(lines: list[str], start: int) -> bool:
    if start + 1 >= len(lines):
        return False
    row, sep = lines[start].strip(), lines[start + 1].strip()
    if not (row.startswith("|") and row.endswith("|") and _TABLE_SEP_RE.match(sep)):
        return False
    return len([c for c in row.strip("|").split("|") if c.strip()]) == 1


def _parse_table_rows(tbl_lines: list[str]) -> list[list[str]]:
    rows = [[c.strip() for c in l.strip().strip("|").split("|")]
            for l in tbl_lines if not _TABLE_SEP_RE.match(l.strip())]
    if not rows:
        return []
    n_cols = max(len(r) for r in rows)
    for r in rows:
        r.extend([""] * (n_cols - len(r)))
    return rows


def _col_letter(n: int) -> str:
    result = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        result = chr(65 + r) + result
    return result


def _write_to_embedded_sheets(doc_id: str, big_tables: list[list[list[str]]],
                              get_blocks_fn) -> None:
    blocks = get_blocks_fn(doc_id)
    sheet_blocks = [b for b in blocks if b.get("block_type") == 30]
    if len(sheet_blocks) < len(big_tables):
        log.warning("嵌入式表格数(%d) < 大表格数(%d)", len(sheet_blocks), len(big_tables))
    for sb, rows in zip(sheet_blocks, big_tables):
        full_token = sb["sheet"]["token"]
        ss_token, sheet_id = full_token.rsplit("_", 1)
        n_cols = max(len(r) for r in rows)
        rng = f"{sheet_id}!A1:{_col_letter(n_cols)}{len(rows)}"
        r = _sp.run(
            [LARK_CLI_CMD, "sheets", "+write", "--spreadsheet-token", ss_token,
             "--sheet-id", sheet_id, "--range", rng,
             "--values", _json.dumps(rows, ensure_ascii=False)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        if r.returncode != 0:
            log.error("写入嵌入表格失败 (%s): %s", full_token, r.stderr or r.stdout)
        else:
            log.info("嵌入表格数据已写入: %d行 × %d列", len(rows), n_cols)
