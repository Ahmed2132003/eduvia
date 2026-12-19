import os
import re
import shutil
import subprocess

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from backups.models import BackupRun
from notifications.models import Notification
from notifications.services import safe_notify

# External commands, kept here so tests can patch them.
PG_DUMP_CMD = 'pg_dump'
TAR_CMD = 'tar'

DEFAULT_OUTPUT_DIR = '/var/backups/eduvia'
# Closest confirmed existing kind; replace with the general kind if you prefer.
NOTIFY_KIND = Notification.Kind.PAYMENT

STAMP_RE = re.compile(r'^\d{8}-\d{6}$')

STEP_PREPARE = 'تجهيز مجلد النسخ الاحتياطي'
STEP_DATABASE = 'نسخ قاعدة البيانات'
STEP_MEDIA = 'نسخ ملفات الوسائط'


def notify_staff(title, body):
    """Notify every staff user. safe_notify never raises."""
    User = get_user_model()

    for user in User.objects.filter(is_staff=True):
        safe_notify(user, NOTIFY_KIND, title, body)


def _db_params():
    """Connection parameters from settings.DATABASES['default']."""
    db = settings.DATABASES['default']
    if 'postgresql' not in db.get('ENGINE', ''):
        raise CommandError('backup_site supports only the PostgreSQL backend.')
    return {
        'name': db.get('NAME'),
        'user': db.get('USER'),
        'password': db.get('PASSWORD'),
        'host': db.get('HOST'),
        'port': db.get('PORT'),
    }


def prune_old_sets(output_dir, keep, current_folder):
    """Delete backup folders beyond the newest `keep`.

    Only folders named YYYYmmdd-HHMMSS are considered. The folder just
    written is never deleted. Returns the list of removed folder names.
    """
    names = sorted(
        (n for n in os.listdir(output_dir)
         if STAMP_RE.match(n)
         and os.path.isdir(os.path.join(output_dir, n))
         and not os.path.islink(os.path.join(output_dir, n))),
        reverse=True,
    )
    current_name = os.path.basename(os.path.normpath(current_folder))

    removed = []
    for name in names[keep:]:
        if name == current_name:
            continue
        shutil.rmtree(os.path.join(output_dir, name))
        removed.append(name)
    return removed


def _mb(num_bytes):
    return '%.1f' % (num_bytes / 1048576.0)


class Command(BaseCommand):
    help = 'نسخ احتياطي لقاعدة البيانات وملفات الوسائط (pg_dump + tar).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--output-dir', default=None,
            help='Backup root. Default: settings.BACKUP_DIR if defined, else %s.' % DEFAULT_OUTPUT_DIR,
        )
        parser.add_argument('--keep', type=int, default=7,
                            help='Number of backup sets to keep (default 7).')
        parser.add_argument('--skip-media', action='store_true',
                            help='Do not archive MEDIA_ROOT.')
        parser.add_argument('--database-only', action='store_true',
                            help='Same as --skip-media.')

    def handle(self, *args, **options):
        output_dir = options['output_dir'] or getattr(settings, 'BACKUP_DIR', DEFAULT_OUTPUT_DIR)
        keep = options['keep']
        if keep < 1:

            raise CommandError('--keep must be at least 1.')
        skip_media = options['skip_media'] or options['database_only']

        run = BackupRun.objects.create()
        step = STEP_PREPARE
        folder = None
        folder_created = False
        try:
            stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
            os.makedirs(output_dir, exist_ok=True)
            folder = os.path.join(output_dir, stamp)
            os.mkdir(folder, 0o700)  # raises if it already exists
            folder_created = True

            step = STEP_DATABASE
            db_path = os.path.join(folder, 'eduvia-%s.sql.gz' % stamp)
            self._dump_database(db_path)
            run.database_path = db_path
            run.database_bytes = os.path.getsize(db_path)

            warning = ''
            if not skip_media:
                step = STEP_MEDIA
                media_root = settings.MEDIA_ROOT
                if os.path.isdir(media_root):
                    media_path = os.path.join(folder, 'media-%s.tar.gz' % stamp)
                    subprocess.run(
                        [TAR_CMD, '--warning=no-file-changed', '-czf', media_path,
                         '-C', str(media_root), '.'],
                        check=True, capture_output=True, text=True,
                    )
                    run.media_path = media_path

                    run.media_bytes = os.path.getsize(media_path)
                else:
                    warning = 'تحذير: مجلد الوسائط غير موجود (%s) وتم تخطيه' % media_root

            run.status = BackupRun.Status.SUCCESS
            run.finished_at = timezone.now()
            run.error = warning
            run.save()
        except Exception as exc:
            self._fail(run, step, exc, folder if folder_created else None)
            raise CommandError('Backup failed at step "%s": %s' % (step, run.error)) from exc

        try:
            prune_old_sets(output_dir, keep, folder)
        except Exception as exc:  # the backup itself succeeded
            self.stderr.write('تحذير: تعذر حذف النسخ القديمة: %s' % exc)

        if run.media_path:
            summary = 'تم النسخ الاحتياطي في %s: قاعدة البيانات %s م.ب وملفات الوسائط %s م.ب' % (
                folder, _mb(run.database_bytes), _mb(run.media_bytes))
        else:
            summary = 'تم النسخ الاحتياطي في %s: قاعدة البيانات %s م.ب (بدون ملفات الوسائط)' % (
                folder, _mb(run.database_bytes))
        self.stdout.write(summary)
        if warning:
            self.stderr.write(warning)

    def _dump_database(self, path):
        params = _db_params()
        cmd = [PG_DUMP_CMD, '--format=plain', '--no-owner', '-Z', '6', '--file', path]
        if params.get('host'):
            cmd += ['--host', str(params['host'])]

        if params.get('port'):
            cmd += ['--port', str(params['port'])]
        if params.get('user'):
            cmd += ['--username', str(params['user'])]
        cmd += ['--dbname', str(params['name'])]
        env = os.environ.copy()
        if params.get('password'):
            env['PGPASSWORD'] = str(params['password'])  # never on the command line
        subprocess.run(cmd, check=True, capture_output=True, text=True, env=env)

    def _fail(self, run, step, exc, created_folder):
        if isinstance(exc, subprocess.CalledProcessError):
            detail = 'exit code %s: %s' % (exc.returncode, (exc.stderr or '').strip())
        else:
            detail = str(exc) or exc.__class__.__name__
        run.status = BackupRun.Status.FAILED
        run.finished_at = timezone.now()
        run.error = detail
        run.save()
        if created_folder:
            # Only the partial folder this run created; never an older set.
            shutil.rmtree(created_folder, ignore_errors=True)
        notify_staff(
            'فشل النسخ الاحتياطي للموقع',
            'فشلت خطوة «%s» أثناء النسخ الاحتياطي اليومي. تفاصيل الخطأ: %s' % (step, detail[:500]),
        )
