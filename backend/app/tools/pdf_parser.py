from __future__ import annotations

import re
from typing import Any

import pymupdf

_PAGE_CHROME_RE = re.compile(
    r"^(?:page\s+\d+\s+of\s+\d+|-\s*\d+\s*-|\[?f\.?\s*no\.?\s*cbic[-/a-z0-9.]+\]?)$",
    re.IGNORECASE,
)


def _rect_contains_center(box: tuple[float, float, float, float], table_box: tuple[float, float, float, float]) -> bool:
    cx = (box[0] + box[2]) * 0.5
    cy = (box[1] + box[3]) * 0.5
    return table_box[0] <= cx <= table_box[2] and table_box[1] <= cy <= table_box[3]


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


class PDFParser:
    """Extracts text, structured tables, and metadata from official GST notifications, circulars, and orders in PDF."""

    @staticmethod
    def parse_pdf_bytes(pdf_bytes: bytes) -> dict[str, Any]:
        if not pdf_bytes:
            return {
                "title": "",
                "text": "",
                "clean_text": "",
                "page_count": 0,
                "pages": [],
                "tables": [],
                "table_count": 0,
                "metadata": {},
            }

        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        meta = doc.metadata or {}
        title = meta.get("title") or ""

        pages: list[dict[str, Any]] = []
        full_text_chunks: list[str] = []
        clean_page_chunks: list[str] = []
        all_tables: list[list[list[str]]] = []

        for page_idx in range(len(doc)):
            page = doc[page_idx]
            page_text = page.get_text("text") or ""
            cleaned_page = re.sub(r"[ \t]+", " ", page_text).strip()

            page_tables: list[list[list[str]]] = []
            table_bboxes: list[tuple[float, float, float, float]] = []
            try:
                finder = page.find_tables()
                for tbl in getattr(finder, "tables", []) or []:
                    raw_rows = tbl.extract() or []
                    norm_rows: list[list[str]] = []
                    for row in raw_rows:
                        cells = [_clean_cell(c) for c in (row or [])]
                        if any(cells):
                            norm_rows.append(cells)
                    if norm_rows:
                        page_tables.append(norm_rows)
                        all_tables.append(norm_rows)
                        if getattr(tbl, "bbox", None):
                            table_bboxes.append(tuple(tbl.bbox))
            except Exception:
                # Gracefully continue with raw text if table geometry fails on malformed PDFs
                pass

            # Build body text excluding detected table bounding boxes and recurring page chrome
            if table_bboxes:
                kept_lines: list[str] = []
                for block in page.get_text("blocks") or []:
                    if len(block) < 5 or not isinstance(block[4], str):
                        continue
                    bbox = (float(block[0]), float(block[1]), float(block[2]), float(block[3]))
                    if any(_rect_contains_center(bbox, tb) for tb in table_bboxes):
                        continue
                    for ln in block[4].splitlines():
                        s = re.sub(r"[ \t]+", " ", ln).strip()
                        if s and not _PAGE_CHROME_RE.match(s):
                            kept_lines.append(s)
                body_only = "\n".join(kept_lines).strip()
            else:
                kept_lines = [
                    ln.strip()
                    for ln in cleaned_page.splitlines()
                    if ln.strip() and not _PAGE_CHROME_RE.match(ln.strip())
                ]
                body_only = "\n".join(kept_lines).strip()

            pages.append({
                "page_number": page_idx + 1,
                "text": cleaned_page,
                "body_text": body_only,
                "tables": page_tables,
            })
            full_text_chunks.append(f"\n--- [Page {page_idx + 1}] ---\n{cleaned_page}")
            if body_only:
                clean_page_chunks.append(body_only)

        full_text = "\n".join(full_text_chunks).strip()
        # Rejoin soft-hyphenated line wraps across page boundaries for clean chunking
        clean_text = re.sub(r"-\n(?=[a-z])", "", "\n".join(clean_page_chunks)).strip()

        return {
            "title": title,
            "page_count": len(doc),
            "text": full_text,
            "clean_text": clean_text or full_text,
            "pages": pages,
            "tables": all_tables,
            "table_count": len(all_tables),
            "metadata": {
                "author": meta.get("author", ""),
                "creation_date": meta.get("creationDate", ""),
                "producer": meta.get("producer", ""),
            },
        }
