"""Turn off TOTP two-factor for one account from the command line.

    python manage.py disable_totp --username <name>

This is the recovery path when TOTP_ENCRYPTION_KEY is lost or changed. Every
secret encrypted with the old key becomes unreadable, and the code step then
fails closed with a "contact support" message. Recovery codes still work in that
situation (they depend on SECRET_KEY, not on TOTP_ENCRYPTION_KEY), but an account
that has none left can only be recovered here. The command clears the account's
TOTP fields and deletes all of its recovery codes. The user can then log in with
the password alone and enable 2FA again, which generates a new secret under the
current key and ten new recovery codes.
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import recovery


class Command(BaseCommand):
    help = 'Clear TOTP secrets and recovery codes for one account (recovery path for a lost TOTP_ENCRYPTION_KEY).'

    def add_arguments(self, parser):
        parser.add_argument('--username', required=True)

    def handle(self, *args, **options):
        User = get_user_model()
        try:
            user = User.objects.get_by_natural_key(options['username'])
        except User.DoesNotExist:
            raise CommandError(f'No user named {options["username"]!r}.')

        had_codes = user.recovery_codes.count()
        with transaction.atomic():
            User.objects.filter(pk=user.pk).update(
                totp_secret='', totp_pending_secret='',
                totp_enabled=False, totp_last_step=None)
            recovery.clear_codes(user)
        self.stdout.write(
            f'Two-factor disabled for {user.get_username()}; '
            f'{had_codes} recovery code(s) deleted.')
