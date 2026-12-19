# core/views_admin.py
from functools import wraps
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from groups.models import GroupSubscription, TeacherGroup

GROUPS_PER_PAGE = 25
SUBSCRIPTIONS_PER_PAGE = 25

SUBSCRIPTION_STATUSES = ('pending_payment', 'active', 'expired', 'rejected')


def superuser_required(view):
    """Redirect anyone who is not a superuser to the login page."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not getattr(request.user, 'is_superuser', False):
            messages.error(request, _("You do not have access to this page."))
            return redirect(settings.LOGIN_URL)
        return view(request, *args, **kwargs)
    return wrapper


class GroupPricingForm(forms.Form):
    # Blank means "fall back to the plan", so both fields are optional.

    monthly_price = forms.DecimalField(
        required=False, min_value=0, max_digits=8, decimal_places=2
    )
    max_students = forms.IntegerField(required=False, min_value=1)


@superuser_required
def admin_group_list(request):
    q = request.GET.get('q', '').strip()

    latest_status = Subquery(
        GroupSubscription.objects.filter(group=OuterRef('pk'))
        .order_by('-created_at')
        .values('status')[:1]
    )
    groups = (

        TeacherGroup.objects
        .select_related('teacher', 'category', 'current_plan')
        .annotate(latest_status=latest_status)
        .order_by('-id')
    )
    if q:
        groups = groups.filter(
            Q(name__icontains=q)
            | Q(teacher__username__icontains=q)
            | Q(category__country__icontains=q)
            | Q(category__stage__icontains=q)
            | Q(category__grade__icontains=q)
        )

    page_obj = Paginator(groups, GROUPS_PER_PAGE).get_page(request.GET.get('page'))

    for group in page_obj:
        if group.max_students is not None:
            group.capacity = group.max_students

        else:
            group.capacity = group.current_plan.max_students if group.current_plan else 0

    return render(request, 'admin_panel/group_list.html', {
        'page_obj': page_obj,
        'q': q,
        'querystring': urlencode({'q': q}) if q else '',
        'active': 'groups',
    })


@superuser_required
def admin_group_edit(request, group_id):
    group = get_object_or_404(
        TeacherGroup.objects.select_related('teacher', 'category', 'current_plan'),
        pk=group_id,

    )

    if request.method == 'POST':
        form = GroupPricingForm(request.POST)
        if form.is_valid():
            group.monthly_price = form.cleaned_data['monthly_price']
            group.max_students = form.cleaned_data['max_students']
            group.save(update_fields=['monthly_price', 'max_students'])
            messages.success(request, _("Group pricing updated."))
            return redirect('admin_panel:group_list')
    else:
        form = GroupPricingForm(initial={
            'monthly_price': group.monthly_price,
            'max_students': group.max_students,
        })


    return render(request, 'admin_panel/group_edit.html', {
        'group': group,
        'form': form,
        'active': 'groups',
    })


@superuser_required
def admin_subscription_list(request):
    status = request.GET.get('status', '').strip()

    subscriptions = (
        GroupSubscription.objects
        .select_related('group', 'group__teacher', 'plan')
        .order_by('-created_at')
    )

    if status in SUBSCRIPTION_STATUSES:
        subscriptions = subscriptions.filter(status=status)
    else:
        status = ''

    page_obj = Paginator(subscriptions, SUBSCRIPTIONS_PER_PAGE).get_page(request.GET.get('page'))

    return render(request, 'admin_panel/subscription_list.html', {
        'page_obj': page_obj,
        'status': status,
        'statuses': SUBSCRIPTION_STATUSES,
        'querystring': urlencode({'status': status}) if status else '',
        'active': 'subscriptions',
    })
