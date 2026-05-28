#!/usr/bin/env python3
"""
Feishu Block-to-Markdown converter.

Converts Feishu document block structures (as returned by the lark-cli
``docs +fetch`` command) into clean Markdown text.

This is a stateless, class-based refactor of the original
``feishu_wiki_exporter.py``.  Each ``FeishuConverter`` instance
carries its own inspection state so multiple conversions can run
concurrently without interference.
"""

from __future__ import annotations

import os
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import logging

from config import (
    WIKI_BASE_URL as _DEFAULT_WIKI_BASE_URL,
    IMAGES_DIR as _DEFAULT_IMAGES_DIR,
    ATTACHMENTS_DIR as _DEFAULT_ATTACHMENTS_DIR,
)

log = logging.getLogger(__name__)

# ============================================================
# Constants
# ============================================================
BLOCK_TYPES: dict[int, str] = {
    1: "page", 2: "text",
    3: "heading1", 4: "heading2", 5: "heading3",
    6: "heading4", 7: "heading5", 8: "heading6",
    9: "heading7", 10: "heading8", 11: "heading9",
    12: "bullet_list", 13: "ordered_list", 14: "code",
    15: "quote", 16: "todo", 17: "divider",
    18: "image", 19: "table", 20: "table_cell",
    22: "quote_container", 23: "task", 24: "toggle_list",
    25: "embed", 27: "image", 28: "file", 29: "view",
    30: "grid", 31: "table", 32: "table_cell",
    33: "callout", 34: "chat_card", 35: "diagram",
    37: "link_preview", 38: "mention_doc", 39: "undefined",
    40: "bitable", 41: "add_ons", 43: "whiteboard",
    999: "unknown",
}

CODE_LANGUAGES: dict[int, str] = {
    1: "plaintext", 2: "abap", 3: "ada", 4: "apache", 5: "apex",
    6: "assembly", 7: "bash", 8: "csharp", 9: "cpp", 10: "c",
    11: "cobol", 12: "css", 13: "coffeescript", 14: "d", 15: "dart",
    16: "delphi", 17: "django", 18: "dockerfile", 19: "erlang", 20: "fortran",
    22: "go", 23: "groovy", 24: "html", 25: "htmlbars", 26: "http",
    27: "haskell", 28: "json", 29: "java", 30: "javascript", 31: "julia",
    32: "kotlin", 33: "latex", 34: "lisp", 36: "lua", 37: "matlab",
    38: "makefile", 39: "markdown", 40: "nginx", 41: "objectivec", 43: "php",
    44: "perl", 46: "powershell", 47: "prolog", 48: "protobuf", 49: "python",
    50: "r", 52: "ruby", 53: "rust", 54: "sas", 55: "scss",
    56: "sql", 57: "scala", 58: "scheme", 60: "shell", 61: "swift",
    62: "thrift", 63: "typescript", 64: "vbscript", 65: "vb", 66: "xml",
    67: "yaml", 68: "cmake", 69: "diff", 70: "gherkin", 71: "graphql",
}

IMAGE_KEYWORD_HINTS: dict[str, str] = {
    "报警": "报警相关截图/监控面板",
    "日志": "日志查询截图",
    "流程": "业务流程图/架构图",
    "架构": "系统架构图",
    "配置": "配置截图",
    "监控": "监控面板截图",
    "数据": "数据图表/查询结果",
    "SQL": "SQL查询结果截图",
    "代码": "代码截图",
    "接口": "接口文档/调用截图",
    "订单": "订单相关截图",
    "问题": "问题排查截图",
    "异常": "异常信息截图",
    "错误": "错误信息截图",
}


# ============================================================
# Data structures
# ============================================================
@dataclass
class InspectionItem:
    """An item that needs manual review after conversion."""
    severity: str          # ERROR / WARNING / INFO
    item_type: str         # image, file, whiteboard, bitable, unknown_block, …
    description: str
    doc_title: str
    doc_path: str
    wiki_url: str
    block_id: str = ""
    media_id: str = ""


@dataclass
class ImageRef:
    """A reference to a Feishu image that needs to be downloaded."""
    media_id: str
    local_path: str      # absolute path where the image should be saved
    rel_path: str        # path used in the Markdown (relative to the .md file)
    description: str
    width: int = 0
    height: int = 0
    block_id: str = ""


@dataclass
class AttachmentRef:
    """A reference to a Feishu file attachment that needs to be downloaded."""
    file_token: str
    file_name: str
    local_path: str      # absolute path where the file should be saved
    rel_path: str        # path used in the Markdown (relative to the .md file)
    block_id: str = ""


