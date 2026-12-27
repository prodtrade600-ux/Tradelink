"""billing/urls.py"""
from django.urls import path
from . import views

app_name = 'billing'

urlpatterns = [
    path('', views.BillingDashboardView.as_view(), name='dashboard'),
    path('boosts/', views.BoostCheckoutListView.as_view(), name='boost_list'),
    path('boosts/purchase/', views.BoostPurchaseView.as_view(), name='boost_purchase'),
    path('services/<str:service_type>/', views.ServiceOrderCreateView.as_view(), name='service_order'),
    path('revenue/', views.RevenueDashboardView.as_view(), name='revenue_dashboard'),
]
