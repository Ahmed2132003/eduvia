import ast
import json

from django.db import migrations, models


def to_json(value):
    for parser in (json.loads, ast.literal_eval):
        try:
            result = json.loads(json.dumps(parser(value), allow_nan=False))
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            continue
        if isinstance(result, (dict, list)):
            return result
    return {}


def convert_reports(apps, schema_editor):
    PerformanceReport = apps.get_model('performance_analysis', 'PerformanceReport')
    reports = PerformanceReport.objects.using(schema_editor.connection.alias)

    for report in reports.iterator():
        report.performance_summary_json = to_json(report.performance_summary)
        report.recommendations_json = to_json(report.recommendations)
        report.save(update_fields=['performance_summary_json', 'recommendations_json'])


class Migration(migrations.Migration):

    dependencies = [
        ('performance_analysis', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='performancereport',
            name='performance_summary_json',
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name='performancereport',
            name='recommendations_json',
            field=models.JSONField(default=dict),
        ),
        migrations.RunPython(convert_reports, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='performancereport',
            name='performance_summary',
        ),
        migrations.RemoveField(
            model_name='performancereport',
            name='recommendations',
        ),
        migrations.RenameField(
            model_name='performancereport',
            old_name='performance_summary_json',
            new_name='performance_summary',
        ),
        migrations.RenameField(
            model_name='performancereport',
            old_name='recommendations_json',
            new_name='recommendations',
        ),
    ]
