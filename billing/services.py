"""
billing/services.py
===================
Shared Flutterwave payment initialization, verification, and idempotent
fulfillment for subscriptions, boosts, KYC credits, and service orders.
"""

import logging
import uuid
from datetime import timedelta
from decimal import Decimal

import requests
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import (
    BoostTargetType,
    FeaturedBoost,
    PaymentTransaction,
    ServiceOrder,
    VerificationCredit,
)

logger = logging.getLogger(__name__)

FLW_BASE = 'https://api.flutterwave.com/v3'
FLW_TIMEOUT = 30

# tx_ref prefixes routed in FlutterwaveCallbackView & FlutterwaveWebhookView
PREFIX_SUBSCRIPTION = 'tl_sub_'
PREFIX_BOOST        = 'tl_boost_'
PREFIX_KYC          = 'tl_kyc_'
PREFIX_SERVICE      = 'tl_svc_'

BILLING_PREFIXES = (
    PREFIX_SUBSCRIPTION,
    PREFIX_BOOST,
    PREFIX_KYC,
    PREFIX_SERVICE,
)


def _flw_headers() -> dict:
    key = getattr(settings, 'FLW_SECRET_KEY', '') or ''
    return {
        'Authorization': f'Bearer {key.strip()}',
        'Content-Type': 'application/json',
    }


def _safe_json(resp) -> dict:
    if resp is None:
        return {}
    try:
        if not resp.text or not resp.text.strip():
            return {}
        return resp.json()
    except Exception:
        return {}


def get_kyc_fee_ngn(ver_type: str, user=None) -> Decimal:
    """
    Return the fee (in NGN) charged for a Dojah KYC verification check.
    Configurable via Django settings / env vars:
      - KYC_NIN_FEE_NGN (default 0 when KYC_FREE_FIRST_NIN is True, else 500)
      - KYC_BVN_FEE_NGN (default 1000)
      - KYC_CAC_FEE_NGN (default 4000)
    """
    ver_type = (ver_type or '').lower()
    if ver_type == 'nin':
        free_first = getattr(settings, 'KYC_FREE_FIRST_NIN', True)
        if free_first:
            if user is None:
                return Decimal('0.00')
            from verification.models import VerificationAttempt
            has_attempted = VerificationAttempt.objects.filter(
                user=user, ver_type=VerificationAttempt.VerType.NIN,
            ).exists()
            if not has_attempted:
                return Decimal('0.00')
        return Decimal(str(getattr(settings, 'KYC_NIN_FEE_NGN', '500.00')))
    if ver_type == 'bvn':
        return Decimal(str(getattr(settings, 'KYC_BVN_FEE_NGN', '1000.00')))
    if ver_type == 'cac':
        return Decimal(str(getattr(settings, 'KYC_CAC_FEE_NGN', '4000.00')))
    return Decimal('0.00')


def get_service_price_ngn(service_type: str) -> Decimal:
    """Return configured price (in NGN) for value-add service orders."""
    prices = {
        ServiceOrder.ServiceType.MANAGED_HIRING: Decimal(str(getattr(settings, 'SERVICE_MANAGED_HIRING_FEE_NGN', '25000.00'))),
        ServiceOrder.ServiceType.CV_POLISH:      Decimal(str(getattr(settings, 'SERVICE_CV_POLISH_FEE_NGN', '1500.00'))),
        ServiceOrder.ServiceType.TRADE_ID_CARD:  Decimal(str(getattr(settings, 'SERVICE_TRADE_ID_CARD_FEE_NGN', '2500.00'))),
    }
    return prices.get(service_type, Decimal('0.00'))


def generate_tx_ref(prefix: str) -> str:
    return f'{prefix}{uuid.uuid4().hex[:22]}'


