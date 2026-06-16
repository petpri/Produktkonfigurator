from django.db import models
from django.utils import timezone
from django.contrib.auth.models import Group, User
import os
from django.utils.timezone import now
from utils.changelog import log_change

# =========================================================
# 01 Kundenanfrage
# =========================================================

class CustomerRequest(models.Model):

    customer_name = models.CharField(max_length=200)
    customer_project = models.CharField(max_length=200)
    processor = models.CharField(max_length=200)
    customer_number = models.CharField(max_length=100, blank=True, null=True)

    status = models.ForeignKey(
        "RequestStatus",
        on_delete=models.PROTECT,
        null=True,
        blank=True
    )

    created_at = models.DateTimeField(default=timezone.now)

    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True
    )

    def __str__(self):
        return f"{self.customer_name} - {self.customer_project} - {self.processor} - {self.customer_number}"

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "09-Kundenanfrage"
        verbose_name_plural = "09-Kundenanfragen"


    @property
    def next_action(self):

        if not self.status:
            return ""

        name = self.status.name.lower()

        if "neu" in name:
            return "⚙ Techniker prüfen"

        if "technisch" in name:
            return "⚙ Techniker arbeitet"

        if "vorschlag" in name:
            return "👀 Kunde prüfen"

        if "rückfrage" in name:
            return "⚙ Techniker prüfen"

        if "freigegeben" in name:
            return "✓ Freigegeben"

        if "produktion" in name:
            return "📦 Produktion"

        return ""

    
    def has_all_required_parameters(self):
        """
        Prüft, ob alle sichtbaren Parameter gesetzt sind
        (Technician überschreibt Customer)
        """

        from .models import RequestParameter, RequestConfigSelection, ConfigOption
        from .services.configurator_engine import get_visible_parameters

        # -------------------------------------------------
        # 1. EFFECTIVE OPTIONEN (Technician > Customer)
        # -------------------------------------------------
        selections = RequestConfigSelection.objects.filter(request=self)

        tech_ids = set(
            selections.filter(source="technician")
            .values_list("option_id", flat=True)
        )

        cust_ids = set(
            selections.filter(source="customer")
            .values_list("option_id", flat=True)
        )

        option_ids = list(tech_ids if tech_ids else cust_ids)

        # 👉 richtige Variable!
        selected_options = ConfigOption.objects.filter(id__in=option_ids)

        # -------------------------------------------------
        # 2. SICHTBARE PARAMETER
        # -------------------------------------------------
        parameters = get_visible_parameters(selected_options)

        # -------------------------------------------------
        # 3. PARAMETERWERTE LADEN
        # -------------------------------------------------
        param_values = RequestParameter.objects.filter(request=self)

        by_param = {}

        for p in param_values:
            pid = p.parameter_id

            if pid not in by_param:
                by_param[pid] = {"customer": None, "technician": None}

            by_param[pid][p.source] = p

        # -------------------------------------------------
        # 4. VALIDIERUNG
        # -------------------------------------------------
        for param in parameters:

            data = by_param.get(param.id, {})
            final = data.get("technician") or data.get("customer")

            # ❌ kein Wert vorhanden
            if not final:
                return False

            # ❌ leerer Zahlenwert
            if param.field_type == "number" and final.value_number is None:
                return False

            # ❌ leerer Text
            if param.field_type == "text" and not final.value_text:
                return False

            # 🔥 optional: select prüfen
            if param.field_type == "select" and not final.option_id:
                return False

        return True

# =========================================================
# 02 Konfigurator
# =========================================================

class Configurator(models.Model):

    name = models.CharField(max_length=200)

    class Meta:
        verbose_name = "01-Konfigurator"
        verbose_name_plural = "01-Konfiguratoren"

    def __str__(self):
        return self.name
    
#--------------------------------------------------
# #######  Configuration Source ##############
# ------------------------------------------------
class ConfigurationSource(models.Model):

    name = models.CharField(max_length=100)

    code = models.CharField(
        max_length=50,
        unique=True
    )

    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["order"]
        verbose_name = "Konfigurationsquelle"
        verbose_name_plural = "Konfigurationsquellen"

class RequestConfiguration(models.Model):

    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="configurations"
    )

    source = models.ForeignKey(
        ConfigurationSource,
        on_delete=models.PROTECT
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.request.id} - {self.source.name}"

# =========================================================
# 03 Konfigurationsebenen
# =========================================================

