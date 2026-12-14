# accounts/management/commands/calculate_payouts.py
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'Calculate and distribute instructor payouts'

    def handle(self, *args, **kwargs):
        raise CommandError(
            'calculate_payouts cannot run: it was written against '
            'Profile.subscription_plan and Course.views, and neither field exists '
            'any more (accounts/migration 0006 removed the subscription fields). '
            'Rebuild it against real payment rows and a payout rule the owner has '
            'approved before anyone runs it.'
        )
