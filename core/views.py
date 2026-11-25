from datetime import timedelta
from io import BytesIO
import csv
import json
import secrets
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.models import Avg
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from . import services as S
from .models import ActivityLog, Assignment, Config, Draft, Question, Submission, Team


def body(request):
    try:
        data = json.loads(request.body or '{}')
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def num(b, key, lo, hi=None, default=None, strict=False):
    """يقرأ رقمًا صحيحًا من JSON ويقيّده بين lo و hi. يرفع ValueError لو القيمة ليست رقمًا
    (أو أقل من lo لما strict=True بدل التقريب الصامت)."""
    v = b.get(key, default)
    if isinstance(v, bool) or v in (None, ''):
        raise ValueError(key)
    v = int(v)
    if strict and v < lo:
        raise ValueError(key)
    return max(lo, v if hi is None else min(v, hi))


csv_safe = S.csv_safe


def client_ip(request):
    """عنوان العميل. X-Forwarded-For يُزوَّر بسهولة، فلا نقرأه إلا خلف NUM_PROXIES من الـ proxies الموثوقة،
    ونأخذ القيمة التي أضافها آخر proxy موثوق (من اليمين) لا التي كتبها العميل."""
    n = settings.NUM_PROXIES
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if n and xff:
        parts = [x.strip() for x in xff.split(',') if x.strip()]
        if parts:
            return parts[max(0, len(parts) - n)]
    return request.META.get('REMOTE_ADDR') or None


def touch(team, now=None, every=30):
    """يحدّث last_seen كل 30 ثانية فقط (بدل كل طلب) لتخفيف الكتابة على SQLite."""
    now = now or timezone.now()
    if not team.last_seen or (now - team.last_seen).total_seconds() >= every:
        Team.objects.filter(pk=team.pk).update(last_seen=now)


def throttled(prefix, key_id, limit, window=60):
    """حدّ طلبات بسيط لكل فريق/مفتاح خلال نافذة زمنية."""
    if limit <= 0:
        return False
    k = f'rl:{prefix}:{key_id}'
    cur = cache.get(k, 0)
    if cur >= limit:
        return True
    cache.set(k, cur + 1, window)
    return False


def team_required(fn):
    @wraps(fn)
    def w(request, *a, **k):
        tid = request.session.get('team_id')
        team = Team.objects.filter(pk=tid, is_active=True).first() if tid else None
        code = 200 if getattr(fn, 'soft', False) else 401
        if not team:
            return JsonResponse({'error': 'auth'}, status=code)
        if team.session_token != request.session.get('tok'):
            return JsonResponse({'error': 'replaced'}, status=code)
        request.team = team
        return fn(request, *a, **k)
    return w


def is_full_admin(user):
    return user.is_authenticated and user.is_superuser


def has_operator_access(user):
    return is_full_admin(user) or (
        user.is_authenticated and user.is_staff and
        user.groups.filter(name='contest_organizers').exists()
    )


def staff_required(fn):
    @wraps(fn)
    def w(request, *a, **k):
        if not has_operator_access(request.user):
            return JsonResponse({'error': 'forbidden'}, status=403)
        return fn(request, *a, **k)
    return w


def soft(fn):
    fn.soft = True  # يرجع 200 بدل 401 عند عدم تسجيل الدخول (لتفادي أخطاء الكونسول)
    return fn


def state_payload(team, cfg):
    now = timezone.now()
    end = S.team_end(cfg, team)
    sub = Submission.objects.filter(team=team).first()
    return {
        'server_time': S.ms(now), 'title': cfg.title, 'team': team.name,
        'phase': S.phase(cfg, team, now), 'start_at': S.ms(cfg.start_at), 'ends_at': S.ms(end),
        'grace': cfg.grace_seconds, 'started': bool(team.assignments.exists()),
        'questions_count': cfg.questions_per_team,
        'submitted': {'receipt': sub.receipt} if sub else None,
        'leaderboard_published': cfg.leaderboard_published,
    }


# ---------- صفحات ----------
@ensure_csrf_cookie
def app(request):
    return render(request, 'app.html', {'title': Config.get().title})


@ensure_csrf_cookie
def dashboard(request):
    if not has_operator_access(request.user):
        return redirect('/admin/login/?next=/dashboard/')
    return render(request, 'dashboard.html', {
        'title': Config.get().title,
        'can_manage': is_full_admin(request.user),
    })


