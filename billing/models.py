"""
billing/models.py
=================
TradeLink NG — Centralized Monetization & Payment Ledger.

Tracks all non-escrow revenue streams paid via Flutterwave:
  • Employer hiring subscriptions  (tl_sub_...)
  • Self-serve featured boosts     (tl_boost_...)
  • KYC verification fee credits   (tl_kyc_...)
  • Value-add B2B / career orders  (tl_svc_...)
"""

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class PaymentTransaction(models.Model):
    """Unified Flutterwave payment ledger for non-escrow platform revenue."""

    class Purpose(models.TextChoices):
        SUBSCRIPTION  = 'subscription',  'Employer Subscription'
        BOOST         = 'boost',         'Featured / Boost Placement'
        KYC_FEE       = 'kyc_fee',       'KYC Verification Fee'
        SERVICE_ORDER = 'service_order', 'Value-Add Service Order'

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        PAID      = 'paid',      'Paid'
        FAILED    = 'failed',    'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    id                 = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user               = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='billing_transactions',
    )
    tx_ref             = models.CharField(max_length=120, unique=True, db_index=True)
    flw_transaction_id = models.CharField(max_length=120, blank=True)
    purpose            = models.CharField(max_length=25, choices=Purpose.choices, db_index=True)
    amount_ngn         = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    currency           = models.CharField(max_length=5, default='NGN')
    status             = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    description        = models.CharField(max_length=255, blank=True)
    metadata           = models.JSONField(default=dict, blank=True)
    paid_at            = models.DateTimeField(null=True, blank=True)
    created_at         = models.DateTimeField(auto_now_add=True)
    updated_at         = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['purpose', 'status', '-created_at']),
            models.Index(fields=['user', '-created_at']),
        ]
        verbose_name = 'Payment Transaction'
        verbose_name_plural = 'Payment Transactions'

    def __str__(self):
        return f'{self.tx_ref} — {self.get_purpose_display()} (₦{self.amount_ngn:,.2f}) [{self.status}]'


class BoostTargetType(models.TextChoices):
    WORKER         = 'worker',         'Artisan Profile'
    DIGITAL_WORKER = 'digital_worker', 'Digital Worker Profile'
    JOB            = 'job',            'Trade Job Listing'
    DIGITAL_GIG    = 'digital_gig',    'Digital Gig Listing'
    PRODUCT        = 'product',        'Marketplace Product'


class BoostPackage(models.Model):
    """Configurable self-serve boost pricing packages."""

    id            = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name          = models.CharField(max_length=120)
    slug          = models.SlugField(max_length=120, unique=True)
    target_type   = models.CharField(max_length=20, choices=BoostTargetType.choices, db_index=True)
    duration_days = models.PositiveSmallIntegerField(default=7)
    price_ngn     = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('1.00'))],
    )
    description   = models.TextField(blank=True)
    is_active     = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    created_at    = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['target_type', 'display_order', 'price_ngn']
        verbose_name = 'Boost Package'
        verbose_name_plural = 'Boost Packages'

    def __str__(self):
        return f'{self.name} ({self.duration_days}d) — ₦{self.price_ngn:,.0f}'


class FeaturedBoost(models.Model):
    """Tracks an active or historical self-serve featured placement."""

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending Payment'
        ACTIVE    = 'active',    'Active'
        EXPIRED   = 'expired',   'Expired'
        CANCELLED = 'cancelled', 'Cancelled'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user         = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='featured_boosts',
    )
    package      = models.ForeignKey(
        BoostPackage,
        on_delete=models.PROTECT,
        related_name='boosts',
    )
    payment      = models.ForeignKey(
        PaymentTransaction,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='boosts',
    )
    target_type  = models.CharField(max_length=20, choices=BoostTargetType.choices, db_index=True)
    target_id    = models.UUIDField(db_index=True)
    target_label = models.CharField(max_length=255, blank=True)
    status       = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    starts_at    = models.DateTimeField(null=True, blank=True)
    expires_at   = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['target_type', 'target_id', 'status']),
            models.Index(fields=['status', 'expires_at']),
        ]
        verbose_name = 'Featured Boost'
        verbose_name_plural = 'Featured Boosts'

    def __str__(self):
        return f'{self.get_target_type_display()}: {self.target_label or self.target_id} [{self.status}]'


class VerificationCredit(models.Model):
    """
    A prepaid credit granting one Dojah KYC lookup for a specific tier.
    Consumed when a user submits their NIN/BVN/CAC verification form.
    """

    class VerType(models.TextChoices):
        NIN = 'nin', 'NIN (Level 1)'
        BVN = 'bvn', 'BVN (Level 2)'
        CAC = 'cac', 'CAC (Level 3)'

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user       = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='verification_credits',
    )
    ver_type   = models.CharField(max_length=10, choices=VerType.choices, db_index=True)
    amount_ngn = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    payment    = models.ForeignKey(
        PaymentTransaction,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='verification_credits',
    )
    is_used    = models.BooleanField(default=False, db_index=True)
    used_at    = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'ver_type', 'is_used']),
        ]
        verbose_name = 'Verification Credit'
        verbose_name_plural = 'Verification Credits'

    def __str__(self):
        state = 'Used' if self.is_used else 'Available'
        return f'{self.user.username} — {self.ver_type.upper()} credit ({state})'


class ServiceOrder(models.Model):
    """
    Value-add B2B & career services:
      • Managed Hiring (we shortlist & vet 3 candidates for employers)
      • CV Polish / Formatting upgrade
      • Printable Verified Trade ID Card
    """

    class ServiceType(models.TextChoices):
        MANAGED_HIRING = 'managed_hiring', 'Managed Hiring & Shortlisting'
        CV_POLISH      = 'cv_polish',      'Professional CV Polish'
        TRADE_ID_CARD  = 'trade_id_card',  'Verified Trade ID Card'

    class Status(models.TextChoices):
        PENDING_PAYMENT = 'pending_payment', 'Pending Payment'
        PAID            = 'paid',            'Paid (Queued)'
        IN_PROGRESS     = 'in_progress',     'In Progress'
        COMPLETED       = 'completed',       'Completed'
        CANCELLED       = 'cancelled',       'Cancelled'

    id            = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user          = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='service_orders',
    )
    service_type  = models.CharField(max_length=25, choices=ServiceType.choices, db_index=True)
    title         = models.CharField(max_length=200)
    details       = models.TextField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    amount_ngn    = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('1.00'))],
    )
    payment       = models.ForeignKey(
        PaymentTransaction,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='service_orders',
    )
    status        = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING_PAYMENT,
        db_index=True,
    )
    admin_note    = models.TextField(blank=True)
    created_at    = models.DateTimeField(auto_now_add=True)
    updated_at    = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Service Order'
        verbose_name_plural = 'Service Orders'

    def __str__(self):
        return f'{self.get_service_type_display()} — {self.title} [{self.status}]'