def initialize_flutterwave_payment(
    *,
    tx_ref: str,
    amount_ngn: Decimal,
    email: str,
    title: str,
    description: str,
    meta: dict | None = None,
    redirect_url: str | None = None,
) -> dict:
    """
    Create a Flutterwave Standard Payment link.
    Returns {'authorization_url': ..., 'reference': tx_ref} or {} on failure.
    """
    payload = {
        'tx_ref': tx_ref,
        'amount': float(Decimal(str(amount_ngn)).quantize(Decimal('0.01'))),
        'currency': 'NGN',
        'redirect_url': redirect_url or settings.FLW_REDIRECT_URL,
        'customer': {'email': email},
        'meta': meta or {},
        'customizations': {
            'title': title[:60],
            'description': description[:120],
        },
    }
    try:
        resp = requests.post(
            f'{FLW_BASE}/payments',
            json=payload,
            headers=_flw_headers(),
            timeout=FLW_TIMEOUT,
        )
    except requests.RequestException:
        logger.exception('initialize_flutterwave_payment failed for tx_ref=%s', tx_ref)
        return {}

    data = _safe_json(resp)
    if resp.ok and data.get('status') == 'success':
        link = data.get('data', {}).get('link')
        if link:
            return {'authorization_url': link, 'reference': tx_ref}

    logger.error(
        'initialize_flutterwave_payment: Flutterwave error for %s (HTTP %s): %s',
        tx_ref, resp.status_code, data.get('message') or resp.text[:200],
    )
    return {}


def verify_flutterwave_transaction(tx_ref: str, expected_amount: Decimal, transaction_id: str | None = None) -> tuple[bool, dict]:
    """
    Verify a Flutterwave payment using transaction_id (preferred) or tx_ref lookup.
    Validates currency == NGN, status successful/completed, and paid amount >= expected_amount.
    """
    try:
        if transaction_id:
            resp = requests.get(
                f'{FLW_BASE}/transactions/{transaction_id}/verify',
                headers=_flw_headers(),
                timeout=FLW_TIMEOUT,
            )
            data = _safe_json(resp)
            tx_data = data.get('data') or {}
            if not resp.ok or data.get('status') != 'success':
                return False, {}
        else:
            resp = requests.get(
                f'{FLW_BASE}/transactions',
                params={'tx_ref': tx_ref},
                headers=_flw_headers(),
                timeout=FLW_TIMEOUT,
            )
            data = _safe_json(resp)
            tx_list = data.get('data') or []
            if not resp.ok or data.get('status') != 'success' or not tx_list:
                return False, {}
            tx_data = tx_list[0]
    except requests.RequestException:
        logger.exception('verify_flutterwave_transaction failed for tx_ref=%s', tx_ref)
        return False, {}

    if tx_data.get('tx_ref') and tx_data.get('tx_ref') != tx_ref:
        logger.warning('verify_flutterwave_transaction: tx_ref mismatch (%s vs %s)', tx_data.get('tx_ref'), tx_ref)
        return False, {}

    tx_status = (tx_data.get('status') or '').lower()
    currency = (tx_data.get('currency') or 'NGN').upper()
    try:
        paid_amount = Decimal(str(tx_data.get('amount', '0')))
    except Exception:
        return False, {}

    if tx_status not in ('successful', 'completed'):
        return False, tx_data
    if currency != 'NGN':
        return False, tx_data
    if paid_amount < Decimal(str(expected_amount)):
        logger.warning(
            'verify_flutterwave_transaction: underpayment for %s (paid=%s < expected=%s)',
            tx_ref, paid_amount, expected_amount,
        )
        return False, tx_data

    return True, tx_data


def create_and_initialize_billing_payment(
    *,
    user,
    purpose: str,
    prefix: str,
    amount_ngn: Decimal,
    title: str,
    description: str,
    metadata: dict | None = None,
) -> tuple[PaymentTransaction | None, dict]:
    """Create a pending PaymentTransaction and return (payment, flutterwave_init_dict)."""
    amount = Decimal(str(amount_ngn)).quantize(Decimal('0.01'))
    tx_ref = generate_tx_ref(prefix)
    payment = PaymentTransaction.objects.create(
        user=user,
        tx_ref=tx_ref,
        purpose=purpose,
        amount_ngn=amount,
        description=description[:255],
        metadata=metadata or {},
    )
    init = initialize_flutterwave_payment(
        tx_ref=tx_ref,
        amount_ngn=amount,
        email=user.email,
        title=title,
        description=description,
        meta={'payment_id': str(payment.pk), 'purpose': purpose, **(metadata or {})},
    )
    if not init.get('authorization_url'):
        payment.status = PaymentTransaction.Status.FAILED
        payment.save(update_fields=['status', 'updated_at'])
        return payment, {}
    return payment, init


