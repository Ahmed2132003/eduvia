from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, authenticate, logout
from django.contrib import messages
from django.utils.translation import gettext as _, gettext_lazy
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from django.db import IntegrityError, transaction
from django.core.cache import cache
from decimal import Decimal

from django.conf import settings
from accounts.models import User, Profile
from .forms import RegistrationForm, ProfileForm, MessageForm

from courses.models import UserProfile
from projects.models import TaskSubmission
from .models import UserChat, UserMessage
from skills_market.models import ServiceOrder
import hashlib
import random
import string
import time

import segno

import logging
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# Registration & Auth
# ─────────────────────────────────────────────

def register_view(request):
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            verification_code = ''.join(random.choices(string.digits, k=6))
            try:
                # لو إرسال الإيميل فشل، المستخدم ميتحفظش
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=form.cleaned_data['username'],
                        email=form.cleaned_data['email'],
                        password=form.cleaned_data['password1'],
                        role='student',
                        is_active=False,
                    )
                    send_mail(
                        'Verify Your Eduvia Account',
                        f'Your verification code is: {verification_code}. It will expire in 10 minutes.',
                        settings.EMAIL_HOST_USER,
                        [user.email],
                        fail_silently=False,
                    )
            except IntegrityError:
                messages.error(request, 'An account with these details already exists.')
            else:
                request.session['temp_user_data'] = {
                    'user_id': user.pk,
                    'verification_code': verification_code,
                    'code_timestamp': time.time(),
                }
                cache.set(f'resend_code:{user.pk}', 1, 60)
                messages.success(

                    request,
                    'A verification code has been sent to your email. Please enter it within 10 minutes.'
                )
                return redirect('accounts:verify_code_form')
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = RegistrationForm()
    return render(request, 'accounts/register.html', {'form': form})


def verify_code_form_view(request):
    if 'temp_user_data' not in request.session:
        messages.error(request, 'No registration data found. Please start the registration process again.')
        return redirect('accounts:register')
    return render(request, 'accounts/verify_code.html')


@csrf_protect
def verify_code_view(request):
    if request.method == 'POST':
        temp_data = request.session.get('temp_user_data')
        if not temp_data or 'user_id' not in temp_data:
            request.session.pop('temp_user_data', None)
            messages.error(request, 'No registration data found.')
            return redirect('accounts:register')

        entered_code = request.POST.get('verification_code')
        code_expired = time.time() - temp_data['code_timestamp'] > 600
        user = User.objects.filter(pk=temp_data['user_id'], is_active=False).first()

        if user is None or code_expired or entered_code != temp_data['verification_code']:

            messages.error(request, 'Invalid or expired verification code.')
            return redirect('accounts:verify_code_form')

        user.is_active = True
        user.save(update_fields=['is_active'])
        Profile.objects.get_or_create(user=user)
        UserProfile.objects.get_or_create(user=user)
        del request.session['temp_user_data']
        login(request, user)
        messages.success(request, 'Registration successful! Your profile has been created.')
        return _offline_session_reset_redirect()
    return redirect('accounts:register')


@csrf_protect
@require_POST
def resend_code(request):
    temp_data = request.session.get('temp_user_data')
    user = None
    if temp_data and 'user_id' in temp_data:
        user = User.objects.filter(pk=temp_data['user_id'], is_active=False).first()
    if user is None:
        request.session.pop('temp_user_data', None)
        messages.error(request, 'No registration data found.')
        return redirect('accounts:register')

    # cache.add بترجع False لو المفتاح لسه موجود (مرة كل 60 ثانية)
    if not cache.add(f'resend_code:{user.pk}', 1, 60):
        messages.error(request, 'Please wait 60 seconds before requesting a new code.')
        return redirect('accounts:verify_code_form')

    verification_code = ''.join(random.choices(string.digits, k=6))

    send_mail(
        'Verify Your Eduvia Account',
        f'Your verification code is: {verification_code}. It will expire in 10 minutes.',
        settings.EMAIL_HOST_USER,
        [user.email],
        fail_silently=False,
    )
    request.session['temp_user_data'] = {
        'user_id': user.pk,
        'verification_code': verification_code,
        'code_timestamp': time.time(),
    }
    messages.success(request, 'A new verification code has been sent to your email.')
    return redirect('accounts:verify_code_form')


