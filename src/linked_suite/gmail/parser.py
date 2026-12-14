"""Smart multi-format email parser for extracting LinkedIn posts, media, and first comments.

Engineered specifically from real-world analysis of emails from:
- `unionprogrammers3@gmail.com` (inline multi-post, `.txt`/`.md` bundles, single/per-post Arabic PDFs + PNGs)
- `devtlaks@gmail.com` (single-post plain text with manual instructions + first-comment link + PNG + carousel PDF,
  and multi-post RTL HTML card bundles with per-post banners + PDF attachments)
- Any future custom sender (generic single-post fallback with attachments & inline images).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup

from linked_suite.gmail.text_utils import (
    clean_markdown_for_linkedin,
    compute_content_hash,
    extract_hashtags,
    extract_pdf_text,
    fix_mojibake,
    is_content_source_pdf,
)
from linked_suite.models import AttachmentData, ExtractedPost, RawEmail

# Arabic ordinal words -> 1-based post index
_ARABIC_ORDINALS: dict[str, int] = {
    "الأول": 1,
    "الاول": 1,
    "األول": 1,
    "الأولى": 1,
    "الثاني": 2,
    "الثانية": 2,
    "الثالث": 3,
    "الثالثة": 3,
    "الرابع": 4,
    "الرابعة": 4,
    "الخامس": 5,
    "الخامسة": 5,
    "السادس": 6,
    "السابع": 7,
    "الثامن": 8,
    "التاسع": 9,
    "العاشر": 10,
}

# Separator line used by devtlaks single-post emails (e.g., "— — — — — —" or "--------")
_DEVTLAKS_SEPARATOR_RE = re.compile(
    r"(?m)^\s*(?:[—–\-_=•·]\s*){5,}\s*$"
)

# Multi-post header boundary regex covering all observed Arabic & English heading styles
# (including optional leading RTL PDF punctuation or wrapped RTL title fragments before `المنشور الثاني:`)
_POST_HEADER_RE = re.compile(
    r"(?im)^[ \t]*(?:[#*_📌🔧🚀✨💡📝\-—–!؟:،.]{0,6}\s*)"
    r"(?:"
    r"(?:منشور\s+(?:LinkedIn|لينكد\s*إن|لينكدإن)\s*(?:رقم\s*)?(?P<idx_ar_li>\d+))"
    r"|(?:(?P<idx_ar_li_pre>\d+)\s+منشور\s+(?:LinkedIn|لينكد\s*إن|لينكدإن))"
    r"|(?:(?P<rtl_pre>[^\n]{1,35}\s+)?المنشور\s+(?P<ord_ar>الأول|الاول|األول|الأولى|الثاني|الثانية|الثالث|الثالثة|الرابع|الرابعة|الخامس|الخامسة|السادس)(?=\s*[:\-—–]|$))"
    r"|(?:المنشور\s+(?P<ord_ar_nocolon>الأول|الاول|األول|الأولى|الثاني|الثانية|الثالث|الثالثة|الرابع|الرابعة|الخامس|الخامسة|السادس))"
    r"|(?:(?:المنشور|البوست)\s*(?:رقم\s*)?(?P<idx_ar>\d+))"
    r"|(?:Post\s*#?(?P<idx_en>\d+))"
    r")"
    r"(?P<rest>[^\n]*)$"
)

# Secondary Markdown H2 splitter for files like `all_posts.txt` using `## Title` per post
_MARKDOWN_H2_RE = re.compile(r"(?m)^##\s+(.+?)\s*$")

# Closing sign-off lines often appended by automated mailers
_SIGNOFF_RE = re.compile(
    r"(?im)\n+\s*(?:بالتوفيق[!؟.]?|تحياتي[،,]?|مع تحيات[،,]?|Best regards[,.]?|Regards[,.]?|Cheers[,.]?)"
    r"(?:\s*\n+\s*(?:Manus AI|Alqudimi|LinkedIn Bot|Team)[^\n]*)?\s*$"
)

# URL regex
_URL_RE = re.compile(r"https?://[^\s<>\"'()]+")

# Index extractor from filenames: post1_image.png, post_image_2.png, post-3-community-banner.png, githydra_post2.png
_FILENAME_INDEX_PATTERNS = (
    re.compile(r"(?:^|[_\-\s])post[_\-\s]?(\d+)(?:[_\-\s.]|$)", re.IGNORECASE),
    re.compile(r"(?:^|[_\-\s])(?:image|img|banner|slide|attachment|doc|pdf)[_\-\s]?(\d+)(?:[_\-\s.]|$)", re.IGNORECASE),
    re.compile(r"[_\-](\d+)\.[a-z0-9]+$", re.IGNORECASE),
)


def extract_index_from_filename(filename: str) -> Optional[int]:
    """Extract a 1-based post index from an attachment filename, if present."""
    name = Path(filename or "").name
    for pat in _FILENAME_INDEX_PATTERNS:
        m = pat.search(name)
        if m:
            try:
                val = int(m.group(1))
                if 1 <= val <= 50:
                    return val
            except ValueError:
                pass
    return None


def _html_to_clean_text(html: str) -> str:
    """Convert HTML into clean newline-preserving plain text."""
    if not html:
        return ""
    soup = BeautifulSoup(fix_mojibake(html), "lxml")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    text = soup.get_text("\n")
    lines = [line.strip() for line in text.splitlines()]
    joined = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", joined).strip()


def _strip_signoff(text: str) -> str:
    return _SIGNOFF_RE.sub("", text or "").strip()


def _extract_header_index(match: re.Match, fallback_idx: int) -> int:
    for grp in ("idx_ar_li", "idx_ar_li_pre", "idx_ar", "idx_en"):
        val = match.group(grp)
        if val:
            return int(val)
    ord_ar = match.group("ord_ar") or match.group("ord_ar_nocolon")
    if ord_ar and ord_ar in _ARABIC_ORDINALS:
        return _ARABIC_ORDINALS[ord_ar]
    return fallback_idx


def _extract_header_title(match: re.Match) -> str:
    rest = (match.group("rest") or "").strip()
    rest = re.sub(r"^[\s:\-—–*#_]+", "", rest)
    rest = re.sub(r"[\s\-—–*#_]+$", "", rest)
    return rest.strip()


def _split_multi_post_text(raw_text: str) -> list[tuple[int, str, str]]:
    """Split a multi-post text/markdown/PDF document into `(post_index, title, body)` tuples."""
    text = fix_mojibake(raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
    matches = list(_POST_HEADER_RE.finditer(text))
    if matches:
        results: list[tuple[int, str, str]] = []
        for i, m in enumerate(matches):
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            idx = _extract_header_index(m, i + 1)
            title = _extract_header_title(m)
            chunk = text[start:end].strip()
            # Trim horizontal divider lines (---) at start/end of chunk
            chunk = re.sub(r"^(?:[\-—–_*]{3,}\s*\n+)+", "", chunk)
            chunk = re.sub(r"(?:\n+[\-—–_*]{3,}\s*)+$", "", chunk)
            chunk = _strip_signoff(chunk)
            cleaned = clean_markdown_for_linkedin(chunk)
            if cleaned:
                results.append((idx, title, cleaned))
        return results

    # Fallback: split on Markdown `## Title` headings when >= 2 substantial sections exist
    h2_matches = list(_MARKDOWN_H2_RE.finditer(text))
    if len(h2_matches) >= 2:
        results = []
        for i, m in enumerate(h2_matches, start=1):
            start = m.end()
            end = h2_matches[i].start() if i < len(h2_matches) else len(text)
            title = m.group(1).strip()
            chunk = _strip_signoff(text[start:end].strip())
            cleaned = clean_markdown_for_linkedin(chunk)
            if len(cleaned) >= 80:
                results.append((i, title, cleaned))
        if len(results) >= 2:
            return results

    return []


def _match_media_to_posts(
    posts: list[ExtractedPost],
    media_attachments: list[AttachmentData],
    doc_attachments: list[AttachmentData],
) -> None:
    """Pair image/video media and LinkedIn document PDFs to each extracted post by index or position."""
    if not posts:
        return

    # Single post -> attach all media and first document PDF
    if len(posts) == 1:
        posts[0].media_paths = [a.saved_path for a in media_attachments if a.saved_path]
        if doc_attachments:
            saved_docs = [a.saved_path for a in doc_attachments if a.saved_path]
            if saved_docs:
                posts[0].document_path = saved_docs[0]
        return

    # Multi-post -> match by explicit filename index first
    post_by_index: dict[int, ExtractedPost] = {p.post_index: p for p in posts}

    unassigned_media: list[AttachmentData] = []
    for att in media_attachments:
        if not att.saved_path:
            continue
        idx = extract_index_from_filename(att.filename)
        if idx is not None and idx in post_by_index:
            post_by_index[idx].media_paths.append(att.saved_path)
        else:
            unassigned_media.append(att)

    # Positional fallback for remaining images without index
    if unassigned_media:
        posts_without_media = [p for p in posts if not p.media_paths]
        target_posts = posts_without_media if posts_without_media else posts
        for i, att in enumerate(unassigned_media):
            if att.saved_path:
                target_posts[i % len(target_posts)].media_paths.append(att.saved_path)

    # Match document PDFs by index or position
    unassigned_docs: list[AttachmentData] = []
    for att in doc_attachments:
        if not att.saved_path:
            continue
        idx = extract_index_from_filename(att.filename)
        if idx is not None and idx in post_by_index and not post_by_index[idx].document_path:
            post_by_index[idx].document_path = att.saved_path
        else:
            unassigned_docs.append(att)

    if unassigned_docs:
        posts_without_doc = [p for p in posts if not p.document_path]
        for p, att in zip(posts_without_doc, unassigned_docs):
            if att.saved_path:
                p.document_path = att.saved_path


class EmailPostParser:
    """Intelligent multi-strategy email parser producing ready-to-schedule LinkedIn posts."""

    def parse(self, email: RawEmail) -> tuple[str, list[ExtractedPost]]:
        """Parse `RawEmail` into `(detected_pattern, list[ExtractedPost])`."""
        subject = fix_mojibake(email.subject or "").strip()
        text_body = fix_mojibake(email.text or "").replace("\r\n", "\n").strip()
        html_body = fix_mojibake(email.html or "").strip()
        effective_body_len = max(len(text_body), len(_html_to_clean_text(html_body)))

        # Separate attachments by kind
        media_atts = [a for a in email.attachments if a.kind in {"image", "video"}]
        text_atts = [a for a in email.attachments if a.kind in {"text", "markdown"}]
        pdf_atts = [a for a in email.attachments if a.kind == "pdf"]

        content_pdfs: list[AttachmentData] = []
        document_pdfs: list[AttachmentData] = []
        for pdf in pdf_atts:
            if pdf.payload and is_content_source_pdf(pdf.filename, pdf.payload, effective_body_len):
                content_pdfs.append(pdf)
            else:
                document_pdfs.append(pdf)

        # --- Strategy 1: devtlaks single-post plain text with instruction header & separator ---
        if text_body:
            posts = self._try_parse_devtlaks_single_text(text_body, subject)
            if posts:
                _match_media_to_posts(posts, media_atts, document_pdfs)
                return "devtlaks_single_text", posts

        # --- Strategy 2: devtlaks multi-post HTML card bundle ---
        if html_body:
            posts = self._try_parse_devtlaks_html_cards(html_body)
            if posts:
                _match_media_to_posts(posts, media_atts, document_pdfs)
                return "devtlaks_html_cards", posts

        # --- Strategy 3: Attached .txt or .md posts bundle (unionprogrammers3 all_posts.txt / linkedin_posts.md) ---
        if text_atts:
            posts = self._try_parse_text_attachments(text_atts, subject)
            if posts:
                _match_media_to_posts(posts, media_atts, document_pdfs)
                return "attached_text_or_markdown", posts

        # --- Strategy 4: Multiple per-post PDFs (e.g., linkedin_post_1.pdf, linkedin_post_2.pdf, linkedin_post_3.pdf) ---
        if len(content_pdfs) >= 2:
            posts = self._try_parse_per_post_pdfs(content_pdfs)
            if posts:
                _match_media_to_posts(posts, media_atts, document_pdfs)
                return "attached_per_post_pdfs", posts

        # --- Strategy 5: Single multi-post content PDF (e.g., linkedin_posts.pdf) ---
        if len(content_pdfs) == 1:
            posts = self._try_parse_bundle_pdf(content_pdfs[0], subject)
            if posts:
                _match_media_to_posts(posts, media_atts, document_pdfs)
                return "attached_bundle_pdf", posts

        # --- Strategy 6: Inline multi-post text/HTML (unionprogrammers3 inline 3-post emails) ---
        inline_source = text_body if (len(text_body) >= 300 or not html_body) else _html_to_clean_text(html_body)
        if inline_source:
            split_items = _split_multi_post_text(inline_source)
            if len(split_items) >= 2:
                posts = [
                    self._build_post(idx, title or subject, content, source_pattern="inline_multi_post")
                    for idx, title, content in split_items
                ]
                _match_media_to_posts(posts, media_atts, document_pdfs)
                return "inline_multi_post", posts

        # --- Strategy 7: Generic single-post fallback (any sender) ---
        fallback_content = clean_markdown_for_linkedin(_strip_signoff(inline_source))
        if fallback_content:
            post = self._build_post(1, subject, fallback_content, source_pattern="generic_single_post")
            posts = [post]
            _match_media_to_posts(posts, media_atts, document_pdfs)
            return "generic_single_post", posts

        return "empty", []

    def _build_post(
        self,
        post_index: int,
        title: str,
        content: str,
        first_comment: str = "",
        source_pattern: str = "generic",
    ) -> ExtractedPost:
        cleaned = content.strip()
        return ExtractedPost(
            post_index=post_index,
            title=title.strip(),
            content=cleaned,
            first_comment=first_comment.strip(),
            hashtags=extract_hashtags(cleaned),
            content_hash=compute_content_hash(cleaned),
            source_pattern=source_pattern,
        )

    def _try_parse_devtlaks_single_text(self, text_body: str, subject: str) -> list[ExtractedPost]:
        """Parse devtlaks single-post email with manual publishing instructions above a divider line."""
        m = _DEVTLAKS_SEPARATOR_RE.search(text_body)
        if not m:
            return []

        header = text_body[: m.start()].strip()
        body = text_body[m.end() :].strip()

        # Confirm header actually contains publishing instructions rather than being a normal post with ---
        instruction_markers = (
            "إرشادات النشر",
            "انشر نص المنشور",
            "أول تعليق",
            "Add document",
            "ارفق المرفق",
            "manual publish",
        )
        if not any(marker.lower() in header.lower() for marker in instruction_markers):
            return []

        if len(body) < 40:
            return []

        # Extract first comment URL from header if mentioned
        first_comment = ""
        url_match = _URL_RE.search(header)
        if url_match:
            url = url_match.group(0).rstrip(".,;)")
            first_comment = url

        # Clean subject prefix like "[LinkedIn جاهز للنشر — أخبار التقنية] Title"
        title = re.sub(r"^\[[^\]]+\]\s*", "", subject).strip() or subject

        return [
            self._build_post(
                post_index=1,
                title=title,
                content=body,
                first_comment=first_comment,
                source_pattern="devtlaks_single_text",
            )
        ]

    def _try_parse_devtlaks_html_cards(self, html_body: str) -> list[ExtractedPost]:
        """Parse devtlaks multi-post RTL HTML card bundles (e.g., مشروع تسعيرة)."""
        soup = BeautifulSoup(html_body, "lxml")
        cards: list[ExtractedPost] = []

        # Cards have <h2> headings like "📌 المنشور 1 — ..." and a sibling <div style="white-space:pre-wrap">
        for card_div in soup.find_all("div"):
            pre_div = card_div.find("div", style=lambda s: bool(s and "pre-wrap" in s.lower()), recursive=False)
            h2 = card_div.find(["h2", "h3"], recursive=False)
            if not pre_div or not h2:
                continue

            heading_text = h2.get_text(" ", strip=True)
            # Determine post index from heading
            idx_match = re.search(r"(\d+)", heading_text)
            post_index = int(idx_match.group(1)) if idx_match else len(cards) + 1

            # Extract newline-preserving post body
            for br in pre_div.find_all("br"):
                br.replace_with("\n")
            post_content = pre_div.get_text().strip()
            post_content = re.sub(r"\n{3,}", "\n\n", post_content)
            if len(post_content) < 30:
                continue

            # Extract first comment block if present
            first_comment = ""
            for child_div in card_div.find_all("div", recursive=False):
                if child_div is pre_div:
                    continue
                for br in child_div.find_all("br"):
                    br.replace_with("\n")
                comment_raw = child_div.get_text().strip()
                if "أول تعليق" in comment_raw or "first comment" in comment_raw.lower():
                    # Remove the label prefix line "أول تعليق (أضفه فورًا بعد النشر):"
                    cleaned_comment = re.sub(
                        r"^.*?(?:أول تعليق[^\n:]*:|first comment[^\n:]*:)\s*",
                        "",
                        comment_raw,
                        flags=re.IGNORECASE,
                    ).strip()
                    first_comment = re.sub(r"\n{3,}", "\n\n", cleaned_comment)
                    break

            cards.append(
                self._build_post(
                    post_index=post_index,
                    title=heading_text,
                    content=post_content,
                    first_comment=first_comment,
                    source_pattern="devtlaks_html_cards",
                )
            )

        return cards

    def _try_parse_text_attachments(
        self, text_atts: list[AttachmentData], subject: str
    ) -> list[ExtractedPost]:
        """Parse attached `.txt` or `.md` files containing one or more posts."""
        all_posts: list[ExtractedPost] = []
        for att in sorted(text_atts, key=lambda a: (extract_index_from_filename(a.filename) or 999, a.filename)):
            if not att.payload:
                continue
            decoded = fix_mojibake(att.payload.decode("utf-8", errors="replace"))
            split_items = _split_multi_post_text(decoded)
            if split_items:
                for idx, title, content in split_items:
                    all_posts.append(
                        self._build_post(
                            post_index=idx,
                            title=title or subject,
                            content=content,
                            source_pattern="attached_text_or_markdown",
                        )
                    )
            else:
                cleaned = clean_markdown_for_linkedin(_strip_signoff(decoded))
                if len(cleaned) >= 40:
                    idx = extract_index_from_filename(att.filename) or (len(all_posts) + 1)
                    all_posts.append(
                        self._build_post(
                            post_index=idx,
                            title=subject,
                            content=cleaned,
                            source_pattern="attached_text_or_markdown",
                        )
                    )
        return all_posts

    def _try_parse_per_post_pdfs(self, content_pdfs: list[AttachmentData]) -> list[ExtractedPost]:
        """Parse individual per-post text PDFs (e.g., linkedin_post_1.pdf, linkedin_post_2.pdf)."""
        posts: list[ExtractedPost] = []
        sorted_pdfs = sorted(
            content_pdfs, key=lambda a: (extract_index_from_filename(a.filename) or 999, a.filename)
        )
        for fallback_i, att in enumerate(sorted_pdfs, start=1):
            raw_text = extract_pdf_text(att.payload)
            if not raw_text.strip():
                continue
            idx = extract_index_from_filename(att.filename) or fallback_i
            split_items = _split_multi_post_text(raw_text)
            if split_items:
                _, title, content = split_items[0]
            else:
                lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
                title = lines[0] if lines else att.filename
                content = "\n".join(lines[1:]).strip() if len(lines) > 1 else raw_text.strip()
            if content:
                posts.append(
                    self._build_post(
                        post_index=idx,
                        title=title,
                        content=clean_markdown_for_linkedin(content),
                        source_pattern="attached_per_post_pdfs",
                    )
                )
        return posts

    def _try_parse_bundle_pdf(self, pdf_att: AttachmentData, subject: str) -> list[ExtractedPost]:
        """Parse a single multi-post text-source PDF (e.g., linkedin_posts.pdf)."""
        raw_text = extract_pdf_text(pdf_att.payload)
        if not raw_text.strip():
            return []

        split_items = _split_multi_post_text(raw_text)
        if split_items:
            return [
                self._build_post(
                    post_index=idx,
                    title=title or subject,
                    content=content,
                    source_pattern="attached_bundle_pdf",
                )
                for idx, title, content in split_items
            ]

        cleaned = clean_markdown_for_linkedin(raw_text)
        if len(cleaned) >= 40:
            return [
                self._build_post(
                    post_index=1,
                    title=subject,
                    content=cleaned,
                    source_pattern="attached_bundle_pdf",
                )
            ]
        return []
