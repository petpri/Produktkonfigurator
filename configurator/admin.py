from django.contrib import admin
from .models import (
    Configurator,
    CustomerRequest,
    ConfigLevel,
    ConfigOption,
    OptionRule,
    RequestConfigSelection,
    ParameterDefinition,
    ParameterOption,
    RequestParameter,
    ParameterConstraint,
    ParameterVisibilityRule,
    DerivedOptionRule,
    RequestStatus,
    ConfigurationSource,
    RequestConfiguration,
    WorkflowField,
    WorkflowValue,
    RequestFile,
    ConfigRule,
    ConfigRuleCondition,
    ConfigRuleEffect,
    RequestStatusTransition,
    ProductionFieldDefinition,
    ProductionRow,
    ProductionFieldValue,
    ProductionData,
    ProductionRowType,
    StatusPermission
)


# ==================================================
# 🔐 STATUS / WORKFLOW
# ==================================================
class StatusPermissionInline(admin.TabularInline):
    model = StatusPermission
    extra = 1


@admin.register(RequestStatus)
class RequestStatusAdmin(admin.ModelAdmin):
    list_display = ("name", "order", "is_closed", "is_edit_locked")
    inlines = [StatusPermissionInline]
   


@admin.register(RequestStatusTransition)
class RequestStatusTransitionAdmin(admin.ModelAdmin):
    list_display = ("from_status", "to_status", "require_all_parameters")
    filter_horizontal = ("allowed_roles",)


# ==================================================
# ⚙️ KONFIGURATOR BASIS
# ==================================================

class ConfigOptionInline(admin.TabularInline):
    model = ConfigOption
    extra = 1


@admin.register(Configurator)
class ConfiguratorAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)

class ParameterInline(admin.TabularInline):
    model = ParameterDefinition
    extra = 0

@admin.register(ConfigLevel)
class ConfigLevelAdmin(admin.ModelAdmin):
    list_display = ("order", "name", "configurator")
    list_display_links = ("name",)
    list_editable = ("order",)
    list_filter = ("configurator",)
    ordering = ("order",)
    search_fields = ("name",)
    inlines = [ConfigOptionInline, ParameterInline]


# ==================================================
# 🧩 OPTIONEN & REGELN
# ==================================================

class OptionRuleInline(admin.TabularInline):
    model = OptionRule
    extra = 1
    filter_horizontal = ("required_options",)


@admin.register(ConfigOption)
class ConfigOptionAdmin(admin.ModelAdmin):
    list_display = ("name", "level")
    list_filter = ("level",)
    search_fields = ("name",)
    inlines = [OptionRuleInline]


@admin.register(OptionRule)
class OptionRuleAdmin(admin.ModelAdmin):
    list_display = ("target_option",)
    filter_horizontal = ("required_options",)


# ==================================================
# 🔧 ERWEITERTE CONFIG RULES
# ==================================================

class ConfigRuleConditionInline(admin.TabularInline):
    model = ConfigRuleCondition
    extra = 1

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "option":
            kwargs["queryset"] = ConfigOption.objects.filter(active=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class ConfigRuleEffectInline(admin.TabularInline):
    model = ConfigRuleEffect
    extra = 1

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "option":
            obj_id = request.resolver_match.kwargs.get("object_id")

            if obj_id:
                try:
                    rule = ConfigRule.objects.get(pk=obj_id)
                    kwargs["queryset"] = ConfigOption.objects.filter(
                        level=rule.target_level,
                        active=True
                    )
                except ConfigRule.DoesNotExist:
                    pass

        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(ConfigRule)
class ConfigRuleAdmin(admin.ModelAdmin):
    list_display = ("name", "target_level", "match_mode", "priority", "active")
    inlines = [ConfigRuleConditionInline, ConfigRuleEffectInline]


# ==================================================
# 📏 PARAMETER
# ==================================================

class ParameterOptionInline(admin.TabularInline):
    model = ParameterOption
    extra = 1


@admin.register(ParameterDefinition)
class ParameterDefinitionAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "level",
        "field_type",
        "unit",
        "has_tolerance",
        "order"
    )
    list_filter = ("level",)
    search_fields = ("name",)
    list_editable = ("order", "level")
    ordering = ("level__order", "order")
    inlines = [ParameterOptionInline]


@admin.register(ParameterOption)
class ParameterOptionAdmin(admin.ModelAdmin):
    list_display = ("name", "parameter")
    list_filter = ("parameter",)
    filter_horizontal = ("required_config_options",)
    search_fields = ("name",)


@admin.register(RequestParameter)
class RequestParameterAdmin(admin.ModelAdmin):
    list_display = ("request", "parameter")
    list_filter = ("parameter",)
    filter_horizontal = ("options",)


@admin.register(ParameterVisibilityRule)
class ParameterVisibilityRuleAdmin(admin.ModelAdmin):
    list_display = ("parameter", "visible")
    filter_horizontal = ("required_options",)


@admin.register(ParameterConstraint)
class ParameterConstraintAdmin(admin.ModelAdmin):
    list_display = ("parameter", "min_value", "max_value")
    filter_horizontal = ("required_options",)


# ==================================================
# 📦 REQUEST / DATEN
# ==================================================

class RequestConfigSelectionInline(admin.TabularInline):
    model = RequestConfigSelection
    extra = 0


@admin.register(CustomerRequest)
class CustomerRequestAdmin(admin.ModelAdmin):
    list_display = (
        "customer_name",
        "customer_project",
        "processor",
        "status",
        "created_at",
    )
    search_fields = (
        "customer_name",
        "customer_project",
        "customer_number",
    )
    list_filter = ("created_at",)
    inlines = [RequestConfigSelectionInline]


@admin.register(RequestConfigSelection)
class RequestConfigSelectionAdmin(admin.ModelAdmin):
    list_display = ("request", "option", "level", "level_order")
    list_filter = ("option__level",)
    search_fields = (
        "request__customer_name",
        "request__customer_project",
        "option__name",
    )
    ordering = ("request", "option__level__order")

    def level(self, obj):
        return obj.option.level.name

    def level_order(self, obj):
        return obj.option.level.order


# ==================================================
# ⚙️ SYSTEM / SONSTIGES
# ==================================================

@admin.register(DerivedOptionRule)
class DerivedOptionRuleAdmin(admin.ModelAdmin):
    list_display = ("target_option",)
    filter_horizontal = ("required_options",)


@admin.register(ConfigurationSource)
class ConfigurationSourceAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "order")
    ordering = ("order",)


@admin.register(WorkflowField)
class WorkflowFieldAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "section",
        "field_type",
        "order",
        "editable_by_customer",
        "editable_by_technician",
    )
    list_editable = ("order", "editable_by_customer", "editable_by_technician")
    list_filter = ("section", "field_type")
    ordering = ("section", "order")


@admin.register(RequestFile)
class RequestFileAdmin(admin.ModelAdmin):
    list_display = ("file", "request", "uploaded_at")

# ==================================================
# 🏭 PRODUKTION (NEU)
# ==================================================

class ProductionFieldInline(admin.TabularInline):
    model = ProductionFieldDefinition
    extra = 1


@admin.register(ProductionRowType)
class ProductionRowTypeAdmin(admin.ModelAdmin):
    inlines = [ProductionFieldInline]