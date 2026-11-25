from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _sqlite_tune(sender, connection, **kwargs):
    if connection.vendor == 'sqlite':
        c = connection.cursor()
        c.execute('PRAGMA journal_mode=WAL;')
        c.execute('PRAGMA synchronous=NORMAL;')
        c.execute('PRAGMA busy_timeout=20000;')


class CoreConfig(AppConfig):
    name = 'core'
    verbose_name = 'المسابقة'

    def ready(self):
        connection_created.connect(_sqlite_tune)
