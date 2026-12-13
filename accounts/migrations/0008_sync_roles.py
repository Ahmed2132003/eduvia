"""E37 — الدور الرسمي هو accounts.User.role.

أي مستخدم كان User.role و UserProfile.role مختلفين عنده، User.role هو اللي كسب،
والبروفايل اتظبط عليه. الحقل القديم لسه موجود (deprecated) ومش بيتشال في البارت ده.

مش بنلمس is_staff هنا: is_staff صلاحية Django إدارية، مش دور تطبيقي، وممكن حد
يكون staff لسبب تشغيلي مش عشانه مدرس.
"""
from django.db import migrations


def sync_profile_roles(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    UserProfile = apps.get_model('courses', 'UserProfile')
    fixed = 0
    for profile in UserProfile.objects.select_related('user').iterator():
        user_role = getattr(profile.user, 'role', None)
        if user_role and profile.role != user_role:
            profile.role = user_role
            profile.save(update_fields=['role'])
            fixed += 1
    print('E37: profile roles synced to accounts.User.role: %d' % fixed)


def noop(apps, schema_editor):
    """الرجوع مش بيرجّع القيم القديمة — مفيش سجل تاريخي ليها."""


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0006_remove_subscription_fields'),
        ('courses', '0024_video_upload_processing'),
    ]

    operations = [
        migrations.RunPython(sync_profile_roles, noop),
    ]
