import os
import shutil
import subprocess
import tempfile
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from backups.management.commands import backup_site
from backups.models import BackupRun


class BackupTestBase(TestCase):
    dump_error = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.out = os.path.join(self.tmp, 'out')
        self.media = os.path.join(self.tmp, 'media')
        os.makedirs(self.media)
        with open(os.path.join(self.media, 'a.txt'), 'w') as fh:
            fh.write('hello')

        ov = override_settings(MEDIA_ROOT=self.media)
        ov.enable()

        self.addCleanup(ov.disable)

        self.calls = []
        patchers = [
            mock.patch.object(backup_site, '_db_params', return_value={
                'name': 'db', 'user': 'u', 'password': 'secret', 'host': 'h', 'port': '5432'}),
            mock.patch.object(backup_site, 'safe_notify'),
            mock.patch.object(backup_site.subprocess, 'run', side_effect=self.fake_run),
        ]
        self.notify = None
        for p in patchers:
            m = p.start()
            self.addCleanup(p.stop)
            if p.attribute == 'safe_notify':
                self.notify = m

        User = get_user_model()
        self.staff = [
            User.objects.create_user(username='staff1', is_staff=True),
            User.objects.create_user(username='staff2', is_staff=True),
        ]
        self.regular = User.objects.create_user(username='regular')

    def fake_run(self, cmd, **kwargs):
        self.calls.append((list(cmd), kwargs))
        if cmd[0] == backup_site.PG_DUMP_CMD:
            if self.dump_error:
                raise subprocess.CalledProcessError(1, cmd, stderr='pg_dump: connection failed')
            target = cmd[cmd.index('--file') + 1]
        elif cmd[0] == backup_site.TAR_CMD:
            target = cmd[cmd.index('-czf') + 1]
        else:

            raise AssertionError('unexpected command %r' % (cmd,))
        with open(target, 'wb') as fh:
            fh.write(b'data')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    def run_backup(self, *extra):
        out = StringIO()
        call_command('backup_site', '--output-dir', self.out, *extra, stdout=out, stderr=StringIO())
        return out.getvalue()


