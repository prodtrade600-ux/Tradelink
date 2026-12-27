"""
core/sitemaps.py
================
Comprehensive XML Sitemaps for TradeLink NG across all public sections:
  - Static landing pages
  - Trade categories & artisan job listings & worker profiles
  - Digital skill categories, digital gigs & digital worker profiles
  - Equipment marketplace categories & active product listings
  - Programmatic local SEO pages (trade/skill + Nigerian state)
"""

from django.contrib.sitemaps import Sitemap
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone


class StaticViewSitemap(Sitemap):
    changefreq = 'daily'
    priority = 0.9

    def items(self):
        return [
            'home',
            'about',
            'marketplace:job_list',
            'marketplace:trade_list',
            'digital:directory',
            'digital:gig_list',
            'mktplace:product_list',
            'mktplace:category_list',
            'contacts:contact_us',
            'privacy_policy',
            'terms_of_use',
        ]

    def location(self, item):
        return reverse(item)


class TradeCategorySitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.85

    def items(self):
        from jobs.models import TradeCategory
        return TradeCategory.objects.filter(is_active=True).order_by('display_order', 'name')

    def location(self, obj):
        return obj.get_absolute_url()


class JobSitemap(Sitemap):
    changefreq = 'daily'
    priority = 0.9

    def items(self):
        from jobs.models import Job
        today = timezone.now().date()
        return (
            Job.objects.filter(status=Job.Status.ACTIVE)
            .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
            .order_by('-updated')
        )

    def lastmod(self, obj):
        return obj.updated

    def location(self, obj):
        return obj.get_absolute_url()


class WorkerProfileSitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.7

    def items(self):
        from jobs.models import WorkerProfile
        return (
            WorkerProfile.objects.select_related('user')
            .filter(profile_completion__gte=30)
            .order_by('-updated')
        )

    def lastmod(self, obj):
        return obj.updated

    def location(self, obj):
        return obj.get_absolute_url()


class DigitalSkillCategorySitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        from digital_skills.models import DigitalSkillCategory
        return DigitalSkillCategory.objects.filter(is_active=True).order_by('display_order', 'name')

    def location(self, obj):
        return obj.get_absolute_url()


class DigitalGigSitemap(Sitemap):
    changefreq = 'daily'
    priority = 0.9

    def items(self):
        from digital_skills.models import DigitalGig
        today = timezone.now().date()
        return (
            DigitalGig.objects.filter(status=DigitalGig.Status.ACTIVE)
            .filter(Q(deadline__isnull=True) | Q(deadline__gte=today))
            .order_by('-updated')
        )

    def lastmod(self, obj):
        return obj.updated

    def location(self, obj):
        return obj.get_absolute_url()


class DigitalWorkerSitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.7

    def items(self):
        from digital_skills.models import DigitalWorkerProfile
        return (
            DigitalWorkerProfile.objects.select_related('user')
            .filter(profile_completion__gte=30)
            .order_by('-updated')
        )

    def lastmod(self, obj):
        return obj.updated

    def location(self, obj):
        return obj.get_absolute_url()


class ProductCategorySitemap(Sitemap):
    changefreq = 'weekly'
    priority = 0.75

    def items(self):
        from marketplace.models import MarketplaceCategory
        return MarketplaceCategory.objects.filter(is_active=True).order_by('display_order', 'name')

    def location(self, obj):
        return obj.get_absolute_url()


class ProductSitemap(Sitemap):
    changefreq = 'daily'
    priority = 0.85

    def items(self):
        from marketplace.models import Product
        return Product.objects.filter(status=Product.Status.ACTIVE).order_by('-updated')

    def lastmod(self, obj):
        return obj.updated

    def location(self, obj):
        return obj.get_absolute_url()


class LocalLandingSitemap(Sitemap):
    """
    Programmatic local SEO pages where at least one active worker or job exists
    for a (trade_category, state) pair, preventing thin/empty URLs in the sitemap.
    """
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        from jobs.models import Job, WorkerProfile
        pairs = set(
            WorkerProfile.objects.filter(
                trade_category__is_active=True,
            ).exclude(state='').values_list('trade_category__slug', 'state')
        )
        pairs |= set(
            Job.objects.filter(
                status=Job.Status.ACTIVE,
                trade_category__is_active=True,
            ).exclude(state='').values_list('trade_category__slug', 'state')
        )
        return sorted((t, s) for t, s in pairs if t and s)

    def location(self, item):
        trade_slug, state_slug = item
        return reverse(
            'marketplace:trade_state_landing',
            kwargs={'trade_slug': trade_slug, 'state_slug': state_slug},
        )
