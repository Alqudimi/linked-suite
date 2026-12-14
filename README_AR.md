<div dir="rtl">

# linked-suite

[![CI](https://github.com/Alqudimi/linked-suite/actions/workflows/ci.yml/badge.svg)](https://github.com/Alqudimi/linked-suite/actions/workflows/ci.yml)
[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Alqudimi/linked-suite/blob/main/notebooks/linked_suite_colab.ipynb)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/Alqudimi/linked-suite/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)

**منظومة ذكية متكاملة لجلب محتوى منشورات LinkedIn ووسائطها من Gmail وجدولتها ونشرها تلقائياً**

> تطوير وصيانة **[Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi)** (`Alqudimi`) · abodx1234freey@gmail.com

---

## نظرة عامة

مشروع **linked-suite** يربط بريدك الإلكتروني في **Gmail** عبر مكتبة `imap-tools` بحسابك في **LinkedIn** بشكل آلي بالكامل.

تقوم المنظومة بمراقبة قائمة مرسلين محددين بعناوين بريدهم الإلكتروني — وتأتي مضبوطة تلقائياً بشكل افتراضي على:

- `unionprogrammers3@gmail.com`
- `devtlaks@gmail.com`

وبإمكانك إضافة أو تعطيل أو حذف أي مرسل آخر بسهولة من سطر الأوامر أو لوحة التحكم أو ملف `.env`.

عند وصول أي رسالة جديدة من أحد المرسلين المحددين، يقوم النظام تلقائياً بـ:

1. **فتح الرسالة وجلبها بأمان** عبر IMAP SSL (مع تتبع الرسائل المعالجة في قاعدة بيانات SQLite لعدم التكرار، ودعم المجلدات العربية مثل `المنشورات` و`منشورات المستودعات`).
2. **تنزيل كافة الوسائط والمرفقات** (الصور `PNG/JPG/WEBP`، الفيديوهات، ومستندات الكاروسيل `PDF`) مع فحص البايتات السحرية (Magic Bytes) للتعامل مع المرفقات المرسلة بنوع `application/octet-stream`.
3. **التحليل والاستخراج الذكي للمحتوى** بدعم كامل لجميع الأنماط الحقيقية للرسائل:
   - رسائل `devtlaks@gmail.com` النصية الفردية: فصل إرشادات النشر اليدوي، استخراج **نص المنشور الصافي**، استخراج **رابط أول تعليق تلقائي**، وربط `image.png` و`attachment.pdf`.
   - رسائل `devtlaks@gmail.com` بحزم بطاقات HTML متعددة المنشورات: استخراج المنشورات الثلاثة مع أول تعليق لكل منشور وربط كل منشور ببانره ومستند الـ PDF الخاص به (`post-1..3`).
   - رسائل `unionprogrammers3@gmail.com` بملفات `.txt` و`.md` المرفقة (`all_posts.txt`، `linkedin_posts.md`): تقسيم المنشورات وتنظيف تنسيق Markdown ليناسب لينكدإن وربطها بالصور `1..3`.
   - رسائل `unionprogrammers3@gmail.com` بملفات PDF النصية (ملف مجمع `linkedin_posts.pdf` أو ملفات منفصلة `linkedin_post_1..3.pdf`): استخراج عربي دقيق يراعي اتجاه RTL دون خلطها بمستندات الكاروسيل!
   - رسائل `unionprogrammers3@gmail.com` النصية المضمنة متعددة المنشورات مع إصلاح ترميز العربية التالف (Mojibake) تلقائياً.
4. **منع التكرار الذكي (Deduplication):** حساب بصمة SHA-256 لنص المنشور لمنع جدولة الرسائل المُعاد إرسالها مرتين.
5. **الجدولة التلقائية بأوقات محددة:** توزيع المنشورات تلقائياً على أوقات النشر المفضلة (افتراضياً `09:00`، `14:00`، `19:30` بتوقيت `Asia/Riyadh`) دون تصادم ومع احترام الحد اليومي والفاصل الزمني.
6. **النشر التلقائي على LinkedIn** عبر **Playwright** (ببيانات حسابك في لينكدإن مع حفظ الجلسة وإضافة أول تعليق تلقائياً) أو عبر **LinkedIn Official REST API**.

---

## البدء السريع

### التثبيت

```bash
git clone https://github.com/Alqudimi/linked-suite.git
cd linked-suite

python -m venv .venv
source .venv/bin/activate

pip install -e .
playwright install --with-deps chromium
```

### الإعداد (`.env`)

انسخ `.env.example` إلى `.env` وأدخل بياناتك (لا ترفع `.env` أبداً إلى GitHub):

```bash
cp .env.example .env
```

```env
EMAIL_APP=your-email@gmail.com
EMAIL_APP_PASSWORD=your-gmail-app-password
GMAIL_SENDERS=unionprogrammers3@gmail.com,devtlaks@gmail.com

LINKEDIN_EMAIL=your-linkedin-email@example.com
LINKEDIN_PASSWORD=your-linkedin-password

SCHEDULE_TIMEZONE=Asia/Riyadh
POSTING_TIMES=09:00,14:00,19:30
MAX_POSTS_PER_DAY=3
MIN_GAP_MINUTES=180
```

### أوامر الاستخدام

```bash
# عرض المرسلين المراقبين (الافتراضيين والمضافين)
linked-suite senders list

# إضافة مرسل جديد
linked-suite senders add writer@example.com --name "كاتب محتوى"

# جلب الرسائل وتنزيل الصور والمرفقات وجدولة المنشورات تلقائياً
linked-suite sync

# عرض قائمة المنشورات المجدولة ومعاينة منشور محدد
linked-suite queue list
linked-suite queue show 1

# تعديل موعد منشور محدد
linked-suite queue reschedule 1 "2026-12-20 19:30"

# التحقق من جلسة LinkedIn واختبار النشر
linked-suite linkedin check
linked-suite publish 1 --dry-run

# تشغيل الخدمة الآلية المستمرة (فحص Gmail كل 15 دقيقة + نشر تلقائي عند الموعد)
linked-suite run --poll-minutes 15

# تشغيل لوحة التحكم الرسومية العربية (Web Dashboard)
linked-suite web --port 8080
```

---

## الترخيص والمطور

مرخص بموجب **رخصة MIT** — راجع [LICENSE](LICENSE).

- **المطور:** Abdulaziz mohammed Alqudimi
- **GitHub:** [Alqudimi](https://github.com/Alqudimi)
- **البريد الإلكتروني:** abodx1234freey@gmail.com

</div>
