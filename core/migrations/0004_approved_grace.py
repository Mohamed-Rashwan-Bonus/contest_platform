from django.db import migrations, models


def set_approved_grace(apps, schema_editor):
    Config = apps.get_model('core', 'Config')
    Config.objects.filter(pk=1).update(grace_seconds=30)


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0003_organizer_group'),
    ]

    operations = [
        migrations.AlterField(
            model_name='config',
            name='grace_seconds',
            field=models.PositiveIntegerField(default=30, verbose_name='فترة السماح بالثواني'),
        ),
        migrations.RunPython(set_approved_grace, migrations.RunPython.noop),
    ]
