import secrets

from django.db import migrations, models

import apps.receipts.models


def fill_tokens(apps, schema_editor):
    Receipt = apps.get_model("receipts", "Receipt")
    for receipt in Receipt.objects.all():
        receipt.access_token = secrets.token_urlsafe(32)
        receipt.save(update_fields=["access_token"])


class Migration(migrations.Migration):

    dependencies = [
        ("receipts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="receipt",
            name="access_token",
            field=models.CharField(max_length=64, null=True, editable=False),
        ),
        migrations.RunPython(fill_tokens, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="receipt",
            name="access_token",
            field=models.CharField(
                default=apps.receipts.models.generate_access_token,
                editable=False, max_length=64, unique=True,
            ),
        ),
    ]
