from django.db import migrations

BADGES = [
    ('first_lesson', 'أول درس', 'أكملت أول درس لك.', 'fas fa-book-open', 10),
    ('streak_7', 'سبعة أيام متتالية', 'نشطت سبعة أيام متتالية.', 'fas fa-fire', 20),
    ('first_assignment', 'أول واجب', 'سلّمت أول واجب لك.', 'fas fa-file-signature', 30),
    ('first_certificate', 'أول شهادة', 'حصلت على أول شهادة لك.', 'fas fa-certificate', 40),
]


def create_badges(apps, schema_editor):
    Badge = apps.get_model('gamification', 'Badge')
    for code, name, description, icon, order in BADGES:
        Badge.objects.get_or_create(code=code, defaults={
            'name_ar': name, 'description': description, 'icon': icon, 'sort_order': order})


def remove_badges(apps, schema_editor):
    apps.get_model('gamification', 'Badge').objects.filter(
        code__in=[b[0] for b in BADGES]).delete()


class Migration(migrations.Migration):

    dependencies = [('gamification', '0001_initial')]

    operations = [migrations.RunPython(create_badges, remove_badges)]
