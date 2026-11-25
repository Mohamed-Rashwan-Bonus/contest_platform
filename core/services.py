import random
import secrets
from datetime import timedelta

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone

from .models import ActivityLog, Assignment, Config, Draft, Question, Submission, Team

CODE_ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'


def ms(dt):
    return int(dt.timestamp() * 1000) if dt else None


def csv_safe(v):
    """يمنع CSV/Formula injection عند فتح الملف في Excel."""
    v = '' if v is None else str(v)
    return "'" + v if v[:1] in ('=', '+', '-', '@', '\t', '\r') else v


def new_code():
    r = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    return r[:4] + '-' + r[4:]


def new_receipt():
    return 'EPS-%s-%s' % (secrets.token_hex(2).upper(), secrets.token_hex(2).upper())


def log(actor, action, detail=''):
    ActivityLog.objects.create(actor=str(actor)[:80], action=action, detail=detail[:300])


def global_end(cfg, now=None):
    """نهاية المسابقة. الإيقاف المؤقت يجمّد الوقت: كل ثانية توقف تُضاف للنهاية."""
    if not cfg.start_at:
        return None
    paused = cfg.paused_seconds
    if cfg.paused_at:  # إيقاف جارٍ الآن: النهاية تتحرك مع الساعة فيبقى المتبقي ثابتًا
        paused += max(0, int(((now or timezone.now()) - cfg.paused_at).total_seconds()))
    scheduled = cfg.start_at + timedelta(minutes=cfg.duration_minutes, seconds=paused)
    return min(cfg.ended_at, scheduled) if cfg.ended_at else scheduled


def team_end(cfg, team, now=None):
    g = global_end(cfg, now)
    return g + timedelta(seconds=team.extra_seconds) if g else None


def phase(cfg, team=None, now=None):
    """waiting | running | paused | closed  (الوقت دائماً من السيرفر)"""
    now = now or timezone.now()
    if cfg.status == 'ended':
        return 'closed'
    if cfg.status == 'not_started' or not cfg.start_at or now < cfg.start_at:
        return 'waiting'
    if cfg.status == 'paused':
        return 'paused'
    end = team_end(cfg, team, now) if team else global_end(cfg, now)
    if now >= end:
        return 'closed'
    return 'running'


def assign_questions(team, cfg):
    """توزيع ثابت: متوازن حسب الصعوبة وأقل الأسئلة استخدامًا أولًا، ثم يتثبت ولا يتغير."""
    try:
        with transaction.atomic():
            if team.assignments.exists():
                return
            usage = {r['question_id']: r['c'] for r in
                     Assignment.objects.values('question_id').annotate(c=Count('id'))}
            qs = list(Question.objects.filter(is_active=True))
            n = min(cfg.questions_per_team, len(qs))  # لو الأسئلة أقل من المطلوب نستخدم المتاح
            if n == 0:
                raise ValueError('not enough questions')
            rnd = random.SystemRandom()
            rnd.shuffle(qs)
            qs.sort(key=lambda q: usage.get(q.id, 0))
            hard = n // 5
            easy = (n - hard + 1) // 2
            want = {1: easy, 2: n - hard - easy, 3: hard}
            chosen = []
            for d, k in want.items():
                chosen += [q for q in qs if q.difficulty == d][:k]
            if len(chosen) < n:
                chosen += [q for q in qs if q not in chosen][:n - len(chosen)]
            rnd.shuffle(chosen)
            Assignment.objects.bulk_create(
                [Assignment(team=team, question=q, position=i) for i, q in enumerate(chosen)])
    except IntegrityError:
        pass  # طلب متوازي (ضغطتين على "ابدأ") وزّع الأسئلة قبلنا: التوزيع الموجود هو المعتمد


def clean_answers(team, answers):
    ids = set(team.assignments.values_list('question_id', flat=True))
    out = {}
    if isinstance(answers, dict):
        for k, v in answers.items():
            try:
                qid, v = int(k), int(v)
            except (TypeError, ValueError):
                continue
            if qid in ids and 0 <= v <= 3:
                out[str(qid)] = v
    return out


def clean_revisions(team, revisions):
    ids = set(team.assignments.values_list('question_id', flat=True))
    out = {}
    if isinstance(revisions, dict):
        for k, v in revisions.items():
            if isinstance(v, bool):
                continue
            try:
                qid, rev = int(k), int(v)
            except (TypeError, ValueError):
                continue
            if qid in ids and rev >= 1:
                out[str(qid)] = rev
    return out


