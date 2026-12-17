from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("detection", "0003_phase2_isolation_forest_default"),
    ]

    operations = [
        migrations.AlterField(
            model_name="alertnotification",
            name="alert_type",
            field=models.CharField(
                choices=[
                    ("early_warning", "Early warning (edge)"),
                    ("stage1", "Stage 1 warning"),
                    ("stage2", "Stage 2 critical"),
                    ("resolved", "Leak event ended"),
                    ("device_offline", "Device offline"),
                    ("device_online", "Device back online"),
                    ("pressure_mismatch", "Pressure-flow mismatch"),
                ],
                max_length=20,
            ),
        ),
    ]