def login_view(request):
    if request.method == 'POST':
        username = request.POST['username']
        password = request.POST['password']
        max_attempts = 5
        lock_seconds = 15 * 60
        raw_key = f"{username.lower()}|{request.META.get('REMOTE_ADDR', '')}"
        cache_key = 'login_attempts:' + hashlib.sha256(raw_key.encode()).hexdigest()

        # المحاولة بتتحسب قبل التحقق عشان الطلبات المتوازية متعديش الحد
        cache.add(cache_key, 0, lock_seconds)
        try:
            attempts = cache.incr(cache_key)
        except ValueError:
            cache.add(cache_key, 1, lock_seconds)
            attempts = 1

        if attempts > max_attempts:
            messages.error(request, 'Too many failed attempts. Please try again in 15 minutes.')
            return render(request, 'accounts/login.html')

        user = authenticate(request, username=username, password=password)
        if user is not None:
            cache.delete(cache_key)
            Profile.objects.get_or_create(user=user)
            if user.totp_enabled:
                # E49: password is right but the user is NOT logged in yet.
                request.session.cycle_key()
                request.session['totp_user_id'] = user.pk
                request.session['totp_user_ts'] = int(time.time())
                request.session['totp_backend'] = getattr(user, 'backend', '')
                return redirect('accounts:2fa_code')
            login(request, user)
            return _offline_session_reset_redirect()
        else:
            if attempts == max_attempts:
                cache.touch(cache_key, lock_seconds)
            messages.error(request, 'Invalid username or password')
    return render(request, 'accounts/login.html')


def _offline_session_reset_redirect():
    response = redirect('home')
    # This is a local display marker, never an authentication credential.
    response.delete_cookie('eduvia_offline_partition', samesite='Strict')
    response['Cache-Control'] = 'private, no-store'
    return response


def logout_view(request):
    logout(request)
    return _offline_session_reset_redirect()


# ─────────────────────────────────────────────
# Profile
# ─────────────────────────────────────────────

@login_required
def profile_view(request, username=None):
    if username:
        user = get_object_or_404(User, username=username)
    else:
        user = request.user

    profile = get_object_or_404(Profile, user=user)
    is_own_profile = (user == request.user)

    if not is_own_profile and request.method == 'POST':
        form = MessageForm(request.POST, request.FILES)
        if form.is_valid():
            chat = (
                UserChat.objects.filter(user1=request.user, user2=user).first()
                or UserChat.objects.filter(user1=user, user2=request.user).first()
                or UserChat.objects.create(user1=request.user, user2=user)
            )
            message = form.save(commit=False)
            message.chat = chat
            message.sender = request.user
            message.save()
            messages.success(request, "Message sent successfully!")
            return redirect('accounts:profile_view', username=user.username)
    else:
        form = MessageForm()

    accepted = TaskSubmission.objects.filter(student=user, status='accepted')
    return render(request, 'accounts/profile.html', {
        'profile': profile,
        'viewed_user': user,
        'is_own_profile': is_own_profile,
        'form': form,
        'contributions': accepted.select_related('task__project').order_by('-approved_at')[:20],
        'contribution_count': accepted.count(),
        'contributor_certificate': getattr(user, 'contributor_certificate', None),
    })


@login_required
def edit_profile_view(request):
    user_profile, _ = UserProfile.objects.get_or_create(user=request.user)
    profile, _ = Profile.objects.get_or_create(user=request.user)

    if request.method == 'POST':
        form = ProfileForm(request.POST, instance=user_profile)
        if form.is_valid():
            form.save()
            profile.full_name = form.cleaned_data['full_name']
            profile.date_of_birth = form.cleaned_data['date_of_birth']
            profile.profile_picture = form.cleaned_data['profile_picture']
            profile.save()
            messages.success(request, 'Profile updated successfully!')
            return redirect('accounts:profile')
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = ProfileForm(instance=user_profile)

    return render(request, 'accounts/edit_profile.html', {'form': form})