class ConfigLevel(models.Model):

    configurator = models.ForeignKey(
        "Configurator",
        on_delete=models.CASCADE,
        related_name="levels",
        null=True,
        
    )

    name = models.CharField(max_length=100)

    order = models.PositiveIntegerField()

    def __str__(self):
        return f"{self.name}"

    class Meta:
        ordering = ["order"]
        verbose_name = "02-Konfiguratorebene"
        verbose_name_plural = "02-Konfiguratorebenen"


# =========================================================
# 04 Optionen pro Level
# =========================================================

class ConfigOption(models.Model):

    level = models.ForeignKey(
        ConfigLevel,
        on_delete=models.CASCADE
    )

    name = models.CharField(max_length=200)
    order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)
    default = models.BooleanField(default=False)
    always_visible = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.level.order} - {self.level.name} - {self.name}"

    class Meta:
        verbose_name = "03-Konfiguratoroption"
        verbose_name_plural = "03-Konfiguratoroptionen"


# =========================================================
# 05 Konfigurationsregeln
# =========================================================

class OptionRule(models.Model):
    """
    Wenn required_options erfüllt sind,
    darf target_option gewählt werden
    """

    target_option = models.ForeignKey(
        ConfigOption,
        on_delete=models.CASCADE,
        related_name="rules"
    )

    required_options = models.ManyToManyField(
        ConfigOption,
        related_name="required_for_rules"
    )

    def __str__(self):

        required = ", ".join(
            opt.name for opt in self.required_options.all()
        )

        return f"{required} → {self.target_option.name}"

    class Meta:
        verbose_name = "04-Konfigurationsregel"
        verbose_name_plural = "04-Konfigurationsregeln"

# =========================================================
# 05b Erweiterte Konfigurationsregeln (Admin steuerbar)
# =========================================================

class ConfigRule(models.Model):

    MATCH_MODES = [
        ("all", "ALLE Bedingungen (UND)"),
        ("any", "MINDESTENS EINE (ODER)"),
    ]

    name = models.CharField(max_length=200)

    target_level = models.ForeignKey(
        ConfigLevel,
        on_delete=models.CASCADE,
        related_name="config_rules"
    )

    priority = models.IntegerField(default=0)
    active = models.BooleanField(default=True)

    # 👇 NEU
    match_mode = models.CharField(
        max_length=10,
        choices=MATCH_MODES,
        default="all"
    )

    def __str__(self):
        return f"{self.name} ({self.target_level.name})"

    class Meta:
        ordering = ["-priority"]
        verbose_name = "04b-Konfigurationsregel (erweitert)"
        verbose_name_plural = "04b-Konfigurationsregeln (erweitert)"

#--------------------------------------------------
# #######  Config Rule condition ##############
# ------------------------------------------------
class ConfigRuleCondition(models.Model):

    rule = models.ForeignKey(
        ConfigRule,
        on_delete=models.CASCADE,
        related_name="conditions"
    )

    option = models.ForeignKey(
        ConfigOption,
        on_delete=models.CASCADE
    )

    def __str__(self):
        return f"{self.rule.name} → IF {self.option.name}"

    class Meta:
        verbose_name = "Bedingung"
        verbose_name_plural = "Bedingungen"

#--------------------------------------------------
# #######  Config Rule effektN ##############
# ------------------------------------------------
class ConfigRuleEffect(models.Model):

    ACTIONS = [
        ("include", "Nur diese erlauben"),
        ("exclude", "Diese ausschließen"),
    ]

    rule = models.ForeignKey(
        ConfigRule,
        on_delete=models.CASCADE,
        related_name="effects"
    )

    option = models.ForeignKey(
        ConfigOption,
        on_delete=models.CASCADE
    )

    action = models.CharField(
        max_length=10,
        choices=ACTIONS
    )

    def __str__(self):
        return f"{self.rule.name} → {self.action} {self.option.name}"

    class Meta:
        verbose_name = "Effekt"
        verbose_name_plural = "Effekte"

# =========================================================
# 06 Parameterdefinition
# =========================================================

