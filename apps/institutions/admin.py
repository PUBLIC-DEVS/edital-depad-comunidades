from django.contrib import admin

from .models import EmployerSanction, Institution, Municipality


@admin.register(Municipality)
class MunicipalityAdmin(admin.ModelAdmin):
    list_display = ("ibge_code", "name", "state")
    search_fields = ("ibge_code", "name", "state")
    list_filter = ("state",)


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = ("cnpj", "name", "trade_name", "municipality", "created_at")
    search_fields = ("cnpj", "name", "trade_name")
    list_filter = ("municipality__state",)


@admin.register(EmployerSanction)
class EmployerSanctionAdmin(admin.ModelAdmin):
    list_display = (
        "list_type",
        "employer_name",
        "formatted_document",
        "document_type",
        "uf",
        "active",
        "updated_at",
    )
    search_fields = ("document", "document_root", "employer_name")
    list_filter = ("list_type", "document_type", "active", "uf")
    readonly_fields = ("document_root", "created_at", "updated_at")