# ─────────────────────────────────────────────
# Chat & Messages
# ─────────────────────────────────────────────

@login_required
def start_chat(request, user_id):
    other_user = get_object_or_404(User, id=user_id)
    if other_user == request.user:
        messages.error(request, "You cannot chat with yourself!")
        return redirect('accounts:profile')

    chat = (
        UserChat.objects.filter(user1=request.user, user2=other_user).first()
        or UserChat.objects.filter(user1=other_user, user2=request.user).first()
        or UserChat.objects.create(user1=request.user, user2=other_user)
    )
    return redirect('accounts:user_chat', chat_id=chat.id)


@login_required
def user_chat(request, chat_id):
    chat = get_object_or_404(UserChat, id=chat_id)
    if request.user not in [chat.user1, chat.user2]:
        messages.error(request, "You do not have permission to access this chat.")
        return redirect('accounts:user_messages')

    messages_list = chat.messages.all().order_by('sent_at')
    other_user = chat.user1 if chat.user2 == request.user else chat.user2

    if request.method == 'POST':
        form = MessageForm(request.POST, request.FILES)
        if form.is_valid():
            message = form.save(commit=False)
            message.chat = chat
            message.sender = request.user
            message.save()
            messages.success(request, "Message sent successfully!")
            return redirect('accounts:user_chat', chat_id=chat.id)
    else:
        form = MessageForm()

    return render(request, 'accounts/user_chat.html', {
        'chat': chat,
        'other_user': other_user,
        'messages': messages_list,
        'form': form,
    })


@login_required
def user_messages(request):
    chats = UserChat.objects.filter(
        Q(user1=request.user) | Q(user2=request.user)
    ).order_by('-created_at')

    service_orders_as_buyer = ServiceOrder.objects.filter(
        buyer=request.user
    ).order_by('-created_at')

    service_orders_as_provider = ServiceOrder.objects.filter(
        service__provider=request.user
    ).order_by('-created_at')

    chat_data = []
    for chat in chats:
        other_user = chat.user1 if chat.user2 == request.user else chat.user2
        chat_data.append({'chat': chat, 'other_user': other_user.username})

    return render(request, 'accounts/user_messages.html', {
        'chat_data': chat_data,
        'service_orders_as_buyer': service_orders_as_buyer,
        'service_orders_as_provider': service_orders_as_provider,
    })

# ─────────────────────────────────────────────
# E49: optional TOTP two-factor
# ─────────────────────────────────────────────
import time  # noqa: E402  (harmless if already imported above)

from django.db.models import Q  # noqa: E402

from . import totp  # noqa: E402

import logging  # noqa: E402

from django.db import transaction  # noqa: E402
from django.views.decorators.cache import never_cache  # noqa: E402

from . import recovery, secret_store  # noqa: E402

twofactor_log = logging.getLogger('accounts.twofactor')

TOTP_SUPPORT_MESSAGE = gettext_lazy('Verification could not be completed because of a server configuration problem. Contact support.')
TOTP_KEY_MISSING_MESSAGE = gettext_lazy('Two-factor authentication cannot be enabled right now because the encryption key is not configured on the server. Contact the system administrator.')
TOTP_PENDING_RESET_MESSAGE = gettext_lazy('The temporary key could not be read. Reload the page to get a new key.')

TOTP_MAX_ATTEMPTS = 5
TOTP_LOCK_SECONDS = 15 * 60
TOTP_PENDING_SECONDS = 5 * 60


def _totp_attempt_key(request, user_pk):
    raw = f"{user_pk}|{request.META.get('REMOTE_ADDR', '')}"
    return 'totp_attempts:' + hashlib.sha256(raw.encode()).hexdigest()


def _totp_count_attempt(key):
    """Same shape as the password lockout: count first, then verify."""
    cache.add(key, 0, TOTP_LOCK_SECONDS)
    try:
        return cache.incr(key)
    except ValueError:
        cache.add(key, 1, TOTP_LOCK_SECONDS)
        return 1


