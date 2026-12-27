"""digital_skills/urls.py"""
from django.urls import path
from . import views
from . import views_escrow

app_name = 'digital'

urlpatterns = [
    # ── Public ──────────────────────────────────────────────────────────────
    path('',                                  views.DigitalWorkerDirectoryView.as_view(),     name='directory'),
    path('hire/<slug:category_slug>/',        views.DigitalCategoryLandingView.as_view(),     name='category_landing'),
    path('hire/<slug:category_slug>/<slug:state_slug>/', views.DigitalCategoryLandingView.as_view(), name='category_state_landing'),
    path('gigs/',                             views.DigitalGigListView.as_view(),             name='gig_list'),
    path('gigs/<uuid:pk>/',                   views.DigitalGigDetailView.as_view(),           name='gig_detail'),
    path('ajax/sub-skills/',                  views.DigitalSubSkillsAjaxView.as_view(),       name='ajax_sub_skills'),

    # ── Digital Worker ───────────────────────────────────────────────────────
    path('dashboard/',                        views.DigitalWorkerDashboardView.as_view(),     name='dashboard'),
    path('matches/',                          views.DigitalWorkerMatchesView.as_view(),       name='worker_matches'),
    path('profile/setup/',                    views.DigitalProfileSetupView.as_view(),        name='profile_setup'),
    path('profile/edit/',                     views.DigitalProfileEditView.as_view(),         name='profile_edit'),
    path('cv/upload/',                        views.CVUploadView.as_view(),                   name='cv_upload'),
    path('cv/status/',                        views.CVUploadStatusView.as_view(),             name='cv_status'),
    path('cv/apply/',                         views.CVApplyProfileView.as_view(),           name='cv_apply'),
    path('portfolio/',                        views.DigitalPortfolioView.as_view(),           name='portfolio'),
    path('portfolio/<uuid:pk>/delete/',       views.DigitalPortfolioDeleteView.as_view(),     name='portfolio_delete'),
    path('gigs/<uuid:pk>/apply/',             views.DigitalApplyView.as_view(),               name='apply'),
    path('my-applications/',                  views.DigitalMyApplicationsView.as_view(),      name='my_applications'),
    path('gigs/<uuid:pk>/save/',              views.DigitalToggleSaveGigView.as_view(),       name='save_gig'),
    path('applications/<uuid:pk>/withdraw/',  views.DigitalWithdrawApplicationView.as_view(), name='withdraw_application'),

    # ── Employer ─────────────────────────────────────────────────────────────
    path('my-gigs/',                          views.DigitalEmployerGigsView.as_view(),        name='employer_gigs'),
    path('gigs/create/',                      views.DigitalGigCreateView.as_view(),           name='gig_create'),
    path('gigs/<slug:slug>/',                 views.DigitalGigDetailView.as_view(),           name='gig_detail_slug'),
    path('gigs/<uuid:pk>/edit/',              views.DigitalGigEditView.as_view(),             name='gig_edit'),
    path('gigs/<uuid:pk>/delete/',            views.DigitalGigDeleteView.as_view(),           name='gig_delete'),
    path('gigs/<uuid:pk>/applicants/',        views.DigitalGigApplicantsView.as_view(),       name='gig_applicants'),
    path('gigs/<uuid:pk>/matches/',           views.DigitalGigMatchesView.as_view(),          name='gig_matches'),
    path('applications/<uuid:pk>/action/',    views.DigitalApplicationActionView.as_view(),   name='application_action'),

    # ── Escrow Contracts & Milestones ────────────────────────────────────────
    path('escrow/contracts/',                               views_escrow.DigitalContractListView.as_view(),    name='contract_list'),
    path('escrow/contracts/<uuid:pk>/',                     views_escrow.DigitalContractDetailView.as_view(),  name='contract_detail'),
    path('escrow/milestones/create/<uuid:contract_pk>/',    views_escrow.DigitalMilestoneCreateView.as_view(), name='milestone_create'),
    path('escrow/milestones/<uuid:pk>/fund/',               views_escrow.DigitalMilestoneFundView.as_view(),   name='milestone_fund'),
    path('escrow/milestones/<uuid:pk>/submit/',             views_escrow.DigitalMilestoneSubmitView.as_view(), name='milestone_submit'),
    path('escrow/milestones/<uuid:pk>/approve/',            views_escrow.DigitalMilestoneApproveView.as_view(),name='milestone_approve'),
    path('escrow/milestones/<uuid:pk>/dispute/',            views_escrow.DigitalMilestoneDisputeView.as_view(),name='milestone_dispute'),
    path('escrow/bank-account/',                            views_escrow.DigitalWorkerBankAccountView.as_view(),name='bank_account_save'),

    # ── Public worker profile ────────────────────────────────────────────────
    # Catch-all: KEEP THIS LAST. <str:username> matches any single path segment,
    # so every fixed 'profile/...' route (setup, edit, etc.) must be listed above it.
    # Also block 'setup' and 'edit' as usernames at signup.
    path('profile/<str:username>/',           views.DigitalPublicProfileView.as_view(),       name='public_profile'),
]
