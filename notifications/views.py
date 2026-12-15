from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from .models import Notification


@login_required
@require_GET
def inbox(request):
    paginator = Paginator(Notification.objects.filter(user=request.user), 20)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'notifications/inbox.html', {'page_obj': page_obj})


def _mark_as_read(request, pk):
    notification = get_object_or_404(Notification, pk=pk, user=request.user)
    if not notification.is_read:
        notification.is_read = True
        notification.save(update_fields=['is_read'])
    return notification


@login_required
@require_GET
def open_notification(request, pk):
    notification = _mark_as_read(request, pk)
    if notification.url and url_has_allowed_host_and_scheme(

        notification.url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(notification.url)
    return redirect('notifications:inbox')


@login_required
@require_POST
def mark_read(request, pk):
    _mark_as_read(request, pk)
    return redirect('notifications:inbox')


@login_required
@require_POST
def mark_all_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')
    return redirect('notifications:inbox')


@never_cache
@login_required
@require_GET
def unread_count(request):
    return render(request, 'notifications/_bell.html')


from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from .services import update_preferences


@login_required
@require_POST
def notification_preferences(request):
    update_preferences(request.user, request.POST)
    messages.success(request, 'Email preferences saved.')
    return redirect('../')