def _totp_consume_step(user, step):
    """Accept each 30-second step once. One conditional UPDATE, so two
    simultaneous submissions of the same code cannot both succeed."""

    return User.objects.filter(pk=user.pk).filter(
        Q(totp_last_step__isnull=True) | Q(totp_last_step__lt=step)
    ).update(totp_last_step=step) == 1


def _totp_clear_pending(session):
    for key in ('totp_user_id', 'totp_user_ts', 'totp_backend'):
        session.pop(key, None)


def _totp_read_secret(user, stored, where):
    """(plaintext, problem). problem is None, 'key_missing' or 'invalid_token'.
    Both failure cases are logged at ERROR with the user id and are
    distinguishable in the log line. Never falls back to anything else."""
    try:
        return secret_store.decrypt_secret(stored), None
    except secret_store.TotpKeyMissing as exc:
        twofactor_log.error('2FA secret unreadable: user_id=%s where=%s cause=key_missing detail=%s',
                            user.pk, where, exc)
        return '', 'key_missing'
    except secret_store.SecretUnreadable:
        twofactor_log.error('2FA secret unreadable: user_id=%s where=%s cause=invalid_token',
                            user.pk, where)
        return '', 'invalid_token'


def _totp_reencrypt_if_legacy(user, stored, plain):
    """A plaintext secret from before E51 is encrypted after its next successful use."""
    if not plain or secret_store.is_encrypted(stored):
        return
    try:
        encrypted = secret_store.encrypt_secret(plain)
    except secret_store.TotpKeyMissing:
        return
    User.objects.filter(pk=user.pk, totp_secret=stored).update(totp_secret=encrypted)


def two_factor_code_view(request):
    pk = request.session.get('totp_user_id')
    started = request.session.get('totp_user_ts') or 0
    user = None
    if isinstance(pk, int) and 0 <= time.time() - started <= TOTP_PENDING_SECONDS:
        user = User.objects.filter(pk=pk, is_active=True, totp_enabled=True).first()
    if user is None:
        _totp_clear_pending(request.session)
        messages.error(request, _('The verification session has expired. Sign in again.'))
        return redirect('accounts:login')

    if request.method == 'POST':
        key = _totp_attempt_key(request, user.pk)
        attempts = _totp_count_attempt(key)
        if attempts > TOTP_MAX_ATTEMPTS:
            messages.error(request, _('Too many incorrect attempts. Try again in 15 minutes.'))
            return render(request, 'accounts/two_factor.html', status=429)

        submitted = request.POST.get('code', '')
        authenticated = False
        used_recovery = False
        if totp.normalize_code(submitted) is not None:
            # Six digits: the existing TOTP path.
            stored = user.totp_secret
            plain, problem = _totp_read_secret(user, stored, 'login')
            if problem:
                messages.error(request, TOTP_SUPPORT_MESSAGE)
                return render(request, 'accounts/two_factor.html')
            step = totp.verify(plain, submitted)
            if step is not None and _totp_consume_step(user, step):
                authenticated = True
                _totp_reencrypt_if_legacy(user, stored, plain)
        elif recovery.consume_code(user, submitted):
            authenticated = True
            used_recovery = True

        if authenticated:
            cache.delete(key)
            backend = request.session.get('totp_backend')
            if backend not in settings.AUTHENTICATION_BACKENDS:

                backend = settings.AUTHENTICATION_BACKENDS[0]
            _totp_clear_pending(request.session)
            Profile.objects.get_or_create(user=user)
            login(request, user, backend=backend)
            request.session['totp_ok'] = True
            if used_recovery:
                left = recovery.remaining(user)
                if left:
                    messages.warning(
                        request,
                        _('You signed in with a recovery code. You have %(left)s of %(total)s codes left. Generate new codes from the two-factor page.') % {'left': left, 'total': recovery.CODE_COUNT})
                else:
                    messages.warning(
                        request,
                        _('You signed in with a recovery code and have no codes left. Generate new codes from the two-factor page now.'))
            return _offline_session_reset_redirect()
        if attempts == TOTP_MAX_ATTEMPTS:
            cache.touch(key, TOTP_LOCK_SECONDS)
        messages.error(request, _('The verification code is incorrect or has already been used.'))
    return render(request, 'accounts/two_factor.html')

