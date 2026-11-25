# منصة المسابقة البرمجية (Django)

Django + SQLite (WAL) + واجهة HTML/CSS/JS خفيفة. الـ standings تتجدد كل 3 دقائق من cache.

## تشغيل بملفات جاهزة (بدون أوامر)
| الملف | الاستخدام |
|---|---|
| `run.bat` | ويندوز: إعداد البيئة وتثبيت الحزم والترحيل ثم التشغيل على المنفذ 8000 (نقر مزدوج) |
| `serve.bat` | ويندوز: تشغيل إنتاجي بـ waitress و`DEBUG=0` وجمع الملفات الثابتة |
| `run.sh` | لينكس/ماك: نفس خطوات `run.bat` |
| `serve.sh` | لينكس/ماك: تشغيل إنتاجي بـ waitress |
| `Procfile` | منصات الاستضافة (Render / Railway / Heroku) |
| `Dockerfile` + `docker-compose.yml` | تشغيل عبر Docker: `docker compose up --build` |
| `.env.example` | نموذج متغيرات البيئة المطلوبة للإنتاج |

> `run.bat` يحتاج Python 3.10+ مثبتًا من python.org مع خيار **Add python.exe to PATH**.
> ملفات `serve.*` تولّد مفتاح `SECRET_KEY` عشوائيًا في `.secret_key` (غير مرفوع للمستودع).

## تشغيل محلي سريع (يدوي)
```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser            # حساب الأدمن
python manage.py runserver 0.0.0.0:8000
```
بعدها كل شيء من **لوحة التحكم** `http://localhost:8000/dashboard/` (لا تحتاج أي أوامر أخرى):
1. **الأسئلة:** ارفع ملف CSV (حمّل النموذج من نفس الصفحة). الأعمدة: `text,code,a,b,c,d,correct,category,difficulty`
2. **الفرق:** اكتب العدد (مثلًا 200) واضغط إنشاء، ثم حمّل أكواد الفرق (CSV) ووزعها.
3. **الإعدادات:** المدة وعدد الأسئلة لكل فريق، ثم **ابدأ المسابقة الآن**.
4. بعد الانتهاء: **نشر الترتيب** وتحميل النتائج.

المتسابقون: `/` | لوحة التحكم: `/dashboard/` | إدارة متقدمة: `/admin/`
(لو الأسئلة أقل من العدد المطلوب لكل فريق، يحصل كل فريق على المتاح بدل الفشل.)
"مسح بيانات التجربة" في الخيارات المتقدمة يعيد المسابقة للصفر بعد أي تجربة.

## قبل المسابقة
- جدولة وقت بداية محدد: من الخيارات المتقدمة ثم "تفعيل المسابقة المجدولة". الفرق تنتظر في غرفة الانتظار.
- أثناء المسابقة: إيقاف مؤقت (يمنع بدء فرق جديدة فقط)، +5 دقائق لفريق، "قبول المسودة" لفريق لم يصله تسليم.

## قواعد مطبقة
- 10 أسئلة لكل فريق: 4 سهل / 4 متوسط / 2 صعب، الأقل استخدامًا أولًا، وتتثبت عند أول دخول.
- جلسة واحدة نشطة لكل فريق (الدخول من جهاز آخر يلغي الأول). زر "إنهاء الجلسة" في Django Admin.
- درجة لكل إجابة صحيحة، والتعادل بأسرع تسليم. تسليم واحد لكل فريق (idempotent).
- بعد انتهاء الوقت: سماح 180 ثانية (قابل للتعديل) والتسليم يُعلَّم "متأخر"، وبعدها يُرفض ويُعالج بـ "قبول المسودة".
- الإجابات الصحيحة لا تُرسل للمتصفح. الوقت والتصحيح على السيرفر.
- الإجابات تُحفظ في IndexedDB، ونسخة احتياطية للسيرفر كل ~50 ثانية، والتسليم يعيد المحاولة تلقائيًا.

## النشر على PythonAnywhere
1. ارفع المجلد (git أو Upload) إلى `/home/USER/contest_platform`.
2. من Bash: `mkvirtualenv --python=python3.12 venv && pip install -r requirements.txt`
3. `python manage.py migrate && python manage.py collectstatic --noinput && python manage.py createsuperuser`
4. تبويب Web: Add new web app → Manual configuration، واضبط virtualenv. في ملف WSGI:
```python
import os, sys
sys.path.insert(0, '/home/USER/contest_platform')
os.environ['DJANGO_SETTINGS_MODULE'] = 'contest.settings'
os.environ['SECRET_KEY'] = 'ضع-قيمة-عشوائية-طويلة'
os.environ['DEBUG'] = '0'
os.environ['ALLOWED_HOSTS'] = 'USER.pythonanywhere.com'
os.environ['CSRF_TRUSTED_ORIGINS'] = 'https://USER.pythonanywhere.com'
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```
5. Static files: URL `/static/` → Directory `/home/USER/contest_platform/staticfiles`. ثم Reload.
6. اختبر الحمل (Locust أو k6) قبل الاعتماد، وراجع حدود الخطة المجانية الحالية.

## التشغيل المحلي على LAN
```bash
DEBUG=0 SECRET_KEY=... ALLOWED_HOSTS='*' python manage.py collectstatic --noinput
DEBUG=0 SECRET_KEY=... ALLOWED_HOSTS='*' waitress-serve --threads=8 --port=8000 contest.wsgi:application
```
ثبّت IP للسيرفر (مثلًا `http://192.168.1.10:8000`)، ووصّله بكابل Ethernet وليس Wi-Fi. شغّل مصدرًا واحدًا فقط للتسليمات (سحابة أو محلي) أثناء المسابقة.

## الاختبارات
`python manage.py test` (تغطي الدخول والتوزيع الثابت والتصحيح والـ idempotency والسماح والجلسة الواحدة والترتيب والأدمن).

## ملاحظات
- كل الكود في تطبيق واحد `core` للبساطة، وتقسيمه لتطبيقات أصغر سهل لاحقًا.
- اللوجوهات مضمّنة في `core/static/core/` (WebP خفيفة حوالي 10-20KB).
- الخط (IBM Plex Sans Arabic) مرفوع داخل المشروع، فالواجهة لا تحتاج إنترنت خارجي إطلاقًا.