# ---------- API الفرق ----------
@require_GET
def health_view(request):
    try:
        with connection.cursor() as c:
            c.execute('SELECT 1;')
            c.fetchone()
        cfg = Config.get()
        return JsonResponse({'ok': True, 'db': 'ok', 'status': cfg.status})
    except Exception:
        return JsonResponse({'ok': False, 'db': 'error'}, status=503)


@require_POST
def login_view(request):
    ip = client_ip(request)
    tkey = 'fail:%s' % ip
    if cache.get(tkey, 0) >= settings.LOGIN_FAIL_LIMIT:
        return JsonResponse({'error': 'throttled'}, status=429)
    code = str(body(request).get('code', '')).strip().upper().replace(' ', '')
    if code and '-' not in code and len(code) == 8:
        code = code[:4] + '-' + code[4:]
    team = Team.objects.filter(code=code, is_active=True).first() if code else None
    if not team:
        cache.set(tkey, cache.get(tkey, 0) + 1, 300)
        return JsonResponse({'error': 'bad_code'}, status=400)
    # جلسة واحدة نشطة: الدخول من جهاز آخر يلغي الجلسة السابقة
    team.session_token = secrets.token_hex(16)
    team.last_seen = timezone.now()
    team.save(update_fields=['session_token', 'last_seen'])
    request.session.cycle_key()
    request.session['team_id'] = team.pk
    request.session['tok'] = team.session_token
    return JsonResponse({'ok': True, **state_payload(team, Config.get())})


@require_GET
@team_required
@soft
def state_view(request):
    touch(request.team)
    return JsonResponse(state_payload(request.team, Config.get()))


@require_POST
@team_required
def start_view(request):
    team, cfg = request.team, Config.get()
    st = state_payload(team, cfg)
    if st['submitted']:
        return JsonResponse({**st, 'questions': []})
    if not team.assignments.exists():
        if st['phase'] != 'running':
            return JsonResponse({'error': st['phase']}, status=409)
        try:
            S.assign_questions(team, cfg)
        except ValueError:
            return JsonResponse({'error': 'no_questions'}, status=500)
    if not team.started_at:
        team.started_at = timezone.now()
        team.save(update_fields=['started_at'])
    # لا نُرسل الإجابة الصحيحة أبدًا للمتصفح
    qs = [{
        'id': a.question_id, 'text': a.question.text, 'code': a.question.code,
        'options': a.question.options, 'category': a.question.category,
        'difficulty': a.question.difficulty,
        'difficulty_label': a.question.get_difficulty_display(),
    } for a in team.assignments.select_related('question')]
    d = Draft.objects.filter(team=team).first()
    return JsonResponse({
        **state_payload(team, cfg),
        'questions': qs,
        'draft': d.answers if d else {},
        'draft_revisions': d.revisions if d else {},
    })


@require_POST
@team_required
def draft_view(request):
    team, cfg = request.team, Config.get()
    if throttled('draft', team.pk, settings.DRAFT_RATE_LIMIT):
        return JsonResponse({'ok': False, 'error': 'throttled'}, status=429)
    now = timezone.now()
    end = S.team_end(cfg, team, now)
    if Submission.objects.filter(team=team).exists() or not team.assignments.exists() or \
            not end or now > end + timedelta(seconds=cfg.grace_seconds):
        return JsonResponse({'ok': False})
    b = body(request)
    answers, revisions = S.save_draft_atomic(team, b.get('answers'), b.get('revisions'))
    touch(team, now)
    return JsonResponse({'ok': True, 'answers': answers, 'revisions': revisions})


@require_POST
@team_required
def submit_view(request):
    team, cfg = request.team, Config.get()
    if throttled('submit', team.pk, settings.SUBMIT_RATE_LIMIT):
        return JsonResponse({'error': 'throttled'}, status=429)
    old = Submission.objects.filter(team=team).first()
    if old:
        return JsonResponse({'ok': True, 'receipt': old.receipt, 'duplicate': True})
    if not team.assignments.exists():
        return JsonResponse({'error': 'not_started'}, status=409)
    b = body(request)
    now = timezone.now()
    end = S.team_end(cfg, team, now)
    if not end:
        return JsonResponse({'error': 'not_started'}, status=409)
    if cfg.status == 'paused':
        return JsonResponse({'error': 'paused'}, status=409)
    if now > end + timedelta(seconds=cfg.grace_seconds):
        return JsonResponse({'error': 'closed'}, status=403)
    sub, created = S.make_submission(team, b.get('answers'), auto=bool(b.get('auto')),
                                     late=now > end, ip=client_ip(request))
    return JsonResponse({'ok': True, 'receipt': sub.receipt, 'late': sub.is_late, 'duplicate': not created})


