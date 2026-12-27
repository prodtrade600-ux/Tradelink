"""
billing/views.py
================
Views for TradeLink NG monetization flows:
  • BillingDashboardView       — User payments, active boosts, KYC credits, service orders
  • BoostCheckoutListView      — Browse & start self-serve Featured Boosts
  • BoostPurchaseView          — POST: create boost + launch Flutterwave checkout
  • ServiceOrderCreateView     — B2B Managed Hiring, CV Polish, Trade ID Card checkout
  • RevenueDashboardView       — Staff-only analytics across all revenue streams
"""

import logging
from decimal import Decimal

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View

from .models import (
    BoostPackage,
    BoostTargetType,
    FeaturedBoost,
    PaymentTransaction,
    ServiceOrder,
    VerificationCredit,
)
from .services import (
    PREFIX_BOOST,
    PREFIX_SERVICE,
    create_and_initialize_billing_payment,
    get_boost_target,
    get_kyc_fee_ngn,
    get_service_price_ngn,
    get_target_label,
)

logger = logging.getLogger(__name__)


class BillingDashboardView(LoginRequiredMixin, View):
    template_name = 'billing/dashboard.html'

    def get(self, request):
        user = request.user
        transactions = PaymentTransaction.objects.filter(user=user).order_by('-created_at')[:30]
        active_boosts = FeaturedBoost.objects.filter(
            user=user,
            status=FeaturedBoost.Status.ACTIVE,
            expires_at__gt=timezone.now(),
        ).select_related('package')
        past_boosts = FeaturedBoost.objects.filter(user=user).exclude(
            status=FeaturedBoost.Status.ACTIVE,
            expires_at__gt=timezone.now(),
        ).select_related('package')[:15]
        kyc_credits = VerificationCredit.objects.filter(user=user).order_by('-created_at')[:15]
        service_orders = ServiceOrder.objects.filter(user=user).order_by('-created_at')[:15]

        subscription = None
        if hasattr(user, 'employer_profile'):
            from hiring.models import EmployerSubscription
            subscription = EmployerSubscription.objects.select_related('plan').filter(
                employer=user.employer_profile
            ).first()

        return render(request, self.template_name, {
            'transactions': transactions,
            'active_boosts': active_boosts,
            'past_boosts': past_boosts,
            'kyc_credits': kyc_credits,
            'service_orders': service_orders,
            'subscription': subscription,
            'kyc_fees': {
                'nin': get_kyc_fee_ngn('nin', user),
                'bvn': get_kyc_fee_ngn('bvn', user),
                'cac': get_kyc_fee_ngn('cac', user),
            },
            'service_prices': {
                'managed_hiring': get_service_price_ngn(ServiceOrder.ServiceType.MANAGED_HIRING),
                'cv_polish': get_service_price_ngn(ServiceOrder.ServiceType.CV_POLISH),
                'trade_id_card': get_service_price_ngn(ServiceOrder.ServiceType.TRADE_ID_CARD),
            },
        })


