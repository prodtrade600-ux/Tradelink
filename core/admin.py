from django.contrib import admin

from core.models import EarlyUserSubscriber, EmailCampaignLog, EmailPreference


@admin.register(EarlyUserSubscriber)
class EarlyUserSubscriberAdmin(admin.ModelAdmin):
    list_display = ('email', 'is_active', 'welcome_sent', 'source', 'subscribed_at')
    list_filter = ('is_active', 'welcome_sent', 'source', 'subscribed_at')
    search_fields = ('email',)
    readonly_fields = ('id', 'subscribed_at', 'unsubscribed_at')


@admin.register(EmailPreference)
class EmailPreferenceAdmin(admin.ModelAdmin):
    list_display = (
        'user',
        'unsubscribed_all',
        'onboarding_emails',
        'match_alerts',
        'weekly_digest',
        'employer_digests',
        'reengagement_emails',
        'updated_at',
    )
    list_filter = (
        'unsubscribed_all',
        'onboarding_emails',
        'match_alerts',
        'weekly_digest',
        'employer_digests',
        'reengagement_emails',
    )
    search_fields = ('user__username', 'user__email')


@admin.register(EmailCampaignLog)
class EmailCampaignLogAdmin(admin.ModelAdmin):
    list_display = ('user', 'campaign_key', 'context_key', 'subject', 'sent_at')
    list_filter = ('campaign_key', 'sent_at')
    search_fields = ('user__username', 'user__email', 'campaign_key', 'subject')
    readonly_fields = ('id', 'user', 'campaign_key', 'context_key', 'subject', 'sent_at')