# ──────────────────────────────────────────────────────────────────────────────
#  BOOST TARGET RESOLUTION & EXPIRY
# ──────────────────────────────────────────────────────────────────────────────

def get_boost_target(target_type: str, target_id, user=None):
    """
    Resolve a boost target object (optionally checking ownership when user is passed).
    Returns the model instance or None.
    """
    from jobs.models import Job, WorkerProfile
    from digital_skills.models import DigitalGig, DigitalWorkerProfile
    from marketplace.models import Product

    if target_type == BoostTargetType.WORKER:
        qs = WorkerProfile.objects.select_related('user')
        if user is not None:
            qs = qs.filter(user=user)
        return qs.filter(pk=target_id).first()

    if target_type == BoostTargetType.DIGITAL_WORKER:
        qs = DigitalWorkerProfile.objects.select_related('user')
        if user is not None:
            qs = qs.filter(user=user)
        return qs.filter(pk=target_id).first()

    if target_type == BoostTargetType.JOB:
        qs = Job.objects.select_related('employer__user')
        if user is not None:
            qs = qs.filter(employer__user=user)
        return qs.filter(pk=target_id).first()

    if target_type == BoostTargetType.DIGITAL_GIG:
        qs = DigitalGig.objects.select_related('employer__user')
        if user is not None:
            qs = qs.filter(employer__user=user)
        return qs.filter(pk=target_id).first()

    if target_type == BoostTargetType.PRODUCT:
        qs = Product.objects.select_related('seller__user')
        if user is not None:
            qs = qs.filter(seller__user=user)
        return qs.filter(pk=target_id).first()

    return None


def get_target_label(target_type: str, obj) -> str:
    if obj is None:
        return ''
    if target_type in (BoostTargetType.WORKER, BoostTargetType.DIGITAL_WORKER):
        return obj.user.get_full_name() or obj.user.username
    return getattr(obj, 'title', str(obj))[:255]


def activate_boost(boost: FeaturedBoost) -> None:
    """Activate a FeaturedBoost and extend featured_until on the target object."""
    now = timezone.now()
    target = get_boost_target(boost.target_type, boost.target_id)

    base_start = now
    if target is not None:
        current_until = getattr(target, 'featured_until', None)
        if current_until and current_until > now:
            base_start = current_until

    expires_at = base_start + timedelta(days=boost.package.duration_days)
    boost.status = FeaturedBoost.Status.ACTIVE
    boost.starts_at = now
    boost.expires_at = expires_at
    boost.save(update_fields=['status', 'starts_at', 'expires_at'])

    if target is not None:
        update_fields = []
        if hasattr(target, 'is_featured'):
            target.is_featured = True
            update_fields.append('is_featured')
        if hasattr(target, 'featured_until'):
            target.featured_until = expires_at
            update_fields.append('featured_until')
        if update_fields:
            target.save(update_fields=update_fields)


def expire_due_boosts() -> int:
    """Mark overdue active FeaturedBoosts expired and clear target flags if none remain."""
    now = timezone.now()
    due = list(
        FeaturedBoost.objects.filter(
            status=FeaturedBoost.Status.ACTIVE,
            expires_at__lte=now,
        )
    )
    count = 0
    for boost in due:
        boost.status = FeaturedBoost.Status.EXPIRED
        boost.save(update_fields=['status'])
        count += 1

        still_active = FeaturedBoost.objects.filter(
            target_type=boost.target_type,
            target_id=boost.target_id,
            status=FeaturedBoost.Status.ACTIVE,
            expires_at__gt=now,
        ).exists()
        if not still_active:
            target = get_boost_target(boost.target_type, boost.target_id)
            if target is not None:
                update_fields = []
                if hasattr(target, 'is_featured'):
                    target.is_featured = False
                    update_fields.append('is_featured')
                if hasattr(target, 'featured_until'):
                    target.featured_until = None
                    update_fields.append('featured_until')
                if update_fields:
                    target.save(update_fields=update_fields)
    return count


