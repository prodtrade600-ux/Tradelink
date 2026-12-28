from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from core.seo import faq_ld, get_base_url, organization_and_website_ld
from core.utils import get_homepage_cache_key


_HOME_FAQ_PAIRS = [
    (
        'Is TradeLink NG free for skilled workers?',
        'Yes — creating a worker profile, browsing jobs, and applying to openings is completely free. There are no hidden fees or subscription costs.',
    ),
    (
        'What trades can I register as on the platform?',
        'We support Electricians, Plumbers, Carpenters, Welders, Masons, Painters, Solar Installers, HVAC Technicians, Auto Mechanics, Hair Stylists, Tailors, Caterers, and digital skill categories.',
    ),
    (
        'How does AI job matching work for workers?',
        'Once your profile or CV is complete, our AI analyses your listed skills, years of experience, and preferred location — then automatically surfaces job openings that best match your profile.',
    ),
    (
        'How do I get the Verified Worker badge?',
        'The Verified badge is awarded after we confirm your identity (NIN/BVN/CAC) and skill credentials. Verification boosts profile visibility and trust with employers.',
    ),
    (
        'Which Nigerian states does TradeLink NG cover?',
        'We cover all 36 Nigerian states plus the FCT (Abuja), including Lagos, Rivers (Port Harcourt), Enugu, Kano, and Oyo (Ibadan).',
    ),
]


def homepage(request):
    """
    Homepage view — passes real database data (short-lived cache for fast TTFB)
    plus homepage Schema.org JSON-LD (Organization, WebSite, FAQPage).
    """
    from jobs.models import (
        TradeCategory,
        Job,
        WorkerProfile,
        EmployerProfile,
        NIGERIAN_STATES,
    )
    from digital_skills.models import (
        DigitalSkillCategory,
        DigitalGig,
        DigitalWorkerProfile,
    )
    from marketplace.models import Product
    from hiring.models import SubscriptionPlan

    today = timezone.now().date()
    cache_key = get_homepage_cache_key(today)
    cached = cache.get(cache_key)
    if cached is None:
        active_jobs_q = Q(status=Job.Status.ACTIVE) & (
            Q(deadline__isnull=True) | Q(deadline__gte=today)
        )
        active_gigs_q = Q(status=DigitalGig.Status.ACTIVE) & (
            Q(deadline__isnull=True) | Q(deadline__gte=today)
        )
        all_categories = list(
            TradeCategory.objects.filter(is_active=True)
            .annotate(
                job_count=Count(
                    'jobs',
                    filter=Q(jobs__status=Job.Status.ACTIVE)
                    & (Q(jobs__deadline__isnull=True) | Q(jobs__deadline__gte=today)),
                    distinct=True,
                ),
                worker_count=Count('workers', distinct=True),
            )
            .order_by('display_order', 'name')
        )
        digital_categories = list(
            DigitalSkillCategory.objects.filter(is_active=True)
            .annotate(
                gig_count=Count(
                    'gigs',
                    filter=Q(gigs__status=DigitalGig.Status.ACTIVE)
                    & (Q(gigs__deadline__isnull=True) | Q(gigs__deadline__gte=today)),
                    distinct=True,
                ),
                worker_count=Count('primary_workers', distinct=True),
            )
            .order_by('display_order', 'name')
        )
        featured_jobs = list(
            Job.objects.filter(active_jobs_q)
            .select_related('employer', 'trade_category')
            .prefetch_related('required_skills')
            .order_by('-is_featured', '-created')[:6]
        )
        featured_digital_gigs = list(
            DigitalGig.objects.filter(active_gigs_q)
            .select_related('employer', 'category')
            .prefetch_related('required_sub_skills')
            .order_by('-is_featured', '-created')[:6]
        )
        featured_products = list(
            Product.objects.filter(status=Product.Status.ACTIVE)
            .select_related('category', 'seller__user')
            .prefetch_related('images')
            .order_by('-is_featured', '-created')[:4]
        )
        subscription_plans = list(
            SubscriptionPlan.objects.filter(is_active=True)
            .order_by('price_monthly_ngn')[:3]
        )
        cached = {
            'all_categories':        all_categories,
            'categories':            all_categories[:8],
            'digital_categories':    digital_categories[:8],
            'featured_jobs':         featured_jobs,
            'featured_digital_gigs': featured_digital_gigs,
            'featured_products':     featured_products,
            'subscription_plans':    subscription_plans,
            'total_workers':         WorkerProfile.objects.count(),
            'total_digital_workers': DigitalWorkerProfile.objects.count(),
            'total_jobs':            Job.objects.filter(active_jobs_q).count(),
            'total_digital_gigs':    DigitalGig.objects.filter(active_gigs_q).count(),
            'total_products':        Product.objects.filter(status=Product.Status.ACTIVE).count(),
            'total_employers':       EmployerProfile.objects.count(),
        }
        cache.set(cache_key, cached, 180)

    base_url = get_base_url(request)
    structured_data = organization_and_website_ld(base_url) + [faq_ld(_HOME_FAQ_PAIRS)]

    return render(request, 'jobs/index.html', {
        **cached,
        'nigerian_states': NIGERIAN_STATES,
        'structured_data': structured_data,
        'canonical_url':   f'{base_url}/',
    })


