import csv
import io
import json
import os
import tempfile
from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook

from . import services as S
from .models import ActivityLog, Assignment, Config, Draft, Question, Submission, Team
from .views import client_ip, csv_safe


def post(c, url, data=None):
    return c.post(url, json.dumps(data or {}), content_type='application/json')


class Base(TestCase):
    def setUp(self):
        cache.clear()
        for d in (1, 2, 3):
            for i in range(10):
                Question.objects.create(text='q%d-%d' % (d, i), option_a='a', option_b='b', option_c='c',
                                        option_d='d', correct='B', difficulty=d)
        self.cfg = Config.get()
        self.cfg.status = 'active'
        self.cfg.start_at = timezone.now() - timedelta(minutes=1)
        self.cfg.save()
        self.team = Team.objects.create(name='T1', code='AAAA-BBBB')
        self.c = Client(enforce_csrf_checks=False)

    def login(self, c=None, code='AAAA-BBBB'):
        return post(c or self.c, '/api/login', {'code': code})


class FlowTests(Base):
    def test_login_bad_and_good(self):
        self.assertEqual(self.login(code='ZZZZ-ZZZZ').status_code, 400)
        r = self.login()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.login(code='aaaabbbb').status_code, 200)  # تطبيع الكود

    def test_assignment_stable_balanced_and_no_answers_leak(self):
        self.login()
        r1 = post(self.c, '/api/start').json()
        self.assertEqual(len(r1['questions']), 10)
        self.assertNotIn('correct', json.dumps(r1))
        diffs = sorted(Question.objects.get(pk=q['id']).difficulty for q in r1['questions'])
        self.assertEqual(diffs, [1] * 4 + [2] * 4 + [3] * 2)
        r2 = post(self.c, '/api/start').json()
        self.assertEqual([q['id'] for q in r1['questions']], [q['id'] for q in r2['questions']])
        self.assertEqual(Assignment.objects.filter(team=self.team).count(), 10)

    def test_submit_grades_and_is_idempotent(self):
        self.login()
        qs = post(self.c, '/api/start').json()['questions']
        ans = {str(q['id']): 1 for q in qs[:7]}  # B صحيحة = index 1
        ans.update({str(qs[7]['id']): 0, '99999': 1})
        r1 = post(self.c, '/api/submit', {'answers': ans}).json()
        r2 = post(self.c, '/api/submit', {'answers': {}}).json()
        self.assertTrue(r1['ok'])
        self.assertEqual(r1['receipt'], r2['receipt'])
        self.assertEqual(Submission.objects.count(), 1)
        expected = sum(Question.objects.get(pk=q['id']).difficulty for q in qs[:7])
        self.assertEqual(Submission.objects.get().score, expected)

    def test_late_within_grace_flagged_and_after_grace_rejected(self):
        self.login()
        post(self.c, '/api/start')
        self.cfg.start_at = timezone.now() - timedelta(minutes=45, seconds=15)  # انتهى منذ 15 ثانية
        self.cfg.save()
        r = post(self.c, '/api/submit', {'answers': {}})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Submission.objects.get().is_late)
        Submission.objects.all().delete()
        self.cfg.start_at = timezone.now() - timedelta(minutes=60)
        self.cfg.save()
        self.assertEqual(post(self.c, '/api/submit', {'answers': {}}).status_code, 403)

    def test_cannot_start_before_open(self):
        self.cfg.start_at = timezone.now() + timedelta(minutes=5)
        self.cfg.save()
        self.login()
        self.assertEqual(post(self.c, '/api/start').status_code, 409)

    def test_single_session(self):
        self.login()
        other = Client()
        self.login(other)
        r = self.c.get('/api/state')
        self.assertEqual(r.json()['error'], 'replaced')
        self.assertEqual(other.get('/api/state').status_code, 200)

    def test_extra_time_extends_deadline(self):
        self.login()
        post(self.c, '/api/start')
        self.cfg.start_at = timezone.now() - timedelta(minutes=50)
        self.cfg.save()
        Team.objects.filter(pk=self.team.pk).update(extra_seconds=600)
        self.assertEqual(self.c.get('/api/state').json()['phase'], 'running')


