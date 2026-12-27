from django.urls import path
from . import views

urlpatterns = [
    path("", views.homepage, name="home"),
    path("about/", views.about_us, name="about"),
    path("privacy/", views.privacy_policy, name="privacy_policy"),
    path("terms/", views.terms_of_use, name="terms_of_use"),
    path("email-preferences/", views.email_preferences, name="email_preferences"),
    path("email/unsubscribe/<str:token>/", views.email_unsubscribe, name="email_unsubscribe"),
    path("join-early-users/", views.early_user_subscribe, name="early_user_subscribe"),
    path("early-users/unsubscribe/<str:token>/", views.early_user_unsubscribe, name="early_user_unsubscribe"),
]
