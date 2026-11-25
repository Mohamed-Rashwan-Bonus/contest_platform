from django.conf import settings
from django.db import migrations


def create_organizer_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.get_or_create(name='contest_organizers')


def remove_organizer_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name='contest_organizers').delete()


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0002_config_pause'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(create_organizer_group, remove_organizer_group),
    ]
