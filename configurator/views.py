from django.shortcuts import render, redirect, get_object_or_404
from django import forms
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden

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

def apply_derived_rules(selected_ids):
    """
    Ergänzt automatisch Optionen basierend auf DerivedOptionRule
    inkl. Debug Output
    """

    print("\n===== DERIVED RULES START =====")

    selected_ids = set(selected_ids)
    print("selected_ids BEFORE:", selected_ids)

    # 🔥 Lade alle benötigten Daten effizient
    rules = DerivedOptionRule.objects.prefetch_related(
        "required_options",
        "target_option__level"
    )

    # 👉 Mapping: option_id → level_id (einmalig laden!)
    option_levels = dict(
        ConfigOption.objects.filter(id__in=selected_ids)
        .values_list("id", "level_id")
    )

    for rule in rules:

        required_ids = set(rule.required_options.values_list("id", flat=True))

        print("\nRule:", rule)
        print("required_ids:", required_ids)

        # 👉 Regelprüfung
        if required_ids.issubset(selected_ids):

            print("✅ TRIGGERED")

            target = rule.target_option
            level_id = target.level_id

            print("→ set target:", target.id, "| level:", level_id)

            # 🔥 LEVEL-OVERRIDE
            selected_ids = {
                oid for oid in selected_ids
                if option_levels.get(oid) != level_id
            }

            # 👉 Ziel setzen
            selected_ids.add(target.id)

            # 👉 Mapping aktualisieren (wichtig für weitere Regeln!)
            option_levels[target.id] = level_id

            print("selected_ids AFTER APPLY:", selected_ids)

        else:
            print("❌ NOT TRIGGERED")

    print("FINAL selected_ids:", selected_ids)
    print("===== DERIVED RULES END =====\n")

    return selected_ids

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

    if not can_transition(req, request.user, new_status):
        return HttpResponseForbidden("Nicht erlaubt")

    req.status = new_status
    req.save()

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
            save_config_selections(obj, selected_by_level, "customer")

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
                        data["value_number"] = float(value.replace(",", "."))
                    except:
                        continue

                    if tol_plus:
                        try:
                            data["tol_plus"] = float(tol_plus.replace(",", "."))
                        except:
                            pass

                    if tol_minus:
                        try:
                            data["tol_minus"] = float(tol_minus.replace(",", "."))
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

    # 🔥 FIX: leere Werte rausfiltern
    if not request_id or not request_id.isdigit():
        request_id = None

    # -------------------------------------------------
    # 1. STATE: REQUEST (HTMX hat Vorrang!)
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
                # 👉 User hat aktiv geändert
                if value == "" or value is None:
                    selected_by_level[level_id] = None
                elif str(value).isdigit():
                    selected_by_level[level_id] = int(value)

            else:
                # 👉 bestehender Zustand
                if str(value).isdigit():
                    selected_by_level[level_id] = int(value)

        except:
            continue

    # -------------------------------------------------
    # 2. INITIAL LOAD → DB verwenden
    # -------------------------------------------------
    is_initial_load = not any(
        key.startswith("selected_option_") for key in request.GET.keys()
    )

    if is_initial_load and request_id and request_id.isdigit():

        selections = RequestConfigSelection.objects.filter(
            request_id=request_id
        ).select_related("option__level")

        selected_by_level = {}

        for sel in selections:
            lvl = sel.option.level_id

            # Technician überschreibt Customer
            if sel.source == "technician":
                selected_by_level[lvl] = sel.option_id
            elif lvl not in selected_by_level:
                selected_by_level[lvl] = sel.option_id

    # -------------------------------------------------
    # 3. LEVELS (CHAIN) – NEU STRUKTURIERT
    # -------------------------------------------------

    levels = ConfigLevel.objects.all().order_by("order")

    # -------------------------------------------------
    # 3.1 USER STATE → selected_ids aufbauen
    # -------------------------------------------------
    selected_ids = set()

    for level in levels:
        selected_id = selected_by_level.get(level.id)
        if selected_id:
            selected_ids.add(selected_id)

    # -------------------------------------------------
    # 3.2 DERIVED RULES 🔥 (JETZT RICHTIG PLATZIERT)
    # -------------------------------------------------
    selected_ids = apply_derived_rules(selected_ids)

    # 👉 UI STATE SYNC
    for opt in ConfigOption.objects.filter(id__in=selected_ids):
        selected_by_level[opt.level_id] = opt.id


    # -------------------------------------------------
    # 3.3 CONFIG CHAIN AUFBAUEN (MIT FINAL STATE)
    # -------------------------------------------------
    config_chain = []

    for level in levels:

        required_ids = list(selected_ids)

        # -------------------------------------------------
        # ALLOWED OPTIONS
        # -------------------------------------------------
        if level.order == 1:
            options = ConfigOption.objects.filter(level=level, active=True)
        else:
            allowed_ids, _ = get_allowed_options(required_ids, level)
            options = ConfigOption.objects.filter(id__in=allowed_ids)

        selected_id = selected_by_level.get(level.id)

        print(f"\nLEVEL {level.id}")
        print("selected_id:", selected_id)
        print("selected_ids:", selected_ids)

        # -------------------------------------------------
        # UI STATE
        # -------------------------------------------------
        selected_option = None

        if selected_id:
            selected_option = next(
                (opt for opt in options if opt.id == selected_id),
                None
            )

            # 👉 falls nicht erlaubt → trotzdem anzeigen
            if selected_option is None:
                selected_option = ConfigOption.objects.filter(id=selected_id).first()

        config_chain.append({
            "level": level,
            "options": options,
            "selected": selected_option
        })


    # -------------------------------------------------
    # 4. PARAMETER
    # -------------------------------------------------
    selected_options = ConfigOption.objects.filter(id__in=selected_ids)
    parameters = get_visible_parameters(selected_options)

    param_state = {}

    # -------------------------------------------------
    # 4.1 HTMX STATE
    # -------------------------------------------------
    for param in parameters:
        pid = param.id

        if param.field_type == "multiselect":
            values = request.GET.getlist(f"param_{pid}")
            values = [v for v in values if str(v).isdigit()]
        else:
            values = request.GET.get(f"param_{pid}", "")

        param_state[pid] = {
            "value": values,
            "tol_plus": request.GET.get(f"param_tol_plus_{pid}", ""),
            "tol_minus": request.GET.get(f"param_tol_minus_{pid}", ""),
        }

    # -------------------------------------------------
    # 4.2 DB FALLBACK
    # -------------------------------------------------
    if request_id and request_id.isdigit():

        params = RequestParameter.objects.filter(request_id=request_id)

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
            if current_value not in [None, "", []]:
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
    # 🔥 CLEANUP: Parameter löschen wenn Level nicht aktiv
    # -------------------------------------------------
    active_level_ids = {opt.level_id for opt in selected_options}

    RequestParameter.objects.filter(
        request_id=request_id
    ).exclude(
        parameter__level_id__in=active_level_ids
    ).delete()




    # -------------------------------------------------
    # 5. CLEAN STATE
    # -------------------------------------------------
    visible_ids = {p.id for p in parameters}

    param_state = {
        pid: data
        for pid, data in param_state.items()
        if pid in visible_ids
    }

    # -------------------------------------------------
    # 6. RENDER
    # -------------------------------------------------
    return render(
        request,
        "configurator/partials/config_chain.html",
        {
            "config_chain": config_chain,
            "parameters": parameters,
            "param_state": param_state,
            "all_levels": levels,
        }
    )
