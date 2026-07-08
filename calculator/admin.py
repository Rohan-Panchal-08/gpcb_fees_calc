from django.contrib import admin

from .models import Category, ExistingFee, FeeSlab, Session, StateFactor


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("label", "code", "pif", "order")
    ordering = ("order",)


@admin.register(FeeSlab)
class FeeSlabAdmin(admin.ModelAdmin):
    list_display = ("order", "label", "upper_bound", "scale_factor")
    ordering = ("order",)


@admin.register(ExistingFee)
class ExistingFeeAdmin(admin.ModelAdmin):
    list_display = ("consent_type", "category", "slab", "amount")
    list_filter = ("consent_type", "category")
    ordering = ("consent_type", "slab__order", "category__order")


@admin.register(StateFactor)
class StateFactorAdmin(admin.ModelAdmin):
    list_display = ("consent_type", "slab", "category", "factor")
    list_filter = ("consent_type", "category")
    ordering = ("consent_type", "slab__order", "category__order")


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("short_id", "status", "created_at", "last_modified", "ended_at", "duration_seconds")
    list_filter = ("status",)
    ordering = ("-last_modified",)
    readonly_fields = ("id", "created_at", "last_modified")
