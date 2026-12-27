"""
hiring/subscriptions.py
=======================
Quota enforcement helpers for EmployerSubscription.

Design rule:
  If no active SubscriptionPlan records exist yet (e.g. fresh DB before
  running `seed_monetization`), quotas are treated as unlimited so nothing
  breaks unexpectedly.
"""

from django.db.models import F
from django.utils import timezone

from .models import EmployerSubscription, SubscriptionPlan


def get_effective_subscription(employer) -> EmployerSubscription | None:
    """
    Return the employer's active EmployerSubscription, auto-assigning the
    free plan when active SubscriptionPlan records exist.
    """
    if employer is None:
        return None

    sub = EmployerSubscription.objects.select_related('plan').filter(employer=employer).first()
    if sub:
        if sub.is_expired():
            free_plan = SubscriptionPlan.objects.filter(
                is_active=True, price_monthly_ngn=0,
            ).order_by('id').first()
            if free_plan and sub.plan_id != free_plan.pk:
                sub.plan = free_plan
                sub.expires_at = None
                sub.is_active = True
                sub.searches_used = 0
                sub.outreach_used = 0
                sub.posts_used = 0
                sub.usage_reset_at = timezone.now()
                sub.save()
        return sub if sub.is_active else None

    free_plan = SubscriptionPlan.objects.filter(
        is_active=True, price_monthly_ngn=0,
    ).order_by('id').first()
    if not free_plan:
        return None

    return EmployerSubscription.objects.create(
        employer=employer,
        plan=free_plan,
        is_active=True,
        usage_reset_at=timezone.now(),
    )


def check_employer_quota(employer, field: str) -> tuple[bool, EmployerSubscription | None]:
    """
    Return (allowed, subscription).
    field in {'search', 'outreach', 'post'}.
    """
    if not SubscriptionPlan.objects.filter(is_active=True).exists():
        return True, None
    sub = get_effective_subscription(employer)
    if sub is None:
        return False, None
    return sub.has_quota(field), sub


def increment_employer_usage(employer, field: str) -> None:
    """Atomically increment monthly usage counter for 'search' | 'outreach' | 'post'."""
    sub = get_effective_subscription(employer)
    if sub is None:
        return
    field_map = {
        'search':   'searches_used',
        'outreach': 'outreach_used',
        'post':     'posts_used',
    }
    col = field_map.get(field)
    if not col:
        return
    EmployerSubscription.objects.filter(pk=sub.pk).update(**{col: F(col) + 1})


def employer_can_download_cv(employer) -> bool:
    """Return True if the employer's active plan allows CV PDF downloads."""
    if not SubscriptionPlan.objects.filter(is_active=True).exists():
        return True
    sub = get_effective_subscription(employer)
    if sub is None:
        return False
    return bool(sub.plan.can_download_cv)
