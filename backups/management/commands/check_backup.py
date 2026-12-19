from django.core.management.base import BaseCommand, CommandError

from backups.management.commands.backup_site import notify_staff
from backups.models import BackupRun


class Command(BaseCommand):
    help = 'يتحقق من وجود نسخة احتياطية ناجحة خلال آخر 36 ساعة وينبه المشرفين إن لم توجد.'

    def handle(self, *args, **options):
        last = (BackupRun.objects
                .filter(status=BackupRun.Status.SUCCESS, finished_at__isnull=False)
                .order_by('-finished_at').first())
        if last is not None and last.is_recent_success:
            self.stdout.write('آخر نسخة احتياطية ناجحة: %s' % last.finished_at.isoformat())
            return

        self.stdout.write('لا توجد نسخة احتياطية ناجحة خلال آخر 36 ساعة')
        notify_staff(
            'لا توجد نسخة احتياطية حديثة',
            'لم تنجح أي عملية نسخ احتياطي خلال آخر 36 ساعة. يرجى فحص الخادم وسجل النسخ الاحتياطي.',
        )
        raise CommandError('No successful backup within 36 hours.')
