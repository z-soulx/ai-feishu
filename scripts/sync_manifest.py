"""
Sync manifest for incremental pull/push.

Maintains a per-space JSON file that tracks the mapping between
Feishu wiki nodes and local files, enabling:
  - Incremental pull: only re-fetch documents whose remote edit_time changed
  - Incremental push: only upload files whose local content changed
  - Reverse index: bidirectional node_token ⟷ local_file lookup
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)


@dataclass
class NodeEntry:
    obj_token: str
    title: str
    obj_type: str = "docx"
    parent_node_token: str = ""
    rel_path: str = ""
    local_file: str = ""
    obj_edit_time: str = ""
    pulled_at: str = ""
    pushed_at: str = ""
    local_md5: str = ""
    has_child: bool = False


@dataclass
class DiffResult:
    new: dict[str, dict] = field(default_factory=dict)
    changed: dict[str, dict] = field(default_factory=dict)
    unchanged: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


class SyncManifest:
    def __init__(self, manifest_path: Path) -> None:
        self.path = manifest_path
        self.space_id: str = ""
        self.space_name: str = ""
        self.last_full_sync: str = ""
        self.nodes: dict[str, NodeEntry] = {}

    @classmethod
    def load(cls, manifest_path: Path) -> SyncManifest:
        m = cls(manifest_path)
        if manifest_path.exists():
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
            m.space_id = raw.get("space_id", "")
            m.space_name = raw.get("space_name", "")
            m.last_full_sync = raw.get("last_full_sync", "")
            for nt, data in raw.get("nodes", {}).items():
                m.nodes[nt] = NodeEntry(**{
                    k: v for k, v in data.items()
                    if k in NodeEntry.__dataclass_fields__
                })
        return m

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "space_id": self.space_id,
            "space_name": self.space_name,
            "last_full_sync": self.last_full_sync,
            "nodes": {nt: asdict(entry) for nt, entry in self.nodes.items()},
        }
        self.path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log.info("Manifest saved: %d nodes → %s", len(self.nodes), self.path)

    def upsert_node(self, node_token: str, entry: NodeEntry) -> None:
        self.nodes[node_token] = entry

    def get_by_local_file(self, local_file: str) -> tuple[str, NodeEntry] | None:
        """Reverse index: find node by local file path."""
        for nt, entry in self.nodes.items():
            if entry.local_file == local_file:
                return nt, entry
        return None

    def diff(self, remote_nodes: dict[str, dict],
             scope_tokens: set[str] | None = None) -> DiffResult:
        """Compare remote nodes against stored state.

        *remote_nodes*: ``{node_token: {api_node_dict}}``
        *scope_tokens*: if given, only check deletion for these node_tokens
            (used for tree-scoped pulls to avoid false "deleted" reports
            for nodes outside the subtree).
        """
        result = DiffResult()
        for nt, rnode in remote_nodes.items():
            if nt not in self.nodes:
                result.new[nt] = rnode
            elif rnode.get("obj_edit_time", "") != self.nodes[nt].obj_edit_time:
                result.changed[nt] = rnode
            else:
                result.unchanged.append(nt)

        check_set = scope_tokens if scope_tokens is not None else set(self.nodes)
        remote_set = set(remote_nodes)
        for nt in check_set:
            if nt in self.nodes and nt not in remote_set:
                result.deleted.append(nt)

        return result

    def find_locally_changed(self, space_root: Path) -> list[tuple[str, NodeEntry]]:
        """Find nodes whose local file was modified since last sync."""
        changed: list[tuple[str, NodeEntry]] = []
        for nt, entry in self.nodes.items():
            if not entry.local_file:
                continue
            local = space_root / entry.local_file
            if not local.exists():
                continue
            current_md5 = file_md5(local)
            if current_md5 != entry.local_md5:
                changed.append((nt, entry))
        return changed

    def find_local_conflicts(
        self, remote_nodes: dict[str, dict], space_root: Path,
    ) -> list[tuple[str, NodeEntry]]:
        """Find nodes that changed both locally and remotely."""
        conflicts: list[tuple[str, NodeEntry]] = []
        for nt, entry in self.nodes.items():
            if nt not in remote_nodes:
                continue
            remote_edit = remote_nodes[nt].get("obj_edit_time", "")
            if remote_edit == entry.obj_edit_time:
                continue
            if not entry.local_file:
                continue
            local = space_root / entry.local_file
            if not local.exists():
                continue
            if file_md5(local) != entry.local_md5:
                conflicts.append((nt, entry))
        return conflicts

    def find_untracked(self, space_root: Path) -> list[str]:
        """Find local .md files not tracked in the manifest.

        Returns relative paths (str) from *space_root*.
        """
        tracked = {e.local_file for e in self.nodes.values() if e.local_file}
        untracked: list[str] = []
        for md_file in space_root.rglob("*.md"):
            if "_meta" in md_file.parts or "_assets" in md_file.parts:
                continue
            rel = str(md_file.relative_to(space_root))
            if rel not in tracked:
                untracked.append(rel)
        return sorted(untracked)

    def find_parent_token(self, local_dir: str) -> str | None:
        """Find the node_token of the parent directory node.

        Convention: a Feishu node ``Foo`` creates both ``Foo.md``
        (document) and ``Foo/`` (directory for children). So the parent
        of ``Foo/bar.md`` is the node whose ``local_file`` == ``Foo.md``.

        Falls back to matching by title when ``local_file`` doesn't
        match exactly (e.g. after re-mapping or manual file moves).
        """
        if not local_dir or local_dir == ".":
            return None
        clean = local_dir.rstrip("/")

        parent_file = clean + ".md"
        for nt, entry in self.nodes.items():
            if entry.local_file == parent_file:
                return nt

        from feishu_converter import safe_filename
        dir_basename = Path(clean).name
        dir_parent_prefix = clean + "/"
        for nt, entry in self.nodes.items():
            if safe_filename(entry.title) == dir_basename:
                if entry.local_file.startswith(dir_parent_prefix) or entry.local_file == parent_file:
                    return nt
        return None


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
