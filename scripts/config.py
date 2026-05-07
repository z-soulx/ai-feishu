"""
Shared configuration for the Feishu Notes Tool.

All paths, URLs, and common settings live here so individual scripts
stay free of hardcoded values.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from enum import Enum
from pathlib import Path

# ============================================================
# Directory layout
# ============================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SPACES_DIR = PROJECT_ROOT / "spaces"

# Legacy flat paths (backward compatibility for old data)
DATA_DIR = PROJECT_ROOT / "data"
INPUT_DIR = PROJECT_ROOT / "input"
OUTPUT_DIR = PROJECT_ROOT / "output"
BLOCKS_CACHE_DIR = DATA_DIR / "blocks"
IMAGES_DIR = DATA_DIR / "images"
ATTACHMENTS_DIR = DATA_DIR / "attachments"

# ============================================================
# Feishu URLs & auth
# ============================================================
WIKI_BASE_URL = "https://my.feishu.cn/wiki"
FEISHU_OPEN_API = "https://open.feishu.cn/open-apis"
TOKEN_CACHE_PATH = Path.home() / "user_token_cache.json"

# ============================================================
# API backend
# ============================================================

class ApiBackend(str, Enum):
    MCP = "mcp"
    CLI = "cli"
    AUTO = "auto"


LARK_CLI_CMD = os.environ.get("LARK_CLI_CMD", "lark-cli")
API_BACKEND = ApiBackend(os.environ.get("API_BACKEND", "auto"))

_cli_available: bool | None = None


def is_cli_available() -> bool:
    """Check if lark-cli is installed and authenticated."""
    global _cli_available
    if _cli_available is not None:
        return _cli_available

    if shutil.which(LARK_CLI_CMD) is None:
        _cli_available = False
        return False

    try:
        r = subprocess.run(
            [LARK_CLI_CMD, "auth", "status"],
            capture_output=True, text=True, timeout=10,
        )
        _cli_available = r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        _cli_available = False
    return _cli_available


def resolve_backend() -> ApiBackend:
    """Resolve effective backend: auto selects CLI if available, else MCP."""
    if API_BACKEND != ApiBackend.AUTO:
        return API_BACKEND
    return ApiBackend.CLI if is_cli_available() else ApiBackend.MCP


# ============================================================
# Space-based directory helpers
# ============================================================

class SpacePaths:
    """Per-space directory layout mirroring the Feishu wiki hierarchy.

    Structure::

        spaces/<space_name>/
        ├── (笔记 & 子目录)        ← 最终结果，直接镜像飞书层级
        ├── _assets/               ← 图片、附件等资源
        │   ├── images/
        │   └── attachments/
        └── _meta/                 ← 工作区
            ├── draft/             ← 拉取的中间产物
            └── cache/             ← blocks JSON 缓存
    """

    def __init__(self, space_name: str) -> None:
        self.root = SPACES_DIR / space_name
        self.assets = self.root / "_assets"
        self.images = self.assets / "images"
        self.attachments = self.assets / "attachments"
        self.meta = self.root / "_meta"
        self.draft = self.meta / "draft"
        self.cache = self.meta / "cache"
        self.blocks = self.cache / "blocks"
        self.manifest = self.meta / "sync_manifest.json"

    def ensure(self) -> None:
        for d in (self.root, self.images, self.attachments, self.draft, self.blocks):
            d.mkdir(parents=True, exist_ok=True)


def get_space_paths(space_name: str) -> SpacePaths:
    """Get paths for a knowledge space; creates dirs on first use."""
    sp = SpacePaths(space_name)
    sp.ensure()
    return sp


# ============================================================
# Conversion defaults
# ============================================================
DEFAULT_EXCLUDE_TITLES: set[str] = {"Company wiki"}

# ============================================================
# Logging
# ============================================================
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(format=LOG_FORMAT, datefmt=LOG_DATE_FORMAT, level=level)


def ensure_dirs() -> None:
    """Create legacy flat directories (backward compatibility)."""
    for d in (DATA_DIR, INPUT_DIR, OUTPUT_DIR, BLOCKS_CACHE_DIR, IMAGES_DIR, ATTACHMENTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