# ──────────────────────────────────────────────────────────────────────────────
#  IDEMPOTENT FULFILLMENT
# ──────────────────────────────────────────────────────────────────────────────

def _fulfill_subscription(payment: PaymentTransaction) -> str:
    from hiring.models import EmployerSubscription, SubscriptionPlan
    from jobs.models import Notification

    plan_id = payment.metadata.get('plan_id')
    plan = SubscriptionPlan.objects.filter(pk=plan_id, is_active=True).first()
    if not plan or not hasattr(payment.user, 'employer_profile'):
        logger.error('_fulfill_subscription: invalid plan or employer for payment %s', payment.tx_ref)
        return reverse('hiring:pricing')

    employer = payment.user.employer_profile
    now = timezone.now()
    sub = EmployerSubscription.objects.filter(employer=employer).first()
    base_date = now
    if sub and sub.is_active and sub.expires_at and sub.expires_at > now:
        base_date = sub.expires_at

    new_expires = base_date + timedelta(days=30)
    if sub:
        sub.plan = plan
        sub.is_active = True
        sub.expires_at = new_expires
        sub.flutterwave_ref = payment.tx_ref
        sub.paystack_ref = payment.tx_ref
        sub.searches_used = 0
        sub.outreach_used = 0
        sub.posts_used = 0
        sub.usage_reset_at = now
        sub.save()
    else:
        EmployerSubscription.objects.create(
            employer=employer,
            plan=plan,
            is_active=True,
            expires_at=new_expires,
            flutterwave_ref=payment.tx_ref,
            paystack_ref=payment.tx_ref,
            usage_reset_at=now,
        )

    Notification.objects.create(
        user=payment.user,
        notif_type=Notification.NotifType.SYSTEM,
        title=f'Subscription active: {plan.name}',
        body=f'Your {plan.name} plan is active until {new_expires:%d %b %Y}.',
        data={'plan_id': str(plan.pk), 'tx_ref': payment.tx_ref},
    )
    return reverse('hiring:pricing')


def _fulfill_boost(payment: PaymentTransaction) -> str:
    from jobs.models import Notification

    boost_id = payment.metadata.get('boost_id')
    boost = FeaturedBoost.objects.select_related('package').filter(pk=boost_id).first()
    if not boost:
        logger.error('_fulfill_boost: boost %s not found for payment %s', boost_id, payment.tx_ref)
        return reverse('billing:dashboard')

    boost.payment = payment
    boost.save(update_fields=['payment'])
    activate_boost(boost)

    Notification.objects.create(
        user=payment.user,
        notif_type=Notification.NotifType.SYSTEM,
        title=f'Boost activated: {boost.target_label or boost.get_target_type_display()}',
        body=f'Your featured boost is live until {boost.expires_at:%d %b %Y}.',
        data={'boost_id': str(boost.pk), 'tx_ref': payment.tx_ref},
    )
    return reverse('billing:dashboard')


def _fulfill_kyc(payment: PaymentTransaction) -> str:
    from jobs.models import Notification

    ver_type = (payment.metadata.get('ver_type') or '').lower()
    if ver_type not in ('nin', 'bvn', 'cac'):
        logger.error('_fulfill_kyc: invalid ver_type %r for payment %s', ver_type, payment.tx_ref)
        return reverse('verify:dashboard')

    VerificationCredit.objects.get_or_create(
        payment=payment,
        defaults={
            'user': payment.user,
            'ver_type': ver_type,
            'amount_ngn': payment.amount_ngn,
        },
    )
    Notification.objects.create(
        user=payment.user,
        notif_type=Notification.NotifType.SYSTEM,
        title=f'{ver_type.upper()} Verification Unlocked',
        body=f'Your payment of ₦{payment.amount_ngn:,.0f} succeeded. Complete your {ver_type.upper()} verification now.',
        data={'ver_type': ver_type, 'tx_ref': payment.tx_ref},
    )
    url_map = {'nin': 'verify:nin', 'bvn': 'verify:bvn', 'cac': 'verify:cac'}
    return reverse(url_map[ver_type])


