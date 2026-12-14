"""Text, encoding, Arabic RTL PDF, Markdown, and magic-byte utilities."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Tuple

import pymupdf

_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_RE = re.compile(r"[A-Za-z0-9]")
_HASHTAG_RE = re.compile(r"(#[\w\u0600-\u06FF]+)")
_MOJIBAKE_MARKERS = ("Ã™", "Ã˜", "Ã¢", "Â\xad", "Ã—", "Ãš", "Ø", "Ù")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".avi"}
TEXT_EXTS = {".txt", ".text"}
MARKDOWN_EXTS = {".md", ".markdown"}
PDF_EXTS = {".pdf"}


def has_arabic(text: str) -> bool:
    """Return True if the string contains any Arabic script characters."""
    return bool(_ARABIC_RE.search(text or ""))


def fix_mojibake(text: str) -> str:
    """Repair UTF-8 text that was double- or triple-encoded as Latin-1/Windows-1252.

    Example from real unionprogrammers3 emails:
        'Ã™Â…Ã™Â†Ã˜Â´Ã™ÂˆÃ˜Â±Ã˜Â§Ã˜Âª LinkedIn' -> 'منشورات LinkedIn'
    """
    if not text:
        return ""
    current = text
    for _ in range(3):
        if has_arabic(current) and not any(m in current for m in ("Ã™", "Ã˜", "Ã¢")):
            break
        if not any(m in current for m in _MOJIBAKE_MARKERS):
            break
        decoded_any = False
        for enc in ("cp1252", "latin-1"):
            try:
                candidate = current.encode(enc).decode("utf-8")
                if candidate != current:
                    current = candidate
                    decoded_any = True
                    break
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        if not decoded_any:
            break
    return current


def detect_file_kind(filename: str, payload: bytes = b"", content_type: str = "") -> str:
    """Classify an attachment using magic bytes first, then filename extension, then MIME type.

    Many automated mailers (including devtlaks@gmail.com via Red Mail) send PNGs and PDFs
    with MIME type `application/octet-stream`, so magic bytes + extension are authoritative.
    """
    ext = Path(filename or "").suffix.lower()
    head = payload[:16] if payload else b""

    # 1. Magic bytes
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff") or head.startswith(
        (b"GIF87a", b"GIF89a")
    ) or (head.startswith(b"RIFF") and b"WEBP" in head):
        return "image"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "video"

    # 2. Extension
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in PDF_EXTS:
        return "pdf"
    if ext in MARKDOWN_EXTS:
        return "markdown"
    if ext in TEXT_EXTS:
        return "text"

    # 3. MIME type fallback
    ct = (content_type or "").lower()
    if ct.startswith("image/"):
        return "image"
    if ct.startswith("video/"):
        return "video"
    if ct == "application/pdf":
        return "pdf"
    if ct in {"text/markdown", "text/x-markdown"}:
        return "markdown"
    if ct == "text/plain":
        return "text"
    return "other"


def safe_filename(filename: str, fallback: str = "attachment") -> str:
    """Produce a filesystem-safe filename preserving extension."""
    cleaned = fix_mojibake(filename or "").strip()
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._")
    return cleaned or fallback


def _normalize_arabic_pdf_token(token: str) -> str:
    """Normalize Arabic Presentation Forms and stray PDF spacing artifacts."""
    t = unicodedata.normalize("NFKC", token)
    # Fix detached Arabic diacritics/tanween
    t = re.sub(r"\s+([ًٌٍَُِّْ])", r"\1", t)
    # Fix common PDF ligature artifacts like 'األ' -> 'الأ', 'اإل' -> 'الإ', 'اآل' -> 'الآ'
    t = t.replace("األ", "الأ").replace("اإل", "الإ").replace("اآل", "الآ")
    # Fix 'ال ' inside words like 'ال مثيل' stays fine, 'بال ' -> 'بلا' when followed by space
    t = re.sub(r"عىل(?=\s|$)", "على", t)
    t = re.sub(r"إىل(?=\s|$)", "إلى", t)
    return t


def _order_spans_for_line(spans: list[dict]) -> str:
    """Reconstruct logical reading order for a visual PDF line containing RTL Arabic and LTR runs."""
    raw_joined = " ".join(s["text"] for s in spans)
    if not has_arabic(raw_joined):
        spans_sorted = sorted(spans, key=lambda s: s["bbox"][0])
        return " ".join(_normalize_arabic_pdf_token(s["text"]).strip() for s in spans_sorted if s["text"].strip())

    # Sort spans visually right-to-left (largest x1 first)
    rtl_spans = sorted(spans, key=lambda s: -s["bbox"][2])

    # Group contiguous pure-LTR runs (e.g., "Post-Quantum Cryptography" or "AES-256-GCM")
    # and reverse only those runs so English phrases remain in LTR reading order!
    def _is_pure_ltr(txt: str) -> bool:
        stripped = txt.strip()
        if not stripped:
            return False
        return (not has_arabic(stripped)) and bool(_LATIN_RE.search(stripped))

    ordered_tokens: list[str] = []
    ltr_buffer: list[str] = []

    def _flush_ltr() -> None:
        if ltr_buffer:
            ordered_tokens.extend(reversed(ltr_buffer))
            ltr_buffer.clear()

    for span in rtl_spans:
        tok = _normalize_arabic_pdf_token(span["text"]).strip()
        if not tok:
            continue
        if _is_pure_ltr(tok):
            ltr_buffer.append(tok)
        else:
            _flush_ltr()
            ordered_tokens.append(tok)
    _flush_ltr()

    line = " ".join(ordered_tokens)
    # Clean spacing around punctuation & hashtags
    line = re.sub(r"\s+([،,:؛.!؟])", r"\1", line)
    # Fix trailing '#' on a word (e.g., 'الذكاء#' -> '#الذكاء')
    line = re.sub(r"([A-Za-z0-9_\u0600-\u06FF]+)#(?=\s|$)", r"#\1", line)
    # Collapse spaces around underscores inside hashtags (e.g., '# أمان _ سيبراني' -> '#أمان_سيبراني')
    line = re.sub(r"#\s+([\w\u0600-\u06FF])", r"#\1", line)
    line = re.sub(r"([\w\u0600-\u06FF])\s*_\s*([\w\u0600-\u06FF])", r"\1_\2", line)
    line = re.sub(r"##+", "#", line)
    line = re.sub(r"\s{2,}", " ", line).strip()
    return line


def inspect_pdf(payload: bytes) -> Tuple[str, int, int]:
    """Extract RTL-aware text from PDF bytes and return `(text, page_count, total_images)`."""
    if not payload:
        return "", 0, 0
    doc = pymupdf.open(stream=payload, filetype="pdf")
    try:
        page_count = len(doc)
        total_images = 0
        out_lines: list[str] = []

        for page in doc:
            total_images += len(page.get_images())
            data = page.get_text("dict")
            raw_lines: list[tuple[float, list[dict]]] = []
            for block in data.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                    if not spans:
                        continue
                    y0 = round(float(line["bbox"][1]), 1)
                    raw_lines.append((y0, spans))

            raw_lines.sort(key=lambda item: item[0])
            merged: list[list] = []
            for y0, spans in raw_lines:
                if merged and abs(merged[-1][0] - y0) <= 3.5:
                    merged[-1][1].extend(spans)
                else:
                    merged.append([y0, list(spans)])

            for _, spans in merged:
                reconstructed = _order_spans_for_line(spans)
                if reconstructed:
                    out_lines.append(reconstructed)
        return "\n".join(out_lines), page_count, total_images
    finally:
        doc.close()


def extract_pdf_text(payload: bytes) -> str:
    """Convenience wrapper returning only the extracted RTL-aware PDF text."""
    text, _, _ = inspect_pdf(payload)
    return text


def is_content_source_pdf(filename: str, payload: bytes, email_body_len: int) -> bool:
    """Decide whether a PDF attachment holds the post text itself vs being a LinkedIn slide/document attachment.

    Real-world distinction observed in Alqudimi's inbox:
    - `linkedin_posts.pdf`, `linkedin_posts_githydra.pdf`, `linkedin_post_1.pdf`:
      Text-heavy PDFs (0 images/page) accompanied by a short cover email (< 450 chars) -> CONTENT SOURCE.
    - `attachment.pdf` (devtlaks):
      7-page image carousel PDF (1 image per page, ~0 text) accompanied by full post body -> DOCUMENT ATTACHMENT.
    - `post-1-launch-attachment.pdf` (devtlaks):
      1-page summary sheet accompanied by a full HTML post body (> 1000 chars) -> DOCUMENT ATTACHMENT.
    """
    low = (filename or "").lower()
    # Explicit document/attachment naming used by devtlaks
    if "attachment" in low or "carousel" in low or "slides" in low or "deck" in low:
        return False

    text, page_count, total_images = inspect_pdf(payload)
    text_len = len(text.strip())

    # Purely visual / image carousel PDF
    if page_count > 0 and total_images >= page_count and text_len < 250:
        return False

    # Explicit posts source naming
    if re.search(r"(linkedin_?posts?|all_?posts?|posts?_\d+)\.pdf$", low):
        return text_len >= 120

    # Fallback heuristic: short cover note email + text-rich PDF with no slide images
    if email_body_len < 450 and text_len >= 200 and total_images == 0:
        return True

    return False


def clean_markdown_for_linkedin(text: str) -> str:
    """Convert Markdown syntax into clean, readable LinkedIn-native plain text.

    LinkedIn does not render Markdown (`**bold**`, `[text](url)`, `*   item`), so leaving raw
    Markdown syntax looks broken in feeds.
    """
    if not text:
        return ""

    t = fix_mojibake(text).replace("\r\n", "\n").replace("\r", "\n")

    # Convert Markdown links [label](url) -> "label (url)" or just "url" if identical
    def _replace_link(match: re.Match) -> str:
        label = match.group(1).strip()
        url = match.group(2).strip()
        if label == url or not label:
            return url
        return f"{label}: {url}"

    t = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", _replace_link, t)

    # Convert fenced code blocks ```lang ... ``` into clean indented lines without backticks
    t = re.sub(r"```[a-zA-Z0-9_-]*\n(.*?)```", lambda m: m.group(1).strip(), t, flags=re.DOTALL)

    # Strip Markdown heading hashes at line start
    t = re.sub(r"(?m)^#{1,6}\s+", "", t)

    # Convert bold/italic wrappers (**text**, __text__) -> text
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"__(.+?)__", r"\1", t)

    # Convert inline code `cmd` -> cmd
    t = re.sub(r"`([^`\n]+)`", r"\1", t)

    # Convert Markdown bullet lists (*   item or -   item) -> "• item"
    t = re.sub(r"(?m)^\s*[\*\-]\s+", "• ", t)

    # Normalize excessive blank lines (max 2 consecutive newlines)
    t = re.sub(r"\n{3,}", "\n\n", t)

    # Trim trailing spaces on each line
    t = "\n".join(line.rstrip() for line in t.split("\n"))
    return t.strip()


def extract_hashtags(text: str) -> list[str]:
    """Extract unique hashtags preserving order."""
    seen: set[str] = set()
    tags: list[str] = []
    for tag in _HASHTAG_RE.findall(text or ""):
        low = tag.lower()
        if low not in seen:
            seen.add(low)
            tags.append(tag)
    return tags


def compute_content_hash(content: str) -> str:
    """Compute a stable SHA-256 fingerprint of normalized post text for deduplication."""
    normalized = unicodedata.normalize("NFKC", content or "").lower()
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