# ---------------------------------------------------------
# UPDATE
# ---------------------------------------------------------
@login_required
def request_update(request, pk):
    print("POST KEYS:", list(request.POST.keys()))
    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    stepper = build_stepper(obj, request.user)
    print("STEPPER:", stepper)
    selected_ids = get_effective_selected_ids(obj)

    if request.method == "POST":
        print("---- POST DEBUG ----")
        for k, v in request.POST.items():
            print(k, "=", v)
        print("--------------------")
        if not can_edit:
            return redirect("request_review", pk=obj.pk)

        form = CustomerRequestForm(request.POST, instance=obj)
        selected_by_level = get_selected_by_level(request.POST)

        if form.is_valid():

            form.save()

            # -------------------------------------------------
            # CONFIG SELECTIONS SPEICHERN
            # -------------------------------------------------
            save_config_selections(obj, selected_by_level, "customer")

            # -------------------------------------------------
            # PARAMETER BASIS AUS DB (STABIL)
            # -------------------------------------------------
            selected_ids = get_effective_selected_ids(obj)
            selected_options = ConfigOption.objects.filter(id__in=selected_ids)
            parameters = get_visible_parameters(selected_options)

            # -------------------------------------------------
            # ALTE PARAMETER LÖSCHEN
            # -------------------------------------------------
            RequestParameter.objects.filter(
                request=obj,
                source="customer"
            ).delete()

            # -------------------------------------------------
            # NEUE PARAMETER SPEICHERN
            # -------------------------------------------------
            for param in parameters:

                pid = param.id

                # MULTISELECT
                if param.field_type == "multiselect":

                    values = request.POST.getlist(f"param_{pid}")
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
                value = (request.POST.get(f"param_{pid}") or "").strip()
                tol_plus = (request.POST.get(f"param_tol_plus_{pid}") or "").strip()
                tol_minus = (request.POST.get(f"param_tol_minus_{pid}") or "").strip()

                if not value and not tol_plus and not tol_minus:
                    continue

                data = {
                    "request": obj,
                    "parameter": param,
                    "source": "customer"
                }

                if param.field_type == "number":
                    try:
                        data["value_number"] = float(value.replace(",", "."))
                    except:
                        continue

                    if tol_plus:
                        try:
                            data["tol_plus"] = float(tol_plus.replace(",", "."))
                        except:
                            pass

                    if tol_minus:
                        try:
                            data["tol_minus"] = float(tol_minus.replace(",", "."))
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
        }
    )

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