def login_user(request):
    return render(request, 'jobs/login.html')


def about_us(request):
    """About Us view detailing TradeLink NG's mission, ecosystem, and verification."""
    from jobs.models import (
        TradeCategory,
        WorkerProfile,
        Job,
        EmployerProfile,
        NIGERIAN_STATES,
    )

    cached = cache.get('core:about_data:v1')
    if cached is None:
        categories = list(TradeCategory.objects.filter(is_active=True).order_by('display_order', 'name'))
        cached = {
            'total_workers':   WorkerProfile.objects.count(),
            'total_jobs':      Job.objects.filter(status=Job.Status.ACTIVE).count(),
            'total_employers': EmployerProfile.objects.count(),
            'categories':      categories,
            'total_trades':    len(categories) or 36,
        }
        cache.set('core:about_data:v1', cached, 300)

    base_url = get_base_url(request)
    return render(request, 'about.html', {
        **cached,
        'nigerian_states_count': len(NIGERIAN_STATES) if NIGERIAN_STATES else 37,
        'canonical_url':         f'{base_url}/about/',
    })


def privacy_policy(request):
    return render(request, 'privacy_policy.html', {
        'page_title': 'Privacy Policy - TradeLink NG',
    })


def terms_of_use(request):
    return render(request, 'terms_of_use.html', {
        'page_title': 'Terms of Use - TradeLink NG',
    })


def robots_txt(request):
    """Serve robots.txt pointing search crawlers to the sitemap index."""
    base_url = get_base_url(request)
    lines = [
        'User-agent: *',
        'Allow: /',
        'Disallow: /admin/',
        'Disallow: /accounts/',
        'Disallow: /signin/',
        'Disallow: /register/',
        'Disallow: /dashboard/',
        'Disallow: /profile/',
        'Disallow: /applications/',
        'Disallow: /matches/',
        'Disallow: /employer/',
        'Disallow: /escrow/',
        'Disallow: /webhooks/',
        'Disallow: /digital/dashboard/',
        'Disallow: /digital/cv/',
        'Disallow: /digital/my-applications/',
        'Disallow: /digital/my-gigs/',
        'Disallow: /digital/matches/',
        'Disallow: /digital/profile/setup/',
        'Disallow: /digital/profile/edit/',
        'Disallow: /digital/portfolio/',
        'Disallow: /marketplace/dashboard/',
        'Disallow: /marketplace/orders/',
        'Disallow: /marketplace/seller/',
        'Disallow: /marketplace/disputes/',
        'Disallow: /chats/',
        'Disallow: /verify/',
        'Disallow: /hire/inbox/',
        'Disallow: /hire/pipeline/',
        'Disallow: /hire/saved/',
        'Disallow: /api/',
        'Disallow: /digital/ajax/',
        '',
        f'Sitemap: {base_url}/sitemap.xml',
    ]
    resp = HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')
    resp['Cache-Control'] = 'public, max-age=86400'
    return resp


@login_required
def email_preferences(request):
    """Allow authenticated users to manage TradeLink NG email notification settings."""
    from core.models import EmailPreference

    pref = EmailPreference.for_user(request.user)
    if request.method == 'POST':
        unsub_all = request.POST.get('unsubscribed_all') == 'on'
        pref.unsubscribed_all = unsub_all
        pref.onboarding_emails = request.POST.get('onboarding_emails') == 'on'
        pref.match_alerts = request.POST.get('match_alerts') == 'on'
        pref.weekly_digest = request.POST.get('weekly_digest') == 'on'
        pref.employer_digests = request.POST.get('employer_digests') == 'on'
        pref.reengagement_emails = request.POST.get('reengagement_emails') == 'on'
        pref.save()
        messages.success(request, 'Your email preferences have been updated.')
        return redirect('email_preferences')

    return render(request, 'accounts/email_preferences.html', {
        'pref': pref,
    })