def _fulfill_service_order(payment: PaymentTransaction) -> str:
    from jobs.models import Notification

    order_id = payment.metadata.get('service_order_id')
    order = ServiceOrder.objects.filter(pk=order_id).first()
    if not order:
        logger.error('_fulfill_service_order: order %s not found for payment %s', order_id, payment.tx_ref)
        return reverse('billing:dashboard')

    order.payment = payment
    order.status = ServiceOrder.Status.PAID
    order.save(update_fields=['payment', 'status', 'updated_at'])

    Notification.objects.create(
        user=payment.user,
        notif_type=Notification.NotifType.SYSTEM,
        title=f'Service order received: {order.get_service_type_display()}',
        body=f'We have received your payment of ₦{payment.amount_ngn:,.0f} and our team will reach out shortly.',
        data={'service_order_id': str(order.pk), 'tx_ref': payment.tx_ref},
    )
    return reverse('billing:dashboard')


def fulfill_billing_payment(tx_ref: str, transaction_id: str | None = None) -> tuple[bool, PaymentTransaction | None, str]:
    """
    Verify and idempotently fulfill any TradeLink billing payment (subscription,
    boost, KYC fee, or value-add service order).
    Returns (success, payment, redirect_url).
    """
    with transaction.atomic():
        payment = PaymentTransaction.objects.select_for_update().select_related('user').filter(tx_ref=tx_ref).first()
        if not payment:
            logger.error('fulfill_billing_payment: no PaymentTransaction for tx_ref=%s', tx_ref)
            return False, None, reverse('billing:dashboard')

        if payment.status == PaymentTransaction.Status.PAID:
            redirect_map = {
                PaymentTransaction.Purpose.SUBSCRIPTION:  reverse('hiring:pricing'),
                PaymentTransaction.Purpose.BOOST:         reverse('billing:dashboard'),
                PaymentTransaction.Purpose.KYC_FEE:       reverse({'nin': 'verify:nin', 'bvn': 'verify:bvn', 'cac': 'verify:cac'}.get((payment.metadata.get('ver_type') or '').lower(), 'verify:dashboard')),
                PaymentTransaction.Purpose.SERVICE_ORDER: reverse('billing:dashboard'),
            }
            return True, payment, redirect_map.get(payment.purpose, reverse('billing:dashboard'))

        ok, tx_data = verify_flutterwave_transaction(tx_ref, payment.amount_ngn, transaction_id=transaction_id)
        if not ok:
            return False, payment, reverse('billing:dashboard')

        payment.status = PaymentTransaction.Status.PAID
        payment.flw_transaction_id = str(tx_data.get('id') or transaction_id or '')
        payment.paid_at = timezone.now()
        payment.save(update_fields=['status', 'flw_transaction_id', 'paid_at', 'updated_at'])

        if payment.purpose == PaymentTransaction.Purpose.SUBSCRIPTION:
            redirect_url = _fulfill_subscription(payment)
        elif payment.purpose == PaymentTransaction.Purpose.BOOST:
            redirect_url = _fulfill_boost(payment)
        elif payment.purpose == PaymentTransaction.Purpose.KYC_FEE:
            redirect_url = _fulfill_kyc(payment)
        elif payment.purpose == PaymentTransaction.Purpose.SERVICE_ORDER:
            redirect_url = _fulfill_service_order(payment)
        else:
            redirect_url = reverse('billing:dashboard')

        return True, payment, redirect_url
