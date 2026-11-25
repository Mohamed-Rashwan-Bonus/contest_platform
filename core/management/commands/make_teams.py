import csv
from django.core.management.base import BaseCommand
from core.models import Team
from core.services import csv_safe, new_code


class Command(BaseCommand):
    help = 'إنشاء فرق وأكواد دخول: --count 200 أو --names names.txt (اسم في كل سطر). يطبع الأكواد في ملف CSV'

    def add_arguments(self, p):
        p.add_argument('--count', type=int, default=0)
        p.add_argument('--names', default='')
        p.add_argument('--out', default='team_codes.csv')

    def handle(self, *a, **o):
        if o['names']:
            names = [l.strip() for l in open(o['names'], encoding='utf-8') if l.strip()]
        else:
            names = ['Team %03d' % i for i in range(1, o['count'] + 1)]
        rows = []
        for n in names:
            while True:
                c = new_code()
                if not Team.objects.filter(code=c).exists():
                    break
            Team.objects.create(name=n, code=c)
            rows.append((csv_safe(n), c))
        with open(o['out'], 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['team', 'code'])
            w.writerows(rows)
        self.stdout.write('تم إنشاء %d فريق وحفظ الأكواد في %s' % (len(rows), o['out']))
