# app/services/workflow_permissions.py
from ..models import RequestStatusTransition
def can_edit_request(request_obj, user):
    status = request_obj.status.code

    # Rollenlogik (anpassen an dein System!)
    if status == "draft":
        return user.is_customer

    if status == "submitted":
        return user.is_technician

    if status == "in_production":
        return user.is_production

    if status == "approved":
        return False

    return False


def can_edit_field(request_obj, user, field_name):
    status = request_obj.status.code

    # Beispiel: Techniker darf nur bestimmte Felder ändern
    if status == "submitted" and user.is_technician:
        return field_name in [
            "technician_note",
            "internal_comment",
        ]

    return can_edit_request(request_obj, user)


def can_transition(obj, user, target):

    if not obj.status:
        return True

    try:
        transition = RequestStatusTransition.objects.get(
            from_status=obj.status,
            to_status=target
        )
    except RequestStatusTransition.DoesNotExist:
        return False

    # -----------------------------
    # 1. Gruppen prüfen
    # -----------------------------
    if transition.allowed_roles.exists():
        if not user.groups.filter(id__in=transition.allowed_roles.all()).exists():
            return False

    # -----------------------------
    # 2. Pflichtparameter prüfen
    # -----------------------------
    if transition.require_all_parameters:
        if not obj.has_all_required_parameters():
            return False

    return True


def is_request_locked(obj, user):

    if not obj.status:
        return True

    status = obj.status

    user_groups = set(
        user.groups.values_list("name", flat=True)
    )

    # Gruppen erlaubt?
    allowed = set(
        status.allowed_roles.values_list("name", flat=True)
    )

    # 👉 wenn user NICHT in allowed → LOCKED
    if not user_groups.intersection(allowed):
        return True

    return False