class ParameterDefinition(models.Model):

    FIELD_TYPES = [
        ("number", "Zahl"),
        ("select", "Auswahl"),
        ("text", "Text"),
        ("multiselect", "Mehrfachauswahl"),
    ]

    name = models.CharField(max_length=100)

    field_type = models.CharField(
        max_length=20,
        choices=FIELD_TYPES
    )

    unit = models.CharField(max_length=20, blank=True)

    has_tolerance = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    level = models.ForeignKey(
        ConfigLevel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="parameters"
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["order"]
        verbose_name = "05-Parameterdefinition"
        verbose_name_plural = "05-Parameterdefinitionen"


# =========================================================
# 07 Parameteroptionen
# =========================================================

class ParameterOption(models.Model):

    parameter = models.ForeignKey(
        ParameterDefinition,
        on_delete=models.CASCADE,
        related_name="options"
    )

    name = models.CharField(max_length=100)

    required_config_options = models.ManyToManyField(
        ConfigOption,
        blank=True
    )

    def __str__(self):
        return f"{self.parameter.name} - {self.name}"

    class Meta:
        verbose_name = "06-Parameteroption"
        verbose_name_plural = "06-Parameteroptionen"


# =========================================================
# 08 Parameterregeln
# =========================================================

class ParameterVisibilityRule(models.Model):

    parameter = models.ForeignKey(
        ParameterDefinition,
        on_delete=models.CASCADE
    )

    required_options = models.ManyToManyField(
        ConfigOption
    )

    visible = models.BooleanField(default=True)

    class Meta:
        verbose_name = "11-Parameter sichtbar"
        verbose_name_plural = "11-Parameter sichtbar"

class ParameterConstraint(models.Model):

    parameter = models.ForeignKey(
        ParameterDefinition,
        on_delete=models.CASCADE
    )

    required_options = models.ManyToManyField(
        ConfigOption
    )

    min_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    max_value = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    class Meta:
        verbose_name = "07-Parameterregel"
        verbose_name_plural = "07-Parameterregeln"

# =========================================================
# 09 Request Daten
# =========================================================

class RequestParameter(models.Model):

    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="parameters"
    )

    parameter = models.ForeignKey(
        ParameterDefinition,
        on_delete=models.CASCADE
    )

    value_text = models.CharField(max_length=200, blank=True)

    value_number = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    tol_plus = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True
    )

    tol_minus = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True
    )

    # 🔹 Für SINGLE SELECT (bestehend)
    option = models.ForeignKey(
        ParameterOption,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    # 🔥 Für MULTISELECT (NEU)
    options = models.ManyToManyField(
        ParameterOption,
        blank=True,
        related_name="request_parameters"
    )

    # 🔥 WICHTIG (hast du schon)
    source = models.CharField(
        max_length=20,
        choices=[
            ("customer", "Customer"),
            ("technician", "Technician"),
        ],
        default="customer"
    )

    # 👇 DAS HIER EINFÜGEN
    def save(self, *args, user=None, **kwargs):

        old = None

        if self.pk:
            old_obj = RequestParameter.objects.get(pk=self.pk)

            old = {
                "value": old_obj.get_value_for_log(),
                "tol_plus": old_obj.tol_plus,
                "tol_minus": old_obj.tol_minus,
            }

        super().save(*args, **kwargs)

        new = {
            "value": self.get_value_for_log(),
            "tol_plus": self.tol_plus,
            "tol_minus": self.tol_minus,
        }


        # VALUE
        log_change(self, user, f"param_{self.parameter_id}", old["value"] if old else None, new["value"])

        # TOL +
        log_change(self, user, f"param_{self.parameter_id}_tol_plus",
                old["tol_plus"] if old else None, new["tol_plus"])

        # TOL -
        log_change(self, user, f"param_{self.parameter_id}_tol_minus",
                old["tol_minus"] if old else None, new["tol_minus"])

    def get_value_for_log(self):
        if self.parameter.field_type == "number":
            return self.value_number

        elif self.parameter.field_type == "text":
            return self.value_text

        elif self.parameter.field_type == "select":
            return self.option_id

        elif self.parameter.field_type == "multiselect":
            return list(self.options.values_list("id", flat=True))

        return None
    
    class Meta:
        verbose_name = "08-Parameterdaten"
        verbose_name_plural = "08-Parameterdaten"
#----------------------------------------------
####  derived rules - automatisch  ###########
# --------------------------------------------

class DerivedOptionRule(models.Model):

    target_option = models.ForeignKey(
        ConfigOption,
        on_delete=models.CASCADE,
        related_name="derived_rules"
    )

    required_options = models.ManyToManyField(
        ConfigOption
    )

    def __str__(self):
        required = ", ".join(
            opt.name for opt in self.required_options.all()
        )
        return f"{required} → automatisch {self.target_option.name}"

#------------------------------------------
######### STATUS ##########################
# -----------------------------------------
class RequestStatus(models.Model):

    name = models.CharField(max_length=100)

    code = models.CharField(
        max_length=50,
        unique=True,
        null=True,
        blank=True
    )

    color = models.CharField(max_length=20, default="secondary")

    order = models.PositiveIntegerField(default=0)

    is_closed = models.BooleanField(default=False)

    # 🔥 NEU
    is_edit_locked = models.BooleanField(
        default=False,
        help_text="Wenn aktiv: Bearbeitung gesperrt (z.B. nach Produktionsfreigabe)"
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["order"]
        verbose_name = "Status"
        verbose_name_plural = "Status"



#---------------------------------------------
##### Produktionsbereich für BANF, etc #######
#---------------------------------------------
class ProductionData(models.Model):

    request = models.OneToOneField(
        CustomerRequest,
        on_delete=models.CASCADE
    )

    order_number = models.CharField(max_length=100, blank=True)
    purchase_order = models.CharField(max_length=100, blank=True)

    design_release = models.BooleanField(default=False)

    notes = models.TextField(blank=True)



#--------------------------------------------------
# ####### Workflow Berecich am Ende ##############
# ------------------------------------------------
# 
class WorkflowField(models.Model):
    FIELD_TYPES = [
        ("text", "Text"),
        ("textarea", "Mehrzeiliger Text"),
        ("number", "Zahl"),
        ("dropdown", "Dropdown"),
        ("boolean", "Ja/Nein"),
        ("date", "Datum"),
    ]

    SECTIONS = [
        ('approval', 'Freigaben'),
        ('packaging', 'Verpackung'),
        ('logistics', 'Versand'),
        ('production', 'Produktion'),
        ('secA', 'A'),
        ('secB', 'B'),
        ('secC', 'C'),
        ('secD', 'D'),
        ('secE', 'E'),
        ('notes', 'Hinweise'),
        ('technical', '🔧 Technik'),
        ('production', '🏭 Produktion'),
        ('quality', '✅ Qualität'),
    ]

    name = models.CharField(max_length=255)
    field_type = models.CharField(max_length=20, choices=FIELD_TYPES)

    options = models.JSONField(blank=True, null=True)

    editable_by_customer = models.BooleanField(default=False)
    editable_by_technician = models.BooleanField(default=True)

    order = models.IntegerField(default=0)
    section = models.CharField(choices=SECTIONS)
    group = models.CharField(max_length=100, blank=True)

    def __str__(self):
        return self.name 

#--------------------------------------------------
# #######  Workflow Value ##############
# ------------------------------------------------
class WorkflowValue(models.Model):

    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="workflow_values"
    )

    field = models.ForeignKey(
        WorkflowField,
        on_delete=models.CASCADE
    )

    value = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.request.id} - {self.field.name}"

