import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, TestCase
from django.views import View

from core.middleware import GlobalRateLimitMiddleware
from core.ratelimit import count_requests, is_rate_limited, is_rate_limited_async, rate_limit

User = get_user_model()


class RateLimitCoreTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.factory = RequestFactory()

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_count_requests_and_is_rate_limited(self):
        req = self.factory.get('/some-path/')
        req.user = type('AnonUser', (), {'is_authenticated': False, 'pk': None})()

        # Limit is 3 requests within 60s
        for _ in range(3):
            self.assertFalse(is_rate_limited(req, key='test_limit:{ip}', limit=3, window=60))

        # 4th request exceeds limit
        self.assertTrue(is_rate_limited(req, key='test_limit:{ip}', limit=3, window=60))

    def test_is_rate_limited_fails_open_on_cache_error(self):
        req = self.factory.get('/some-path/')
        req.user = type('AnonUser', (), {'is_authenticated': False, 'pk': None})()

        with patch('core.ratelimit.count_requests', side_effect=RuntimeError('Redis connection lost')):
            self.assertFalse(is_rate_limited(req, key='test_limit:{ip}', limit=3, window=60))

    def test_rate_limit_decorator_injects_headers_on_success(self):
        class SampleView(View):
            @rate_limit(key='sample:{ip}', limit=5, window=60)
            def get(self, request):
                return HttpResponse('OK')

        req = self.factory.get('/sample/')
        req.user = type('AnonUser', (), {'is_authenticated': False, 'pk': None})()

        view = SampleView.as_view()
        response = view(req)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-RateLimit-Limit'], '5')
        self.assertEqual(response['X-RateLimit-Remaining'], '4')
        self.assertIn('X-RateLimit-Reset', response)

    def test_rate_limit_decorator_json_response_on_block(self):
        class ApiView(View):
            @rate_limit(key='api:{ip}', limit=2, window=60, message='Rate limited.', json=True)
            def post(self, request):
                return JsonResponse({'status': 'ok'})

        req = self.factory.post('/api/')
        req.user = type('AnonUser', (), {'is_authenticated': False, 'pk': None})()
        view = ApiView.as_view()

        # Hit 1 & 2
        r1 = view(req)
        self.assertEqual(r1.status_code, 200)
        r2 = view(req)
        self.assertEqual(r2.status_code, 200)

        # Hit 3 (exceeded)
        r3 = view(req)
        self.assertEqual(r3.status_code, 429)
        self.assertEqual(r3['X-RateLimit-Limit'], '2')
        self.assertEqual(r3['X-RateLimit-Remaining'], '0')
        self.assertEqual(r3['Retry-After'], '60')

        data = json.loads(r3.content)
        self.assertEqual(data.get('error'), 'Rate limited.')

    def test_rate_limit_decorator_redirect_on_block(self):
        class FormActionView(View):
            @rate_limit(key='form:{ip}', limit=1, window=60, message='Slow down.', json=False)
            def post(self, request):
                return HttpResponse('Success')

        req = self.factory.post('/form-url/')
        # Set session and messages for redirect behavior
        req.user = type('AnonUser', (), {'is_authenticated': False, 'pk': None})()
        req.session = {}
        # Simulate messages framework
        from django.contrib.messages.storage.fallback import FallbackStorage
        setattr(req, '_messages', FallbackStorage(req))

        view = FormActionView.as_view()

        # Hit 1
        r1 = view(req)
        self.assertEqual(r1.status_code, 200)

        # Hit 2 (blocked)
        r2 = view(req)
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(r2['Location'], '/form-url/')
        self.assertEqual(r2['X-RateLimit-Limit'], '1')
        self.assertEqual(r2['X-RateLimit-Remaining'], '0')
        self.assertEqual(r2['Retry-After'], '60')

    async def test_is_rate_limited_async(self):
        user_pk = 42

        # Allow 2 requests
        is_blocked_1 = await is_rate_limited_async(user_pk, key='async_test:{user}', limit=2, window=60)
        self.assertFalse(is_blocked_1)

        is_blocked_2 = await is_rate_limited_async(user_pk, key='async_test:{user}', limit=2, window=60)
        self.assertFalse(is_blocked_2)

        # 3rd request is blocked
        is_blocked_3 = await is_rate_limited_async(user_pk, key='async_test:{user}', limit=2, window=60)
        self.assertTrue(is_blocked_3)


class GlobalRateLimitMiddlewareTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.factory = RequestFactory()

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_middleware_allows_normal_traffic_and_blocks_excess(self):
        def get_response(request):
            return HttpResponse('OK')

        middleware = GlobalRateLimitMiddleware(get_response)
        middleware.limit = 3
        middleware.window = 60

        req = self.factory.get('/some-page/')

        # 3 requests pass
        for _ in range(3):
            resp = middleware(req)
            self.assertEqual(resp.status_code, 200)

        # 4th request gets 429
        resp4 = middleware(req)
        self.assertEqual(resp4.status_code, 429)
        self.assertIn(b'Rate limit exceeded', resp4.content)

    def test_middleware_exempts_admin_static_and_media(self):
        def get_response(request):
            return HttpResponse('OK')

        middleware = GlobalRateLimitMiddleware(get_response)
        middleware.limit = 1
        middleware.window = 60

        admin_req = self.factory.get('/admin/login/')

        # Multiple requests to /admin/ should never be blocked by global middleware
        for _ in range(5):
            resp = middleware(admin_req)
            self.assertEqual(resp.status_code, 200)

    def test_middleware_fails_open_on_cache_error(self):
        def get_response(request):
            return HttpResponse('OK')

        middleware = GlobalRateLimitMiddleware(get_response)
        req = self.factory.get('/test/')

        with patch('core.ratelimit.count_requests', side_effect=Exception('Cache offline')):
            resp = middleware(req)
            self.assertEqual(resp.status_code, 200)


class SEOSlugImageAndSpeedTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.employer_user = User.objects.create_user(
            username='seo_employer',
            email='seo_employer@example.com',
            password='StrongPassword123!',
            account_type='employer',
        )
        self.worker_user = User.objects.create_user(
            username='seo_worker',
            email='seo_worker@example.com',
            password='StrongPassword123!',
            first_name='Adewale',
            last_name='Okafor',
            account_type='worker',
        )
        self.digital_user = User.objects.create_user(
            username='seo_digital',
            email='seo_digital@example.com',
            password='StrongPassword123!',
            first_name='Zainab',
            last_name='Bello',
            account_type='digital_worker',
        )

        from jobs.models import EmployerProfile, Job, TradeCategory, WorkerProfile
        from digital_skills.models import DigitalGig, DigitalSkillCategory, DigitalWorkerProfile
        from marketplace.models import MarketplaceCategory, Product

        self.trade = TradeCategory.objects.create(
            name='Solar Electrician',
            slug='solar-electrician',
            is_active=True,
        )
        self.employer, _ = EmployerProfile.objects.get_or_create(
            user=self.employer_user,
            defaults={'company_name': 'SunTech Lagos', 'state': 'lagos'},
        )
        self.employer.company_name = 'SunTech Lagos'
        self.employer.state = 'lagos'
        self.employer.save()

        self.worker, _ = WorkerProfile.objects.get_or_create(
            user=self.worker_user,
            defaults={'trade_category': self.trade, 'state': 'lagos'},
        )
        self.worker.trade_category = self.trade
        self.worker.state = 'lagos'
        self.worker.save()

        self.job = Job.objects.create(
            employer=self.employer,
            title='Install 5kVA Solar Inverter',
            description='Complete residential solar inverter and battery installation in Lekki Phase 1.',
            trade_category=self.trade,
            job_type=Job.JobType.CONTRACT,
            pay_type=Job.PayType.FIXED,
            pay_min=150000,
            state='lagos',
            lga='Lekki',
            status=Job.Status.ACTIVE,
        )

        self.digital_cat = DigitalSkillCategory.objects.create(
            name='Backend Development',
            slug='backend-development',
            is_active=True,
        )
        self.digital_profile, _ = DigitalWorkerProfile.objects.get_or_create(
            user=self.digital_user,
            defaults={'primary_category': self.digital_cat, 'state': 'lagos', 'headline': 'Python Django Engineer'},
        )
        self.digital_profile.primary_category = self.digital_cat
        self.digital_profile.state = 'lagos'
        self.digital_profile.headline = 'Python Django Engineer'
        self.digital_profile.save()

        self.gig = DigitalGig.objects.create(
            employer=self.employer,
            category=self.digital_cat,
            title='Build Django REST API',
            description='Design and deploy a scalable Django REST API with PostgreSQL and Redis.',
            work_type=DigitalGig.WorkType.REMOTE,
            budget_type=DigitalGig.BudgetType.FIXED,
            budget_min=200000,
            status=DigitalGig.Status.ACTIVE,
        )

        self.mkt_cat = MarketplaceCategory.objects.create(
            name='Multimeters',
            slug='multimeters',
            is_active=True,
        )
        self.product = Product.objects.create(
            seller=self.worker,
            category=self.mkt_cat,
            title='Fluke 87V Industrial Multimeter',
            description='True-RMS industrial multimeter calibrated and ready for electrical diagnostics.',
            condition=Product.Condition.USED_GOOD,
            price=185000,
            state='lagos',
            status=Product.Status.ACTIVE,
        )

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_slugs_and_optional_job_images(self):
        self.assertFalse(bool(self.job.image))
        self.assertFalse(bool(self.gig.image))

        self.assertTrue(self.job.slug.startswith('install-5kva-solar-inverter-'))
        self.assertTrue(self.worker.slug)
        self.assertTrue(self.employer.slug)
        self.assertTrue(self.gig.slug.startswith('build-django-rest-api-'))
        self.assertTrue(self.digital_profile.slug)
        self.assertTrue(self.product.slug.startswith('fluke-87v-industrial-multimeter-'))

        self.assertEqual(self.job.get_absolute_url(), f'/jobs/{self.job.slug}/')
        self.assertEqual(self.gig.get_absolute_url(), f'/digital/gigs/{self.gig.slug}/')
        self.assertEqual(self.product.get_absolute_url(), f'/marketplace/products/{self.product.slug}/')

    def test_slug_and_uuid_detail_routes_and_json_ld(self):
        from django.urls import reverse

        # Job: both slug and UUID work and carry JobPosting JSON-LD + slug canonical
        for url in (
            self.job.get_absolute_url(),
            reverse('marketplace:job_detail', kwargs={'pk': self.job.pk}),
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            html = resp.content.decode('utf-8')
            self.assertIn('"@type": "JobPosting"', html)
            self.assertIn(f'/jobs/{self.job.slug}/', html)

        # Digital gig
        for url in (
            self.gig.get_absolute_url(),
            reverse('digital:gig_detail', kwargs={'pk': self.gig.pk}),
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertIn(b'"@type": "JobPosting"', resp.content)

        # Marketplace product
        for url in (
            self.product.get_absolute_url(),
            reverse('mktplace:product_detail', kwargs={'pk': self.product.pk}),
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertIn(b'"@type": "Product"', resp.content)

    def test_robots_txt_and_sitemaps(self):
        robots = self.client.get('/robots.txt')
        self.assertEqual(robots.status_code, 200)
        body = robots.content.decode('utf-8')
        self.assertIn('Disallow: /admin/', body)
        self.assertIn('Sitemap:', body)
        self.assertIn('/sitemap.xml', body)

        index_resp = self.client.get('/sitemap.xml')
        self.assertEqual(index_resp.status_code, 200)
        index_xml = index_resp.content.decode('utf-8')
        self.assertIn('sitemap-static.xml', index_xml)
        self.assertIn('sitemap-jobs.xml', index_xml)
        self.assertIn('sitemap-local.xml', index_xml)

        jobs_xml = self.client.get('/sitemap-jobs.xml').content.decode('utf-8')
        self.assertIn(self.job.slug, jobs_xml)

        local_xml = self.client.get('/sitemap-local.xml').content.decode('utf-8')
        self.assertIn('/trades/solar-electrician/in/lagos/', local_xml)

    def test_homepage_json_ld_gzip_and_noindex_filters(self):
        home = self.client.get('/', HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(home.status_code, 200)
        self.assertEqual(home.get('Content-Encoding'), 'gzip')

        home_plain = self.client.get('/')
        html = home_plain.content.decode('utf-8')
        self.assertIn('"@type": "Organization"', html)
        self.assertIn('"@type": "FAQPage"', html)
        self.assertIn('<link rel="canonical"', html)

        filtered_jobs = self.client.get('/jobs/?q=solar')
        self.assertEqual(filtered_jobs.status_code, 200)
        self.assertIn(b'<meta name="robots" content="noindex,follow">', filtered_jobs.content)

    def test_programmatic_local_landing_pages_thin_vs_populated(self):
        populated = self.client.get('/trades/solar-electrician/in/lagos/')
        self.assertEqual(populated.status_code, 200)
        self.assertIn(b'<meta name="robots" content="index,follow">', populated.content)
        self.assertIn(b'Hire Verified Solar Electricians in Lagos, Nigeria', populated.content)

        thin = self.client.get('/trades/solar-electrician/in/taraba/')
        self.assertEqual(thin.status_code, 200)
        self.assertIn(b'<meta name="robots" content="noindex,follow">', thin.content)

        digital_cat = self.client.get('/digital/hire/backend-development/')
        self.assertEqual(digital_cat.status_code, 200)
        self.assertIn(b'<meta name="robots" content="index,follow">', digital_cat.content)
        self.assertIn(b'Build Django REST API', digital_cat.content)


class EmailEngagementSystemTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.worker_user = User.objects.create_user(
            username='eng_worker',
            email='eng_worker@example.com',
            password='StrongPassword123!',
            first_name='Tunde',
            account_type='worker',
        )
        self.digital_user = User.objects.create_user(
            username='eng_digital',
            email='eng_digital@example.com',
            password='StrongPassword123!',
            first_name='Amaka',
            account_type='digital_worker',
        )
        self.employer_user = User.objects.create_user(
            username='eng_employer',
            email='eng_employer@example.com',
            password='StrongPassword123!',
            first_name='Bola',
            account_type='employer',
        )

    def tearDown(self):
        cache.clear()
        super().tearDown()

    @patch('core.service.email_engagement.send_email', return_value=True)
    def test_role_specific_welcome_emails_and_dedup(self, mock_send):
        from core.models import EmailCampaignLog
        from core.service.email_engagement import send_welcome_email

        self.assertTrue(send_welcome_email(self.worker_user))
        self.assertTrue(send_welcome_email(self.digital_user))
        self.assertTrue(send_welcome_email(self.employer_user))
        self.assertEqual(mock_send.call_count, 3)

        subjects = [c.kwargs['subject'] for c in mock_send.call_args_list]
        self.assertIn('Complete your trade profile', subjects[0])
        self.assertIn('Upload your CV', subjects[1])
        self.assertIn('Post your first job', subjects[2])
        self.assertIn('List-Unsubscribe', mock_send.call_args_list[0].kwargs['headers'])

        # Calling a second time is deduplicated by EmailCampaignLog
        self.assertFalse(send_welcome_email(self.digital_user))
        self.assertEqual(mock_send.call_count, 3)
        self.assertEqual(
            EmailCampaignLog.objects.filter(user=self.digital_user, campaign_key='welcome_day0').count(),
            1,
        )

    @patch('core.service.email_engagement.send_email', return_value=True)
    def test_day2_nudge_skips_completed_digital_worker_with_cv(self, mock_send):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from digital_skills.models import CVUpload
        from core.service.email_engagement import send_onboarding_nudge

        profile = self.digital_user.digital_worker_profile
        # Incomplete profile without CV receives Day 2 nudge
        self.assertTrue(send_onboarding_nudge(self.digital_user, step='day2'))
        self.assertEqual(mock_send.call_count, 1)

        # Worker who completed CVUpload + profile >= 70% skips Day 2 nudge
        u2 = User.objects.create_user(
            username='eng_digital_done',
            email='eng_digital_done@example.com',
            password='StrongPassword123!',
            account_type='digital_worker',
        )
        p2 = u2.digital_worker_profile
        p2.profile_completion = 80
        p2.save(update_fields=['profile_completion'])
        CVUpload.objects.create(
            worker=p2,
            cv_file=SimpleUploadedFile('cv.pdf', b'%PDF-1.4 ok', content_type='application/pdf'),
            status=CVUpload.Status.DONE,
        )
        self.assertFalse(send_onboarding_nudge(u2, step='day2'))
        self.assertEqual(mock_send.call_count, 1)

    @patch('core.service.email_engagement.send_email', return_value=True)
    def test_cv_ocr_match_email_respects_70_percent_threshold(self, mock_send):
        from core.service.email_engagement import send_cv_ocr_match_email

        profile = self.digital_user.digital_worker_profile
        low_only = [{'gig_id': '11111111-1111-1111-1111-111111111111', 'title': 'Low Fit', 'score': 0.62, 'score_pct': 62}]
        self.assertFalse(send_cv_ocr_match_email(profile, low_only, cv_upload_id='cv-low'))
        self.assertEqual(mock_send.call_count, 0)

        high = [{
            'gig_id': '22222222-2222-2222-2222-222222222222',
            'title': 'Django Backend Role',
            'employer_name': 'Lagos FinTech',
            'work_type_display': 'Fully Remote',
            'state_display': 'Lagos',
            'budget_display': '₦250,000',
            'score': 0.84,
            'score_pct': 84,
        }]
        self.assertTrue(send_cv_ocr_match_email(profile, high, cv_upload_id='cv-high'))
        self.assertIn('Django Backend Role', mock_send.call_args.kwargs['html_content'])

    @patch('core.service.email_engagement.send_email', return_value=True)
    def test_employer_applicant_digest_and_weekly_digest(self, mock_send):
        from core.service.email_engagement import send_employer_applicant_digest, send_weekly_digest_for_user
        from digital_skills.models import DigitalApplication, DigitalGig, DigitalSkillCategory
        from jobs.models import EmployerProfile

        employer, _ = EmployerProfile.objects.get_or_create(
            user=self.employer_user,
            defaults={'company_name': 'NaijaTech Ltd', 'state': 'lagos'},
        )
        cat = DigitalSkillCategory.objects.create(name='Software QA', slug='software-qa-eng')
        gig = DigitalGig.objects.create(
            employer=employer,
            category=cat,
            title='QA Automation Engineer',
            description='Playwright testing contract.',
            work_type=DigitalGig.WorkType.REMOTE,
            budget_type=DigitalGig.BudgetType.FIXED,
            budget_min=150000,
            status=DigitalGig.Status.ACTIVE,
        )
        DigitalApplication.objects.create(
            gig=gig,
            worker=self.digital_user.digital_worker_profile,
            cover_note='Ready to test!',
        )

        self.assertTrue(send_employer_applicant_digest(employer))
        self.assertIn('QA Automation Engineer', mock_send.call_args.kwargs['html_content'])

        self.assertTrue(send_weekly_digest_for_user(self.digital_user))
        self.assertIn('QA Automation Engineer', mock_send.call_args.kwargs['html_content'])

    @patch('core.service.email_engagement.send_email', return_value=True)
    def test_one_click_unsubscribe_preferences_and_weekly_cap(self, mock_send):
        from core.models import EmailCampaignLog, EmailPreference
        from core.service.email_engagement import (
            MAX_ENGAGEMENT_EMAILS_PER_WEEK,
            build_unsubscribe_url,
            send_onboarding_nudge,
            send_winback_email,
        )

        unsub_url = build_unsubscribe_url(self.worker_user, category='all')
        unsub_path = '/' + unsub_url.split('://', 1)[1].split('/', 1)[1]

        # RFC 8058 one-click POST without login
        r_post = self.client.post(unsub_path)
        self.assertEqual(r_post.status_code, 200)
        pref = EmailPreference.objects.get(user=self.worker_user)
        self.assertTrue(pref.unsubscribed_all)

        # Unsubscribed user receives no engagement emails
        self.assertFalse(send_onboarding_nudge(self.worker_user, step='day2'))
        self.assertEqual(mock_send.call_count, 0)

        # Authenticated /email-preferences/ toggles preferences back on
        self.client.force_login(self.worker_user)
        r_pref = self.client.post('/email-preferences/', data={
            'onboarding_emails': 'on',
            'match_alerts': 'on',
            'weekly_digest': 'on',
            'employer_digests': 'on',
            'reengagement_emails': 'on',
        })
        self.assertEqual(r_pref.status_code, 302)
        pref.refresh_from_db()
        self.assertFalse(pref.unsubscribed_all)

        # Global 7-day cap blocks additional engagement emails once cap is reached
        for i in range(MAX_ENGAGEMENT_EMAILS_PER_WEEK):
            EmailCampaignLog.objects.create(
                user=self.digital_user,
                campaign_key=f'dummy_{i}',
                subject='Test',
            )
        self.assertFalse(send_winback_email(self.digital_user, tier='14d'))


class HomepageActiveJobsTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        from datetime import timedelta
        from django.utils import timezone
        from jobs.models import EmployerProfile, Job, TradeCategory
        from digital_skills.models import DigitalGig, DigitalSkillCategory

        self.today = timezone.now().date()
        self.employer_user = User.objects.create_user(
            username='hp_employer',
            email='hp_employer@example.com',
            password='StrongPassword123!',
            account_type='employer',
        )
        self.employer, _ = EmployerProfile.objects.get_or_create(
            user=self.employer_user,
            defaults={'company_name': 'Lagos Build Co', 'state': 'lagos'},
        )
        self.trade = TradeCategory.objects.create(
            name='Homepage Electrician',
            slug='homepage-electrician',
            is_active=True,
        )
        self.digital_cat = DigitalSkillCategory.objects.create(
            name='Homepage Web Dev',
            slug='homepage-web-dev',
            is_active=True,
        )

        # Jobs that SHOULD appear on homepage
        self.job_future = Job.objects.create(
            employer=self.employer,
            trade_category=self.trade,
            title='Future Deadline Active Job',
            description='Still open for applications.',
            state='lagos',
            status=Job.Status.ACTIVE,
            deadline=self.today + timedelta(days=7),
        )
        self.job_today = Job.objects.create(
            employer=self.employer,
            trade_category=self.trade,
            title='Today Deadline Active Job',
            description='Closes end of day today.',
            state='lagos',
            status=Job.Status.ACTIVE,
            deadline=self.today,
        )
        self.job_no_deadline = Job.objects.create(
            employer=self.employer,
            trade_category=self.trade,
            title='Open Ended Active Job',
            description='No closing date set.',
            state='lagos',
            status=Job.Status.ACTIVE,
            deadline=None,
        )

        # Jobs that MUST NOT appear on homepage
        self.job_expired_status_active = Job.objects.create(
            employer=self.employer,
            trade_category=self.trade,
            title='Stale Expired Deadline Job',
            description='Deadline passed yesterday but status still active.',
            state='lagos',
            status=Job.Status.ACTIVE,
            deadline=self.today - timedelta(days=1),
        )
        for status_val in (
            Job.Status.DRAFT,
            Job.Status.PAUSED,
            Job.Status.FILLED,
            Job.Status.CLOSED,
            Job.Status.EXPIRED,
        ):
            Job.objects.create(
                employer=self.employer,
                trade_category=self.trade,
                title=f'Inactive {status_val} Job',
                description='Should not be listed.',
                state='lagos',
                status=status_val,
                deadline=self.today + timedelta(days=7),
            )

        # Digital gigs: active+future/today/null vs active+past vs inactive
        self.gig_future = DigitalGig.objects.create(
            employer=self.employer,
            category=self.digital_cat,
            title='Active Future Digital Gig',
            description='Open remote gig.',
            status=DigitalGig.Status.ACTIVE,
            deadline=self.today + timedelta(days=5),
        )
        self.gig_no_deadline = DigitalGig.objects.create(
            employer=self.employer,
            category=self.digital_cat,
            title='Open Ended Digital Gig',
            description='No deadline remote gig.',
            status=DigitalGig.Status.ACTIVE,
            deadline=None,
        )
        self.gig_expired = DigitalGig.objects.create(
            employer=self.employer,
            category=self.digital_cat,
            title='Expired Digital Gig',
            description='Deadline already passed.',
            status=DigitalGig.Status.ACTIVE,
            deadline=self.today - timedelta(days=2),
        )
        DigitalGig.objects.create(
            employer=self.employer,
            category=self.digital_cat,
            title='Closed Digital Gig',
            description='Already closed.',
            status=DigitalGig.Status.CLOSED,
            deadline=self.today + timedelta(days=5),
        )

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_homepage_only_shows_active_unexpired_jobs_and_gigs(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)

        featured_titles = {j.title for j in resp.context['featured_jobs']}
        self.assertEqual(
            featured_titles,
            {
                self.job_future.title,
                self.job_today.title,
                self.job_no_deadline.title,
            },
        )
        self.assertEqual(resp.context['total_jobs'], 3)

        cat = next(c for c in resp.context['all_categories'] if c.slug == self.trade.slug)
        self.assertEqual(cat.job_count, 3)

        gig_titles = {g.title for g in resp.context['featured_digital_gigs']}
        self.assertEqual(
            gig_titles,
            {self.gig_future.title, self.gig_no_deadline.title},
        )
        self.assertEqual(resp.context['total_digital_gigs'], 2)

        dcat = next(c for c in resp.context['digital_categories'] if c.slug == self.digital_cat.slug)
        self.assertEqual(dcat.gig_count, 2)

        html = resp.content.decode('utf-8')
        self.assertNotIn(self.job_expired_status_active.title, html)
        self.assertNotIn(self.gig_expired.title, html)

    def test_every_homepage_job_link_loads_without_404(self):
        from django.urls import reverse

        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        for job in resp.context['featured_jobs']:
            detail = self.client.get(reverse('marketplace:job_detail', kwargs={'pk': job.pk}))
            self.assertEqual(detail.status_code, 200, f'Homepage job {job.title} returned {detail.status_code}')

        expired_detail = self.client.get(
            reverse('marketplace:job_detail', kwargs={'pk': self.job_expired_status_active.pk})
        )
        self.assertEqual(expired_detail.status_code, 404)

    def test_homepage_cache_invalidates_on_job_expire_and_delete(self):
        # Prime cache
        r1 = self.client.get('/')
        self.assertEqual(r1.context['total_jobs'], 3)

        # Close one job -> cache must invalidate immediately
        self.job_future.status = self.job_future.Status.CLOSED
        self.job_future.save(update_fields=['status'])
        r2 = self.client.get('/')
        self.assertEqual(r2.context['total_jobs'], 2)
        self.assertNotIn(self.job_future.title, {j.title for j in r2.context['featured_jobs']})

        # Delete another active job -> cache must invalidate immediately
        self.job_today.delete()
        r3 = self.client.get('/')
        self.assertEqual(r3.context['total_jobs'], 1)
        self.assertEqual({j.title for j in r3.context['featured_jobs']}, {self.job_no_deadline.title})