class LeaderboardAndAdminTests(Base):
    def test_leaderboard_hidden_then_ordered(self):
        self.assertFalse(self.c.get('/api/leaderboard').json()['published'])
        t2 = Team.objects.create(name='T2', code='CCCC-DDDD')
        c2 = Client()
        for c, code, n in ((self.c, 'AAAA-BBBB', 1), (c2, 'CCCC-DDDD', 10)):
            self.login(c, code)
            qs = post(c, '/api/start').json()['questions']
            post(c, '/api/submit', {'answers': {str(q['id']): 1 for q in qs[:n]}})
        self.cfg.leaderboard_published = True
        self.cfg.save()
        rows = self.c.get('/api/leaderboard').json()['rows']
        self.assertEqual([r['name'] for r in rows], ['T2', 'T1'])
        self.assertEqual(rows[0]['rank'], 1)

    def test_admin_api_requires_staff_and_controls(self):
        self.assertEqual(Client().get('/api/admin/overview').status_code, 403)
        user = User.objects.create_user('boss', password='x', is_staff=True)
        user.groups.add(Group.objects.get(name='contest_organizers'))
        a = Client()
        a.login(username='boss', password='x')
        self.assertEqual(a.get('/api/admin/overview').json()['stats']['teams'], 1)
        self.assertEqual(post(a, '/api/admin/control', {'action': 'extend', 'team_id': self.team.pk, 'minutes': 5, 'confirm': True}).status_code, 200)
        self.team.refresh_from_db()
        self.assertEqual(self.team.extra_seconds, 300)
        post(a, '/api/admin/control', {'action': 'end', 'confirm': True})
        self.assertEqual(Config.get().status, 'ended')
        self.assertEqual(a.get('/dashboard/export.csv').status_code, 200)


class SetupTests(Base):
    def test_fewer_questions_than_required_still_works(self):
        Question.objects.exclude(pk__in=list(Question.objects.values_list('pk', flat=True)[:3])).delete()
        self.login()
        r = post(self.c, '/api/start')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()['questions']), 3)

    def test_no_questions_gives_clear_error(self):
        Question.objects.all().delete()
        self.login()
        r = post(self.c, '/api/start')
        self.assertEqual(r.json()['error'], 'no_questions')

    def test_dashboard_import_teams_reset(self):
        User.objects.create_superuser('boss', email='boss@example.com', password='x')
        a = Client()
        a.login(username='boss', password='x')
        csv_text = 'text,code,a,b,c,d,correct,category,difficulty\nس1,,1,2,3,4,B,x,2\nس2,,1,2,3,4,Z,x,1\n'
        r = post(a, '/api/admin/control', {'action': 'import_questions', 'csv': csv_text}).json()
        self.assertEqual((r['imported'], r['bad_rows']), (1, [3]))
        r = post(a, '/api/admin/control', {'action': 'make_teams', 'count': 4}).json()
        self.assertEqual(r['created'], 4)
        self.assertEqual(Team.objects.count(), 5)
        self.login()
        post(self.c, '/api/start')
        r = post(a, '/api/admin/control', {'action': 'reset'})  # المسابقة جارية: لازم تأكيد صريح
        self.assertEqual((r.status_code, r.json()['error']), (409, 'running_needs_confirm'))
        self.assertEqual(Assignment.objects.count(), 10)
        post(a, '/api/admin/control', {'action': 'reset', 'confirm': True})
        self.assertEqual(Assignment.objects.count(), 0)
        self.assertEqual(Config.get().status, 'not_started')
        self.assertEqual(a.get('/dashboard/teams.csv').status_code, 200)


class AdminMixin:
    def admin(self):
        User.objects.create_superuser('boss', email='boss@example.com', password='x')
        a = Client()
        a.login(username='boss', password='x')
        return a


