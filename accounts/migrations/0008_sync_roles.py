"""E37 — الدور الرسمي هو accounts.User.role.

أي مستخدم كان User.role و UserProfile.role مختلفين عنده، User.role هو اللي كسب،
والبروفايل اتظبط عليه. الحقل القديم لسه موجود (deprecated) ومش بيتشال في البارت ده.

مش بنلمس is_staff هنا: is_staff صلاحية Django إدارية، مش دور تطبيقي، وممكن حد
يكون staff لسبب تشغيلي مش عشانه مدرس.
"""
from django.db import migrations


def _snapshot_path():
    """ملف بيتكتب قبل التغيير، عشان الرجوع يبقى استرجاع حقيقي مش no-op."""
    from django.conf import settings
    import os
    base = getattr(settings, 'E37_ROLE_SNAPSHOT_DIR', None) or settings.BASE_DIR
    return os.path.join(str(base), 'e37_role_snapshot.json')


def sync_profile_roles(apps, schema_editor):
    import json
    User = apps.get_model('accounts', 'User')
    UserProfile = apps.get_model('courses', 'UserProfile')

    affected = []
    for profile in UserProfile.objects.select_related('user').iterator():
        user_role = getattr(profile.user, 'role', None)
        if user_role and profile.role != user_role:
            affected.append({
                'username': profile.user.username,
                'account_role': user_role,
                'profile_role_before': profile.role,
                'is_staff': bool(getattr(profile.user, 'is_staff', False)),
                'is_superuser': bool(getattr(profile.user, 'is_superuser', False)),
            })
    path = _snapshot_path()
    try:
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(affected, fh, ensure_ascii=False, indent=2)
        print('E37: snapshot of affected users written to %s (%d rows)' % (path, len(affected)))
    except OSError as exc:
        print('E37: could not write the snapshot (%s) — continuing, but rollback will not restore' % exc)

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
