import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase
from django.utils import timezone

from .models import Assignment, Config, Question, Submission, Team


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
        self.assertEqual(Submission.objects.get().score, 7)

    def test_late_within_grace_flagged_and_after_grace_rejected(self):
        self.login()
        post(self.c, '/api/start')
        self.cfg.start_at = timezone.now() - timedelta(minutes=46)  # انتهى منذ دقيقة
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
        for c, code, n in ((self.c, 'AAAA-BBBB', 3), (c2, 'CCCC-DDDD', 5)):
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
        User.objects.create_user('boss', password='x', is_staff=True)
        a = Client()
        a.login(username='boss', password='x')
        self.assertEqual(a.get('/api/admin/overview').json()['stats']['teams'], 1)
        self.assertEqual(post(a, '/api/admin/control', {'action': 'extend', 'team_id': self.team.pk, 'minutes': 5}).status_code, 200)
        self.team.refresh_from_db()
        self.assertEqual(self.team.extra_seconds, 300)
        post(a, '/api/admin/control', {'action': 'end'})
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
        User.objects.create_user('boss', password='x', is_staff=True)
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
        post(a, '/api/admin/control', {'action': 'reset'})
        self.assertEqual(Assignment.objects.count(), 0)
        self.assertEqual(Config.get().status, 'not_started')
        self.assertEqual(a.get('/dashboard/teams.csv').status_code, 200)
