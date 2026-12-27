"""
core/signals.py
===============
Lifecycle signals for automated Day 0 user welcome emails on signup.
"""

import logging

from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

logger = logging.getLogger(__name__)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def queue_welcome_email_on_signup(sender, instance, created, **kwargs):
    """Queue a role-tailored Day 0 Welcome email after a new user transaction commits."""
    if not created or not getattr(instance, 'email', ''):
        return

    user_id = str(instance.pk)

    def _enqueue():
        try:
            from core.tasks import send_welcome_email_task
            send_welcome_email_task.delay(user_id)
        except Exception as exc:
            logger.info('Could not queue Day 0 welcome email for user %s: %s', user_id, exc)

    transaction.on_commit(_enqueue)