def _totp_group(secret):
    return ' '.join(secret[i:i + 4] for i in range(0, len(secret), 4))


@login_required
def two_factor_setup_view(request):
    """Acts only on request.user; nothing in the request names another account."""
    user = request.user
    eligible = user.is_superuser or user.is_staff or user.role == 'instructor'
    if not eligible and not user.totp_enabled:
        messages.error(request, _('Two-factor authentication is available to teachers and administrators only.'))
        return redirect('accounts:profile')

    if request.method == 'POST':
        action = request.POST.get('action', '')
        if action == 'enable' and not user.totp_enabled and not secret_store.key_configured():
            messages.error(request, TOTP_KEY_MISSING_MESSAGE)
            return redirect('accounts:2fa_setup')

        key = _totp_attempt_key(request, user.pk)
        if _totp_count_attempt(key) > TOTP_MAX_ATTEMPTS:
            messages.error(request, _('Too many incorrect attempts. Try again in 15 minutes.'))
            return redirect('accounts:2fa_setup')
        code = request.POST.get('code', '')

        if action == 'enable' and not user.totp_enabled:
            pending, problem = _totp_read_secret(user, user.totp_pending_secret, 'setup_enable')
            step = totp.verify(pending, code) if pending else None
            if problem:
                messages.error(request, TOTP_PENDING_RESET_MESSAGE)
            elif step is None:
                messages.error(request, _('The verification code is incorrect.'))
            else:
                encrypted = secret_store.encrypt_secret(pending)
                plain_codes = None
                with transaction.atomic():
                    changed = User.objects.filter(pk=user.pk, totp_enabled=False).update(
                        totp_secret=encrypted, totp_pending_secret='',
                        totp_enabled=True, totp_last_step=step)
                    if changed == 1:
                        plain_codes = recovery.issue_codes(user)
                if plain_codes is not None:
                    cache.delete(key)
                    request.session.cycle_key()
                    request.session['totp_ok'] = True      # this session just proved the code
                    request.session['new_recovery_codes'] = plain_codes
                    messages.success(request, _('Two-factor authentication has been enabled. Save your recovery codes now.'))
                    return redirect('accounts:2fa_recovery_codes')
        elif action == 'disable' and user.totp_enabled:
            stored = user.totp_secret
            plain, problem = _totp_read_secret(user, stored, 'setup_disable')
            if problem:
                messages.error(request, TOTP_SUPPORT_MESSAGE)
            else:
                step = totp.verify(plain, code)
                if step is None or not _totp_consume_step(user, step):
                    messages.error(request, _('The verification code is incorrect or has already been used.'))
                else:
                    cache.delete(key)
                    with transaction.atomic():
                        User.objects.filter(pk=user.pk).update(
                            totp_secret='', totp_pending_secret='',
                            totp_enabled=False, totp_last_step=None)
                        recovery.clear_codes(user)
                    request.session.pop('totp_ok', None)
                    request.session.pop('new_recovery_codes', None)
                    messages.success(request, _('Two-factor authentication has been turned off.'))
        elif action == 'regenerate' and user.totp_enabled:
            # A current TOTP code is required. A recovery code is not six digits,
            # so totp.verify rejects it and nothing is regenerated.
            stored = user.totp_secret
            plain, problem = _totp_read_secret(user, stored, 'setup_regenerate')
            if problem:
                messages.error(request, TOTP_SUPPORT_MESSAGE)
            else:
                step = totp.verify(plain, code)
                if step is None or not _totp_consume_step(user, step):
                    messages.error(request, _('The verification code is incorrect or has already been used.'))
                else:
                    cache.delete(key)
                    _totp_reencrypt_if_legacy(user, stored, plain)
                    plain_codes = recovery.issue_codes(user)
                    request.session['new_recovery_codes'] = plain_codes
                    messages.success(
                        request, _('New recovery codes were generated and all the old codes were invalidated.'))
                    return redirect('accounts:2fa_recovery_codes')
        return redirect('accounts:2fa_setup')

    secret = ''
    qr_png = ''
    key_missing = not secret_store.key_configured()
    if not user.totp_enabled and not key_missing:
        pending_plain, problem = '', None
        if user.totp_pending_secret:
            pending_plain, problem = _totp_read_secret(user, user.totp_pending_secret, 'setup_page')
        if problem or not pending_plain:
            # No pending secret, or one that cannot be read: start a new one.
            pending_plain = totp.generate_secret()
            User.objects.filter(pk=user.pk).update(
                totp_pending_secret=secret_store.encrypt_secret(pending_plain))

        secret = _totp_group(pending_plain)
        if pending_plain:
            # The URI is built from the raw secret and only ever lives inside the image.
            # A PNG data URI, not inline SVG: the SVG renderer rounds the module edges
            # at this size and the code stops scanning.
            uri = totp.provisioning_uri(pending_plain, user.get_username())
            qr_png = segno.make(uri, error='m').png_data_uri(
                scale=4, border=2, dark='#0f172a', light='#ffffff')
    return render(request, 'accounts/2fa_setup.html', {
        'enabled': user.totp_enabled,
        'secret': secret,
        'qr_png': qr_png,
        'key_missing': key_missing,
        'recovery_remaining': recovery.remaining(user) if user.totp_enabled else 0,
        'account_name': user.get_username(),
    })


