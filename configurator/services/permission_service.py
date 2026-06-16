def get_permissions(obj, user):

    permissions = {
        "can_edit": False,
        "can_transition": False,
    }

    if not obj.status:
        return permissions

    # 🔒 GLOBAL LOCK
    if obj.status.is_edit_locked:
        return permissions

    # -------------------------
    # EDIT RECHTE (ADMIN STEUERT!)
    # -------------------------
    user_groups = user.groups.all()

    perms = obj.status.permissions.filter(
        group__in=user_groups,
        can_edit=True
    )

    if perms.exists():
        permissions["can_edit"] = True

    # -------------------------
    # TRANSITIONS (wie gehabt)
    # -------------------------
    from .workflow_service import get_available_transitions

    if get_available_transitions(obj, user):
        permissions["can_transition"] = True

    return permissions