class BoostCheckoutListView(LoginRequiredMixin, View):
    """
    GET /billing/boosts/
    Lists every eligible profile/job/gig/product owned by the user alongside
    matching active BoostPackage tiers so they can boost in one click.
    """
    template_name = 'billing/boost_options.html'

    def get(self, request):
        user = request.user
        packages_by_type = {}
        for pkg in BoostPackage.objects.filter(is_active=True).order_by('target_type', 'display_order', 'price_ngn'):
            packages_by_type.setdefault(pkg.target_type, []).append(pkg)

        targets = []
        if hasattr(user, 'worker_profile'):
            wp = user.worker_profile
            targets.append({
                'type': BoostTargetType.WORKER,
                'type_label': 'Artisan Profile',
                'id': wp.pk,
                'label': wp.user.get_full_name() or wp.user.username,
                'is_featured': wp.is_featured,
                'featured_until': wp.featured_until,
                'packages': packages_by_type.get(BoostTargetType.WORKER, []),
            })
            from marketplace.models import Product
            for product in Product.objects.filter(seller=wp, status=Product.Status.ACTIVE).order_by('-created')[:20]:
                targets.append({
                    'type': BoostTargetType.PRODUCT,
                    'type_label': 'Marketplace Product',
                    'id': product.pk,
                    'label': f'{product.title} (₦{product.price:,.0f})',
                    'is_featured': product.is_featured,
                    'featured_until': product.featured_until,
                    'packages': packages_by_type.get(BoostTargetType.PRODUCT, []),
                })

        if hasattr(user, 'digital_worker_profile'):
            dp = user.digital_worker_profile
            targets.append({
                'type': BoostTargetType.DIGITAL_WORKER,
                'type_label': 'Digital Worker Profile',
                'id': dp.pk,
                'label': dp.headline or dp.user.get_full_name() or dp.user.username,
                'is_featured': dp.is_featured,
                'featured_until': dp.featured_until,
                'packages': packages_by_type.get(BoostTargetType.DIGITAL_WORKER, []),
            })

        if hasattr(user, 'employer_profile'):
            from jobs.models import Job
            from digital_skills.models import DigitalGig
            ep = user.employer_profile
            for job in Job.objects.filter(employer=ep, status=Job.Status.ACTIVE).order_by('-created')[:20]:
                targets.append({
                    'type': BoostTargetType.JOB,
                    'type_label': 'Trade Job',
                    'id': job.pk,
                    'label': job.title,
                    'is_featured': job.is_featured,
                    'featured_until': job.featured_until,
                    'packages': packages_by_type.get(BoostTargetType.JOB, []),
                })
            for gig in DigitalGig.objects.filter(employer=ep, status=DigitalGig.Status.ACTIVE).order_by('-created')[:20]:
                targets.append({
                    'type': BoostTargetType.DIGITAL_GIG,
                    'type_label': 'Digital Gig',
                    'id': gig.pk,
                    'label': gig.title,
                    'is_featured': gig.is_featured,
                    'featured_until': gig.featured_until,
                    'packages': packages_by_type.get(BoostTargetType.DIGITAL_GIG, []),
                })

        preselected_type = request.GET.get('type', '')
        preselected_id = request.GET.get('id', '')

        return render(request, self.template_name, {
            'targets': targets,
            'preselected_type': preselected_type,
            'preselected_id': preselected_id,
        })


class BoostPurchaseView(LoginRequiredMixin, View):
    """POST /billing/boosts/purchase/ — initiate Flutterwave checkout for a boost."""

    def post(self, request):
        package_id = request.POST.get('package_id', '').strip()
        target_type = request.POST.get('target_type', '').strip()
        target_id = request.POST.get('target_id', '').strip()

        package = get_object_or_404(BoostPackage, pk=package_id, is_active=True)
        if package.target_type != target_type:
            messages.error(request, 'Selected boost package does not match that item type.')
            return redirect('billing:boost_list')

        target = get_boost_target(target_type, target_id, user=request.user)
        if target is None:
            messages.error(request, 'Could not find that item under your account.')
            return redirect('billing:boost_list')

        label = get_target_label(target_type, target)
        boost = FeaturedBoost.objects.create(
            user=request.user,
            package=package,
            target_type=target_type,
            target_id=target.pk,
            target_label=label,
            status=FeaturedBoost.Status.PENDING,
        )

        payment, init = create_and_initialize_billing_payment(
            user=request.user,
            purpose=PaymentTransaction.Purpose.BOOST,
            prefix=PREFIX_BOOST,
            amount_ngn=package.price_ngn,
            title='TradeLink Featured Boost',
            description=f'{package.name} ({package.duration_days} days) — {label}',
            metadata={
                'boost_id': str(boost.pk),
                'package_id': str(package.pk),
                'target_type': target_type,
                'target_id': str(target.pk),
            },
        )
        if not init.get('authorization_url'):
            boost.status = FeaturedBoost.Status.CANCELLED
            boost.save(update_fields=['status'])
            messages.error(request, 'Could not start Flutterwave payment. Please try again.')
            return redirect('billing:boost_list')

        boost.payment = payment
        boost.save(update_fields=['payment'])
        return redirect(init['authorization_url'])


