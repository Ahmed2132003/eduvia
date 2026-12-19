from django.db import migrations, models
from django.db.models import OuterRef, Subquery


def backfill_group_values(apps, schema_editor):
    """Copy price and seats from each group's current plan: one UPDATE per column."""
    TeacherGroup = apps.get_model('groups', 'TeacherGroup')
    GroupCapacityPlan = apps.get_model('groups', 'GroupCapacityPlan')

    with_plan = TeacherGroup.objects.filter(current_plan__isnull=False)

    with_plan.update(
        monthly_price=Subquery(
            GroupCapacityPlan.objects.filter(pk=OuterRef('current_plan_id'))
            .values('monthly_price')[:1]
        )
    )
    with_plan.update(
        max_students=Subquery(
            GroupCapacityPlan.objects.filter(pk=OuterRef('current_plan_id'))
            .values('max_students')[:1]
        )
    )


class Migration(migrations.Migration):

    dependencies = [
        ('groups', '0017_grouptodoitem_reminder_sent'),
    ]

    operations = [
        migrations.AddField(
            model_name='teachergroup',
            name='monthly_price',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=8, null=True),
        ),
        migrations.AddField(
            model_name='teachergroup',
            name='max_students',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        # Reverse is a no-op: reversing the AddField operations drops the columns.
        migrations.RunPython(backfill_group_values, migrations.RunPython.noop),
    ]
