import uuid

from django.conf import settings
from django.db import models


class EmailPreference(models.Model):
    """
    Per-user opt-in preferences for automated lifecycle, AI match, digest,
    and re-engagement emails.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='email_preference',
    )
    onboarding_emails = models.BooleanField(
        default=True,
        help_text='Welcome checklist, profile completion, and trust/verification tips.',
    )
    match_alerts = models.BooleanField(
        default=True,
        help_text='Instant CV OCR and AI job/gig match notifications.',
    )
    weekly_digest = models.BooleanField(
        default=True,
        help_text='Weekly curated jobs and digital gigs matching your skills and state.',
    )
    employer_digests = models.BooleanField(
        default=True,
        help_text='Daily summary of new applicants on active job or gig postings.',
    )
    reengagement_emails = models.BooleanField(
        default=True,
        help_text='Occasional reminders about new local openings when inactive.',
    )
    unsubscribed_all = models.BooleanField(
        default=False,
        help_text='Master opt-out for all non-essential engagement and digest emails.',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Email Preference'
        verbose_name_plural = 'Email Preferences'

    def __str__(self) -> str:
        status = 'Unsubscribed' if self.unsubscribed_all else 'Subscribed'
        return f'{self.user.username} ({status})'

    def allows(self, category: str) -> bool:
        """Return True if the user accepts emails for `category`."""
        if self.unsubscribed_all:
            return False
        if category == 'all':
            return True
        return bool(getattr(self, category, True))

    @classmethod
    def for_user(cls, user) -> 'EmailPreference':
        pref, _ = cls.objects.get_or_create(user=user)
        return pref


class EmailCampaignLog(models.Model):
    """
    Audit & deduplication log for automated engagement and digest emails.
    Prevents duplicate onboarding sends and enforces global send frequency caps.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='email_logs',
    )
    campaign_key = models.CharField(max_length=80, db_index=True)
    context_key = models.CharField(max_length=120, blank=True, default='')
    subject = models.CharField(max_length=255)
    sent_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = 'Email Campaign Log'
        verbose_name_plural = 'Email Campaign Logs'
        ordering = ['-sent_at']
        indexes = [
            models.Index(fields=['user', 'campaign_key', 'sent_at']),
            models.Index(fields=['user', 'sent_at']),
        ]

    def __str__(self) -> str:
        return f'{self.user.username} :: {self.campaign_key} @ {self.sent_at:%Y-%m-%d}'


class EarlyUserSubscriber(models.Model):
    """
    Stores email addresses submitted via the footer 'Join Early Users & Get Job Alerts'
    form (including visitors who have not registered an account yet).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, max_length=254, db_index=True)
    source = models.CharField(max_length=50, default='footer_form')
    is_active = models.BooleanField(default=True, db_index=True)
    welcome_sent = models.BooleanField(default=False)
    subscribed_at = models.DateTimeField(auto_now_add=True)
    unsubscribed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Early User Subscriber'
        verbose_name_plural = 'Early User Subscribers'
        ordering = ['-subscribed_at']

    def __str__(self) -> str:
        status = 'Active' if self.is_active else 'Unsubscribed'
        return f'{self.email} ({status})'