class PauseTests(AdminMixin, Base):
    def test_pause_freezes_time_and_resume_extends_deadline(self):
        a = self.admin()
        self.cfg.start_at = timezone.now() - timedelta(minutes=10)
        self.cfg.save()
        before = S.global_end(Config.get())
        post(a, '/api/admin/control', {'action': 'pause'})
        cfg = Config.get()
        self.assertEqual(cfg.status, 'paused')
        # أثناء الإيقاف: المتبقي ثابت (النهاية تتحرك مع الساعة)
        t1 = timezone.now() + timedelta(minutes=5)
        self.assertGreaterEqual(S.global_end(cfg, t1), before + timedelta(minutes=4, seconds=59))
        self.login()
        self.assertEqual(self.c.get('/api/state').json()['phase'], 'paused')
        # استئناف بعد 5 دقايق: النهاية تتأخر 5 دقايق بالظبط
        cfg.paused_at = timezone.now() - timedelta(minutes=5)
        cfg.save()
        post(a, '/api/admin/control', {'action': 'resume'})
        cfg = Config.get()
        self.assertEqual((cfg.status, cfg.paused_at), ('active', None))
        self.assertAlmostEqual(cfg.paused_seconds, 300, delta=2)
        self.assertAlmostEqual((S.global_end(cfg) - before).total_seconds(), 300, delta=2)

    def test_pause_resume_state_guards(self):
        a = self.admin()
        self.assertEqual(post(a, '/api/admin/control', {'action': 'resume'}).status_code, 409)
        Config.objects.update(status='not_started')
        self.assertEqual(post(a, '/api/admin/control', {'action': 'pause'}).status_code, 409)


