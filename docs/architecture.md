# البنية التقنية

## نظرة عامة

التطبيق Django واحد داخل `core` يقدم API وصفحات HTML/CSS/JavaScript. اختيار التطبيق الواحد مقصود لتقليل تعقيد النسخة الحالية؛ تقسيمه إلى Django apps مستقلة لم يحدث بعد.

- PostgreSQL لبيئة الإنتاج، وSQLite مع WAL للتطوير أو خادم LAN المعزول.
- جلسات Django في قاعدة البيانات.
- الإجابات الصحيحة والتصحيح محفوظان على الخادم.
- واجهة المتسابق تحفظ محليًا في IndexedDB، وترسل مسودة دورية إلى الخادم، ثم تتطلب إيصالًا من الخادم للتسليم النهائي.
- ترتيب النتائج يُخزّن في cache لمدة 180 ثانية؛ إجراء تحديث يدوي يمسح cache.

## تدفق الفريق

1. يدخل الفريق كودًا فريدًا.
2. يفتح الخادم جلسة جديدة للفريق ويستبدل أي جلسة نشطة سابقة.
3. عند بدء الفريق، يختار الخادم توزيعًا ثابتًا للأسئلة ويعيد نص السؤال والاختيارات دون الإجابة الصحيحة.
4. تحفظ الواجهة الاختيارات محليًا وتزامن المسودة إلى الخادم.
5. يقبل الخادم تسليمًا واحدًا؛ يحسب النقاط من مستوى صعوبة الأسئلة ويصدر إيصالًا.
6. الترتيب حسب النقاط ثم وقت إيصال الخادم.

## مخطط البيانات

```mermaid
erDiagram
    TEAM ||--o{ ASSIGNMENT : receives
    QUESTION ||--o{ ASSIGNMENT : assigned_as
    TEAM ||--o| DRAFT : saves
    TEAM ||--o| SUBMISSION : submits
    CONFIG {
      int id
      string status
      datetime start_at
      int duration_minutes
      int grace_seconds
      int paused_seconds
    }
    ACTIVITY_LOG {
      int id
      string actor
      string action
      datetime at
    }
    TEAM {
      int id
      string code
      string name
      string session_token
      datetime started_at
    }
    QUESTION {
      int id
      string text
      string correct
      int difficulty
      string category
    }
    ASSIGNMENT {
      int team_id
      int question_id
      int position
    }
    DRAFT {
      int team_id
      json answers
    }
    SUBMISSION {
      int team_id
      int score
      datetime submitted_at
      string receipt
    }
```

سجل `ActivityLog` يسجل قرارات الإدارة منفصلًا. سجل العمليات للقراءة فقط من خلال إدارة Django، وواجهته تعرض آخر السجلات.

## حدود معروفة

- الترتيب المؤقت يستخدم cache ملفات محلية؛ لا توجد خدمة cache مشتركة متعددة الخوادم. شغّل نسخة تطبيق واحدة ما لم تُصمم خدمة cache مشتركة.
- لا يوجد failover تلقائي بين قاعدة سحابية وقاعدة LAN. يجب اختيار مصدر البيانات قبل المسابقة.
- سعة PostgreSQL والاستضافة والشبكة لا تعتبر مثبتة قبل اختبار التحميل الميداني.
