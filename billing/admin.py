from django.contrib import admin
from .models import (
    BoostPackage,
    FeaturedBoost,
    PaymentTransaction,
    ServiceOrder,
    VerificationCredit,
)


@admin.register(PaymentTransaction)
class PaymentTransactionAdmin(admin.ModelAdmin):
    list_display = ['tx_ref', 'user', 'purpose', 'amount_ngn', 'status', 'paid_at', 'created_at']
    list_filter = ['purpose', 'status', 'currency']
    search_fields = ['tx_ref', 'flw_transaction_id', 'user__email', 'user__username']
    readonly_fields = ['id', 'tx_ref', 'flw_transaction_id', 'paid_at', 'created_at', 'updated_at']


@admin.register(BoostPackage)
class BoostPackageAdmin(admin.ModelAdmin):
    list_display = ['name', 'target_type', 'duration_days', 'price_ngn', 'is_active', 'display_order']
    list_filter = ['target_type', 'is_active']
    list_editable = ['price_ngn', 'is_active', 'display_order']
    prepopulated_fields = {'slug': ('name',)}


@admin.register(FeaturedBoost)
class FeaturedBoostAdmin(admin.ModelAdmin):
    list_display = ['target_type', 'target_label', 'user', 'package', 'status', 'starts_at', 'expires_at']
    list_filter = ['target_type', 'status']
    search_fields = ['target_label', 'user__username', 'user__email']
    readonly_fields = ['id', 'created_at']


@admin.register(VerificationCredit)
class VerificationCreditAdmin(admin.ModelAdmin):
    list_display = ['user', 'ver_type', 'amount_ngn', 'is_used', 'used_at', 'created_at']
    list_filter = ['ver_type', 'is_used']
    search_fields = ['user__username', 'user__email']


@admin.register(ServiceOrder)
class ServiceOrderAdmin(admin.ModelAdmin):
    list_display = ['title', 'service_type', 'user', 'amount_ngn', 'status', 'created_at']
    list_filter = ['service_type', 'status']
    list_editable = ['status']
    search_fields = ['title', 'user__username', 'user__email']
    readonly_fields = ['id', 'created_at', 'updated_at']
