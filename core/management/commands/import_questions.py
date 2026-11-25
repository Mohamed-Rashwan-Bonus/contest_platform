from django.core.management.base import BaseCommand
from core.services import import_questions_csv


class Command(BaseCommand):
    help = 'استيراد أسئلة من CSV بالأعمدة: text,code,a,b,c,d,correct,category,difficulty'

    def add_arguments(self, p):
        p.add_argument('path')

    def handle(self, *a, **o):
        n, bad = import_questions_csv(open(o['path'], encoding='utf-8-sig').read())
        self.stdout.write('تم استيراد %d سؤال%s' % (n, ' (صفوف بها مشاكل: %s)' % bad if bad else ''))