@login_required
@never_cache
def two_factor_recovery_codes_view(request):
    """The only place recovery codes are ever visible. The session key is
    popped on this request, so a reload shows only the 'shown once' note."""
    user = request.user
    codes = request.session.pop('new_recovery_codes', None)
    if not user.totp_enabled:
        return redirect('accounts:2fa_setup')
    if not isinstance(codes, list):
        codes = []
    codes = [c for c in codes if isinstance(c, str)]
    return render(request, 'accounts/2fa_recovery_codes.html', {
        'codes': codes,
        'remaining': recovery.remaining(user),
    })


# ─────────────────────────────────────────────
# E50: instructor application (needs admin approval)
# ─────────────────────────────────────────────
from django.db import IntegrityError, transaction  # noqa: E402

from .forms import InstructorApplicationForm  # noqa: E402
from .models import InstructorApplication  # noqa: E402


@login_required
def instructor_apply_view(request):
    """Creates a pending application and changes nothing about the account."""
    user = request.user
    if user.is_superuser or user.role == 'instructor':
        messages.info(request, _('Your account is already a teacher account.'))
        return redirect('accounts:profile')
    if InstructorApplication.objects.filter(
            user=user, status=InstructorApplication.Status.PENDING).exists():
        messages.info(request, _('You already have a request under review.'))
        return redirect('accounts:profile')

    if request.method == 'POST':
        form = InstructorApplicationForm(request.POST)
        if form.is_valid():
            application = form.save(commit=False)
            application.user = user
            application.status = InstructorApplication.Status.PENDING
            try:
                with transaction.atomic():
                    application.save()
            except IntegrityError:       # a second tab won the race
                messages.info(request, _('You already have a request under review.'))

                return redirect('accounts:profile')
            messages.success(request, _('Your request has been sent. The administration will review it.'))
            return redirect('accounts:profile')
    else:
        profile = Profile.objects.filter(user=user).first()
        form = InstructorApplicationForm(initial={
            'full_name': getattr(profile, 'full_name', '') or '',
            'phone_number': getattr(profile, 'phone_number', '') or '',
        })
    return render(request, 'accounts/instructor_apply.html', {'form': form})


import calendar as _calendar
import datetime as _dt

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.access import is_instructor
from accounts.models import PayoutRequest, get_instructor_percent
from accounts.payouts import instructor_summary

