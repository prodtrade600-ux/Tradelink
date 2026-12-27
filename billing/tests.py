"""Focused unit tests for TradeLink NG monetization features."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from billing.models import (
    BoostPackage,
    BoostTargetType,
    FeaturedBoost,
    PaymentTransaction,
    ServiceOrder,
    VerificationCredit,
)
from billing.services import (
    activate_boost,
    expire_due_boosts,
    fulfill_billing_payment,
    get_kyc_fee_ngn,
)
from digital_skills.models import (
    DigitalApplication,
    DigitalContract,
    DigitalGig,
    DigitalMilestone,
)
from hiring.models import EmployerSubscription, SubscriptionPlan
from hiring.subscriptions import check_employer_quota, increment_employer_usage
from marketplace.fees import calculate_marketplace_fee
from marketplace.models import Order, Product
from verification.models import VerificationAttempt

User = get_user_model()


class MarketplaceTieredFeeTests(TestCase):
    def test_low_tier_5_percent(self):
        res = calculate_marketplace_fee(Decimal('50000'))
        self.assertEqual(res['fee_pct'], Decimal('5.00'))
        self.assertEqual(res['platform_fee'], Decimal('2500.00'))
        self.assertEqual(res['seller_payout'], Decimal('47500.00'))
        self.assertFalse(res['capped'])

    def test_mid_tier_3_percent(self):
        res = calculate_marketplace_fee(Decimal('250000'))
        self.assertEqual(res['fee_pct'], Decimal('3.00'))
        self.assertEqual(res['platform_fee'], Decimal('7500.00'))
        self.assertEqual(res['seller_payout'], Decimal('242500.00'))
        self.assertFalse(res['capped'])

    def test_high_tier_2_percent_and_cap(self):
        res_uncapped = calculate_marketplace_fee(Decimal('800000'))
        self.assertEqual(res_uncapped['fee_pct'], Decimal('2.00'))
        self.assertEqual(res_uncapped['platform_fee'], Decimal('16000.00'))
        self.assertFalse(res_uncapped['capped'])

        res_capped = calculate_marketplace_fee(Decimal('2000000'))
        self.assertEqual(res_capped['platform_fee'], Decimal('30000.00'))
        self.assertEqual(res_capped['seller_payout'], Decimal('1970000.00'))
        self.assertTrue(res_capped['capped'])


class MonetizationIntegrationTests(TestCase):
    def setUp(self):
        self.employer_user = User.objects.create_user(
            username='emp_money', email='emp_money@test.ng', password='Password123!',
            account_type='employer',
        )
        self.worker_user = User.objects.create_user(
            username='wrk_money', email='wrk_money@test.ng', password='Password123!',
            account_type='worker',
        )
        self.digital_user = User.objects.create_user(
            username='dig_money', email='dig_money@test.ng', password='Password123!',
            account_type='digital_worker',
        )
        self.employer = self.employer_user.employer_profile
        self.worker = self.worker_user.worker_profile
        self.digital = self.digital_user.digital_worker_profile

    def test_subscription_quota_and_fulfillment(self):
        free = SubscriptionPlan.objects.create(
            name='Free Test', price_monthly_ngn=Decimal('0'),
            talent_searches_per_month=2, direct_outreach_per_month=1,
            job_posts_per_month=1, can_download_cv=False,
        )
        pro = SubscriptionPlan.objects.create(
            name='Pro Test', price_monthly_ngn=Decimal('15000'),
            talent_searches_per_month=0, direct_outreach_per_month=25,
            job_posts_per_month=10, can_download_cv=True,
        )
        allowed, sub = check_employer_quota(self.employer, 'outreach')
        self.assertTrue(allowed)
        self.assertEqual(sub.plan, free)
        increment_employer_usage(self.employer, 'outreach')
        allowed_after, _ = check_employer_quota(self.employer, 'outreach')
        self.assertFalse(allowed_after)

        # Fulfill upgrade payment via mocked Flutterwave verification
        payment = PaymentTransaction.objects.create(
            user=self.employer_user,
            tx_ref='tl_sub_testupgrade001',
            purpose=PaymentTransaction.Purpose.SUBSCRIPTION,
            amount_ngn=Decimal('15000.00'),
            metadata={'plan_id': pro.pk},
        )
        with patch('billing.services.verify_flutterwave_transaction', return_value=(True, {'id': '999'})):
            ok, _, _ = fulfill_billing_payment(payment.tx_ref, transaction_id='999')
        self.assertTrue(ok)
        sub.refresh_from_db()
        self.assertEqual(sub.plan, pro)
        self.assertTrue(sub.has_quota('outreach'))

    def test_boost_activation_and_expiry(self):
        pkg = BoostPackage.objects.create(
            name='Worker 7d', slug='w-7d', target_type=BoostTargetType.WORKER,
            duration_days=7, price_ngn=Decimal('1500.00'),
        )
        boost = FeaturedBoost.objects.create(
            user=self.worker_user, package=pkg,
            target_type=BoostTargetType.WORKER, target_id=self.worker.pk,
            target_label='wrk_money',
        )
        activate_boost(boost)
        self.worker.refresh_from_db()
        self.assertTrue(self.worker.is_featured)
        self.assertIsNotNone(self.worker.featured_until)

        # Force expire
        boost.expires_at = timezone.now() - timedelta(minutes=5)
        boost.save(update_fields=['expires_at'])
        expired = expire_due_boosts()
        self.assertEqual(expired, 1)
        self.worker.refresh_from_db()
        self.assertFalse(self.worker.is_featured)

    def test_kyc_fee_and_credit_fulfillment(self):
        self.assertEqual(get_kyc_fee_ngn('nin', self.worker_user), Decimal('0.00'))
        VerificationAttempt.objects.create(
            user=self.worker_user, ver_type=VerificationAttempt.VerType.NIN,
            status=VerificationAttempt.Status.FAILED,
        )
        self.assertGreater(get_kyc_fee_ngn('nin', self.worker_user), Decimal('0.00'))
        self.assertGreater(get_kyc_fee_ngn('bvn', self.worker_user), Decimal('0.00'))

        payment = PaymentTransaction.objects.create(
            user=self.worker_user, tx_ref='tl_kyc_testbvn001',
            purpose=PaymentTransaction.Purpose.KYC_FEE,
            amount_ngn=Decimal('1000.00'),
            metadata={'ver_type': 'bvn'},
        )
        with patch('billing.services.verify_flutterwave_transaction', return_value=(True, {'id': '777'})):
            ok, _, _ = fulfill_billing_payment(payment.tx_ref, transaction_id='777')
        self.assertTrue(ok)
        self.assertTrue(
            VerificationCredit.objects.filter(user=self.worker_user, ver_type='bvn', is_used=False).exists()
        )

    def test_digital_milestone_payout_math(self):
        gig = DigitalGig.objects.create(
            employer=self.employer, title='Build Landing Page', description='React page',
            status=DigitalGig.Status.ACTIVE,
        )
        app = DigitalApplication.objects.create(gig=gig, worker=self.digital, status=DigitalApplication.Status.HIRED)
        contract = DigitalContract.objects.create(
            gig=gig, application=app, employer=self.employer, worker=self.digital,
        )
        ms = DigitalMilestone.objects.create(
            contract=contract, title='Design & Build', amount=Decimal('100000.00'),
        )
        fee, worker_amt = ms.compute_payout()
        self.assertEqual(fee, Decimal('10000.00'))
        self.assertEqual(worker_amt, Decimal('90000.00'))
