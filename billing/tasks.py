"""billing/tasks.py — Scheduled monetization maintenance tasks."""

import logging
from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(name='billing.tasks.expire_featured_boosts_task')
def expire_featured_boosts_task():
    """Expire overdue featured boosts and remove is_featured flags on targets."""
    from .services import expire_due_boosts
    expired_count = expire_due_boosts()
    logger.info('expire_featured_boosts_task: expired %s boost(s).', expired_count)
    return expired_count


@shared_task(name='billing.tasks.reset_employer_subscriptions_task')
def reset_employer_subscriptions_task():
    """
    Daily task:
      1. Mark paid subscriptions past expires_at inactive (downgrade to free limits).
      2. Reset monthly usage counters (searches_used, outreach_used, posts_used)
         when 30 days have passed since usage_reset_at (or started_at).
    """
    from datetime import timedelta
    from hiring.models import EmployerSubscription, SubscriptionPlan

    now = timezone.now()
    free_plan = SubscriptionPlan.objects.filter(price_monthly_ngn=0, is_active=True).order_by('id').first()

    # 1. Handle expired paid subscriptions
    expired_qs = EmployerSubscription.objects.filter(
        is_active=True,
        expires_at__isnull=False,
        expires_at__lte=now,
    ).select_related('plan')
    expired_count = 0
    for sub in expired_qs:
        if free_plan and sub.plan_id != free_plan.pk:
            sub.plan = free_plan
            sub.expires_at = None
            sub.is_active = True
            sub.searches_used = 0
            sub.outreach_used = 0
            sub.posts_used = 0
            sub.usage_reset_at = now
            sub.save()
        else:
            sub.is_active = False
            sub.save(update_fields=['is_active'])
        expired_count += 1

    # 2. Reset monthly usage counters every 30 days for active plans
    cutoff = now - timedelta(days=30)
    reset_qs = EmployerSubscription.objects.filter(is_active=True).filter(
        usage_reset_at__lte=cutoff
    )
    reset_count = reset_qs.update(
        searches_used=0,
        outreach_used=0,
        posts_used=0,
        usage_reset_at=now,
    )

    logger.info(
        'reset_employer_subscriptions_task: expired=%s, reset=%s.',
        expired_count, reset_count,
    )
    return {'expired': expired_count, 'reset': reset_count}
