from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from accounts import secret_store

FIELDS = ('totp_secret', 'totp_pending_secret')


class Command(BaseCommand):
    help = ('Encrypt every TOTP secret (active and pending) that is still stored '
            'in plaintext from before E51. Needs TOTP_ENCRYPTION_KEY. Safe to re-run.')

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Report what would change without writing anything.')

    def handle(self, *args, **options):
        dry = options['dry_run']
        if not secret_store.key_configured():
            raise CommandError(
                'TOTP_ENCRYPTION_KEY is missing or is not a valid Fernet key. Nothing was changed.')

        User = get_user_model()
        counts = {field: 0 for field in FIELDS}
        rows = (User.objects
                .filter(Q(totp_secret__gt='') | Q(totp_pending_secret__gt=''))
                .only('pk', *FIELDS))
        for user in rows.iterator():
            for field in FIELDS:
                value = getattr(user, field)
                if not value or secret_store.is_encrypted(value):
                    continue
                if dry:
                    counts[field] += 1
                    continue
                updated = User.objects.filter(pk=user.pk, **{field: value}).update(
                    **{field: secret_store.encrypt_secret(value)})
                counts[field] += updated

        verb = 'Would encrypt' if dry else 'Encrypted'
        total = sum(counts.values())
        self.stdout.write(
            f'{verb} {total} value(s): {counts["totp_secret"]} totp_secret, '
            f'{counts["totp_pending_secret"]} totp_pending_secret.')
