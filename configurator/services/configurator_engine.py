from ..models import (
    ConfigOption,
    ConfigRule,
    ParameterVisibilityRule,
    ParameterDefinition,
    RequestParameter,
    RequestConfigSelection 
)

# ---------------------------------------------------------
# VALUE RESOLUTION (NEU 🔥)
# ---------------------------------------------------------

def get_effective_value(*, customer_value=None, technician_value=None, default=None):
    """
    Zentrale Priorität:
    Technician > Customer > Default
    """
    if technician_value is not None:
        return technician_value

    if customer_value is not None:
        return customer_value

    return default

# ---------------------------------------------------------
# OPTIONS
# ---------------------------------------------------------

def get_allowed_options(selected_option_ids, level):

    selected_ids = set(selected_option_ids)

    # -----------------------------------
    # 1. Basis: alle Optionen des Levels
    # -----------------------------------
    options = ConfigOption.objects.filter(
        level=level,
        active=True
    )

    allowed_ids = set(options.values_list("id", flat=True))

    # 👉 aktuell gewählte Optionen NUR dieses Levels
    selected_on_level = set(
        ConfigOption.objects.filter(
            id__in=selected_ids,
            level=level
        ).values_list("id", flat=True)
    )

    # -----------------------------------
    # 2. Regeln
    # -----------------------------------
    rules = ConfigRule.objects.filter(
        target_level=level,
        active=True
    ).prefetch_related(
        "conditions__option",
        "effects__option"
    )

    for rule in rules:

        condition_ids = {c.option_id for c in rule.conditions.all()}

        if rule.match_mode == "all":
            match = condition_ids.issubset(selected_ids)
        else:
            match = bool(condition_ids & selected_ids)

        if not match:
            continue

        for effect in rule.effects.all():

            if effect.action == "exclude":
                allowed_ids.discard(effect.option_id)

            elif effect.action == "include":
                allowed_ids.add(effect.option_id)

            elif effect.action == "select":
                
                # 🔥 AUTO-SELECT NUR wenn auf diesem Level nichts gewählt ist
                if not selected_on_level:
                    selected_ids.add(effect.option_id)

    # -----------------------------------
    # 3. Gewählte Optionen IMMER erlauben
    # -----------------------------------
    allowed_ids.update(selected_on_level)

    return allowed_ids, selected_ids

# ---------------------------------------------------------
# OPTION VALUES (NEU 🔥)
# ---------------------------------------------------------

def get_option_value(option, request):

    customer = option.configselection_set.filter(
        request=request,
        source="customer"
    ).first()

    technician = option.configselection_set.filter(
        request=request,
        source="technician"
    ).first()

    return get_effective_value(
        technician_value=technician.value if technician else None,
        customer_value=customer.value if customer else None,
        default=option.default
    )

# ---------------------------------------------------------
# PARAMETER VALUES (NEU 🔥)
# ---------------------------------------------------------

def get_parameter_value(parameter, request):

    customer = parameter.parameterselection_set.filter(
        request=request,
        source="customer"
    ).first()

    technician = parameter.parameterselection_set.filter(
        request=request,
        source="technician"
    ).first()

    return get_effective_value(
        technician_value=technician.value if technician else None,
        customer_value=customer.value if customer else None,
        default=parameter.default
    )

# ---------------------------------------------------------
# PARAMETER VISIBILITY
# ---------------------------------------------------------

