"""Comprehensive unit tests covering all 6 real email formats + fallback + RTL PDF + mojibake."""

from __future__ import annotations

import pymupdf

from linked_suite.gmail.parser import EmailPostParser, extract_index_from_filename
from linked_suite.gmail.text_utils import (
    clean_markdown_for_linkedin,
    detect_file_kind,
    fix_mojibake,
)
from linked_suite.models import AttachmentData, RawEmail


def _make_text_pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line, fontsize=11)
        y += 18
    data = doc.tobytes()
    doc.close()
    return data


def test_fix_mojibake_repairs_double_encoded_arabic():
    broken = "Ã™Â…Ã™Â†Ã˜Â´Ã™ÂˆÃ˜Â±Ã˜Â§Ã˜Âª LinkedIn Ã˜Â§Ã™Â„Ã™ÂŠÃ™ÂˆÃ™Â…Ã™ÂŠÃ˜Â©"
    fixed = fix_mojibake(broken)
    assert "منشورات" in fixed
    assert "اليومية" in fixed
    # Valid Arabic stays intact
    assert fix_mojibake("مرحبا بك في لينكدإن") == "مرحبا بك في لينكدإن"


def test_detect_file_kind_magic_bytes_overrides_octet_stream():
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    pdf_bytes = b"%PDF-1.7\n..."
    assert detect_file_kind("image.png", png_bytes, "application/octet-stream") == "image"
    assert detect_file_kind("attachment.pdf", pdf_bytes, "application/octet-stream") == "pdf"
    assert detect_file_kind("no_ext", png_bytes, "application/octet-stream") == "image"
    assert detect_file_kind("all_posts.txt", b"hello", "text/plain") == "text"
    assert detect_file_kind("linkedin_posts.md", b"# hi", "text/markdown") == "markdown"


def test_extract_index_from_filename_patterns():
    assert extract_index_from_filename("post_image_1.png") == 1
    assert extract_index_from_filename("post2_image.png") == 2
    assert extract_index_from_filename("githydra_post3.png") == 3
    assert extract_index_from_filename("post-1-launch-banner.png") == 1
    assert extract_index_from_filename("post-2-architecture-attachment.pdf") == 2
    assert extract_index_from_filename("linkedin_post_3.pdf") == 3
    assert extract_index_from_filename("image.png") is None


def test_clean_markdown_for_linkedin():
    md = "## عنوان\n**ميزة مهمة:**\n*   نقطة أولى\n*   [GitHub](https://github.com/Alqudimi)\n"
    cleaned = clean_markdown_for_linkedin(md)
    assert "**" not in cleaned
    assert "##" not in cleaned
    assert "• نقطة أولى" in cleaned
    assert "GitHub: https://github.com/Alqudimi" in cleaned