class RequestFile(models.Model):

    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="files"
    )

    file = models.FileField(upload_to='request_files/')
    description = models.CharField(max_length=255, blank=True)

    uploaded_by = models.ForeignKey(   # 🔥 NEU
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True
    )

    uploaded_at = models.DateTimeField(auto_now_add=True)

    visible_to_customer = models.BooleanField(default=True)

    def save(self, *args, **kwargs):

        if self.file and self.uploaded_by:

            name, ext = os.path.splitext(self.file.name)

            timestamp = now().strftime("%Y-%m-%d_%H-%M")

            new_name = f"{self.description}_{self.uploaded_by.username}_{timestamp}{ext}"

            self.file.name = f"request_files/{new_name}"

        super().save(*args, **kwargs)
#--------------------------------------------------
# #######  TRANSRequest konfig Selection ##############
# ------------------------------------------------

class RequestConfigSelection(models.Model):

    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="selections"
    )

    level = models.ForeignKey(
        ConfigLevel,
        on_delete=models.CASCADE
    )

    option = models.ForeignKey(
        ConfigOption,
        on_delete=models.CASCADE
    )

    source = models.CharField(
        max_length=20,
        choices=[
            ("customer", "Customer"),
            ("technician", "Technician"),
        ]
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("request", "level", "source")
        verbose_name = "10-Konfiguratordaten"
        verbose_name_plural = "10-Konfiguratordaten"


#--------------------------------------------------
# #######  TRANSNISTION ##############
# ------------------------------------------------

class RequestStatusTransition(models.Model):

    from_status = models.ForeignKey(
        "RequestStatus",
        on_delete=models.CASCADE,
        related_name="transitions_from"
    )

    to_status = models.ForeignKey(
        "RequestStatus",
        on_delete=models.CASCADE,
        related_name="transitions_to"
    )

    allowed_roles = models.ManyToManyField(
        Group,
        blank=True,
        help_text="Welche Rollen dürfen diesen Übergang durchführen"
    )

    require_all_parameters = models.BooleanField(
        default=False,
        help_text="Nur erlaubt, wenn alle Pflichtparameter gesetzt sind"
    )

    class Meta:
        unique_together = ("from_status", "to_status")

    def __str__(self):
        return f"{self.from_status} → {self.to_status}"


# =========================================================
# 🏭 PRODUKTION (NEU - DYNAMISCH)
# =========================================================

class ProductionRowType(models.Model):
    """
    Definiert den Typ einer Zeile (z.B. Komponente, Tätigkeit)
    → komplett Admin-gesteuert
    """

    name = models.CharField(max_length=100)
    code = models.CharField(max_length=50, unique=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Produktions-Zeilentyp"
        verbose_name_plural = "Produktions-Zeilentypen"


# ---------------------------------------------------------

class ProductionFieldDefinition(models.Model):
    """
    Definiert Felder pro Zeilentyp
    → Admin bestimmt Struktur
    """

    FIELD_TYPES = [
        ("text", "Text"),
        ("number", "Zahl"),
        ("dropdown", "Dropdown"),
        ("date", "Datum"),
    ]

    row_type = models.ForeignKey(
        ProductionRowType,
        on_delete=models.CASCADE,
        related_name="fields"
    )

    name = models.CharField(max_length=100)

    field_type = models.CharField(
        max_length=20,
        choices=FIELD_TYPES
    )

    # Für Dropdown-Felder
    options = models.JSONField(blank=True, null=True)

    required = models.BooleanField(default=False)

    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.row_type.name} - {self.name}"

    class Meta:
        ordering = ["order"]
        verbose_name = "Produktions-Feld"
        verbose_name_plural = "Produktions-Felder"


# ---------------------------------------------------------

class ProductionRow(models.Model):
    """
    Eine Zeile im Produktionsbereich
    """

    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="production_rows"
    )

    row_type = models.ForeignKey(
        ProductionRowType,
        on_delete=models.PROTECT
    )

    created_at = models.DateTimeField(auto_now_add=True)

    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Request {self.request.id} - {self.row_type.name}"

    class Meta:
        ordering = ["order", "created_at"]
        verbose_name = "Produktions-Zeile"
        verbose_name_plural = "Produktions-Zeilen"


