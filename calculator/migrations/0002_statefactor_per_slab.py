import django.db.models.deletion
from django.db import migrations, models


def clear_state_factors(apps, schema_editor):
    """The old rows are one average-per-category factor; they don't map onto
    a slab, so wipe them here and let seed_fee_data repopulate the correct
    per-slab rows."""
    StateFactor = apps.get_model("calculator", "StateFactor")
    StateFactor.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('calculator', '0001_initial'),
    ]

    operations = [
        migrations.AlterUniqueTogether(
            name='statefactor',
            unique_together=set(),
        ),
        migrations.RunPython(clear_state_factors, migrations.RunPython.noop),
        migrations.AddField(
            model_name='statefactor',
            name='slab',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='state_factors', to='calculator.feeslab', default=1),
            preserve_default=False,
        ),
        migrations.AlterModelOptions(
            name='statefactor',
            options={'ordering': ['consent_type', 'slab__order', 'category__order']},
        ),
        migrations.AlterUniqueTogether(
            name='statefactor',
            unique_together={('slab', 'consent_type', 'category')},
        ),
    ]
