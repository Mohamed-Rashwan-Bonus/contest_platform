from datetime import timedelta
import csv
import json
from functools import wraps

from django.contrib.admin.views.decorators import staff_member_required  # noqa: F401
from django.core.cache import cache
from django.db.models import Avg
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from . import services as S
from .models import ActivityLog, Assignment, Config, Draft, Question, Submission, Team


def body(request):
    try:
        return json.loads(request.body or '{}')
    except ValueError:
        return {}


def client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    return (xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR')) or None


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


def staff_required(fn):
    @wraps(fn)
    def w(request, *a, **k):
        u = request.user
        if not (u.is_authenticated and u.is_staff):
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
    if not (request.user.is_authenticated and request.user.is_staff):
        return redirect('/admin/login/?next=/dashboard/')
    return render(request, 'dashboard.html', {'title': Config.get().title})


# ---------- API الفرق ----------
@require_POST
def login_view(request):
    ip = client_ip(request)
    tkey = 'fail:%s' % ip
    if cache.get(tkey, 0) >= 100:
        return JsonResponse({'error': 'throttled'}, status=429)
    code = str(body(request).get('code', '')).strip().upper().replace(' ', '')
    if code and '-' not in code and len(code) == 8:
        code = code[:4] + '-' + code[4:]
    team = Team.objects.filter(code=code, is_active=True).first() if code else None
    if not team:
        cache.set(tkey, cache.get(tkey, 0) + 1, 300)
        return JsonResponse({'error': 'bad_code'}, status=400)
    # جلسة واحدة نشطة: الدخول من جهاز آخر يلغي الجلسة السابقة
    import secrets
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
    Team.objects.filter(pk=request.team.pk).update(last_seen=timezone.now())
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
    qs = [{'id': a.question_id, 'text': a.question.text, 'code': a.question.code,
           'options': a.question.options} for a in team.assignments.select_related('question')]
    d = Draft.objects.filter(team=team).first()
    return JsonResponse({**state_payload(team, cfg), 'questions': qs, 'draft': d.answers if d else {}})


@require_POST
@team_required
def draft_view(request):
    team, cfg = request.team, Config.get()
    now = timezone.now()
    end = S.team_end(cfg, team)
    if Submission.objects.filter(team=team).exists() or not team.assignments.exists() or \
            not end or now > end + timedelta(seconds=cfg.grace_seconds):
        return JsonResponse({'ok': False})
    Draft.objects.update_or_create(team=team, defaults={'answers': S.clean_answers(team, body(request).get('answers'))})
    Team.objects.filter(pk=team.pk).update(last_seen=now)
    return JsonResponse({'ok': True})


@require_POST
@team_required
def submit_view(request):
    team, cfg = request.team, Config.get()
    old = Submission.objects.filter(team=team).first()
    if old:
        return JsonResponse({'ok': True, 'receipt': old.receipt, 'duplicate': True})
    if not team.assignments.exists():
        return JsonResponse({'error': 'not_started'}, status=409)
    b = body(request)
    now = timezone.now()
    end = S.team_end(cfg, team)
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
                   'start_at': S.ms(cfg.start_at), 'ends_at': S.ms(S.global_end(cfg)),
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
    b = body(request)
    act = b.get('action')
    cfg = Config.get()
    who = request.user.get_username()
    now = timezone.now()
    detail = ''
    if act == 'start_now':
        if b.get('duration'):
            cfg.duration_minutes = max(1, int(b['duration']))
        cfg.status, cfg.start_at, cfg.ended_at = 'active', now, None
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
        count = max(0, min(int(b.get('count') or 0), 1000))
        if not names and not count:
            return JsonResponse({'error': 'empty'}, status=400)
        made = S.create_teams(names, count)
        S.log(who, act, '%d teams' % len(made))
        return JsonResponse({'ok': True, 'created': len(made)})
    elif act == 'reset':
        Submission.objects.all().delete(); Draft.objects.all().delete(); Assignment.objects.all().delete()
        Team.objects.update(started_at=None, extra_seconds=0)
        cfg.status, cfg.ended_at, cfg.start_at, cfg.leaderboard_published = 'not_started', None, None, False
        cache.delete('lb')
        detail = 'reset competition data'
    elif act == 'activate':
        if not cfg.start_at:
            return JsonResponse({'error': 'set_start_first'}, status=400)
        cfg.status, cfg.ended_at = 'active', None
    elif act == 'pause':
        cfg.status = 'paused'
    elif act == 'resume':
        cfg.status = 'active'
    elif act == 'end':
        cfg.status, cfg.ended_at = 'ended', now
    elif act in ('publish', 'unpublish'):
        cfg.leaderboard_published = act == 'publish'
        cache.delete('lb')
    elif act == 'refresh_lb':
        cache.delete('lb')
    elif act == 'settings':
        if 'title' in b:
            cfg.title = str(b['title'])[:120]
        if 'duration' in b:
            cfg.duration_minutes = max(1, int(b['duration']))
        if 'per_team' in b:
            cfg.questions_per_team = max(1, int(b['per_team']))
        if 'grace' in b:
            cfg.grace_seconds = max(0, int(b['grace']))
        if 'start_at' in b:
            dt = parse_datetime(b['start_at']) if b['start_at'] else None
            if dt and timezone.is_naive(dt):
                dt = timezone.make_aware(dt)
            cfg.start_at = dt
        detail = json.dumps({k: b[k] for k in ('title', 'duration', 'grace', 'start_at') if k in b}, ensure_ascii=False)
    elif act == 'extend':
        t = Team.objects.filter(pk=b.get('team_id')).first()
        if not t:
            return JsonResponse({'error': 'no_team'}, status=404)
        t.extra_seconds += int(b.get('minutes', 5)) * 60
        t.save(update_fields=['extra_seconds'])
        detail = '%s +%s min' % (t.name, b.get('minutes', 5))
    elif act == 'accept_draft':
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
        w.writerow([t.name, t.code])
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
def export_csv(request):
    cfg = Config.get()
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="results.csv"'
    resp.write('\ufeff')
    w = csv.writer(resp)
    w.writerow(['rank', 'team', 'code', 'score', 'submitted_at', 'seconds_from_start', 'late', 'auto', 'by_admin', 'receipt'])
    for i, s in enumerate(Submission.objects.select_related('team').order_by('-score', 'submitted_at'), 1):
        sec = int((s.submitted_at - cfg.start_at).total_seconds()) if cfg.start_at else ''
        w.writerow([i, s.team.name, s.team.code, s.score, timezone.localtime(s.submitted_at).strftime('%Y-%m-%d %H:%M:%S'),
                    sec, int(s.is_late), int(s.auto), int(s.by_admin), s.receipt])
    return resp
