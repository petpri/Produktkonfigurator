from ..models import RequestStatus, RequestStatusTransition
from .workflow_permissions_alt import can_transition


def can_customer_edit(request_obj, user):

    if not user.groups.filter(name="Kunden").exists():
        return False

    if not request_obj.status:
        return False

    name = request_obj.status.name.lower()

    return "neu" in name


def can_technician_edit(request_obj, user):

    print("USER GROUPS:", list(user.groups.all()))
    print("STATUS:", request_obj.status)

    if not user.groups.filter(name="Techniker").exists():
        return False

    if not request_obj.status:
        return False

    name = request_obj.status.name.lower()

    return (
        "technisch" in name
        or "vorschlag" in name
    )

def build_stepper(request_obj, user):
    statuses = RequestStatus.objects.all().order_by("order")

    stepper = []

    for status in statuses:

        # STATE bestimmen
        if status.id == request_obj.status_id:
            state = "current"
        elif status.order < request_obj.status.order:
            state = "done"
        else:
            state = "upcoming"

        # CLICKABLE prüfen (nur wenn Transition erlaubt!)
        clickable = can_transition(request_obj, user, status)

        stepper.append({
            "id": status.id,
            "name": status.name,
            "color": status.color,
            "state": state,
            "clickable": clickable
        })

    return stepper

def can_transition(request, user, to_status):
    """
    Prüft, ob ein Benutzer den Status wechseln darf
    """

    if not request.status:
        return False

    transition = RequestStatusTransition.objects.filter(
        from_status=request.status,
        to_status=to_status
    ).first()

    if not transition:
        return False

    if request.status and request.status.is_edit_locked:
        return False

    # 🔐 Rollen prüfen
    if transition.allowed_roles.exists():
        if not user.groups.filter(id__in=transition.allowed_roles.all()).exists():
            return False

    # 📋 Pflichtparameter prüfen
    if transition.require_all_parameters:
        if not request.has_all_required_parameters():
            return False

    return True



def get_available_transitions(request, user):
    """
    Gibt alle erlaubten Ziel-Status zurück
    """

    if not request.status:
        return []

    transitions = RequestStatusTransition.objects.filter(
        from_status=request.status
    )

    allowed = []

    for t in transitions:
        if can_transition(request, user, t.to_status):
            allowed.append(t.to_status)

    return allowed