# -----------------------------
# request_technican_update
# -----------------------------
@login_required
def request_technician_update(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    if not can_edit:
        return redirect("request_review", pk=obj.pk)

    stepper = build_stepper(obj, request.user)
    print("STEPPER:", stepper)
    selected_ids = get_effective_selected_ids(obj)

    if request.method == "POST":
        print("\n==== DEBUG START ====")

        print("POST selected_by_level:", get_selected_by_level(request.POST))

        db_before = list(RequestConfigSelection.objects.filter(request=obj).values_list("level_id", "option_id", "source"))
        print("DB BEFORE:", db_before)

        save_config_selections(obj, get_selected_by_level(request.POST), "technician")

        db_after = list(RequestConfigSelection.objects.filter(request=obj).values_list("level_id", "option_id", "source"))
        print("DB AFTER:", db_after)

        print("==== DEBUG END ====\n")

        selected_by_level = get_selected_by_level(request.POST)

        save_config_selections(obj, selected_by_level, "technician")

        selected_options, parameters = get_effective_selected_options_and_parameters(selected_by_level)

        RequestParameter.objects.filter(
            request=obj,
            source="technician"
        ).delete()

        valid_param_ids = {p.id for p in parameters}

        for key in request.POST.keys():

            if not key.startswith("param_"):
                continue

            try:
                pid = int(key.split("_")[-1])
            except:
                continue

            if pid not in valid_param_ids:
                continue

            param = next((p for p in parameters if p.id == pid), None)
            if not param:
                continue

            if param.field_type == "multiselect":

                values = request.POST.getlist(f"param_{param.id}")
                values = [int(v) for v in values if str(v).isdigit()]

                if not values:
                    continue

                rp = RequestParameter.objects.create(
                    request=obj,
                    parameter=param,
                    source="technician"
                )
                rp.options.set(values)
                continue

            value = (request.POST.get(f"param_{param.id}") or "").strip()
            tol_plus = (request.POST.get(f"param_tol_plus_{param.id}") or "").strip()
            tol_minus = (request.POST.get(f"param_tol_minus_{param.id}") or "").strip()

            if not value and not tol_plus and not tol_minus:
                continue

            data = {
                "request": obj,
                "parameter": param,
                "source": "technician"
            }

            if param.field_type == "number":

                if value:
                    try:
                        data["value_number"] = float(value.replace(",", "."))
                    except:
                        continue

                if tol_plus:
                    try:
                        data["tol_plus"] = float(tol_plus.replace(",", "."))
                    except:
                        pass

                if tol_minus:
                    try:
                        data["tol_minus"] = float(tol_minus.replace(",", "."))
                    except:
                        pass

            elif param.field_type == "text":
                data["value_text"] = value

            elif param.field_type == "select":
                if value:
                    data["option_id"] = value

            RequestParameter.objects.create(**data)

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
        }
    )


