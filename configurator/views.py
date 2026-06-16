from django.shortcuts import render, redirect, get_object_or_404
from django import forms
from django.core.paginator import Paginator
from django.http import HttpResponse, HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from decimal import Decimal, InvalidOperation

def to_decimal(val):
    try:
        return Decimal(val.replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None

from .models import (
    CustomerRequest,
    ConfigLevel,
    ConfigOption,
    RequestStatus,
    RequestParameter,
    RequestConfigSelection,
    RequestStatusTransition,
    WorkflowField,
    WorkflowValue,
    RequestFile,
    ProductionRowType,
    ProductionRow,
    DerivedOptionRule,
    RequestMessage,
    ChangeLog,
    ParameterDefinition
 
)


from .services.workflow_service import (
    build_stepper,
    can_transition
)

from .services.configurator_engine import (
    get_allowed_options,
    get_visible_parameters,
    get_effective_value,
    get_parameter_values_for_request
)


from .services.permission_service import get_permissions

# ---------------------------------------------------------
# 🔒 EDIT LOCK GUARD (ZENTRAL)
# ---------------------------------------------------------


def enforce_edit_lock(obj, user, permissions):
    """
    Zentrale Sperrlogik für ALLE Write-Operationen
    """

    # 🔥 Global Permission
    if not permissions.get("can_edit", False):
        return HttpResponseForbidden("Keine Bearbeitungsrechte")

    # 🔥 Status Lock (harte Sperre)
    if obj.status and obj.status.is_edit_locked:
        return HttpResponseForbidden("Status ist gesperrt")

    return None
# ---------------------------------------------------------
# ENDE 🔒 EDIT LOCK GUARD (ZENTRAL)
# ---------------------------------------------------------


def apply_derived_rules(selected_ids):

    selected_ids = set(selected_ids)

    rules = list(
        DerivedOptionRule.objects.prefetch_related(
            "required_options",
            "target_option__level"
        )
    )

    for iteration in range(10):  # 🔥 Sicherheitslimit

        print(f"\n--- RULE ITERATION {iteration} ---")

        before = selected_ids.copy()

        option_levels = dict(
            ConfigOption.objects.filter(id__in=selected_ids)
            .values_list("id", "level_id")
        )

        level_targets = {}  # 🔥 Konflikt-Tracking

        for rule in rules:

            required_ids = set(rule.required_options.values_list("id", flat=True))

            if not required_ids.issubset(selected_ids):
                continue

            target = rule.target_option
            level_id = target.level_id

            print(f"Rule TRIGGERED: {rule} → {target.id}")

            # 🔥 KONFLIKT CHECK
            if level_id in level_targets:
                print(
                    f"⚠️ KONFLIKT: Level {level_id} wird überschrieben "
                    f"{level_targets[level_id]} → {target.id}"
                )

            level_targets[level_id] = target.id

        # 🔥 APPLY PHASE (nach Sammlung!)
        for level_id, target_id in level_targets.items():

            # alte Optionen dieses Levels entfernen
            selected_ids = {
                oid for oid in selected_ids
                if option_levels.get(oid) != level_id
            }

            selected_ids.add(target_id)

        # 🔥 STOP CONDITION
        if selected_ids == before:
            print("✔ STABLE STATE REACHED")
            break

    else:
        print("💣 WARNING: Max iterations reached (possible rule loop)")

    print("FINAL selected_ids:", selected_ids)

    return selected_ids

# -----------------rebuild ---------------------------------
def rebuild_state(selected_by_level, changed_level):

    try:
        changed_level = int(changed_level) if changed_level else None
    except:
        changed_level = None

    levels = ConfigLevel.objects.all().order_by("order")

    new_selected_by_level = {}
    selected_ids = set()

    for level in levels:

        level_id = level.id
        selected_id = selected_by_level.get(level_id)

        # 🔹 Basis-Level (immer erlaubt)
        if level.order == 1:
            allowed_ids = set(
                ConfigOption.objects.filter(level=level, active=True)
                .values_list("id", flat=True)
            )
        else:
            allowed_ids, _ = get_allowed_options(list(selected_ids), level)

        # 🔥 ENTSCHEIDUNG
        if selected_id and selected_id in allowed_ids:
            new_selected_by_level[level_id] = selected_id
            selected_ids.add(selected_id)
        else:
            # 👉 wird nur gelöscht wenn UNGÜLTIG
            continue

    # 🔥 Regeln am Ende anwenden
    selected_ids = apply_derived_rules(selected_ids)

    # 🔥 Sync zurück auf Levels
    option_levels = dict(
        ConfigOption.objects.filter(id__in=selected_ids)
        .values_list("id", "level_id")
    )

    final_selected_by_level = {}
    for oid in selected_ids:
        lvl = option_levels.get(oid)
        if lvl:
            final_selected_by_level[lvl] = oid

    return final_selected_by_level, selected_ids


# ---------------------------------------------------------
# HELPER
# ---------------------------------------------------------
def get_selected_by_level(data):
    """
    Liefert alle ConfigLevel-Werte aus dem Formular.
    'Bitte wählen' wird explizit als None gesetzt.
    """

    result = {}

    for key in data.keys():

        if not key.startswith("selected_option_"):
            continue

        try:
            level_id = int(key.split("_")[-1])
            value = data.get(key)

            # 🔥 ENTSCHEIDEND
            if value == "" or value is None:
                result[level_id] = None
            elif str(value).isdigit():
                result[level_id] = int(value)

        except:
            continue

    return result

# ---------------------------------------------------------
# HELPER
# ---------------------------------------------------------

def get_selected_ids_from_request(data):
    selected_ids = []
    for key in data.keys():
        if key.startswith("selected_option_"):
            values = data.getlist(key)
            for value in values:
                try:
                    selected_ids.append(int(value))
                except (TypeError, ValueError):
                    continue
    return selected_ids

# ---------------------------------------------------------
# EFFECTIVE SELECTION HELPER 🔥
# ---------------------------------------------------------

def get_effective_selected_ids(obj, override_selected_by_level=None):
    """
    Technician > Customer
    Optional: override durch aktuelle User-Auswahl
    """

    tech = {
        sel.level_id: sel.option_id
        for sel in RequestConfigSelection.objects.filter(
            request=obj,
            source="technician"
        )
    }

    cust = {
        sel.level_id: sel.option_id
        for sel in RequestConfigSelection.objects.filter(
            request=obj,
            source="customer"
        )
    }

    result = {}

    # Basis: DB
    for level_id in set(list(tech.keys()) + list(cust.keys())):
        result[level_id] = tech.get(level_id) or cust.get(level_id)

    # 🔥 OVERRIDE DURCH FORM (DAS IST DER FIX)
    if override_selected_by_level:
        for level_id, option_id in override_selected_by_level.items():
            if option_id is None:
                # 👉 bewusst gelöscht → raus damit
                result.pop(level_id, None)
            else:
                result[level_id] = option_id

    return list(result.values())

# ---------------------------------------------------------
# REQUEST LIST
# ---------------------------------------------------------

@login_required
def request_list(request):
    customer = request.GET.get("customer", "")
    project = request.GET.get("project", "")
    status = request.GET.get("status", "")
    sort = request.GET.get("sort", "-id")

    allowed_sort = [
        "id", "-id",
        "customer_name", "-customer_name",
        "customer_project", "-customer_project",
        "processor", "-processor",
        "created_at", "-created_at"
    ]

    if sort not in allowed_sort:
        sort = "-id"

    qs = CustomerRequest.objects.all()

    if customer:
        qs = qs.filter(customer_name__icontains=customer)

    if project:
        qs = qs.filter(customer_project__icontains=project)

    if status:
        qs = qs.filter(status_id=status)

    qs = qs.order_by(sort)

    paginator = Paginator(qs, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    context = {
        "page_obj": page_obj,
        "customer": customer,
        "project": project,
        "status": status,
        "sort": sort,
        "statuses": RequestStatus.objects.all(),
    }

    if request.headers.get("HX-Request"):
        return render(request, "configurator/partials/request_table.html", context)

    return render(request, "configurator/request_list.html", context)


# ---------------------------------------------------------
# STATUS
# ---------------------------------------------------------

@login_required
def request_status_update(request, pk):

    req = get_object_or_404(CustomerRequest, pk=pk)
    new_status_id = request.POST.get("status_id")

    if not new_status_id:
        return HttpResponse("Fehler", status=400)

    new_status = get_object_or_404(RequestStatus, id=new_status_id)

    allowed, reasons = can_transition(req, request.user, new_status, return_reasons=True)

    if not allowed:
        return HttpResponse(
            " | ".join(reasons),
            status=400
        )

    old_status = req.status.name if req.status else None

    req.status = new_status
    req.save()

    from utils.changelog import log_change
    log_change(
        req,
        request.user,
        "status",
        old_status,
        new_status.name
    )

    # 🔥 WICHTIG: Stepper neu rendern
    stepper = build_stepper(req, request.user)

    return render(request, "configurator/partials/stepper.html", {
        "stepper": stepper,
        "request_obj": req
    })

# ---------------------------------------------------------
# FORM
# ---------------------------------------------------------

class CustomerRequestForm(forms.ModelForm):
    class Meta:
        model = CustomerRequest
        fields = [
            "customer_name",
            "customer_project",
            "processor",
            "customer_number",
        ]


# ---------------------------------------------------------
# CREATE
# ---------------------------------------------------------
@login_required
def request_create(request):

    if request.method == "POST":

        form = CustomerRequestForm(request.POST)
        selected_by_level = get_selected_by_level(request.POST)

        if form.is_valid():

            # -----------------------------
            # 1. Request speichern
            # -----------------------------
            obj = form.save(commit=False)
            obj.created_by = request.user
            # 🔥 Startstatus setzen
            obj.status = RequestStatus.objects.order_by("order").first()

            obj.save()

            # -----------------------------
            # 2. Optionen speichern
            # -----------------------------
            save_config_selections(obj, selected_by_level, "customer", request.user)

            # -----------------------------
            # 3. Parameter bestimmen
            # -----------------------------
            selected_options = ConfigOption.objects.filter(id__in=selected_by_level.values())
            parameters = get_visible_parameters(selected_options)

            # -----------------------------
            # 4. Parameter speichern
            # -----------------------------
            for param in parameters:

                # MULTISELECT
                if param.field_type == "multiselect":

                    values = request.POST.getlist(f"param_{param.id}")
                    values = [int(v) for v in values if str(v).isdigit()]

                    if not values:
                        continue

                    rp = RequestParameter.objects.create(
                        request=obj,
                        parameter=param,
                        source="customer"
                    )

                    rp.options.set(values)
                    continue

                # STANDARD
                value = (request.POST.get(f"param_{param.id}") or "").strip()
                tol_plus = (request.POST.get(f"param_tol_plus_{param.id}") or "").strip()
                tol_minus = (request.POST.get(f"param_tol_minus_{param.id}") or "").strip()

                if not value and not tol_plus and not tol_minus:
                    continue

                data = {
                    "request": obj,
                    "parameter": param,
                    "source": "customer"
                }

                if param.field_type == "number":
                    try:
                        data["value_number"] = to_decimal(value)
                    except:
                        continue

                    if tol_plus:
                        try:
                            data["tol_plus"] = to_decimal(tol_plus)
                        except:
                            pass

                    if tol_minus:
                        try:
                            data["tol_minus"] = to_decimal(tol_minus)
                        except:
                            pass

                elif param.field_type == "text":
                    data["value_text"] = value

                elif param.field_type == "select":
                    if value:
                        data["option_id"] = value

                RequestParameter.objects.create(**data)

            return redirect("request_list")

    else:
        form = CustomerRequestForm()

    return render(
        request,
        "configurator/request_form.html",
        {
            "form": form,
            "title": "Neue Anfrage",
            "selected_options": [],
        }
    )

# ---------------------------------------------------------
# HTMX CONFIGURATOR
# ---------------------------------------------------------
def load_child_options(request):
    print("\n===== LOAD OPTIONS DEBUG =====")
    print("GET RAW:", request.GET)
    print("request_id:", request.GET.get("request_id"))

    request_id = request.GET.get("request_id")

    if not request_id or not request_id.isdigit():
        request_id = None

    # -------------------------------------------------
    # 1. STATE: REQUEST (INPUT STATE)
    # -------------------------------------------------
    selected_by_level = {}
    changed_level = request.GET.get("changed_level")

    for key, values in request.GET.lists():

        if not key.startswith("selected_option_"):
            continue

        try:
            level_id = int(key.split("_")[-1])
            value = values[-1] if values else None

            if str(level_id) == str(changed_level):
                if value == "" or value is None:
                    selected_by_level[level_id] = None
                elif str(value).isdigit():
                    selected_by_level[level_id] = int(value)
            else:
                if str(value).isdigit():
                    selected_by_level[level_id] = int(value)

        except:
            continue

    # -------------------------------------------------
    # 2. INITIAL LOAD → DB
    # -------------------------------------------------
    is_initial_load = not any(
        key.startswith("selected_option_") for key in request.GET.keys()
    )

    if is_initial_load and request_id:

        selections = RequestConfigSelection.objects.filter(
            request_id=request_id
        ).select_related("option__level")

        selected_by_level = {}

        for sel in selections:
            lvl = sel.option.level_id

            if sel.source == "technician":
                selected_by_level[lvl] = sel.option_id
            elif lvl not in selected_by_level:
                selected_by_level[lvl] = sel.option_id

    # -------------------------------------------------
    # 3. RESET + REBUILD 🔥 (KERNFIX)
    # -------------------------------------------------
    selected_by_level, selected_ids = rebuild_state(
        selected_by_level,
        changed_level
    )

    # -------------------------------------------------
    # 4. LEVELS / CONFIG CHAIN
    # -------------------------------------------------
    levels = ConfigLevel.objects.all().order_by("order")

    config_chain = []
    valid_ids = set()

    for level in levels:

        required_ids = list(valid_ids)

        if level.order == 1:
            allowed_ids = set(
                ConfigOption.objects.filter(level=level, active=True)
                .values_list("id", flat=True)
            )
        else:
            allowed_ids, _ = get_allowed_options(required_ids, level)

        selected_id = selected_by_level.get(level.id)

        if selected_id and selected_id in allowed_ids:
            valid_ids.add(selected_id)
        else:
            selected_id = None

        options = ConfigOption.objects.filter(id__in=allowed_ids)

        selected_option = None
        if selected_id:
            selected_option = options.filter(id=selected_id).first()

        config_chain.append({
            "level": level,
            "options": options,
            "selected": selected_option
        })

    # 👉 FINAL VALID STATE
    selected_ids = valid_ids

    # -------------------------------------------------
    # 5. PARAMETER
    # -------------------------------------------------
    selected_options = ConfigOption.objects.filter(id__in=selected_ids)
    parameters = get_visible_parameters(selected_options)

    param_state = {}

    # -------------------------------------------------
    # 5.1 HTMX STATE
    # -------------------------------------------------
    for param in parameters:
        pid = param.id

        if param.field_type == "multiselect":

            values = request.GET.getlist(f"param_{pid}")
            values = [v for v in values if str(v).isdigit()]

            if not values:
                values = None

        else:
            values = request.GET.get(f"param_{pid}", "")

        param_state[pid] = {
            "value": values,
            "tol_plus": request.GET.get(f"param_tol_plus_{pid}", ""),
            "tol_minus": request.GET.get(f"param_tol_minus_{pid}", ""),
        }

    # -------------------------------------------------
    # 5.2 DB FALLBACK
    # -------------------------------------------------
    if request_id:

        params = RequestParameter.objects.filter(
            request_id=request_id
        ).prefetch_related("options")

        by_param = {}

        for p in params:
            pid = p.parameter_id

            if pid not in by_param:
                by_param[pid] = {"customer": None, "technician": None}

            by_param[pid][p.source] = p

        for pid, data in by_param.items():

            final = data["technician"] or data["customer"]
            if not final:
                continue

            param = next((p for p in parameters if p.id == pid), None)
            if not param:
                continue

            current_value = param_state.get(pid, {}).get("value")

            is_empty = (
                current_value is None or
                current_value == "" or
                (isinstance(current_value, list) and len(current_value) == 0)
            )

            if not is_empty:
                continue

            if param.field_type == "multiselect":
                values = list(final.options.values_list("id", flat=True))
                param_state[pid]["value"] = [str(v) for v in values]

            elif param.field_type == "select":
                param_state[pid]["value"] = str(final.option_id) if final.option_id else ""

            elif param.field_type == "number":
                param_state[pid]["value"] = final.value_number or ""

            elif param.field_type == "text":
                param_state[pid]["value"] = final.value_text or ""

            param_state[pid]["tol_plus"] = final.tol_plus or ""
            param_state[pid]["tol_minus"] = final.tol_minus or ""

    # -------------------------------------------------
    # 6. CLEAN STATE
    # -------------------------------------------------
    visible_ids = {p.id for p in parameters}

    param_state = {
        pid: data
        for pid, data in param_state.items()
        if pid in visible_ids
    }

    permissions = get_permissions(
        CustomerRequest.objects.get(id=request_id),
        request.user
    ) if request_id else {"can_edit": True}

    is_locked = not permissions["can_edit"]

    # -------------------------------------------------
    # 7. RENDER
    # -------------------------------------------------
    # 🔥 LOCK LOGIK (NEU)

    if request_id:
        obj = CustomerRequest.objects.get(id=request_id)
        permissions = get_permissions(obj, request.user)

        is_locked = not permissions["can_edit"] or (
            obj.status and obj.status.is_edit_locked
        )
    else:
        is_locked = False

    return render(
        request,
        "configurator/partials/config_chain.html",
        {
            "config_chain": config_chain,
            "parameters": parameters,
            "param_state": param_state,
            "all_levels": levels,
            "is_locked": is_locked,   # 🔥 DAS FEHLT BEI DIR
        }
    )
# ---------------------------------------------------------
# UPDATE
# ---------------------------------------------------------
# ---------------------------------------------------------
# UPDATE (FINAL – LOCK KORREKT)
# ---------------------------------------------------------
@login_required
def request_update(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    stepper = build_stepper(obj, request.user)
    selected_ids = get_effective_selected_ids(obj)

    if request.method == "POST":

        # 🔒 LOCK NUR HIER!
        if not can_edit or (obj.status and obj.status.is_edit_locked):
            return HttpResponseForbidden("Keine Bearbeitungsrechte")

        form = CustomerRequestForm(request.POST, instance=obj)
        selected_by_level = get_selected_by_level(request.POST)

        if form.is_valid():

            form.save()

            save_config_selections(obj, selected_by_level, "customer", request.user)

            selected_ids = get_effective_selected_ids(obj)
            selected_options = ConfigOption.objects.filter(id__in=selected_ids)
            parameters = get_visible_parameters(selected_options)

            for param in parameters:

                pid = param.id

                existing = RequestParameter.objects.filter(
                    request=obj,
                    parameter=param,
                    source="customer"
                ).first()

                if param.field_type == "multiselect":

                    values = request.POST.getlist(f"param_{pid}")
                    values = [int(v) for v in values if str(v).isdigit()]

                    if not values:
                        continue

                    if not existing:
                        existing = RequestParameter.objects.create(
                            request=obj,
                            parameter=param,
                            source="customer"
                        )

                    existing.options.set(values)
                    continue

                value = (request.POST.get(f"param_{pid}") or "").strip()
                tol_plus = (request.POST.get(f"param_tol_plus_{pid}") or "").strip()
                tol_minus = (request.POST.get(f"param_tol_minus_{pid}") or "").strip()

                if not existing and value == "" and tol_plus == "" and tol_minus == "":
                    continue

                if not existing:
                    existing = RequestParameter.objects.create(
                        request=obj,
                        parameter=param,
                        source="customer"
                    )

                if param.field_type == "number":

                    existing.value_number = to_decimal(value) if value else None
                    existing.tol_plus = to_decimal(tol_plus) if tol_plus else None
                    existing.tol_minus = to_decimal(tol_minus) if tol_minus else None

                elif param.field_type == "text":
                    existing.value_text = value

                elif param.field_type == "select":
                    if value:
                        existing.option_id = value

                existing.save(user=request.user)

            return redirect("request_list")

    else:
        form = CustomerRequestForm(instance=obj)

    return render(
        request,
        "configurator/request_form.html",
        {
            "form": form,
            "title": "Anfrage bearbeiten",
            "selected_options": selected_ids,
            "request_obj": obj,
            "can_edit": can_edit,
            "stepper": stepper,
            "permissions": permissions,
            "is_locked": not can_edit or (obj.status and obj.status.is_edit_locked),
        }
    )
# ----------------------------------------------
# ---- REQUEST OPEN -----------------------------
#----------------------------------------------
@login_required
def request_open(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    # Kunde
    if request.user.groups.filter(name="Kunden").exists():
        if obj.status and "neu" in obj.status.name.lower():
            return redirect("request_update", pk=pk)
        return redirect("request_review", pk=pk)

    # Techniker
    if request.user.groups.filter(name="Techniker").exists():
        return redirect("request_review", pk=pk)

    # Produktion
    if request.user.groups.filter(name="Produktion").exists():
        return redirect("request_review", pk=pk)

    return HttpResponse(status=403)


# ---------------------------------------------------------
# TECHNICIAN UPDATE (LOCKED VERSION)
# ---------------------------------------------------------
# ---------------------------------------------------------
# TECHNICIAN UPDATE (FINAL – LOCK KORREKT)
# ---------------------------------------------------------
@login_required
def request_technician_update(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    stepper = build_stepper(obj, request.user)
    selected_ids = get_effective_selected_ids(obj)

    if request.method == "POST":

        # 🔒 LOCK NUR HIER!
        if not can_edit or (obj.status and obj.status.is_edit_locked):
            return HttpResponseForbidden("Keine Bearbeitungsrechte")

        selected_by_level = get_selected_by_level(request.POST)

        save_config_selections(obj, selected_by_level, "technician", request.user)

        selected_options, parameters = get_effective_selected_options_and_parameters(selected_by_level)

        for param in parameters:

            pid = param.id

            tech_param = RequestParameter.objects.filter(
                request=obj,
                parameter=param,
                source="technician"
            ).first()

            if param.field_type == "multiselect":

                values = request.POST.getlist(f"param_{pid}")
                values = [int(v) for v in values if str(v).isdigit()]

                if not values:
                    continue

                if not tech_param:
                    tech_param = RequestParameter.objects.create(
                        request=obj,
                        parameter=param,
                        source="technician"
                    )

                tech_param.options.set(values)
                continue

            value = (request.POST.get(f"param_{pid}") or "").strip()
            tol_plus = (request.POST.get(f"param_tol_plus_{pid}") or "").strip()
            tol_minus = (request.POST.get(f"param_tol_minus_{pid}") or "").strip()

            if not tech_param and value == "" and tol_plus == "" and tol_minus == "":
                continue

            if not tech_param:
                tech_param = RequestParameter.objects.create(
                    request=obj,
                    parameter=param,
                    source="technician"
                )

            if param.field_type == "number":

                tech_param.value_number = to_decimal(value) if value else None
                tech_param.tol_plus = to_decimal(tol_plus) if tol_plus else None
                tech_param.tol_minus = to_decimal(tol_minus) if tol_minus else None

            elif param.field_type == "text":
                tech_param.value_text = value

            elif param.field_type == "select":
                if value:
                    tech_param.option_id = value

            tech_param.save(user=request.user)

        return redirect("request_review", pk=pk)

    return render(
        request,
        "configurator/request_form.html",
        {
            "form": CustomerRequestForm(instance=obj),
            "title": "Techniker bearbeiten",
            "selected_options": selected_ids,
            "request_obj": obj,
            "can_edit": can_edit,
            "stepper": stepper,
            "permissions": permissions,
            "is_locked": not can_edit or (obj.status and obj.status.is_edit_locked),
        }
    )# ------------------------------------------------
# ------------- Ende Request_technician_update----
################################################
@login_required
def request_status_dropdown(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    # 🔥 Stepper nicht vergessen (war vorher ein Bug!)
    stepper = build_stepper(obj, request.user)

    transitions = RequestStatusTransition.objects.filter(
        from_status=obj.status
    ).select_related("to_status")

    allowed_statuses = [obj.status]

    # 🔥 OPTIONAL: für Debug / spätere UI-Anzeige
    blocked_statuses = []

    for t in transitions:

        allowed, reasons = can_transition(
            obj,
            request.user,
            t.to_status,
            return_reasons=True
        )

        if allowed:
            allowed_statuses.append(t.to_status)
        else:
            # 👉 merken warum blockiert (für späteres UI)
            blocked_statuses.append({
                "status": t.to_status,
                "reasons": reasons
            })

            # 🔍 Debug (kannst du später rausnehmen)
            print(
                f"BLOCKED: {t.to_status} → {' | '.join(reasons)}"
            )

    return render(
        request,
        "configurator/partials/status_dropdown.html",
        {
            "request": obj,
            "allowed_statuses": allowed_statuses,
            "blocked_statuses": blocked_statuses,  # 🔥 optional fürs UI
            "stepper": stepper,
        }
    )
# ---------request_review ------------------

@login_required
def request_review(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    stepper = build_stepper(obj, request.user)

    levels = ConfigLevel.objects.all().order_by("order")

    rows = []

    for level in levels:

        cust = RequestConfigSelection.objects.filter(
            request=obj,
            level=level,
            source="customer"
        ).select_related("option").first()

        tech = RequestConfigSelection.objects.filter(
            request=obj,
            level=level,
            source="technician"
        ).select_related("option").first()

        final_option = get_effective_value(
            technician_value=tech.option if tech else None,
            customer_value=cust.option if cust else None,
            default=None
        )

        if cust and tech:
            status = "same" if cust.option_id == tech.option_id else "changed"
        elif tech:
            status = "added"
        elif cust:
            status = "customer_only"
        else:
            status = "empty"
        
        rows.append({
            "level": level,
            "customer": cust.option if cust else None,
            "technician": tech.option if tech else None,
            "final": final_option,
            "status": status
        })

    # -------------------------------------------------
    # 🔹 PARAMETER
    # -------------------------------------------------
    parameter_rows = get_parameter_values_for_request(obj)

    # -------------------------------------------------
    # 🔥 PRODUKTION
    # -------------------------------------------------
    production_rows = ProductionRow.objects.filter(
        request=obj
    ).prefetch_related(
        "values",
        "row_type__fields"
    ).order_by("order", "id")

    for row in production_rows:
        row.value_map = {
            v.field_id: v for v in row.values.all()
        }

    # -------------------------------------------------
    # 🔥 NEU: MESSAGES (FIX!)
    # -------------------------------------------------
    messages = obj.messages.select_related("user").order_by("created_at")
    logs = ChangeLog.objects.filter(request=obj)

    # Mapping vorbereiten
    level_map = {
        f"config_level_{lvl.id}": lvl.name
        for lvl in ConfigLevel.objects.all()
    }

    param_map = {
        f"param_{p.id}": p.name
        for p in ParameterDefinition.objects.all()
    }

    # Anzeige vorbereiten
    for log in logs:

        # 2. Parameter
        if log.field in param_map:
            log.display_field = param_map[log.field]
            continue

        # 3. Config-Level
        if log.field in level_map:
            log.display_field = level_map[log.field]
            continue

        # 4. Fallback
        log.display_field = log.field
    # -------------------------------------------------
    # 🔥 RENDER
    # -------------------------------------------------
    return render(
        request,
        "configurator/request_review.html",
        {
            "request_obj": obj,
            "rows": rows,
            "parameter_rows": parameter_rows,
            "can_edit": can_edit,
            "stepper": stepper,
            "permissions": permissions,
            "production_rows": production_rows,

            # 🔥 DAS IST DER WICHTIGE FIX
            "messages": messages,
            "logs": logs,
        }
    )

# ----------add message -------------------------
@login_required
def add_message(request, pk):
    print("ADD MESSAGE CALLED")
    obj = get_object_or_404(CustomerRequest, pk=pk)

    text = (request.POST.get("text") or "").strip()

    if text:
        msg = RequestMessage.objects.create(
            request=obj,
            user=request.user,
            text=text
        )

        # 🔥 NUR DIE NEUE MESSAGE RENDERN (HTMX)
        return render(request, "configurator/partials/message_item.html", {
            "msg": msg
        })

    return HttpResponse("")

def save_config_selections(request_obj, selected_by_level, source, user):

    for level_id, option_id in selected_by_level.items():

        existing = RequestConfigSelection.objects.filter(
            request=request_obj,
            level_id=level_id,
            source=source
        ).first()

        # -----------------------------------
        # DELETE
        # -----------------------------------
        if not option_id:
            if existing:
                old = existing.option_id
                existing.delete()

                from utils.changelog import log_change
                log_change(existing, user, f"config_level_{level_id}", old, None)
            continue

        # -----------------------------------
        # CREATE
        # -----------------------------------
        if not existing:
            obj = RequestConfigSelection.objects.create(
                request=request_obj,
                level_id=level_id,
                source=source,
                option_id=option_id
            )

            from utils.changelog import log_change
            log_change(obj, user, f"config_level_{level_id}", None, option_id)
            continue

        # -----------------------------------
        # UPDATE
        # -----------------------------------
        if existing.option_id != option_id:
            old = existing.option_id
            existing.option_id = option_id
            existing.save()

            from utils.changelog import log_change
            log_change(existing, user, f"config_level_{level_id}", old, option_id)
        
def get_effective_selected_options_and_parameters(selected_by_level):

    levels = ConfigLevel.objects.all().order_by("order")

    selected_ids = set()

    for level in levels:

        required_ids = list(selected_ids)

        if level.order == 1:
            allowed_ids = set(
                ConfigOption.objects.filter(
                    level=level,
                    active=True
                ).values_list("id", flat=True)
            )
        else:
            allowed_ids, selected_ids = get_allowed_options(required_ids, level)

        selected_id = selected_by_level.get(level.id)

        if selected_id and selected_id in allowed_ids:
            selected_ids.add(selected_id)

    selected_options = ConfigOption.objects.filter(id__in=selected_ids)
    parameters = get_visible_parameters(selected_options)

    return selected_options, parameters

@login_required
def delete_file(request, file_id):

    file = get_object_or_404(RequestFile, id=file_id)

    if file.uploaded_by != request.user:
        return HttpResponse(status=403)

    request_id = file.request.id
    file.delete()

    return redirect("request_review", pk=request_id)

# ---------------------------------------------------------
# SAVE WORKFLOW (LOCKED VERSION)
# ---------------------------------------------------------
@login_required
def save_workflow(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    # 🔒 HARD LOCK
    if not can_edit or (obj.status and obj.status.is_edit_locked):
        return HttpResponseForbidden("Keine Bearbeitungsrechte")

    for field in WorkflowField.objects.all():

        # 👉 nur Techniker darf grundsätzlich
        if not request.user.groups.filter(name="Techniker").exists():
            continue

        value = request.POST.get(f"wf_{field.id}")

        WorkflowValue.objects.update_or_create(
            request=obj,
            field=field,
            defaults={"value": value}
        )

    return redirect("request_review", pk=pk)

@login_required
def upload_file(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    file = request.FILES.get("file")
    description = request.POST.get("description", "")

    if file:
        RequestFile.objects.create(
            request=obj,
            file=file,
            description=description,
            uploaded_by=request.user
        )

    return redirect("request_review", pk=pk)

@login_required
def delete_file(request, file_id):

    file = get_object_or_404(RequestFile, id=file_id)

    if file.uploaded_by != request.user:
        return HttpResponse(status=403)

    request_id = file.request.id
    file.delete()

    return redirect("request_review", pk=request_id)



@login_required
def add_production_row(request, pk, type_code):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    # 🔐 Nur Techniker
    if not request.user.groups.filter(name="Techniker").exists():
        return HttpResponse(status=403)

    row_type = get_object_or_404(ProductionRowType, code=type_code)

    order = obj.production_rows.count() + 1

    row = ProductionRow.objects.create(
        request=obj,
        row_type=row_type,
        order=order
    )

    # ❗ NUR ROW RENDERN
    return render(request, "configurator/partials/production_row_table.html", {
        "row": row
    })
# ----------------------------------------
# ----------- SAVE PRODUCTION
# -----------------------------------------
# ---------------------------------------------------------
# SAVE PRODUCTION (LOCKED VERSION)
# ---------------------------------------------------------
@login_required
def save_production(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    # 🔒 HARD LOCK
    if not can_edit or (obj.status and obj.status.is_edit_locked):
        return HttpResponseForbidden("Keine Bearbeitungsrechte")

    from .models import ProductionRow, ProductionFieldDefinition, ProductionFieldValue

    # 🔥 NUR VALUES LÖSCHEN (NICHT ROWS!)
    ProductionFieldValue.objects.filter(row__request=obj).delete()

    for key, value in request.POST.items():

        if not key.startswith("prod_"):
            continue

        try:
            _, row_id, field_id = key.split("_")
            row_id = int(row_id)
            field_id = int(field_id)
        except:
            continue

        if value == "":
            continue

        row = ProductionRow.objects.filter(id=row_id, request=obj).first()
        field = ProductionFieldDefinition.objects.filter(id=field_id).first()

        if not row or not field:
            continue

        data = {
            "row": row,
            "field": field
        }

        if field.field_type == "number":
            try:
                data["value_number"] = to_decimal(value)
            except:
                continue

        elif field.field_type == "date":
            data["value_date"] = value

        else:
            data["value_text"] = value

        ProductionFieldValue.objects.create(**data)

    return redirect("request_review", pk=pk)