class BackupSiteTests(BackupTestBase):
    def test_success_writes_run_and_files(self):
        summary = self.run_backup()
        run = BackupRun.objects.get()
        self.assertEqual(run.status, BackupRun.Status.SUCCESS)
        self.assertIsNotNone(run.finished_at)
        self.assertTrue(run.database_path.endswith('.sql.gz'))
        self.assertTrue(run.media_path.endswith('.tar.gz'))
        self.assertGreater(run.database_bytes, 0)
        self.assertGreater(run.media_bytes, 0)
        self.assertTrue(os.path.isfile(run.database_path))
        self.assertTrue(os.path.isfile(run.media_path))
        self.assertTrue(os.path.dirname(run.database_path).startswith(self.out))
        self.assertIn('تم النسخ الاحتياطي', summary)
        self.notify.assert_not_called()

    def test_password_goes_in_environment_not_command_line(self):
        self.run_backup()
        cmd, kwargs = self.calls[0]
        self.assertEqual(cmd[0], backup_site.PG_DUMP_CMD)
        self.assertNotIn('secret', ' '.join(cmd))

        self.assertEqual(kwargs['env']['PGPASSWORD'], 'secret')
        self.assertTrue(kwargs['check'])
        self.assertTrue(kwargs['capture_output'])

    def test_pg_dump_failure_marks_failed_and_notifies_staff(self):
        self.dump_error = True
        with self.assertRaises(CommandError):
            self.run_backup()
        run = BackupRun.objects.get()
        self.assertEqual(run.status, BackupRun.Status.FAILED)
        self.assertIn('connection failed', run.error)
        self.assertIsNotNone(run.finished_at)
        notified = [c.args[0] for c in self.notify.call_args_list]
        self.assertCountEqual(notified, self.staff)
        title, body = self.notify.call_args.args[2], self.notify.call_args.args[3]
        self.assertIn('فشل', title)
        self.assertIn('قاعدة البيانات', body)
        # the partial folder of the failed run is removed
        self.assertEqual(os.listdir(self.out), [])

    def test_skip_media_leaves_media_path_empty(self):
        self.run_backup('--skip-media')
        run = BackupRun.objects.get()
        self.assertEqual(run.status, BackupRun.Status.SUCCESS)
        self.assertEqual(run.media_path, '')
        self.assertEqual(run.media_bytes, 0)
        self.assertEqual([c[0][0] for c in self.calls], [backup_site.PG_DUMP_CMD])
        files = os.listdir(os.path.dirname(run.database_path))
        self.assertFalse([f for f in files if f.startswith('media-')])

    def test_missing_media_root_is_a_warning_not_a_failure(self):
        shutil.rmtree(self.media)

        self.run_backup()
        run = BackupRun.objects.get()
        self.assertEqual(run.status, BackupRun.Status.SUCCESS)
        self.assertEqual(run.media_path, '')
        self.assertTrue(run.error)
        self.notify.assert_not_called()

    def test_pruning_keeps_only_keep_folders(self):
        old = ['20240101-000000', '20240102-000000', '20240103-000000',
               '20240104-000000', '20240105-000000']
        for name in old:
            os.makedirs(os.path.join(self.out, name))
        os.makedirs(os.path.join(self.out, 'notes-keep'))  # not a backup set: untouched
        self.run_backup('--keep', '2')
        run = BackupRun.objects.get()
        current = os.path.basename(os.path.dirname(run.database_path))
        self.assertEqual(
            sorted(os.listdir(self.out)),
            sorted(['notes-keep', '20240105-000000', current]),
        )
        self.assertTrue(os.path.isdir(os.path.join(self.out, current)))

    def test_pruning_never_deletes_the_folder_just_written(self):
        os.makedirs(os.path.join(self.out, '29991231-235959'))  # sorts newer than the new one
        self.run_backup('--keep', '1')
        run = BackupRun.objects.get()
        current = os.path.basename(os.path.dirname(run.database_path))
        self.assertTrue(os.path.isdir(os.path.join(self.out, current)))
        self.assertTrue(os.path.isfile(run.database_path))


class CheckBackupTests(BackupTestBase):

    def make_success(self, hours_ago):
        run = BackupRun.objects.create(status=BackupRun.Status.SUCCESS)
        BackupRun.objects.filter(pk=run.pk).update(
            finished_at=timezone.now() - timedelta(hours=hours_ago))
        return run

    def test_no_runs_fails_and_notifies(self):
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command('check_backup', stdout=out)
        self.assertTrue(out.getvalue().strip())
        self.assertCountEqual([c.args[0] for c in self.notify.call_args_list], self.staff)

    def test_old_success_fails_and_notifies(self):
        self.make_success(37)
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command('check_backup', stdout=out)
        self.assertTrue(out.getvalue().strip())
        self.assertCountEqual([c.args[0] for c in self.notify.call_args_list], self.staff)

    def test_recent_success_passes_without_notifying(self):
        self.make_success(1)
        out = StringIO()
        call_command('check_backup', stdout=out)
        self.assertTrue(out.getvalue().strip())
        self.notify.assert_not_called()


class IsRecentSuccessTests(TestCase):
    def test_property(self):
        now = timezone.now()

        S = BackupRun.Status
        self.assertTrue(BackupRun(status=S.SUCCESS, finished_at=now - timedelta(hours=35)).is_recent_success)
        self.assertFalse(BackupRun(status=S.SUCCESS, finished_at=now - timedelta(hours=37)).is_recent_success)
        self.assertFalse(BackupRun(status=S.FAILED, finished_at=now - timedelta(hours=1)).is_recent_success)
        self.assertFalse(BackupRun(status=S.RUNNING, finished_at=now).is_recent_success)
        self.assertFalse(BackupRun(status=S.SUCCESS, finished_at=None).is_recent_success)
