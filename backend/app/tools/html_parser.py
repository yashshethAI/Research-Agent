from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

# Try importing trafilatura for superior main-body extraction
try:
    import trafilatura

    _HAS_TRAFILATURA = True
except ImportError:
    _HAS_TRAFILATURA = False
    logger.info("trafilatura not installed; falling back to BeautifulSoup-only HTML parsing.")


class HTMLParser:
    """Extracts statutory and legal text from official government HTML web pages.

    Uses trafilatura for clean main-body extraction when available, retaining
    BeautifulSoup4 for tables and as a fallback.
    """

    @staticmethod
    def parse_html(html_content: str, base_url: str = "") -> dict[str, Any]:
        if not html_content:
            return {"title": "", "text": "", "tables": []}

        soup = BeautifulSoup(html_content, "html.parser")

        # 1. Extract title
        title = ""
        if soup.title and soup.title.string:
            title = soup.title.string.strip()

        # 2. Decompose non-content elements
        for element in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "iframe"]):
            element.decompose()

        # 3. Extract and format tables (always via BeautifulSoup)
        extracted_tables = []
        for table in soup.find_all("table"):
            table_rows = []
            for tr in table.find_all("tr"):
                cells = [c.get_text(strip=True) for c in tr.find_all(["th", "td"])]
                if cells:
                    table_rows.append(cells)
            if table_rows:
                extracted_tables.append(table_rows)

        # 4. Main-body text extraction: prefer trafilatura, fallback to BS4
        trafilatura_text = ""
        if _HAS_TRAFILATURA:
            try:
                extracted = trafilatura.extract(
                    html_content,
                    include_tables=True,
                    include_links=False,
                    include_comments=False,
                    favor_recall=True,
                    url=base_url or None,
                )
                if extracted and len(extracted.strip()) > 100:
                    trafilatura_text = extracted.strip()
            except Exception as e:
                logger.debug(f"trafilatura extraction failed for '{base_url}': {e}")

        if trafilatura_text:
            cleaned_text = re.sub(r"\n{3,}", "\n\n", trafilatura_text).strip()
        else:
            # Fallback: BS4 structure-preserving extraction
            body = soup.find("body") or soup
            text_lines = []
            for child in body.descendants:
                if isinstance(child, Tag):
                    if child.name in ["h1", "h2", "h3", "h4", "h5", "h6"]:
                        heading_text = child.get_text(strip=True)
                        if heading_text:
                            text_lines.append(f"\n\n### {heading_text}\n")
                    elif child.name in ["p", "li", "tr"]:
                        p_text = child.get_text(strip=True)
                        if p_text:
                            text_lines.append(p_text)

            raw_text = "\n".join(text_lines) if text_lines else body.get_text(separator="\n", strip=True)
            cleaned_text = re.sub(r"\n{3,}", "\n\n", raw_text).strip()

        return {
            "title": title,
            "text": cleaned_text,
            "table_count": len(extracted_tables),
            "tables": extracted_tables,
        }

    _SKIP_ASSET_EXTS = (
        ".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
        ".woff", ".woff2", ".ttf", ".eot", ".mp4", ".mp3", ".zip", ".rar",
    )

    @classmethod
    def extract_links(cls, html_content: str, base_url: str) -> list[dict[str, str]]:
        """Extracts normalized document/directory links from HTML before boilerplate decomposition."""
        if not html_content or not base_url:
            return []

        soup = BeautifulSoup(html_content, "html.parser")
        seen: set[str] = set()
        links: list[dict[str, str]] = []

        for tag in soup.find_all("a", href=True):
            raw_href = (tag.get("href") or "").strip()
            if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue

            resolved = urljoin(base_url, raw_href)
            clean_url, _ = urldefrag(resolved)
            parsed = urlparse(clean_url)
            if parsed.scheme not in ("http", "https"):
                continue

            path_l = (parsed.path or "").lower()
            if any(path_l.endswith(ext) for ext in cls._SKIP_ASSET_EXTS):
                continue

            if clean_url in seen:
                continue
            seen.add(clean_url)

            label = re.sub(r"\s+", " ", tag.get_text(" ", strip=True) or "").strip()
            links.append({"url": clean_url, "label": label[:200]})

        return links