@require_GET
def leaderboard_view(request):
    cfg = Config.get()
    if not cfg.leaderboard_published:
        return JsonResponse({'published': False})
    return JsonResponse({'published': True, **S.leaderboard()})


# ---------- API الأدمن ----------
@require_GET
@staff_required
def admin_overview(request):
    cfg = Config.get()
    now = timezone.now()
    subs = {s.team_id: s for s in Submission.objects.all()}
    drafts = set(Draft.objects.values_list('team_id', flat=True))
    teams = []
    online = 0
    for t in Team.objects.all().order_by('name'):
        on = bool(t.last_seen and (now - t.last_seen).total_seconds() < 90)
        online += on
        s = subs.get(t.pk)
        teams.append({'id': t.pk, 'name': t.name, 'code': t.code, 'started': bool(t.started_at),
                      'online': on, 'extra': t.extra_seconds, 'has_draft': t.pk in drafts,
                      'submitted': bool(s), 'score': s.score if s else None, 'late': s.is_late if s else False,
                      'by_admin': s.by_admin if s else False})
    avg = Submission.objects.aggregate(a=Avg('score'))['a']
    return JsonResponse({
        'server_time': S.ms(now),
        'config': {'title': cfg.title, 'status': cfg.status, 'phase': S.phase(cfg, None, now),
                   'start_at': S.ms(cfg.start_at), 'ends_at': S.ms(S.global_end(cfg, now)),
                   'duration': cfg.duration_minutes, 'grace': cfg.grace_seconds,
                   'published': cfg.leaderboard_published, 'per_team': cfg.questions_per_team},
        'bank': {'total': Question.objects.filter(is_active=True).count(),
                 'easy': Question.objects.filter(is_active=True, difficulty=1).count(),
                 'medium': Question.objects.filter(is_active=True, difficulty=2).count(),
                 'hard': Question.objects.filter(is_active=True, difficulty=3).count()},
        'stats': {'teams': len(teams), 'started': sum(t['started'] for t in teams),
                  'submitted': len(subs), 'online': online, 'avg': round(avg, 2) if avg is not None else None},
        'teams': teams,
        'logs': [{'at': S.ms(l.at), 'actor': l.actor, 'action': l.action, 'detail': l.detail}
                 for l in ActivityLog.objects.all()[:25]],
    })


@require_POST
@staff_required
def admin_control(request):
    try:
        return _admin_control(request)
    except (ValueError, TypeError):
        return JsonResponse({'error': 'bad_value'}, status=400)


