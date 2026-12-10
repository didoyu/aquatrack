from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("detection", "0002_phase2prediction"),
    ]

    operations = [
        migrations.AlterField(
            model_name="phase2prediction",
            name="model_version",
            field=models.CharField(
                default="phase2_actual_isolation_forest",
                max_length=80,
            ),
        ),
    ]
