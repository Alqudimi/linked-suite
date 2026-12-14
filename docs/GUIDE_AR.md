<div dir="rtl">

# الدليل الكامل — linked-suite

> الدليل التفصيلي خطوة بخطوة لتشغيل واستخدام **linked-suite**. النسخة الإنجليزية: [GUIDE.md](GUIDE.md)

## 1. ماذا يقدم المشروع؟

يقوم **linked-suite** بأتمتة دورة النشر على لينكدإن بالكامل من بريدك في Gmail:

1. الاتصال الآمن ببريد Gmail باستخدام مكتبة `imap-tools`.
2. مراقبة المرسلين المحددين (الافتراضي تلقائياً: `unionprogrammers3@gmail.com` و`devtlaks@gmail.com` مع إمكانية إضافة أو حذف أي مرسل).
3. تنزيل كافة صور ومرفقات المنشورات (بما في ذلك صور البنرات ومستندات PDF المخصصة للكاروسيل) داخل مجلد `data/media/`.
4. تحليل واستخراج نصوص المنشورات والهاشتاجات ورابط أول تعليق تلقائياً عبر 6 أنماط حقيقية مختلفة (نصوص فردية بإرشادات، بطاقات HTML متعددة المنشورات، ملفات `.txt`/`.md`، ملفات PDF عربية بترتيب RTL، رسائل نصية مضمنة، بالإضافة لنمط عام لأي مرسل جديد).
5. منع جدولة المنشورات المكررة عبر بصمة SHA-256.
6. جدولة المنشورات تلقائياً في أوقات محددة بدون تضارب داخل قاعدة بيانات SQLite (`data/linked_suite.db`).
7. النشر الآلي على LinkedIn عبر **Playwright** (مع حفظ الجلسة وإضافة أول تعليق تلقائياً) أو عبر **LinkedIn Official REST API**.

## 2. التثبيت

```bash
git clone https://github.com/Alqudimi/linked-suite.git
cd linked-suite
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
playwright install chromium
```

## 3. الإعداد

```bash
cp .env.example .env
```

أدخل بيانات بريد Gmail (`EMAIL_APP` و`EMAIL_APP_PASSWORD`) وحساب LinkedIn (`LINKEDIN_EMAIL` و`LINKEDIN_PASSWORD`) في ملف `.env`.

## 4. الأوامر اليومية

```bash
# إدارة المرسلين المراقبين
linked-suite senders list
linked-suite senders add writer@example.com --name "كاتب"

# مزامنة Gmail وتنزيل الوسائط والجدولة التلقائية
linked-suite sync

# استعراض المنشورات المجدولة وتعديل مواعيدها
linked-suite queue list
linked-suite queue show 1
linked-suite queue reschedule 1 "2026-12-20 19:30"

# فحص جلسة لينكدإن والتجربة الآمنة
linked-suite linkedin check
linked-suite publish 1 --dry-run

# تشغيل المجدول التلقائي المستمر
linked-suite run --poll-minutes 15

# تشغيل لوحة التحكم الرسومية
linked-suite web --port 8080
```

---

تطوير وصيانة [Abdulaziz mohammed Alqudimi](https://github.com/Alqudimi) (`Alqudimi`) · abodx1234freey@gmail.com

</div>