# ---------------------------------------------------------

class ProductionFieldValue(models.Model):
    """
    Speichert Werte je Feld je Zeile
    """

    row = models.ForeignKey(
        ProductionRow,
        on_delete=models.CASCADE,
        related_name="values"
    )

    field = models.ForeignKey(
        ProductionFieldDefinition,
        on_delete=models.CASCADE
    )

    value_text = models.TextField(blank=True, null=True)

    value_number = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True
    )

    value_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"{self.row} - {self.field.name}"

    class Meta:
        verbose_name = "Produktions-Wert"
        verbose_name_plural = "Produktions-Werte"

class StatusPermission(models.Model):

    status = models.ForeignKey(
        RequestStatus,
        on_delete=models.CASCADE,
        related_name="permissions"
    )

    group = models.ForeignKey(
        Group,
        on_delete=models.CASCADE
    )

    can_edit = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.status} - {self.group}"

class RequestMessage(models.Model):
    request = models.ForeignKey(
        CustomerRequest,
        on_delete=models.CASCADE,
        related_name="messages"
    )
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE
    )
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} - {self.created_at:%d.%m.%Y %H:%M}"

# ------------------------------------
# CHANGE LOG 
# ------------------------------------
class ChangeLog(models.Model):
    request = models.ForeignKey("CustomerRequest", on_delete=models.CASCADE)
    user = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True)

    model = models.CharField(max_length=100)
    object_id = models.IntegerField()

    field = models.CharField(max_length=100)

    old_value = models.TextField(null=True, blank=True)
    new_value = models.TextField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]