@login_required
def request_status_dropdown(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    transitions = RequestStatusTransition.objects.filter(
        from_status=obj.status
    ).select_related("to_status")

    allowed_statuses = [obj.status]

    for t in transitions:
        if can_transition(obj, request.user, t.to_status):
            allowed_statuses.append(t.to_status)

    return render(request, "configurator/partials/status_dropdown.html", {
        "request": obj,
        "allowed_statuses": allowed_statuses,
        "stepper": stepper,
    })

@login_required
def request_review(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    permissions = get_permissions(obj, request.user)
    can_edit = permissions["can_edit"]

    stepper = build_stepper(obj, request.user)
    print("STEPPER:", stepper)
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

    # 🔹 bestehend
    parameter_rows = get_parameter_values_for_request(obj)

    # 🔥 NEU: Produktionsdaten laden
    production_rows = ProductionRow.objects.filter(
        request=obj
    ).prefetch_related(
        "values",
        "row_type__fields"
    ).order_by("order", "id")

    # 🔥 WERTE VORBEREITEN (KEY = field_id)
    for row in production_rows:
        row.value_map = {
            v.field_id: v for v in row.values.all()
        }
    # 🔥 RENDER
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

            # 🔥 NEU
            "production_rows": production_rows,
        }
    )


def save_config_selections(request_obj, selected_by_level, source):

    for level_id, option_id in selected_by_level.items():

        # 🔥 KOMPLETT LÖSCHEN (customer + technician!)
        if option_id is None:
            RequestConfigSelection.objects.filter(
                request=request_obj,
                level_id=level_id
            ).delete()
            continue

        # 🔥 NEU SETZEN
        RequestConfigSelection.objects.update_or_create(
            request=request_obj,
            level_id=level_id,
            source=source,
            defaults={"option_id": option_id}
        )

        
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

@login_required
def save_workflow(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    for field in WorkflowField.objects.all():

        # 👉 NUR TECHNIKER DARF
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

@login_required
def save_production(request, pk):

    obj = get_object_or_404(CustomerRequest, pk=pk)

    if not request.user.groups.filter(name="Techniker").exists():
        return HttpResponse(status=403)

    print("POST DATA:", request.POST)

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

        # 👉 WICHTIG: Row MUSS existieren
        row = ProductionRow.objects.filter(id=row_id, request=obj).first()
        field = ProductionFieldDefinition.objects.filter(id=field_id).first()

        if not row or not field:
            print("SKIP:", row_id, field_id)
            continue

        data = {
            "row": row,
            "field": field
        }

        if field.field_type == "number":
            try:
                data["value_number"] = float(value.replace(",", "."))
            except:
                continue

        elif field.field_type == "date":
            data["value_date"] = value

        else:
            data["value_text"] = value

        ProductionFieldValue.objects.create(**data)

    return redirect("request_review", pk=pk)