class RobustnessTests(AdminMixin, Base):
    def test_bad_admin_numbers_return_400_not_500(self):
        a = self.admin()
        self.assertEqual(
            post(a, '/api/admin/control', {'action': 'settings', 'duration': 30, 'confirm': True}).status_code,
            409,
        )
        Config.objects.update(status='not_started', start_at=None)
        for payload in ({'action': 'settings', 'duration': 'abc', 'confirm': True}, {'action': 'settings', 'grace': [], 'confirm': True},
                        {'action': 'extend', 'team_id': self.team.pk, 'minutes': 'x', 'confirm': True},
                        {'action': 'settings', 'per_team': None, 'confirm': True}):
            self.assertEqual(post(a, '/api/admin/control', payload).status_code, 400, payload)

    def test_extend_cannot_be_negative(self):
        a = self.admin()
        r = post(a, '/api/admin/control', {'action': 'extend', 'team_id': self.team.pk, 'minutes': -30, 'confirm': True})
        self.assertEqual(r.status_code, 400)
        self.team.refresh_from_db()
        self.assertEqual(self.team.extra_seconds, 0)  # لا يقصّر وقت الفريق

    def test_json_list_body_does_not_crash(self):
        r = self.c.post('/api/login', '[1,2]', content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_submit_without_start_at_is_409(self):
        self.login()
        post(self.c, '/api/start')
        Config.objects.update(start_at=None)
        self.assertEqual(post(self.c, '/api/submit', {'answers': {}}).status_code, 409)

    def test_parallel_assignment_is_safe(self):
        S.assign_questions(self.team, Config.get())
        S.assign_questions(self.team, Config.get())  # الثاني لا يكرر ولا يرمي
        self.assertEqual(self.team.assignments.count(), 10)

    def test_import_dedupes_and_is_atomic(self):
        csv_text = 'text,code,a,b,c,d,correct,category,difficulty\nس1,,1,2,3,4,B,x,2\nس1,,1,2,3,4,B,x,2\n'
        self.assertEqual(S.import_questions_csv(csv_text), (1, []))
        self.assertEqual(S.import_questions_csv(csv_text), (0, []))  # إعادة الرفع لا تكرر
        self.assertEqual(Question.objects.filter(text='س1').count(), 1)

    def test_csv_injection_is_neutralised(self):
        self.assertEqual(csv_safe('=HYPERLINK("x")'), "'=HYPERLINK(\"x\")")
        self.assertEqual(csv_safe('فريق عادي'), 'فريق عادي')
        a = self.admin()
        Team.objects.create(name='=1+1', code='EEEE-FFFF')
        self.assertIn("'=1+1", a.get('/dashboard/teams.csv').content.decode('utf-8'))

    def test_touch_does_not_write_every_request(self):
        self.login()
        t = Team.objects.get(pk=self.team.pk)
        first = t.last_seen
        self.c.get('/api/state')
        self.assertEqual(Team.objects.get(pk=self.team.pk).last_seen, first)  # أقل من 30 ثانية: لا كتابة


class ClientIpTests(TestCase):
    def req(self, xff=None):
        extra = {'REMOTE_ADDR': '10.0.0.1'}
        if xff:
            extra['HTTP_X_FORWARDED_FOR'] = xff
        return RequestFactory().get('/', **extra)

    @override_settings(NUM_PROXIES=0)
    def test_direct_ignores_spoofed_header(self):
        self.assertEqual(client_ip(self.req('6.6.6.6')), '10.0.0.1')

    @override_settings(NUM_PROXIES=1)
    def test_one_proxy_uses_value_added_by_proxy(self):
        self.assertEqual(client_ip(self.req('6.6.6.6, 203.0.113.9')), '203.0.113.9')  # الأولى مزوَّرة من العميل
        self.assertEqual(client_ip(self.req()), '10.0.0.1')


class ThrottleTests(Base):
    @override_settings(LOGIN_FAIL_LIMIT=3)
    def test_login_throttle_kicks_in(self):
        for _ in range(3):
            self.assertEqual(self.login(code='ZZZZ-ZZZZ').status_code, 400)
        self.assertEqual(self.login(code='ZZZZ-ZZZZ').status_code, 429)


class AuditAndEndToEndTests(TestCase):
    def setUp(self):
        cache.clear()
        self.c = Client(enforce_csrf_checks=False)

    def test_settings_log_includes_per_team(self):
        User.objects.create_superuser('boss', email='boss@example.com', password='x')
        a = Client()
        a.login(username='boss', password='x')
        r = post(a, '/api/admin/control', {'action': 'settings', 'per_team': 8, 'duration': 60, 'confirm': True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Config.get().questions_per_team, 8)
        entry = ActivityLog.objects.filter(action='settings').first()
        self.assertIsNotNone(entry)
        logged = json.loads(entry.detail)
        self.assertEqual(logged.get('per_team'), 8)
        self.assertEqual(logged.get('duration'), 60)

    def test_make_teams_command_escapes_csv_formulas(self):
        with tempfile.TemporaryDirectory() as tmp:
            names_path = os.path.join(tmp, 'names.txt')
            out_path = os.path.join(tmp, 'codes.csv')
            with open(names_path, 'w', encoding='utf-8') as f:
                f.write('=CMD()\n+SUM(1,2)\n-1\n@evil\nNormal Team\n')
            stdout = io.StringIO()
            call_command('make_teams', names=names_path, out=out_path, stdout=stdout)
            with open(out_path, encoding='utf-8-sig', newline='') as f:
                rows = list(csv.reader(f))
        self.assertEqual(rows[0], ['team', 'code'])
        self.assertEqual([r[0] for r in rows[1:]], ["'=CMD()", "'+SUM(1,2)", "'-1", "'@evil", 'Normal Team'])

    def test_full_competition_use_case_end_to_end(self):
        # 1. Superuser setup: import balanced bank, create teams, configure settings, start contest
        User.objects.create_superuser('admin', email='admin@example.com', password='x')
        admin = Client()
        admin.login(username='admin', password='x')

        csv_lines = ['text,code,a,b,c,d,correct,category,difficulty']
        for diff, count in ((1, 6), (2, 6), (3, 3)):
            for i in range(count):
                correct = 'ABCD'[(diff + i) % 4]
                csv_lines.append(f'Q{diff}-{i},print({i}),optA,optB,optC,optD,{correct},Algo,{diff}')
        imp = post(admin, '/api/admin/control', {'action': 'import_questions', 'csv': '\n'.join(csv_lines)})
        self.assertEqual((imp.status_code, imp.json()['imported'], imp.json()['bad_rows']), (200, 15, []))

        mk = post(admin, '/api/admin/control', {'action': 'make_teams', 'names': 'Alpha\nBeta\nGamma'})
        self.assertEqual((mk.status_code, mk.json()['created']), (200, 3))

        st_set = post(admin, '/api/admin/control', {
            'action': 'settings', 'title': 'E2E Cup', 'duration': 30, 'per_team': 10, 'grace': 30, 'confirm': True,
        })
        self.assertEqual(st_set.status_code, 200)
        self.assertEqual(post(admin, '/api/admin/control', {'action': 'start_now', 'confirm': True}).status_code, 200)

        # 2. Organizer role permissions check
        org_user = User.objects.create_user('org', password='x', is_staff=True)
        org_user.groups.add(Group.objects.get(name='contest_organizers'))
        org = Client()
        org.login(username='org', password='x')
        self.assertEqual(org.get('/api/admin/overview').status_code, 200)
        self.assertEqual(post(org, '/api/admin/control', {'action': 'settings', 'duration': 15, 'confirm': True}).status_code, 403)
        self.assertEqual(post(org, '/api/admin/control', {'action': 'reset', 'confirm': True}).status_code, 403)

        # 3. Teams log in and start; verify 4/4/2 split and no answer key leakage
        teams = {t.name: (t, Client()) for t in Team.objects.order_by('name')}
        questions_by_team = {}
        for name, (team, client) in teams.items():
            self.assertEqual(post(client, '/api/login', {'code': team.code}).status_code, 200)
            r = post(client, '/api/start')
            self.assertEqual(r.status_code, 200)
            payload = r.json()
            self.assertNotIn('correct', json.dumps(payload))
            qs = payload['questions']
            self.assertEqual(len(qs), 10)
            self.assertEqual(sorted(q['difficulty'] for q in qs), [1] * 4 + [2] * 4 + [3] * 2)
            questions_by_team[name] = qs

        # Helper to build full-score answer map from server key
        def correct_map(qs):
            db_qs = Question.objects.in_bulk([q['id'] for q in qs])
            return {str(q['id']): db_qs[q['id']].correct_index for q in qs}

        alpha_ans = correct_map(questions_by_team['Alpha'])
        beta_ans = correct_map(questions_by_team['Beta'])
        gamma_easy_ans = {
            str(q['id']): Question.objects.get(pk=q['id']).correct_index
            for q in questions_by_team['Gamma'] if q['difficulty'] == 1
        }

        # 4. Draft saving and pause behavior (drafts allowed, final submit blocked while paused)
        self.assertTrue(post(teams['Gamma'][1], '/api/draft', {'answers': gamma_easy_ans}).json()['ok'])
        self.assertEqual(post(org, '/api/admin/control', {'action': 'pause'}).status_code, 200)
        self.assertEqual(post(teams['Alpha'][1], '/api/submit', {'answers': alpha_ans}).status_code, 409)
        self.assertTrue(post(teams['Alpha'][1], '/api/draft', {'answers': alpha_ans}).json()['ok'])
        self.assertEqual(post(org, '/api/admin/control', {'action': 'resume'}).status_code, 200)

        # 5. Alpha submits on time (18 pts); Beta submits in 30s grace window (18 pts, late); Gamma misses grace -> admin accepts draft (4 pts)
        sub_alpha = post(teams['Alpha'][1], '/api/submit', {'answers': alpha_ans})
        self.assertEqual(sub_alpha.status_code, 200)
        self.assertFalse(sub_alpha.json()['late'])

        Config.objects.update(start_at=timezone.now() - timedelta(minutes=30, seconds=10), paused_seconds=0)
        sub_beta = post(teams['Beta'][1], '/api/submit', {'answers': beta_ans})
        self.assertEqual(sub_beta.status_code, 200)
        self.assertTrue(sub_beta.json()['late'])

        Config.objects.update(start_at=timezone.now() - timedelta(minutes=35), paused_seconds=0)
        self.assertEqual(post(teams['Gamma'][1], '/api/submit', {'answers': gamma_easy_ans}).status_code, 403)
        self.assertEqual(
            post(org, '/api/admin/control', {'action': 'accept_draft', 'team_id': teams['Gamma'][0].pk, 'confirm': True}).status_code,
            200,
        )

        # 6. Leaderboard hidden until published, then sorted by score DESC, submitted_at ASC
        self.assertFalse(self.c.get('/api/leaderboard').json()['published'])
        self.assertEqual(post(org, '/api/admin/control', {'action': 'publish'}).status_code, 200)
        lb = self.c.get('/api/leaderboard').json()
        self.assertTrue(lb['published'])
        self.assertEqual([(r['rank'], r['name'], r['score']) for r in lb['rows']], [
            (1, 'Alpha', 18),
            (2, 'Beta', 18),
            (3, 'Gamma', 4),
        ])

        # 7. Verify CSV and Excel exports
        csv_resp = org.get('/dashboard/export.csv')
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('Alpha', csv_resp.content.decode('utf-8-sig'))

        assign_resp = org.get('/dashboard/assignments.csv')
        self.assertEqual(assign_resp.status_code, 200)
        self.assertEqual(len(assign_resp.content.decode('utf-8-sig').splitlines()), 31)  # 1 header + 30 assignments

        xlsx_resp = org.get('/dashboard/export.xlsx')
        self.assertEqual(xlsx_resp.status_code, 200)
        wb = load_workbook(io.BytesIO(xlsx_resp.content))
        ws = wb.active
        self.assertEqual(ws.max_row, 4)
        self.assertEqual([ws.cell(row=r, column=2).value for r in (2, 3, 4)], ['Alpha', 'Beta', 'Gamma'])
        self.assertEqual([ws.cell(row=r, column=4).value for r in (2, 3, 4)], [18, 18, 4])


class LanDeploymentAndResilienceTests(Base):
    def test_health_and_operational_headers(self):
        r = self.c.get('/api/health', HTTP_X_REQUEST_ID='probe-123')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])
        self.assertEqual(r.json()['db'], 'ok')
        self.assertEqual(r['X-Request-ID'], 'probe-123')
        self.assertIn('no-store', r['Cache-Control'])

        r2 = self.c.get('/api/leaderboard', HTTP_X_REQUEST_ID='bad id with spaces!!')
        self.assertTrue(r2['X-Request-ID'].startswith('req-'))
        self.assertIn('no-store', r2['Cache-Control'])

    def test_draft_revisions_ignore_stale_and_merge_monotonically(self):
        self.login()
        qs = post(self.c, '/api/start').json()['questions']
        q1, q2 = str(qs[0]['id']), str(qs[1]['id'])

        # Save initial revision 2 for q1 and revision 1 for q2
        r1 = post(self.c, '/api/draft', {'answers': {q1: 2, q2: 0}, 'revisions': {q1: 2, q2: 1}})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()['answers'], {q1: 2, q2: 0})
        self.assertEqual(r1.json()['revisions'], {q1: 2, q2: 1})

        # Out-of-order stale retry for q1 (rev 1 < 2) must NOT overwrite q1, while rev 2 on q2 must apply
        r2 = post(self.c, '/api/draft', {'answers': {q1: 0, q2: 3}, 'revisions': {q1: 1, q2: 2}})
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()['answers'], {q1: 2, q2: 3})
        self.assertEqual(r2.json()['revisions'], {q1: 2, q2: 2})

        # Re-login / start returns persisted draft + revisions for client reconciliation
        r_start = post(self.c, '/api/start').json()
        self.assertEqual(r_start['draft'], {q1: 2, q2: 3})
        self.assertEqual(r_start['draft_revisions'], {q1: 2, q2: 2})

    @override_settings(DRAFT_RATE_LIMIT=2, SUBMIT_RATE_LIMIT=2)
    def test_draft_and_submit_rate_limits(self):
        self.login()
        qs = post(self.c, '/api/start').json()['questions']
        qid = str(qs[0]['id'])
        self.assertEqual(post(self.c, '/api/draft', {'answers': {qid: 1}, 'revisions': {qid: 1}}).status_code, 200)
        self.assertEqual(post(self.c, '/api/draft', {'answers': {qid: 2}, 'revisions': {qid: 2}}).status_code, 200)
        self.assertEqual(post(self.c, '/api/draft', {'answers': {qid: 3}, 'revisions': {qid: 3}}).status_code, 429)

        self.assertEqual(post(self.c, '/api/submit', {'answers': {qid: 1}}).status_code, 200)
        self.assertEqual(post(self.c, '/api/submit', {'answers': {qid: 1}}).status_code, 200)
        self.assertEqual(post(self.c, '/api/submit', {'answers': {qid: 1}}).status_code, 429)

    def test_host_resource_limit_calculator_caps_cpu_and_free_ram(self):
        from scripts.lan_ctl import calculate_host_limits

        # Case 1: 16 GB total RAM, 8 GB free RAM (Windows using 50%), 8 CPU cores
        lim = calculate_host_limits(total_ram_mb=16384, avail_ram_mb=8192, cpu_cores=8)
        # Project RAM cap <= 80% of free RAM (6553 MB) and <= 80% of total RAM
        self.assertLessEqual(lim['web_mem_mb'] + lim['db_mem_mb'], int(8192 * 0.80))
        self.assertLessEqual(round(lim['web_cpus'] + lim['db_cpus'], 2), round(8 * 0.85, 2))
        self.assertGreaterEqual(lim['web_threads'], 8)
        self.assertLessEqual(lim['web_threads'], 32)

        # Case 2: Insufficient free RAM fails clearly
        with self.assertRaises(ValueError):
            calculate_host_limits(total_ram_mb=8192, avail_ram_mb=500, cpu_cores=4)
