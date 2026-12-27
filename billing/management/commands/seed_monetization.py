"""
Seed default TradeLink NG monetization records:
  - Employer SubscriptionPlan tiers (Free, SME / Contractor, Corporate / Developer)
  - Self-serve BoostPackage tiers for profiles, jobs, digital gigs, and products
Safe to run multiple times (idempotent update_or_create).
"""

from decimal import Decimal
from django.core.management.base import BaseCommand

from billing.models import BoostPackage, BoostTargetType
from hiring.models import SubscriptionPlan


SUBSCRIPTION_PLANS = [
    {
        'name': 'Free Starter',
        'price_monthly_ngn': Decimal('0.00'),
        'talent_searches_per_month': 20,
        'direct_outreach_per_month': 3,
        'job_posts_per_month': 1,
        'can_download_cv': False,
        'is_active': True,
    },
    {
        'name': 'SME / Contractor',
        'price_monthly_ngn': Decimal('15000.00'),
        'talent_searches_per_month': 200,
        'direct_outreach_per_month': 25,
        'job_posts_per_month': 10,
        'can_download_cv': True,
        'is_active': True,
    },
    {
        'name': 'Corporate / Developer',
        'price_monthly_ngn': Decimal('75000.00'),
        'talent_searches_per_month': 0,   # unlimited
        'direct_outreach_per_month': 0,   # unlimited
        'job_posts_per_month': 0,         # unlimited
        'can_download_cv': True,
        'is_active': True,
    },
]

BOOST_PACKAGES = [
    # Artisan Profile boosts
    {
        'slug': 'worker-boost-7d',
        'name': 'Artisan Spotlight (7 Days)',
        'target_type': BoostTargetType.WORKER,
        'duration_days': 7,
        'price_ngn': Decimal('1500.00'),
        'description': 'Appear at the top of talent search & trade category pages for 7 days.',
        'display_order': 1,
    },
    {
        'slug': 'worker-boost-30d',
        'name': 'Artisan Pro Spotlight (30 Days)',
        'target_type': BoostTargetType.WORKER,
        'duration_days': 30,
        'price_ngn': Decimal('4500.00'),
        'description': 'Top placement across search & trade directories for a full month.',
        'display_order': 2,
    },
    # Digital Worker Profile boosts
    {
        'slug': 'digital-worker-boost-7d',
        'name': 'Digital Pro Spotlight (7 Days)',
        'target_type': BoostTargetType.DIGITAL_WORKER,
        'duration_days': 7,
        'price_ngn': Decimal('2000.00'),
        'description': 'Pin your digital profile near the top of search & category pages for 7 days.',
        'display_order': 1,
    },
    {
        'slug': 'digital-worker-boost-30d',
        'name': 'Digital Pro Spotlight (30 Days)',
        'target_type': BoostTargetType.DIGITAL_WORKER,
        'duration_days': 30,
        'price_ngn': Decimal('6000.00'),
        'description': 'Priority visibility across the digital directory for 30 days.',
        'display_order': 2,
    },
    # Trade Job boosts
    {
        'slug': 'job-boost-7d',
        'name': 'Featured Urgent Job (7 Days)',
        'target_type': BoostTargetType.JOB,
        'duration_days': 7,
        'price_ngn': Decimal('3000.00'),
        'description': 'Pin your job at the top of listings with a Featured badge for 7 days.',
        'display_order': 1,
    },
    {
        'slug': 'job-boost-14d',
        'name': 'Featured Urgent Job (14 Days)',
        'target_type': BoostTargetType.JOB,
        'duration_days': 14,
        'price_ngn': Decimal('5000.00'),
        'description': 'Double your hiring speed with 14 days of top job placement.',
        'display_order': 2,
    },
    # Digital Gig boosts
    {
        'slug': 'digital-gig-boost-7d',
        'name': 'Featured Digital Gig (7 Days)',
        'target_type': BoostTargetType.DIGITAL_GIG,
        'duration_days': 7,
        'price_ngn': Decimal('3500.00'),
        'description': 'Keep your digital gig pinned at the top of the gig board for 7 days.',
        'display_order': 1,
    },
    # Marketplace Product boosts
    {
        'slug': 'product-boost-7d',
        'name': 'Promoted Tool Listing (7 Days)',
        'target_type': BoostTargetType.PRODUCT,
        'duration_days': 7,
        'price_ngn': Decimal('1000.00'),
        'description': 'Show your tool or equipment at the top of marketplace search for 7 days.',
        'display_order': 1,
    },
    {
        'slug': 'product-boost-30d',
        'name': 'Promoted Tool Listing (30 Days)',
        'target_type': BoostTargetType.PRODUCT,
        'duration_days': 30,
        'price_ngn': Decimal('3000.00'),
        'description': 'Keep your listing promoted across categories for a full month.',
        'display_order': 2,
    },
]


class Command(BaseCommand):
    help = 'Seed default SubscriptionPlan and BoostPackage records for monetization.'

    def handle(self, *args, **options):
        for data in SUBSCRIPTION_PLANS:
            name = data['name']
            defaults = {k: v for k, v in data.items() if k != 'name'}
            obj, created = SubscriptionPlan.objects.update_or_create(name=name, defaults=defaults)
            verb = 'Created' if created else 'Updated'
            self.stdout.write(f'{verb} SubscriptionPlan: {obj}')

        for data in BOOST_PACKAGES:
            slug = data['slug']
            defaults = {k: v for k, v in data.items() if k != 'slug'}
            obj, created = BoostPackage.objects.update_or_create(slug=slug, defaults=defaults)
            verb = 'Created' if created else 'Updated'
            self.stdout.write(f'{verb} BoostPackage: {obj}')

        self.stdout.write(self.style.SUCCESS('Monetization plans and boost packages seeded successfully.'))