class ServiceOrderCreateView(LoginRequiredMixin, View):
    """
    GET/POST /billing/services/<service_type>/
    Self-serve checkout for value-add services:
      - managed_hiring (B2B shortlist & vetting)
      - cv_polish      (Career CV formatting)
      - trade_id_card  (Printable QR Verified Trade ID Card)
    """
    template_name = 'billing/service_order.html'

    VALID_TYPES = {
        ServiceOrder.ServiceType.MANAGED_HIRING: {
            'heading': 'Managed Hiring & Candidate Shortlisting',
            'subtitle': 'Our team vets and delivers 3 interview-ready, NIN-verified candidates matched to your brief.',
            'title_placeholder': 'e.g. 2 Experienced Solar Installers — Lekki Phase 1',
            'details_placeholder': 'Describe skills required, start date, salary range, and location...',
        },
        ServiceOrder.ServiceType.CV_POLISH: {
            'heading': 'Professional CV Polish & Rewrite',
            'subtitle': 'Get a recruiter-ready PDF CV optimized for Nigerian employers and international remote gigs.',
            'title_placeholder': 'e.g. Senior React Developer CV Polish',
            'details_placeholder': 'Paste links to your LinkedIn/portfolio or highlight target roles...',
        },
        ServiceOrder.ServiceType.TRADE_ID_CARD: {
            'heading': 'Verified Trade ID Card (Printable QR Badge)',
            'subtitle': 'Receive a printable digital ID card displaying your TradeLink verification level and hire-me QR code.',
            'title_placeholder': 'e.g. Electrical Contractor Trade ID Card',
            'details_placeholder': 'Name to display on card, business name (optional), and primary trade...',
        },
    }

    def get(self, request, service_type):
        if service_type not in self.VALID_TYPES:
            messages.error(request, 'Unknown service requested.')
            return redirect('billing:dashboard')
        price = get_service_price_ngn(service_type)
        return render(request, self.template_name, {
            'service_type': service_type,
            'meta': self.VALID_TYPES[service_type],
            'price_ngn': price,
        })

    def post(self, request, service_type):
        if service_type not in self.VALID_TYPES:
            messages.error(request, 'Unknown service requested.')
            return redirect('billing:dashboard')

        title = request.POST.get('title', '').strip()
        details = request.POST.get('details', '').strip()
        contact_phone = request.POST.get('contact_phone', '').strip()

        if not title:
            messages.error(request, 'Please provide a short title for your request.')
            return redirect('billing:service_order', service_type=service_type)

        price = get_service_price_ngn(service_type)
        order = ServiceOrder.objects.create(
            user=request.user,
            service_type=service_type,
            title=title[:200],
            details=details,
            contact_phone=contact_phone[:30],
            amount_ngn=price,
            status=ServiceOrder.Status.PENDING_PAYMENT,
        )

        payment, init = create_and_initialize_billing_payment(
            user=request.user,
            purpose=PaymentTransaction.Purpose.SERVICE_ORDER,
            prefix=PREFIX_SERVICE,
            amount_ngn=price,
            title='TradeLink NG Service Order',
            description=f'{order.get_service_type_display()}: {order.title}',
            metadata={'service_order_id': str(order.pk), 'service_type': service_type},
        )
        if not init.get('authorization_url'):
            order.status = ServiceOrder.Status.CANCELLED
            order.save(update_fields=['status'])
            messages.error(request, 'Could not initialize payment. Please try again.')
            return redirect('billing:service_order', service_type=service_type)

        order.payment = payment
        order.save(update_fields=['payment'])
        return redirect(init['authorization_url'])


