from django.db import models


class Config(models.Model):
    STATUS = [('not_started', 'لم تبدأ'), ('active', 'نشطة'), ('paused', 'متوقفة'), ('ended', 'منتهية')]
    title = models.CharField('عنوان المسابقة', max_length=120, default='مسابقة البرمجة')
    start_at = models.DateTimeField('وقت البداية', null=True, blank=True)
    duration_minutes = models.PositiveIntegerField('المدة بالدقائق', default=45)
    grace_seconds = models.PositiveIntegerField('فترة السماح بالثواني', default=30)
    questions_per_team = models.PositiveIntegerField('عدد الأسئلة لكل فريق', default=10)
    status = models.CharField('الحالة', max_length=12, choices=STATUS, default='not_started')
    ended_at = models.DateTimeField(null=True, blank=True)
    paused_at = models.DateTimeField('بدء الإيقاف المؤقت الحالي', null=True, blank=True)
    paused_seconds = models.PositiveIntegerField('إجمالي مدد الإيقاف المؤقت (ثانية)', default=0)
    leaderboard_published = models.BooleanField('نشر الترتيب', default=False)

    class Meta:
        verbose_name = 'إعدادات المسابقة'
        verbose_name_plural = 'إعدادات المسابقة'

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return self.title


class Question(models.Model):
    DIFF = [(1, 'سهل'), (2, 'متوسط'), (3, 'صعب')]
    text = models.TextField('نص السؤال')
    code = models.TextField('كود (اختياري)', blank=True)
    option_a = models.CharField(max_length=300)
    option_b = models.CharField(max_length=300)
    option_c = models.CharField(max_length=300)
    option_d = models.CharField(max_length=300)
    correct = models.CharField('الإجابة الصحيحة', max_length=1, choices=[(c, c) for c in 'ABCD'])
    category = models.CharField('التصنيف', max_length=60, blank=True)
    difficulty = models.PositiveSmallIntegerField('الصعوبة', choices=DIFF, default=1)
    is_active = models.BooleanField('مفعّل', default=True)

    class Meta:
        verbose_name = 'سؤال'
        verbose_name_plural = 'بنك الأسئلة'

    @property
    def options(self):
        return [self.option_a, self.option_b, self.option_c, self.option_d]

    @property
    def correct_index(self):
        return 'ABCD'.index(self.correct)

    def __str__(self):
        return self.text[:60]


class Team(models.Model):
    name = models.CharField('اسم الفريق', max_length=120)
    code = models.CharField('كود الدخول', max_length=16, unique=True)
    members = models.TextField('الأعضاء', blank=True)
    is_active = models.BooleanField('مفعّل', default=True)
    session_token = models.CharField(max_length=40, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    extra_seconds = models.IntegerField('وقت إضافي (ثانية)', default=0)
    last_seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'فريق'
        verbose_name_plural = 'الفرق'

    def __str__(self):
        return self.name


class Assignment(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='assignments')
    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField()

    class Meta:
        unique_together = [('team', 'question'), ('team', 'position')]
        ordering = ['position']


class Draft(models.Model):
    team = models.OneToOneField(Team, on_delete=models.CASCADE)
    answers = models.JSONField(default=dict)
    revisions = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)


class Submission(models.Model):
    team = models.OneToOneField(Team, on_delete=models.CASCADE)
    answers = models.JSONField(default=dict)
    score = models.PositiveSmallIntegerField(default=0)
    submitted_at = models.DateTimeField()
    is_late = models.BooleanField(default=False)
    auto = models.BooleanField(default=False)
    by_admin = models.BooleanField(default=False)
    receipt = models.CharField(max_length=20, unique=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        verbose_name = 'تسليم'
        verbose_name_plural = 'التسليمات'


class ActivityLog(models.Model):
    at = models.DateTimeField(auto_now_add=True)
    actor = models.CharField(max_length=80)
    action = models.CharField(max_length=60)
    detail = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['-at']
        verbose_name = 'سجل عملية'
        verbose_name_plural = 'سجل العمليات'