def _admin_control(request):
    b = body(request)
    act = b.get('action')
    cfg = Config.get()
    who = request.user.get_username()
    if not is_full_admin(request.user) and act not in {
        'start_now', 'activate', 'pause', 'resume', 'end', 'publish',
        'unpublish', 'refresh_lb', 'extend', 'accept_draft',
    }:
        return JsonResponse({'error': 'forbidden'}, status=403)
    now = timezone.now()
    detail = ''
    if act == 'start_now':
        if b.get('confirm') is not True:
            return JsonResponse({'error': 'confirm_required'}, status=409)
        if cfg.status in ('active', 'paused') or Submission.objects.exists() or Assignment.objects.exists():
            return JsonResponse({'error': 'reset_required'}, status=409)
        if not Team.objects.exists() or not Question.objects.filter(is_active=True).exists():
            return JsonResponse({'error': 'not_ready'}, status=409)
        if b.get('duration') and not is_full_admin(request.user):
            return JsonResponse({'error': 'forbidden'}, status=403)
        if b.get('duration'):
            cfg.duration_minutes = num(b, 'duration', 1, 1440)
        cfg.status, cfg.start_at, cfg.ended_at = 'active', now, None
        cfg.paused_at, cfg.paused_seconds = None, 0
        detail = '%s min' % cfg.duration_minutes
    elif act == 'import_questions':
        try:
            n, bad = S.import_questions_csv(str(b.get('csv', '')))
        except ValueError:
            return JsonResponse({'error': 'missing_columns'}, status=400)
        S.log(who, act, '%d questions' % n)
        return JsonResponse({'ok': True, 'imported': n, 'bad_rows': bad})
    elif act == 'make_teams':
        names = [x for x in str(b.get('names', '')).splitlines() if x.strip()]
        count = num(b, 'count', 0, 1000, default=0) if b.get('count') else 0
        if not names and not count:
            return JsonResponse({'error': 'empty'}, status=400)
        made = S.create_teams(names, count)
        S.log(who, act, '%d teams' % len(made))
        return JsonResponse({'ok': True, 'created': len(made)})
    elif act == 'reset':
        end = S.global_end(cfg, now)
        running = cfg.status in ('active', 'paused') and end and now < end
        if b.get('confirm') is not True:
            error = 'running_needs_confirm' if running else 'confirm_required'
            return JsonResponse({'error': error}, status=409)  # المسابقة جارية: لا حذف بدون تأكيد صريح
        Submission.objects.all().delete(); Draft.objects.all().delete(); Assignment.objects.all().delete()
        Team.objects.update(started_at=None, extra_seconds=0)
        cfg.status, cfg.ended_at, cfg.start_at, cfg.leaderboard_published = 'not_started', None, None, False
        cfg.paused_at, cfg.paused_seconds = None, 0
        cache.delete('lb')
        detail = 'reset competition data'
    elif act == 'activate':
        if b.get('confirm') is not True:
            return JsonResponse({'error': 'confirm_required'}, status=409)
        if Submission.objects.exists() or Assignment.objects.exists():
            return JsonResponse({'error': 'reset_required'}, status=409)
        if not Team.objects.exists() or not Question.objects.filter(is_active=True).exists():
            return JsonResponse({'error': 'not_ready'}, status=409)
        if not cfg.start_at:
            return JsonResponse({'error': 'set_start_first'}, status=400)
        cfg.status, cfg.ended_at = 'active', None
        cfg.paused_at, cfg.paused_seconds = None, 0
    elif act == 'pause':
        # الإيقاف يجمّد الوقت: النهاية تتأخر بقدر مدة الإيقاف (انظر services.global_end)
        if cfg.status != 'active' or S.phase(cfg, None, now) != 'running':
            return JsonResponse({'error': 'not_running'}, status=409)
        cfg.status = 'paused'
        cfg.paused_at = max(now, cfg.start_at) if cfg.start_at else now
    elif act == 'resume':
        if cfg.status != 'paused':
            return JsonResponse({'error': 'not_paused'}, status=409)
        if cfg.paused_at:
            cfg.paused_seconds += max(0, int((now - cfg.paused_at).total_seconds()))
        cfg.status, cfg.paused_at = 'active', None
    elif act == 'end':
        if b.get('confirm') is not True:
            return JsonResponse({'error': 'confirm_required'}, status=409)
        cfg.status, cfg.ended_at, cfg.paused_at = 'ended', now, None
    elif act in ('publish', 'unpublish'):
        cfg.leaderboard_published = act == 'publish'
        cache.delete('lb')
    elif act == 'refresh_lb':
        cache.delete('lb')
    elif act == 'settings':
        if b.get('confirm') is not True:
            return JsonResponse({'error': 'confirm_required'}, status=409)
        if cfg.status == 'paused' or (cfg.status == 'active' and cfg.start_at and now >= cfg.start_at):
            return JsonResponse({'error': 'settings_locked'}, status=409)
        if 'title' in b:
            cfg.title = str(b['title'])[:120]
        if 'duration' in b:
            cfg.duration_minutes = num(b, 'duration', 1, 1440)
        if 'per_team' in b:
            cfg.questions_per_team = num(b, 'per_team', 1, 200)
        if 'grace' in b:
            cfg.grace_seconds = num(b, 'grace', 0, 3600)
        if 'start_at' in b:
            raw_start = b['start_at']
            dt = parse_datetime(raw_start) if raw_start else None
            if raw_start and dt is None:
                return JsonResponse({'error': 'bad_value'}, status=400)
            if dt and timezone.is_naive(dt):
                dt = timezone.make_aware(dt)
            cfg.start_at = dt
        detail = json.dumps({k: b[k] for k in ('title', 'duration', 'per_team', 'grace', 'start_at') if k in b}, ensure_ascii=False)
    elif act == 'extend':
        if b.get('confirm') is not True:
            return JsonResponse({'error': 'confirm_required'}, status=409)
        t = Team.objects.filter(pk=b.get('team_id')).first()
        if not t:
            return JsonResponse({'error': 'no_team'}, status=404)
        minutes = num(b, 'minutes', 1, 240, default=5, strict=True)  # موجب فقط: التمديد لا يقصّر وقت الفريق
        t.extra_seconds += minutes * 60
        t.save(update_fields=['extra_seconds'])
        detail = '%s +%s min' % (t.name, minutes)
    elif act == 'accept_draft':
        if b.get('confirm') is not True:
            return JsonResponse({'error': 'confirm_required'}, status=409)
        t = Team.objects.filter(pk=b.get('team_id')).first()
        d = Draft.objects.filter(team=t).first() if t else None
        if not t or not t.assignments.exists():
            return JsonResponse({'error': 'no_team'}, status=404)
        S.make_submission(t, d.answers if d else {}, late=True, by_admin=True)
        detail = t.name
    else:
        return JsonResponse({'error': 'bad_action'}, status=400)
    cfg.save()
    S.log(who, act, detail)
    return JsonResponse({'ok': True})


