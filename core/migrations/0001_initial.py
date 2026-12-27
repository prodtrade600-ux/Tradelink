from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='EmailPreference',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('onboarding_emails', models.BooleanField(default=True, help_text='Welcome checklist, profile completion, and trust/verification tips.')),
                ('match_alerts', models.BooleanField(default=True, help_text='Instant CV OCR and AI job/gig match notifications.')),
                ('weekly_digest', models.BooleanField(default=True, help_text='Weekly curated jobs and digital gigs matching your skills and state.')),
                ('employer_digests', models.BooleanField(default=True, help_text='Daily summary of new applicants on active job or gig postings.')),
                ('reengagement_emails', models.BooleanField(default=True, help_text='Occasional reminders about new local openings when inactive.')),
                ('unsubscribed_all', models.BooleanField(default=False, help_text='Master opt-out for all non-essential engagement and digest emails.')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='email_preference', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Email Preference',
                'verbose_name_plural': 'Email Preferences',
            },
        ),
        migrations.CreateModel(
            name='EmailCampaignLog',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('campaign_key', models.CharField(db_index=True, max_length=80)),
                ('context_key', models.CharField(blank=True, default='', max_length=120)),
                ('subject', models.CharField(max_length=255)),
                ('sent_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='email_logs', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Email Campaign Log',
                'verbose_name_plural': 'Email Campaign Logs',
                'ordering': ['-sent_at'],
                'indexes': [
                    models.Index(fields=['user', 'campaign_key', 'sent_at'], name='core_emailc_user_id_9a0d6a_idx'),
                    models.Index(fields=['user', 'sent_at'], name='core_emailc_user_id_3c6e2f_idx'),
                ],
            },
        ),
    ]