@dataclass
class ConversionResult:
    """Return value of a single document conversion."""
    markdown: str
    items: list[InspectionItem]
    stats: dict[str, int]
    images: list[ImageRef] = field(default_factory=list)
    attachments: list[AttachmentRef] = field(default_factory=list)


# ============================================================
# Converter
# ============================================================
class FeishuConverter:
    """Stateful-per-run converter: Feishu blocks -> Markdown.

    Create a new instance (or call ``reset()``) before each conversion
    batch to get a clean inspection slate.
    """

    def __init__(
        self,
        wiki_base_url: str | None = None,
        resolve_sheets: bool = True,
        images_dir: str | None = None,
        attachments_dir: str | None = None,
    ) -> None:
        self.wiki_base_url = wiki_base_url or _DEFAULT_WIKI_BASE_URL
        self.resolve_sheets = resolve_sheets
        self.images_dir = str(images_dir or _DEFAULT_IMAGES_DIR)
        self.attachments_dir = str(attachments_dir or _DEFAULT_ATTACHMENTS_DIR)
        self.reset()

    # -- state management --------------------------------------------------

    def reset(self) -> None:
        self._items: list[InspectionItem] = []
        self._images: list[ImageRef] = []
        self._attachments: list[AttachmentRef] = []
        self._stats: dict[str, int] = {
            "total_images": 0,
            "total_files": 0,
            "total_whiteboards": 0,
        }

    @property
    def items(self) -> list[InspectionItem]:
        return list(self._items)

    @property
    def images(self) -> list[ImageRef]:
        return list(self._images)

    @property
    def attachments(self) -> list[AttachmentRef]:
        return list(self._attachments)

    @property
    def stats(self) -> dict[str, int]:
        return dict(self._stats)

    # -- public entry point ------------------------------------------------

    def convert(
        self,
        blocks_data: dict | list,
        doc_title: str,
        doc_path: str = "",
        wiki_url: str = "",
    ) -> ConversionResult:
        """Convert a full Feishu document to Markdown.

        ``wiki_url`` **must** use the ``node_token`` (not ``obj_token``).
        """
        self.reset()

        if not blocks_data:
            md = f"# {doc_title}\n\n*文档内容为空*\n"
            return ConversionResult(md, [], self.stats)

        blocks = self._normalise_blocks(blocks_data)
        block_map: dict[str, dict] = {}
        for b in blocks:
            if isinstance(b, dict):
                bid = b.get("block_id", "")
                if bid:
                    block_map[bid] = b

        root = next(
            (b for b in blocks if isinstance(b, dict) and b.get("block_type") == 1),
            None,
        )

        md_parts: list[str] = []
        if root:
            for cid in root.get("children", []):
                child = block_map.get(cid)
                if child:
                    self._fill_children(child, block_map)
                    md = self._block_to_md(child, 0, doc_title, doc_path, wiki_url)
                    if md:
                        md_parts.append(md)
        else:
            for b in blocks:
                if isinstance(b, dict) and b.get("block_type", 0) != 1:
                    self._fill_children(b, block_map)
                    md = self._block_to_md(b, 0, doc_title, doc_path, wiki_url)
                    if md:
                        md_parts.append(md)

        content = "\n".join(md_parts)
        header = f"# {doc_title}\n\n"
        if wiki_url:
            header += f"> 飞书原文: [{doc_title}]({wiki_url})\n\n"

        return ConversionResult(header + content, self.items, self.stats, self.images, self.attachments)

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _normalise_blocks(data: Any) -> list[dict]:
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            if "blocks" in data:
                return data["blocks"]
            if "children" in data:
                return data["children"]
            return [data]
        return []

    @staticmethod
    def _fill_children(block: dict, block_map: dict[str, dict]) -> None:
        children_ids = block.get("children", [])
        if not children_ids:
            return
        children_blocks = []
        for cid in children_ids:
            child = block_map.get(cid)
            if child:
                FeishuConverter._fill_children(child, block_map)
                children_blocks.append(child)
        block["children_blocks"] = children_blocks

    # -- record inspection items ------------------------------------------

    def _add_item(
        self,
        severity: str,
        item_type: str,
        description: str,
        doc_title: str,
        doc_path: str,
        wiki_url: str,
        block_id: str = "",
        media_id: str = "",
    ) -> None:
        self._items.append(InspectionItem(
            severity=severity,
            item_type=item_type,
            description=description,
            doc_title=doc_title,
            doc_path=doc_path,
            wiki_url=wiki_url,
            block_id=block_id,
            media_id=media_id,
        ))

    # -- text element extraction ------------------------------------------

    def _extract_text(self, elements: list, doc_title: str, doc_path: str) -> str:
        if not elements:
            return ""
        parts: list[str] = []
        for elem in elements:
            if not isinstance(elem, dict):
                continue

            if "text_run" in elem:
                tr = elem["text_run"]
                content = tr.get("content", "")
                style = tr.get("text_element_style", {})

                if style.get("link"):
                    link_url = style["link"].get("url", "")
                    try:
                        link_url = urllib.parse.unquote(link_url)
                    except Exception:
                        pass
                    parts.append(f"[{content}]({link_url})")
                    continue

                fmt = content
                if style.get("bold"):
                    fmt = f"**{fmt}**"
                if style.get("italic"):
                    fmt = f"*{fmt}*"
                if style.get("strikethrough"):
                    fmt = f"~~{fmt}~~"
                if style.get("underline"):
                    fmt = f"<u>{fmt}</u>"
                if style.get("inline_code"):
                    fmt = f"`{fmt}`"
                parts.append(fmt)

            elif "mention_doc" in elem:
                m = elem["mention_doc"]
                title = m.get("title", "文档")
                obj_type = m.get("obj_type", 22)
                token = m.get("token", "")
                if obj_type == 16:
                    url = f"{self.wiki_base_url}/{token}"
                else:
                    url = f"https://my.feishu.cn/docx/{token}"
                parts.append(f"[{title}]({url})")

            elif "mention_user" in elem:
                uid = elem["mention_user"].get("user_id", "unknown")
                parts.append(f"@{uid}")

            elif "equation" in elem:
                parts.append(f"$${elem['equation'].get('content', '')}$$")

            elif "file" in elem:
                fi = elem["file"]
                ft = fi.get("file_token", "")
                fn = fi.get("file_name", "未知文件")
                self._add_item("WARNING", "inline_file", f"内嵌文件: {fn}",
                               doc_title, doc_path, "", media_id=ft)
                self._stats["total_files"] += 1
                parts.append(f"<!-- FEISHU_FILE: '{fn}' (token: {ft}) -->")

            else:
                parts.append(f"<!-- FEISHU_UNKNOWN_ELEMENT: {list(elem.keys())} -->")

        return "".join(parts)

    # -- block -> markdown ------------------------------------------------

    def _block_to_md(
        self, block: dict, indent: int,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        bt = block.get("block_type", 999)
        bid = block.get("block_id", "")
        prefix = "  " * indent

        # text
        if bt == 2:
            text = self._extract_text(
                block.get("text", {}).get("elements", []), doc_title, doc_path)
            return f"{text}\n" if text.strip() else ""

        # headings 1-9
        if 3 <= bt <= 11:
            level = bt - 2
            hd = block.get(f"heading{level}", block.get("heading", {}))
            if not hd:
                for k in block:
                    if k.startswith("heading"):
                        hd = block[k]
                        break
            text = self._extract_text(hd.get("elements", []), doc_title, doc_path)
            return f"{'#' * level} {text}\n"

        # bullet list
        if bt == 12:
            ld = block.get("bullet", block.get("bullet_list", {}))
            text = self._extract_text(ld.get("elements", []), doc_title, doc_path)
            kids = self._render_children(block, indent + 1, doc_title, doc_path, wiki_url)
            return f"{prefix}- {text}\n{kids}"

        # ordered list
        if bt == 13:
            ld = block.get("ordered", block.get("ordered_list", {}))
            text = self._extract_text(ld.get("elements", []), doc_title, doc_path)
            kids = self._render_children(block, indent + 1, doc_title, doc_path, wiki_url)
            return f"{prefix}1. {text}\n{kids}"

        # code
        if bt == 14:
            cd = block.get("code", {})
            text = self._extract_text(cd.get("elements", []), doc_title, doc_path)
            lang = CODE_LANGUAGES.get(cd.get("language", 1), "plaintext")
            return f"```{lang}\n{text}\n```\n"

        # quote
        if bt == 15:
            text = self._extract_text(
                block.get("quote", {}).get("elements", []), doc_title, doc_path)
            return "\n".join(f"> {l}" for l in text.split("\n")) + "\n"

        # todo
        if bt == 16:
            td = block.get("todo", {})
            text = self._extract_text(td.get("elements", []), doc_title, doc_path)
            cb = "[x]" if td.get("style", {}).get("done") else "[ ]"
            return f"- {cb} {text}\n"

        # divider / todo (API sometimes uses 17 for todo)
        if bt == 17:
            if "todo" in block:
                td = block["todo"]
                text = self._extract_text(td.get("elements", []), doc_title, doc_path)
                cb = "[x]" if td.get("style", {}).get("done") else "[ ]"
                return f"- {cb} {text}\n"
            return "---\n"

        # image
        if bt in (18, 27):
            return self._handle_image(block, bid, doc_title, doc_path, wiki_url)

        # table (grid)
        if bt in (19, 31):
            td = block.get("table", {})
            rows = td.get("property", {}).get("row_size", 0)
            cols = td.get("property", {}).get("column_size", 0)
            meta = f"<!-- feishu:grid rows={rows} cols={cols} -->\n"
            return meta + self._convert_table(block, doc_title, doc_path, wiki_url)

        # table cell (old API) — handled inside table
        if bt == 20:
            return ""

        # table cell / iframe (new API block_type=32)
        if bt == 32:
            if "table_cell" in block:
                return ""
            url = block.get("iframe", block.get("embed", {})).get("url", "")
            return f"[嵌入内容]({url})\n" if url else ""

        # quote container / divider (22) / chat_card (34)
        if bt in (22, 34):
            if "divider" in block and not block.get("children") and not block.get("children_blocks"):
                return "---\n"
            md = ""
            for child in block.get("children_blocks", []):
                child_md = self._block_to_md(child, 0, doc_title, doc_path, wiki_url)
                md += "\n".join(f"> {l}" for l in child_md.split("\n") if l) + "\n"
            return md

        # toggle / grid (24)
        if bt == 24:
            if "grid" in block:
                return self._render_children_flat(block, indent, doc_title, doc_path, wiki_url)
            td = block.get("toggle_list", block.get("heading_toggle", {}))
            text = self._extract_text(td.get("elements", []), doc_title, doc_path)
            kids = ""
            for child in block.get("children_blocks", []):
                kids += "  " + self._block_to_md(child, indent + 1, doc_title, doc_path, wiki_url)
            return f"<!-- feishu:toggle -->\n<details>\n<summary>{text}</summary>\n\n{kids}\n</details>\n"

        # grid column / embed (25)
        if bt == 25:
            if "grid_column" in block:
                return self._render_children_flat(block, indent, doc_title, doc_path, wiki_url)
            url = block.get("iframe", block.get("embed", {})).get("url", "")
            if url:
                return f"[嵌入内容]({url})\n"
            self._add_item("WARNING", "embed", "嵌入内容/iframe",
                           doc_title, doc_path, wiki_url, block_id=bid)
            return "<!-- FEISHU_EMBED -->\n"

        # grid layout (30) — may also be an embedded sheet
        if bt == 30:
            if "sheet" in block:
                return self._handle_sheet(block, bid, doc_title, doc_path, wiki_url)
            return self._render_children_flat(block, indent, doc_title, doc_path, wiki_url)

        # file (23 with file key, or 28)
        if (bt == 23 and "file" in block) or bt == 28:
            return self._handle_file(block, bid, doc_title, doc_path, wiki_url)

        # callout / view (33)
        if bt == 33:
            if "view" in block:
                return self._render_children_flat(block, 0, doc_title, doc_path, wiki_url)
            callout = block.get("callout", {})
            emoji = callout.get("emoji_id", "")
            bg_color = callout.get("background_color", "")
            kids = self._render_children_flat(block, 0, doc_title, doc_path, wiki_url)
            meta = f"<!-- feishu:callout icon={emoji} color={bg_color} -->\n"
            return f"{meta}> {emoji} {kids}\n"

        # link preview (37)
        if bt == 37:
            url = block.get("link_preview", {}).get("url", "")
            return f"[链接预览]({url})\n" if url else ""

        # bitable (40)
        if bt == 40:
            token = block.get("bitable", {}).get("token", "")
            self._add_item("WARNING", "bitable", f"多维表格 (token: {token})",
                           doc_title, doc_path, wiki_url, block_id=bid)
            return f"<!-- feishu:bitable token={token} DO_NOT_EDIT -->\n> ⚠️ [多维表格] 此内容仅在飞书中可用\n"

        # whiteboard (43)
        if bt == 43:
            bd = block.get("board", block.get("whiteboard", {}))
            token = bd.get("token", "")
            self._add_item("WARNING", "whiteboard", f"白板 (token: {token})",
                           doc_title, doc_path, wiki_url, block_id=bid)
            self._stats["total_whiteboards"] += 1
            return f"<!-- feishu:whiteboard token={token} DO_NOT_EDIT -->\n> ⚠️ [画板] 此内容仅在飞书中可用\n"

        # synced block (49)
        if bt == 49:
            return self._render_children_flat(block, 0, doc_title, doc_path, wiki_url)

        # unknown — try to salvage text
        for key in ("text", "heading", "paragraph"):
            if key in block:
                data = block[key]
                if isinstance(data, dict) and "elements" in data:
                    text = self._extract_text(data["elements"], doc_title, doc_path)
                    if text:
                        return f"{text}\n"

        type_name = BLOCK_TYPES.get(bt, "unknown")
        self._add_item("ERROR", f"unknown_block_type_{bt}",
                        f"未知块类型 {bt} ({type_name})",
                        doc_title, doc_path, wiki_url, block_id=bid)
        return f"<!-- FEISHU_UNKNOWN_BLOCK: type={bt} ({type_name}) id={bid} -->\n"

    # -- child rendering helpers ------------------------------------------

    def _render_children(
        self, block: dict, indent: int,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        if not block.get("children"):
            return ""
        md = ""
        for child in block.get("children_blocks", []):
            md += self._block_to_md(child, indent, doc_title, doc_path, wiki_url)
        return md

    def _render_children_flat(
        self, block: dict, indent: int,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        md = ""
        for child in block.get("children_blocks", []):
            md += self._block_to_md(child, indent, doc_title, doc_path, wiki_url)
        return md

    # -- image handling ---------------------------------------------------

    def _handle_image(
        self, block: dict, bid: str,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        img = block.get("image", {})
        media_id = img.get("token", "")
        w, h = img.get("width", 0), img.get("height", 0)
        desc = self._guess_image_desc(block, doc_title)

        self._add_item("INFO", "image", desc,
                        doc_title, doc_path, wiki_url,
                        block_id=bid, media_id=media_id)
        self._stats["total_images"] += 1

        abs_img_path = str(Path(self.images_dir) / f"{media_id}.png")

        if doc_path:
            try:
                rel = os.path.relpath(abs_img_path, str(Path(doc_path).parent))
            except ValueError:
                rel = abs_img_path
        else:
            rel = abs_img_path

        self._images.append(ImageRef(
            media_id=media_id,
            local_path=abs_img_path,
            rel_path=rel,
            description=desc,
            width=w,
            height=h,
            block_id=bid,
        ))

        size = f" ({w}x{h})" if w and h else ""
        return (
            f"<!-- FEISHU_IMAGE: {desc}{size} | media_id: {media_id} -->\n"
            f"![{desc}]({rel})\n"
        )

    @staticmethod
    def _guess_image_desc(block: dict, doc_title: str) -> str:
        img = block.get("image", {})
        for field in ("caption", "alt_text"):
            val = img.get(field, "")
            if val:
                return val
        for kw, hint in IMAGE_KEYWORD_HINTS.items():
            if kw in doc_title:
                return f"{hint} (来自: {doc_title})"
        return f"飞书文档图片 (来自: {doc_title})"

    # -- file handling ----------------------------------------------------

    def _handle_file(
        self, block: dict, bid: str,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        fd = block.get("file", {})
        ft = fd.get("token", "")
        fn = fd.get("name", "未知文件")
        self._add_item("WARNING", "file", f"文件: {fn}",
                        doc_title, doc_path, wiki_url,
                        block_id=bid, media_id=ft)
        self._stats["total_files"] += 1

        safe_fn = re.sub(r'[/\\:*?"<>|]', '-', fn)
        abs_file_path = str(Path(self.attachments_dir) / f"{ft}_{safe_fn}")

        if doc_path:
            try:
                rel = os.path.relpath(abs_file_path, str(Path(doc_path).parent))
            except ValueError:
                rel = abs_file_path
        else:
            rel = abs_file_path

        self._attachments.append(AttachmentRef(
            file_token=ft,
            file_name=fn,
            local_path=abs_file_path,
            rel_path=rel,
            block_id=bid,
        ))

        return (
            f"<!-- FEISHU_ATTACHMENT: '{fn}' (token: {ft}) -->\n"
            f"[{fn}]({rel})\n"
        )

    # -- sheet (embedded spreadsheet) handling -----------------------------

    def _handle_sheet(
        self, block: dict, bid: str,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        token = block["sheet"].get("token", "")
        meta = f"<!-- feishu:sheet token={token} -->\n"
        if not self.resolve_sheets:
            self._add_item("WARNING", "sheet", f"嵌入电子表格 (token: {token})",
                           doc_title, doc_path, wiki_url, block_id=bid)
            return f"{meta}<!-- 电子表格未解析 -->\n"

        try:
            from feishu_api import read_spreadsheet_as_markdown
            md = read_spreadsheet_as_markdown(token)
            self._add_item("INFO", "sheet", f"电子表格已解析 (token: {token})",
                           doc_title, doc_path, wiki_url, block_id=bid)
            return meta + md
        except Exception as exc:
            log.warning("Failed to resolve sheet %s: %s", token, exc)
            self._add_item("WARNING", "sheet",
                           f"电子表格读取失败 (token: {token}): {exc}",
                           doc_title, doc_path, wiki_url, block_id=bid)
            return f"{meta}<!-- 电子表格读取失败 -->\n"

    # -- table conversion -------------------------------------------------

    def _convert_table(
        self, block: dict,
        doc_title: str, doc_path: str, wiki_url: str,
    ) -> str:
        td = block.get("table", {})
        rows = td.get("property", {}).get("row_size", 0)
        cols = td.get("property", {}).get("column_size", 0)
        if rows == 0 or cols == 0:
            return "<!-- FEISHU_TABLE: 空表格 -->\n"

        cells = td.get("cells", [])
        children_blocks = block.get("children_blocks", [])
        matrix = [["" for _ in range(cols)] for _ in range(rows)]

        cb_map: dict[str, dict] = {}
        for cb in children_blocks:
            if isinstance(cb, dict):
                bid = cb.get("block_id", "")
                if bid:
                    cb_map[bid] = cb

        if cells:
            first = cells[0]
            if isinstance(first, str):
                idx = 0
                for i in range(rows):
                    for j in range(cols):
                        if idx < len(cells):
                            cb = cb_map.get(cells[idx])
                            if cb:
                                matrix[i][j] = self._cell_text(cb, doc_title, doc_path, wiki_url)
                            idx += 1
            elif isinstance(first, list):
                for i, row_cells in enumerate(cells):
                    if i >= rows:
                        break
                    for j, ci in enumerate(row_cells if isinstance(row_cells, list) else [row_cells]):
                        if j >= cols:
                            break
                        if isinstance(ci, dict):
                            matrix[i][j] = self._block_to_md(ci, 0, doc_title, doc_path, wiki_url).strip()
                        elif isinstance(ci, list):
                            matrix[i][j] = "".join(
                                self._block_to_md(c, 0, doc_title, doc_path, wiki_url).strip()
                                for c in ci if isinstance(c, dict)
                            )

        if all(c == "" for row in matrix for c in row) and children_blocks:
            idx = 0
            for i in range(rows):
                for j in range(cols):
                    if idx < len(children_blocks):
                        cb = children_blocks[idx]
                        if isinstance(cb, dict):
                            matrix[i][j] = self._cell_text(cb, doc_title, doc_path, wiki_url)
                        idx += 1

        for i in range(rows):
            for j in range(cols):
                matrix[i][j] = matrix[i][j].replace("|", "｜").replace("\n", " ")

        lines: list[str] = []
        if rows > 0:
            lines.append("| " + " | ".join(matrix[0]) + " |")
            lines.append("| " + " | ".join(["---"] * cols) + " |")
            for i in range(1, rows):
                lines.append("| " + " | ".join(matrix[i]) + " |")
        return "\n".join(lines) + "\n"

    def _cell_text(self, cell: dict, doc_title: str, doc_path: str, wiki_url: str) -> str:
        parts: list[str] = []
        for sb in cell.get("children_blocks", []):
            t = self._block_to_md(sb, 0, doc_title, doc_path, wiki_url).strip()
            if t:
                parts.append(t)
        if not parts:
            t = self._block_to_md(cell, 0, doc_title, doc_path, wiki_url).strip()
            if t:
                parts.append(t)
        return " ".join(parts)


# ============================================================
# Utility (kept module-level for backward compat)
# ============================================================
def safe_filename(name: str, max_length: int = 100) -> str:
    """Convert a document title into a filesystem-safe filename."""
    name = name.strip()
    name = re.sub(r'[/\\:*?"<>|]', "-", name)
    name = re.sub(r"\s+", " ", name)
    name = name.strip("-").strip()
    if len(name) > max_length:
        name = name[:max_length]
    return name or "untitled"
