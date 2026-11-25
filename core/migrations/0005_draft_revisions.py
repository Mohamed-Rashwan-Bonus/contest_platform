from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0004_approved_grace'),
    ]

    operations = [
        migrations.AddField(
            model_name='draft',
            name='revisions',
            field=models.JSONField(default=dict),
        ),
    ]