@method_decorator(staff_member_required, name='dispatch')
class RevenueDashboardView(View):
    """GET /billing/revenue/ — Staff-only revenue overview across every stream."""
    template_name = 'billing/revenue_dashboard.html'

    def get(self, request):
        from jobs.models import Milestone
        from marketplace.models import Order
        from digital_skills.models import DigitalMilestone
        from hiring.models import EmployerSubscription

        paid_billing = PaymentTransaction.objects.filter(status=PaymentTransaction.Status.PAID)
        by_purpose = {
            row['purpose']: {
                'total': row['total'] or Decimal('0.00'),
                'count': row['count'],
            }
            for row in paid_billing.values('purpose').annotate(
                total=Sum('amount_ngn'), count=Count('id'),
            )
        }

        # Escrow fees earned
        mkt_fees = Order.objects.filter(
            status__in=[Order.Status.CONFIRMED, Order.Status.COMPLETED]
        ).aggregate(total=Sum('platform_fee_amount'), gmv=Sum('agreed_price'), count=Count('id'))

        job_released = Milestone.objects.filter(status=Milestone.Status.RELEASED).select_related('contract')
        job_gmv = Decimal('0.00')
        job_fees = Decimal('0.00')
        for ms in job_released:
            job_gmv += ms.amount or Decimal('0.00')
            if ms.worker_amount is not None:
                job_fees += (ms.amount - ms.worker_amount)
            else:
                pct = Decimal(str(ms.contract.platform_fee_pct or Decimal('10.00')))
                job_fees += (ms.amount * pct / Decimal('100')).quantize(Decimal('0.01'))

        dig_released = DigitalMilestone.objects.filter(status=DigitalMilestone.Status.RELEASED).select_related('contract')
        dig_gmv = Decimal('0.00')
        dig_fees = Decimal('0.00')
        for ms in dig_released:
            dig_gmv += ms.amount or Decimal('0.00')
            if ms.worker_amount is not None:
                dig_fees += (ms.amount - ms.worker_amount)
            else:
                pct = Decimal(str(ms.contract.platform_fee_pct or Decimal('10.00')))
                dig_fees += (ms.amount * pct / Decimal('100')).quantize(Decimal('0.01'))

        direct_billing_total = paid_billing.aggregate(total=Sum('amount_ngn'))['total'] or Decimal('0.00')
        escrow_fee_total = (mkt_fees['total'] or Decimal('0.00')) + job_fees + dig_fees
        grand_total = direct_billing_total + escrow_fee_total

        active_paid_subs = EmployerSubscription.objects.filter(
            is_active=True, plan__price_monthly_ngn__gt=0,
        ).count()
        active_boosts = FeaturedBoost.objects.filter(
            status=FeaturedBoost.Status.ACTIVE, expires_at__gt=timezone.now(),
        ).count()

        recent_payments = PaymentTransaction.objects.select_related('user').order_by('-created_at')[:25]

        return render(request, self.template_name, {
            'grand_total': grand_total,
            'direct_billing_total': direct_billing_total,
            'escrow_fee_total': escrow_fee_total,
            'by_purpose': by_purpose,
            'mkt_gmv': mkt_fees['gmv'] or Decimal('0.00'),
            'mkt_fees': mkt_fees['total'] or Decimal('0.00'),
            'mkt_count': mkt_fees['count'] or 0,
            'job_gmv': job_gmv,
            'job_fees': job_fees,
            'job_count': job_released.count(),
            'dig_gmv': dig_gmv,
            'dig_fees': dig_fees,
            'dig_count': dig_released.count(),
            'active_paid_subs': active_paid_subs,
            'active_boosts': active_boosts,
            'recent_payments': recent_payments,
        })