def save_draft_atomic(team, answers, revisions=None):
    """يحفظ المسودة ذريًا مع دمج رقم المراجعة لكل سؤال لمنع الكتابة القديمة فوق الأحدث."""
    cleaned_ans = clean_answers(team, answers)
    has_revs = isinstance(revisions, dict)
    cleaned_revs = clean_revisions(team, revisions) if has_revs else {}
    with transaction.atomic():
        locked = Team.objects.select_for_update().filter(pk=team.pk).first()
        if not locked:
            return {}, {}
        draft, created = Draft.objects.select_for_update().get_or_create(team=team)
        cur_ans = dict(draft.answers or {})
        cur_revs = {}
        for k, v in (draft.revisions or {}).items():
            try:
                cur_revs[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
        changed = False
        for qid, choice in cleaned_ans.items():
            old_rev = cur_revs.get(qid, 0)
            if has_revs and qid in cleaned_revs:
                inc_rev = cleaned_revs[qid]
                if inc_rev < old_rev:
                    continue
                if cur_ans.get(qid) != choice or cur_revs.get(qid) != inc_rev:
                    cur_ans[qid] = choice
                    cur_revs[qid] = inc_rev
                    changed = True
            else:
                new_rev = old_rev + 1
                if cur_ans.get(qid) != choice or cur_revs.get(qid) != new_rev:
                    cur_ans[qid] = choice
                    cur_revs[qid] = new_rev
                    changed = True
        if changed or created:
            draft.answers = cur_ans
            draft.revisions = cur_revs
            draft.save(update_fields=['answers', 'revisions', 'updated_at'])
        return cur_ans, cur_revs


def grade(team, answers):
    key = {
        a.question_id: (a.question.correct_index, a.question.difficulty)
        for a in team.assignments.select_related('question')
    }
    # Approved scoring: easy=1, medium=2, hard=3; wrong or blank=0.
    return sum(
        key[int(qid)][1] for qid, selected in answers.items()
        if int(qid) in key and key[int(qid)][0] == selected
    )


def make_submission(team, answers, auto=False, late=False, ip=None, by_admin=False):
    """idempotent: فريق واحد = تسليم واحد. المحاولة الثانية ترجع نفس الإيصال."""
    answers = clean_answers(team, answers)
    try:
        with transaction.atomic():
            sub = Submission.objects.create(
                team=team, answers=answers, score=grade(team, answers), auto=auto, is_late=late,
                by_admin=by_admin, receipt=new_receipt(), ip=ip, submitted_at=timezone.now())
        return sub, True
    except IntegrityError:
        return Submission.objects.get(team=team), False


def leaderboard(force=False):
    """يُحسب مرة كل 3 دقائق ويُخزَّن في cache."""
    data = None if force else cache.get('lb')
    if data:
        return data
    cfg = Config.get()
    rows = []
    for s in Submission.objects.select_related('team').order_by('-score', 'submitted_at', 'team_id'):
        sec = int((s.submitted_at - cfg.start_at).total_seconds()) if cfg.start_at else None
        rows.append({'name': s.team.name, 'score': s.score,
                     'seconds': max(sec, 0) if sec is not None else None})
    for i, r in enumerate(rows, 1):
        r['rank'] = i
    data = {'rows': rows, 'updated_at': ms(timezone.now()), 'total_teams': Team.objects.count()}
    cache.set('lb', data, 180)
    return data


def import_questions_csv(text):
    """يستورد أسئلة من نص CSV: text,code,a,b,c,d,correct,category,difficulty
    الاستيراد كله أو لا شيء (atomic)، والسؤال المطابق تمامًا لسؤال موجود يُتخطّى فلا يتكرر عند إعادة الرفع."""
    import csv
    import io
    rd = csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    cols = {(f or '').strip().lower() for f in (rd.fieldnames or [])}
    if not {'text', 'a', 'b', 'c', 'd', 'correct'} <= cols:
        raise ValueError('missing_columns')
    sig = lambda t, c, a, b, cc, d, k: (t, c, a, b, cc, d, k)  # noqa: E731
    seen = {sig(q.text, q.code, q.option_a, q.option_b, q.option_c, q.option_d, q.correct)
            for q in Question.objects.all()}
    new, bad = [], []
    for i, r in enumerate(rd, 2):
        r = {(k or '').strip().lower(): (v or '').strip() for k, v in r.items() if k is not None}
        c = r.get('correct', '').upper()
        if c in ('1', '2', '3', '4'):
            c = 'ABCD'[int(c) - 1]
        if not r.get('text') or len(c) != 1 or c not in 'ABCD':
            bad.append(i)
            continue
        try:
            d = min(3, max(1, int(r.get('difficulty') or 1)))
        except ValueError:
            d = 1
        key = sig(r['text'], r.get('code', ''), r.get('a', ''), r.get('b', ''), r.get('c', ''), r.get('d', ''), c)
        if key in seen:
            continue
        seen.add(key)
        new.append(Question(text=r['text'], code=r.get('code', ''), option_a=r['a'], option_b=r['b'],
                            option_c=r['c'], option_d=r['d'], correct=c,
                            category=r.get('category', ''), difficulty=d))
    with transaction.atomic():
        Question.objects.bulk_create(new)
    return len(new), bad


def create_teams(names=None, count=0):
    names = [n.strip() for n in (names or []) if n.strip()]
    if not names:
        start = Team.objects.count()
        names = ['فريق %03d' % (start + i) for i in range(1, count + 1)]
    out = []
    for nm in names:
        while True:
            c = new_code()
            if not Team.objects.filter(code=c).exists():
                break
        Team.objects.create(name=nm[:120], code=c)
        out.append((nm, c))
    return out
