from django.contrib import admin

from . import services as S
from .models import ActivityLog, Config, Draft, Question, Submission, Team


@admin.register(Config)
class ConfigAdmin(admin.ModelAdmin):
    list_display = ('title', 'status', 'start_at', 'duration_minutes', 'leaderboard_published')


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ('text', 'category', 'difficulty', 'correct', 'is_active')
    list_filter = ('difficulty', 'category', 'is_active')
    search_fields = ('text', 'category')


@admin.action(description='تسليم من المسودة (حالة استثنائية)')
def submit_from_draft(modeladmin, request, queryset):
    for t in queryset:
        if t.assignments.exists() and not Submission.objects.filter(team=t).exists():
            d = Draft.objects.filter(team=t).first()
            S.make_submission(t, d.answers if d else {}, late=True, by_admin=True)
            S.log(request.user.get_username(), 'accept_draft', t.name)


@admin.action(description='إنهاء الجلسة الحالية (يسمح بالدخول من جهاز جديد)')
def reset_session(modeladmin, request, queryset):
    queryset.update(session_token='')


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'is_active', 'started_at', 'extra_seconds', 'last_seen')
    search_fields = ('name', 'code')
    list_filter = ('is_active',)
    actions = [submit_from_draft, reset_session]


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ('team', 'score', 'submitted_at', 'is_late', 'auto', 'by_admin', 'receipt')
    list_filter = ('is_late', 'auto', 'by_admin')
    readonly_fields = ('team', 'answers', 'score', 'submitted_at', 'receipt', 'ip')


@admin.register(Draft)
class DraftAdmin(admin.ModelAdmin):
    list_display = ('team', 'updated_at')


@admin.register(ActivityLog)
class LogAdmin(admin.ModelAdmin):
    list_display = ('at', 'actor', 'action', 'detail')
    readonly_fields = ('at', 'actor', 'action', 'detail')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return request.method in ('GET', 'HEAD')

    def has_delete_permission(self, request, obj=None):
        return False