def _parse_day(raw):
    try:
        return _dt.datetime.strptime((raw or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        return None


def _payout_window(data):
    """(start, end, valid). Falls back to the current month when the input is missing or bad."""
    now = timezone.now()
    today = timezone.localtime(now).date() if settings.USE_TZ else now.date()
    first = today.replace(day=1)
    last = today.replace(day=_calendar.monthrange(today.year, today.month)[1])
    start = _parse_day(data.get('start'))
    end = _parse_day(data.get('end'))
    if start is None or end is None or start > end:
        return first, last, False
    return start, end, True


@login_required
def instructor_payouts(request):
    if not is_instructor(request.user):
        raise PermissionDenied
    start, end, _valid = _payout_window(request.GET)
    instructor_percent = get_instructor_percent()
    summary = instructor_summary(request.user, start, end, instructor_percent)
    payout_requests = PayoutRequest.objects.filter(instructor=request.user)
    has_pending = payout_requests.filter(status=PayoutRequest.Status.PENDING).exists()
    return render(request, 'accounts/instructor_payouts.html', {
        'summary': summary,
        'start': start,

        'end': end,
        'instructor_percent': instructor_percent,
        'commission_percent': Decimal('100') - instructor_percent,
        'payout_requests': payout_requests,
        'has_pending': has_pending,
    })


@login_required
@require_POST
def request_payout(request):
    if not is_instructor(request.user):
        raise PermissionDenied
    start, end, valid = _payout_window(request.POST)
    if not valid:
        messages.error(request, 'الفترة المحددة غير صحيحة.')
        return redirect('accounts:instructor_payouts')
    with transaction.atomic():
        # lock the user row so a double click cannot create two pending requests
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if PayoutRequest.objects.filter(
                instructor=request.user, status=PayoutRequest.Status.PENDING).exists():
            messages.error(request, 'لديك طلب تحويل قيد المراجعة بالفعل.')
            return redirect('accounts:instructor_payouts')
        # a second request over the same days would pay the same revenue twice
        overlapping = PayoutRequest.objects.filter(
            instructor=request.user,
            period_start__lte=end,
            period_end__gte=start,
        ).exclude(status=PayoutRequest.Status.REJECTED)
        if overlapping.exists():
            messages.error(request, 'الفترة دي متداخلة مع طلب تحويل تاني، اختار فترة مختلفة.')
            return redirect('accounts:instructor_payouts')
        amount = instructor_summary(request.user, start, end)['instructor_share']
        if amount <= 0:
            messages.error(request, 'لا يوجد مبلغ مستحق في هذه الفترة.')
            return redirect('accounts:instructor_payouts')
        PayoutRequest.objects.create(
            instructor=request.user, amount=amount,
            period_start=start, period_end=end,
            status=PayoutRequest.Status.PENDING,

        )
    messages.success(request, 'تم إرسال طلب التحويل، وسيتم مراجعته قريبا.')
    return redirect('%s?start=%s&end=%s' % (
        reverse('accounts:instructor_payouts'), start.isoformat(), end.isoformat()))


@login_required
def staff_payout_requests(request):
    if not request.user.is_staff:
        raise PermissionDenied
    if request.method == 'POST':
        decision = request.POST.get('decision')
        allowed = (PayoutRequest.Status.APPROVED, PayoutRequest.Status.REJECTED,
                   PayoutRequest.Status.PAID)
        try:
            pk = int(request.POST.get('request_id', ''))
        except ValueError:
            pk = None
        payout = PayoutRequest.objects.filter(pk=pk).first() if pk is not None else None
        if payout is None or decision not in [s.value for s in allowed]:
            messages.error(request, 'طلب غير صالح.')
        else:
            payout.status = decision
            payout.decided_at = timezone.now()
            payout.decided_by = request.user
            payout.save(update_fields=['status', 'decided_at', 'decided_by'])
            messages.success(request, 'تم تحديث حالة الطلب.')
        return redirect('accounts:staff_payout_requests')
    payout_requests = PayoutRequest.objects.select_related('instructor', 'decided_by')
    return render(request, 'accounts/staff_payout_requests.html', {
        'payout_requests': payout_requests,
    })