@csrf_exempt
def email_unsubscribe(request, token):
    """
    One-click email unsubscribe supporting both browser GET clicks and RFC 8058
    POST List-Unsubscribe=One-Click requests using a signed token.
    """
    from django.contrib.auth import get_user_model
    from core.models import EmailPreference
    from core.service.email_engagement import parse_unsubscribe_token

    parsed = parse_unsubscribe_token(token)
    if not parsed:
        if request.method == 'POST':
            return HttpResponse('Invalid or expired unsubscribe token.', status=400)
        return render(request, 'accounts/unsubscribe_confirm.html', {
            'valid': False,
        }, status=400)

    user_id, category = parsed
    User = get_user_model()
    user = User.objects.filter(pk=user_id).first()
    if not user:
        if request.method == 'POST':
            return HttpResponse('User not found.', status=404)
        return render(request, 'accounts/unsubscribe_confirm.html', {'valid': False}, status=404)

    pref = EmailPreference.for_user(user)
    action = request.POST.get('action', 'unsubscribe')

    if request.method == 'POST' and action == 'resubscribe':
        pref.unsubscribed_all = False
        if category != 'all' and hasattr(pref, category):
            setattr(pref, category, True)
        pref.save()
        resubscribed = True
    else:
        if category == 'all' or request.method == 'POST':
            pref.unsubscribed_all = True
        elif hasattr(pref, category):
            setattr(pref, category, False)
        else:
            pref.unsubscribed_all = True
        pref.save()
        resubscribed = False

    if request.method == 'POST' and action != 'resubscribe' and not request.POST.get('csrfmiddlewaretoken'):
        # RFC 8058 mail-client one-click POST
        return HttpResponse('Unsubscribed', status=200)

    return render(request, 'accounts/unsubscribe_confirm.html', {
        'valid': True,
        'category': category,
        'pref': pref,
        'resubscribed': resubscribed,
        'token': token,
    })


def early_user_subscribe(request):
    """
    POST /join-early-users/
    Saves an email from the footer 'Join Early Users & Get Job Alerts' form
    and dispatches `send_early_user_welcome_email_task` via Celery.
    Supports both AJAX (JSON) and standard form submission.
    """
    from django.core.exceptions import ValidationError
    from django.core.validators import validate_email
    from django.http import JsonResponse
    from core.models import EarlyUserSubscriber
    from core.tasks import send_early_user_welcome_email_task

    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or '/'

    if request.method != 'POST':
        return redirect('home')

    email = (request.POST.get('email') or '').strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        msg = 'Please enter a valid email address.'
        if is_ajax:
            return JsonResponse({'ok': False, 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect(next_url)

    sub, created = EarlyUserSubscriber.objects.get_or_create(
        email=email,
        defaults={'source': 'footer_form', 'is_active': True},
    )
    reactivated = False
    if not created and not sub.is_active:
        sub.is_active = True
        sub.unsubscribed_at = None
        sub.save(update_fields=['is_active', 'unsubscribed_at'])
        reactivated = True

    queued = False
    if created or reactivated or not sub.welcome_sent:
        try:
            send_early_user_welcome_email_task.delay(str(sub.pk))
            queued = True
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning(
                'Could not enqueue send_early_user_welcome_email_task for %s: %s', email, exc
            )

    if created or reactivated:
        msg = "You're in! Check your inbox shortly for your TradeLink NG welcome & job alerts email."
    elif queued:
        msg = "Welcome back! We've queued your TradeLink NG job alerts email."
    else:
        msg = "You're already subscribed to TradeLink NG early user job alerts."

    if is_ajax:
        return JsonResponse({'ok': True, 'message': msg, 'queued': queued})

    messages.success(request, msg)
    return redirect(next_url)


@csrf_exempt
def early_user_unsubscribe(request, token):
    """
    One-click unsubscribe endpoint for EarlyUserSubscriber emails.
    Supports browser GET clicks and RFC 8058 POST requests.
    """
    from django.core import signing
    from django.utils import timezone
    from core.models import EarlyUserSubscriber

    signer = signing.TimestampSigner(salt='tradelink-early-user-unsub-v1')
    try:
        payload = signer.unsign_object(token, max_age=60 * 60 * 24 * 365)
        sub_id = str(payload.get('s', '')).strip()
    except Exception:
        if request.method == 'POST':
            return HttpResponse('Invalid or expired unsubscribe token.', status=400)
        return render(request, 'accounts/unsubscribe_confirm.html', {'valid': False}, status=400)

    sub = EarlyUserSubscriber.objects.filter(pk=sub_id).first()
    if not sub:
        if request.method == 'POST':
            return HttpResponse('Subscriber not found.', status=404)
        return render(request, 'accounts/unsubscribe_confirm.html', {'valid': False}, status=404)

    sub.is_active = False
    sub.unsubscribed_at = timezone.now()
    sub.save(update_fields=['is_active', 'unsubscribed_at'])

    if request.method == 'POST' and not request.POST.get('csrfmiddlewaretoken'):
        return HttpResponse('Unsubscribed', status=200)

    return render(request, 'accounts/unsubscribe_confirm.html', {
        'valid': True,
        'category': 'job_alerts',
        'resubscribed': False,
        'token': token,
    })