@staff_required
def teams_csv(request):
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="team_codes.csv"'
    resp.write('\ufeff')
    w = csv.writer(resp)
    w.writerow(['team', 'code'])
    for t in Team.objects.all().order_by('name'):
        w.writerow([csv_safe(t.name), t.code])
    return resp


@staff_required
def questions_template(request):
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="questions_template.csv"'
    resp.write('\ufeff')
    w = csv.writer(resp)
    w.writerow(['text', 'code', 'a', 'b', 'c', 'd', 'correct', 'category', 'difficulty'])
    w.writerow(['ما ناتج الكود التالي؟', 'print(2 + 3)', '5', '23', 'خطأ', 'None', 'A', 'Python', 1])
    return resp


@staff_required
def assignments_csv(request):
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="assignments.csv"'
    resp.write('\ufeff')
    w = csv.writer(resp)
    w.writerow(['team', 'code', 'position', 'question', 'category', 'difficulty'])
    for a in Assignment.objects.select_related('team', 'question').order_by('team__name', 'position'):
        w.writerow([csv_safe(a.team.name), a.team.code, a.position + 1,
                    csv_safe(a.question.text), csv_safe(a.question.category), a.question.get_difficulty_display()])
    return resp


@staff_required
def export_xlsx(request):
    cfg = Config.get()
    wb = Workbook()
    ws = wb.active
    ws.title = 'النتائج'
    ws.append(['الترتيب', 'الفريق', 'الكود', 'الدرجة', 'وقت التسليم',
               'الثواني من البداية', 'متأخر', 'تلقائي', 'بواسطة المنظم', 'الإيصال'])
    for i, s in enumerate(
        Submission.objects.select_related('team').order_by('-score', 'submitted_at', 'team_id'), 1
    ):
        seconds = int((s.submitted_at - cfg.start_at).total_seconds()) if cfg.start_at else None
        ws.append([i, csv_safe(s.team.name), s.team.code, s.score,
                   timezone.localtime(s.submitted_at).replace(tzinfo=None), seconds,
                   'نعم' if s.is_late else 'لا', 'نعم' if s.auto else 'لا',
                   'نعم' if s.by_admin else 'لا', s.receipt])
    header_fill = PatternFill('solid', fgColor='1B3A7A')
    for cell in ws[1]:
        cell.font = Font(color='FFFFFF', bold=True)
        cell.fill = header_fill
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    for col, width in {'A': 10, 'B': 28, 'C': 18, 'D': 12, 'E': 22,
                       'F': 18, 'G': 12, 'H': 12, 'I': 18, 'J': 20}.items():
        ws.column_dimensions[col].width = width
    out = BytesIO()
    wb.save(out)
    resp = HttpResponse(
        out.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    resp['Content-Disposition'] = 'attachment; filename="results.xlsx"'
    return resp


@staff_required
def export_csv(request):
    cfg = Config.get()
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="results.csv"'
    resp.write('\ufeff')
    w = csv.writer(resp)
    w.writerow(['rank', 'team', 'code', 'score', 'submitted_at', 'seconds_from_start', 'late', 'auto', 'by_admin', 'receipt'])
    for i, s in enumerate(Submission.objects.select_related('team').order_by('-score', 'submitted_at', 'team_id'), 1):
        sec = int((s.submitted_at - cfg.start_at).total_seconds()) if cfg.start_at else ''
        w.writerow([i, csv_safe(s.team.name), s.team.code, s.score, timezone.localtime(s.submitted_at).strftime('%Y-%m-%d %H:%M:%S'),
                    sec, int(s.is_late), int(s.auto), int(s.by_admin), s.receipt])
    return resp
