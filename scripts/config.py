"""
Shared configuration for the Feishu Notes Tool.

All paths, URLs, and common settings live here so individual scripts
stay free of hardcoded values.
"""

import logging
import os
from pathlib import Path

# ============================================================
# Directory layout
# ============================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent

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
# Conversion defaults
# ============================================================
DEFAULT_EXCLUDE_TITLES: set[str] = {"Company wiki"}

# ============================================================
# Logging
# ============================================================
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: int = logging.INFO) -> None:
    """Configure root logger with a consistent format."""
    logging.basicConfig(format=LOG_FORMAT, datefmt=LOG_DATE_FORMAT, level=level)


def ensure_dirs() -> None:
    """Create standard project directories if they don't exist."""
    for d in (DATA_DIR, INPUT_DIR, OUTPUT_DIR, BLOCKS_CACHE_DIR, IMAGES_DIR, ATTACHMENTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