def get_visible_parameters(selected_options):
    """
    Liefert NUR Parameter:
    - deren Level aktiv ist
    - deren Regeln erfüllt sind
    """

    selected_ids = set(
        selected_options.values_list("id", flat=True)
    )

    # -------------------------------------------------
    # 🔥 AKTIVE LEVEL bestimmen (GAMECHANGER)
    # -------------------------------------------------
    active_level_ids = set(
        selected_options.values_list("level_id", flat=True)
    )

    visible = []

    # -------------------------------------------------
    # 1. Parameter holen (MIT LEVEL!)
    # -------------------------------------------------
    all_parameters = ParameterDefinition.objects.select_related("level").all()

    # -------------------------------------------------
    # 2. Regeln laden
    # -------------------------------------------------
    rules = (
        ParameterVisibilityRule.objects
        .prefetch_related("required_options")
        .select_related("parameter")
    )

    # -------------------------------------------------
    # 3. Regeln gruppieren
    # -------------------------------------------------
    rules_by_param = {}

    for rule in rules:
        rules_by_param.setdefault(rule.parameter_id, []).append(rule)

    # -------------------------------------------------
    # 4. Hauptlogik
    # -------------------------------------------------
    for param in all_parameters:

        # -----------------------------------
        # 🔥 LEVEL NICHT AKTIV → SKIP
        # -----------------------------------
        if param.level_id not in active_level_ids:
            continue

        param_rules = rules_by_param.get(param.id, [])

        # -----------------------------------
        # KEINE REGEL → sichtbar
        # -----------------------------------
        if not param_rules:
            visible.append(param)
            continue

        # -----------------------------------
        # REGELN prüfen
        # -----------------------------------
        for rule in param_rules:

            required_ids = set(
                rule.required_options.values_list("id", flat=True)
            )

            # keine required → direkte Sichtbarkeit
            if not required_ids:
                if rule.visible:
                    visible.append(param)
                continue

            # Regeln erfüllt
            if required_ids.issubset(selected_ids):
                if rule.visible:
                    visible.append(param)

    # -------------------------------------------------
    # 🔥 SORTIERUNG
    # -------------------------------------------------
    return sorted(visible, key=lambda p: (p.level.order, p.order))
# ---------------------------------------------------------
# PARAMETER VALUES (REVIEW)
# ---------------------------------------------------------

def get_parameter_values_for_request(obj):
    """
    Liefert alle Parameter inkl. Customer + Technician Werte
    """

    # -------------------------------------------------
    # 1. Selections sammeln
    # -------------------------------------------------
    selected_ids = set()

    selections = RequestConfigSelection.objects.filter(
        request=obj
    ).select_related("option")

    by_level = {}

    for sel in selections:
        lvl = sel.option.level_id

        if lvl not in by_level:
            by_level[lvl] = {"customer": None, "technician": None}

        by_level[lvl][sel.source] = sel.option_id

    for lvl, data in by_level.items():
        selected = data["technician"] or data["customer"]
        if selected:
            selected_ids.add(selected)

    selected_options = ConfigOption.objects.filter(id__in=selected_ids)

    # -------------------------------------------------
    # 2. Sichtbare Parameter
    # -------------------------------------------------
    parameters = get_visible_parameters(selected_options)

    # -------------------------------------------------
    # 3. Parameterwerte laden
    # -------------------------------------------------
    params = RequestParameter.objects.filter(request=obj)

    by_param = {}

    for p in params:
        pid = p.parameter_id

        if pid not in by_param:
            by_param[pid] = {"customer": None, "technician": None}

        by_param[pid][p.source] = p

    # -------------------------------------------------
    # 4. Rows bauen
    # -------------------------------------------------
    rows = []

    for param in parameters:

        data = by_param.get(param.id, {})

        customer = data.get("customer")
        technician = data.get("technician")

        final = technician or customer

        if customer and technician:

            if param.field_type == "multiselect":
                cust_ids = set(customer.options.values_list("id", flat=True))
                tech_ids = set(technician.options.values_list("id", flat=True))
                status = "same" if cust_ids == tech_ids else "changed"

            elif param.field_type == "select":
                status = "same" if customer.option_id == technician.option_id else "changed"

            elif param.field_type == "number":
                same_value = customer.value_number == technician.value_number
                same_tol = (
                    customer.tol_plus == technician.tol_plus and
                    customer.tol_minus == technician.tol_minus
                )
                status = "same" if (same_value and same_tol) else "changed"

            elif param.field_type == "text":
                status = "same" if customer.value_text == technician.value_text else "changed"

            else:
                status = "changed"

        elif technician:
            status = "added"

        elif customer:
            status = "customer_only"

        else:
            status = "empty"

        rows.append({
            "parameter": param,
            "customer": customer,
            "technician": technician,
            "final": final,
            "status": status,
        })

    return rows