def test_pattern1_devtlaks_single_text_with_first_comment_and_media():
    text = (
        "إرشادات النشر اليدوي: ارفق المرفقين مع الرسالة — image.png كصورة المنشور، وattachment.pdf كمستند عبر خيار Add document في لينكدإن.\n"
        "انشر نص المنشور أدناه كما هو (انسخه من السطر الفاصل)، ووضع رابط المستودع في أول تعليق بعد النشر: https://github.com/Alqudimi/OmniCoreDB\n\n"
        "— — — — — — — — — — — — — — — —\n\n"
        "واجهة واحدة لكل قواعد بياناتك.\n\n"
        "الرابط في أول تعليق.\n\n"
        "#OpenSource #FastAPI #قواعد_البيانات"
    )
    email = RawEmail(
        uid="4657",
        sender="devtlaks@gmail.com",
        subject="[LinkedIn جاهز للنشر — ترويج GitHub] OmniCoreDB من الداخل",
        text=text,
        attachments=[
            AttachmentData(
                filename="image.png",
                content_type="application/octet-stream",
                kind="image",
                saved_path="/tmp/image.png",
                payload=b"\x89PNG\r\n\x1a\n",
            ),
            AttachmentData(
                filename="attachment.pdf",
                content_type="application/octet-stream",
                kind="pdf",
                saved_path="/tmp/attachment.pdf",
                payload=b"%PDF-1.7\n",
            ),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "devtlaks_single_text"
    assert len(posts) == 1
    p = posts[0]
    assert "إرشادات النشر اليدوي" not in p.content
    assert "واجهة واحدة لكل قواعد بياناتك" in p.content
    assert p.first_comment == "https://github.com/Alqudimi/OmniCoreDB"
    assert p.media_paths == ["/tmp/image.png"]
    assert p.document_path == "/tmp/attachment.pdf"
    assert "#OpenSource" in p.hashtags
    assert "#قواعد_البيانات" in p.hashtags


def test_pattern2_devtlaks_html_cards_bundle():
    html = """<!DOCTYPE html><html dir="rtl"><body>
    <p>حزمة منشورات جاهزة</p>
    <div style="border:2px solid #0b6e4f;">
      <h2>📌 المنشور 1 — منشور الإطلاق</h2>
      <div style="white-space:pre-wrap;">كم سعر الدولار اليوم؟<br><br>أطلقت منصة تسعيرة مفتوحة المصدر.<br>#اليمن #OpenSource</div>
      <div style="background:#eef3f9;"><b>أول تعليق (أضفه فورًا بعد النشر):</b><br>https://github.com/Alqudimi/taseerah</div>
    </div>
    <div style="border:2px solid #1a5fb4;">
      <h2>🔧 المنشور 2 — المنشور التقني</h2>
      <div style="white-space:pre-wrap;">معمارية نظيفة من أربع طبقات مع 37 اختبار وحدة.<br>#CleanArchitecture</div>
      <div style="background:#eef3f9;"><b>أول تعليق (أضفه فورًا بعد النشر):</b><br>راجع ARCHITECTURE.md</div>
    </div>
    </body></html>"""

    email = RawEmail(
        uid="4660",
        sender="devtlaks@gmail.com",
        subject="منشورات لينكدإن الجاهزة — مشروع تسعيرة",
        html=html,
        attachments=[
            AttachmentData(filename="post-1-launch-banner.png", kind="image", saved_path="/tmp/p1.png"),
            AttachmentData(filename="post-1-launch-attachment.pdf", kind="pdf", saved_path="/tmp/p1.pdf"),
            AttachmentData(filename="post-2-architecture-banner.png", kind="image", saved_path="/tmp/p2.png"),
            AttachmentData(filename="post-2-architecture-attachment.pdf", kind="pdf", saved_path="/tmp/p2.pdf"),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "devtlaks_html_cards"
    assert len(posts) == 2
    assert posts[0].post_index == 1
    assert posts[0].media_paths == ["/tmp/p1.png"]
    assert posts[0].document_path == "/tmp/p1.pdf"
    assert "https://github.com/Alqudimi/taseerah" in posts[0].first_comment
    assert posts[1].post_index == 2
    assert posts[1].media_paths == ["/tmp/p2.png"]
    assert posts[1].document_path == "/tmp/p2.pdf"


def test_pattern3_attached_markdown_bundle_unionprogrammers3():
    md_bytes = (
        "# منشورات LinkedIn لمشروع GitHydra\n\n"
        "## المنشور الأول: تقديم GitHydra\n\n"
        "هل سئمت من تعقيدات Git؟ إليك **GitHydra**!\n#GitHydra #Python\n\n"
        "## المنشور الثاني: ميزات متقدمة\n\n"
        "*   **منطقة تجهيز تفاعلية:** سهلة وسريعة.\n#GitWorkflow\n\n"
        "## المنشور الثالث: ابدأ اليوم\n\n"
        "ثبت الأداة الآن بـ `pip install githydra`.\n#OpenSource\n"
    ).encode("utf-8")

    email = RawEmail(
        uid="3550",
        sender="unionprogrammers3@gmail.com",
        subject="LinkedIn Posts for GitHydra Project",
        text="Hello Abdulaziz,\nAttached are the three LinkedIn posts.",
        attachments=[
            AttachmentData(filename="linkedin_posts.md", kind="markdown", payload=md_bytes, saved_path="/tmp/posts.md"),
            AttachmentData(filename="post1_image.png", kind="image", saved_path="/tmp/img1.png"),
            AttachmentData(filename="post2_image.png", kind="image", saved_path="/tmp/img2.png"),
            AttachmentData(filename="post3_image.png", kind="image", saved_path="/tmp/img3.png"),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "attached_text_or_markdown"
    assert len(posts) == 3
    assert posts[0].media_paths == ["/tmp/img1.png"]
    assert posts[1].media_paths == ["/tmp/img2.png"]
    assert posts[2].media_paths == ["/tmp/img3.png"]
    assert "**" not in posts[0].content
    assert "• منطقة تجهيز تفاعلية:" in posts[1].content


def test_pattern4_per_post_pdfs():
    p1_pdf = _make_text_pdf_bytes(["Post 1: Intro to Streamlit", "Build interactive computer vision apps in minutes with Python and OpenCV. " * 3, "#Python #OpenCV"])
    p2_pdf = _make_text_pdf_bytes(["Post 2: Pipelines", "Combine multiple filters and see live visual results instantaneously. " * 3, "#ComputerVision"])

    email = RawEmail(
        uid="3486",
        sender="unionprogrammers3@gmail.com",
        subject="محتوى LinkedIn اليومي",
        text="إليك المنشورات في ملفات PDF المرفقة.",
        attachments=[
            AttachmentData(filename="linkedin_post_1.pdf", kind="pdf", payload=p1_pdf, saved_path="/tmp/p1.pdf"),
            AttachmentData(filename="linkedin_post_2.pdf", kind="pdf", payload=p2_pdf, saved_path="/tmp/p2.pdf"),
            AttachmentData(filename="post_image_1.png", kind="image", saved_path="/tmp/i1.png"),
            AttachmentData(filename="post_image_2.png", kind="image", saved_path="/tmp/i2.png"),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "attached_per_post_pdfs"
    assert len(posts) == 2
    assert posts[0].media_paths == ["/tmp/i1.png"]
    assert posts[0].document_path is None  # content-source PDF must NOT be uploaded as LinkedIn document!
    assert posts[1].media_paths == ["/tmp/i2.png"]


def test_pattern5_bundle_pdf():
    bundle_pdf = _make_text_pdf_bytes(
        [
            "LinkedIn Posts for ZyraCrypt",
            "Post 1: Modern Cryptography",
            "ZyraCrypt brings AES-256-GCM and post-quantum security to Python developers everywhere. " * 2,
            "#ZyraCrypt #Security",
            "Post 2: Key Management",
            "Threshold signatures and HSM integration make key management resilient and auditable. " * 2,
            "#Cryptography #Python",
        ]
    )
    email = RawEmail(
        uid="3587",
        sender="unionprogrammers3@gmail.com",
        subject="ZyraCrypt Posts",
        text="Attached is the PDF with posts.",
        attachments=[
            AttachmentData(filename="linkedin_posts.pdf", kind="pdf", payload=bundle_pdf, saved_path="/tmp/bundle.pdf"),
            AttachmentData(filename="post1_image.png", kind="image", saved_path="/tmp/z1.png"),
            AttachmentData(filename="post2_image.png", kind="image", saved_path="/tmp/z2.png"),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "attached_bundle_pdf"
    assert len(posts) == 2
    assert posts[0].media_paths == ["/tmp/z1.png"]
    assert posts[1].media_paths == ["/tmp/z2.png"]
    assert posts[0].document_path is None


def test_pattern6_inline_multi_post():
    body = (
        "Hello,\nHere are the 3 LinkedIn posts:\n\n"
        "--- Post 1 ---\n\n"
        "Discover LungVisionAI for pneumonia detection using deep learning.\n#AI #Healthcare\n\n"
        "--- Post 2 ---\n\n"
        "Clean web UI built for clinicians with modular CNN pipelines.\n#DeepLearning\n\n"
        "--- Post 3 ---\n\n"
        "Open-source on GitHub under MIT license. Star and contribute today!\n#OpenSource\n\n"
        "Best regards,\nManus AI"
    )
    email = RawEmail(
        uid="3579",
        sender="unionprogrammers3@gmail.com",
        subject="LinkedIn Posts for LungVisionAI Project",
        text=body,
        attachments=[
            AttachmentData(filename="post1_image.png", kind="image", saved_path="/tmp/l1.png"),
            AttachmentData(filename="post2_image.png", kind="image", saved_path="/tmp/l2.png"),
            AttachmentData(filename="post3_image.png", kind="image", saved_path="/tmp/l3.png"),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "inline_multi_post"
    assert len(posts) == 3
    assert "Manus AI" not in posts[2].content
    assert [p.media_paths for p in posts] == [["/tmp/l1.png"], ["/tmp/l2.png"], ["/tmp/l3.png"]]


def test_h2_headings_without_post_keyword_and_leading_rtl_punctuation():
    txt_bytes = (
        "## اكتشف MLTools: ثورتك في عالم تعلم الآلة!\n\n"
        "مكتبة بايثون احترافية لتبسيط دورة حياة تعلم الآلة بالكامل مع دعم كامل للنمذجة والتقييم السريع.\n#MLTools\n"
        "## وداعاً لمشاكل البيانات مع MLTools!\n\n"
        "معالجة مسبقة ذكية وتلقائية لجميع أنواع الميزات والبيانات المفقودة وتحسين الذاكرة بسهولة.\n#DataScience\n"
        "## بناء نماذج قوية بسهولة!\n\n"
        "جربها اليوم وشاركنا ملاحظاتك ومساهماتك على GitHub لبناء أداة أقوى للجميع.\n#Python\n"
    ).encode("utf-8")
    email = RawEmail(
        uid="3597",
        sender="unionprogrammers3@gmail.com",
        subject="MLTools",
        text="المحتوى مرفق في ملف نصي.",
        attachments=[
            AttachmentData(filename="all_posts.txt", kind="text", payload=txt_bytes, saved_path="/tmp/all.txt"),
            AttachmentData(filename="post_image_1.png", kind="image", saved_path="/tmp/m1.png"),
            AttachmentData(filename="post_image_2.png", kind="image", saved_path="/tmp/m2.png"),
            AttachmentData(filename="post_image_3.png", kind="image", saved_path="/tmp/m3.png"),
        ],
    )
    pattern, posts = EmailPostParser().parse(email)
    assert pattern == "attached_text_or_markdown"
    assert len(posts) == 3
    assert [p.media_paths for p in posts] == [["/tmp/m1.png"], ["/tmp/m2.png"], ["/tmp/m3.png"]]

    # Also test RTL leading punctuation on Arabic ordinal headers (`!المنشور الأول:` and `:المنشور الثالث`)
    rtl_text = (
        "!المنشور الأول: اكتشف القوة\n"
        "نص المنشور الأول الكامل عن معالجة الصور الرقمية بالبايثون.\n#Python\n"
        "المنشور الثاني: أطلق الإبداع\n"
        "نص المنشور الثاني الكامل عن الخوارزميات.\n#OpenCV\n"
        ":المنشور الثالث سهولة الاستخدام\n"
        "نص المنشور الثالث الكامل عن المجتمع.\n#OpenSource\n"
    )
    email2 = RawEmail(
        uid="3570",
        sender="unionprogrammers3@gmail.com",
        subject="RTL Test",
        text=rtl_text,
        attachments=[
            AttachmentData(filename="post1_image.png", kind="image", saved_path="/tmp/r1.png"),
            AttachmentData(filename="post2_image.png", kind="image", saved_path="/tmp/r2.png"),
            AttachmentData(filename="post3_image.png", kind="image", saved_path="/tmp/r3.png"),
        ],
    )
    pattern2, posts2 = EmailPostParser().parse(email2)
    assert pattern2 == "inline_multi_post"
    assert len(posts2) == 3
    assert [p.media_paths for p in posts2] == [["/tmp/r1.png"], ["/tmp/r2.png"], ["/tmp/r3.png"]]

