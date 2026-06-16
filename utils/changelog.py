def format_value(value, field, instance=None):

    from configurator.models import ConfigOption

    if value in [None, "", "?"]:
        return ""

    # 🔥 CONFIG LEVEL (bleibt gleich)
    if field.startswith("config_level_"):

        if not str(value).isdigit():
            return str(value)

        try:
            option = ConfigOption.objects.get(id=int(value))
            return option.name
        except:
            return str(value)

    # 🔥 PARAMETER SELECT / MULTISELECT (NEU!)
    if field.startswith("param_") and instance:

        param = instance.parameter

        # MULTISELECT
        if isinstance(value, list):
            names = []
            for v in value:
                try:
                    opt = param.options.get(id=int(v))
                    names.append(opt.name)
                except:
                    names.append(str(v))
            return ", ".join(names)

        # SELECT
        if str(value).isdigit():
            try:
                opt = param.options.get(id=int(value))
                return opt.name
            except:
                return str(value)

    return str(value)

FIELD_LABELS = {
    "status": "Status",
}

def log_change(instance, user, field, old, new):
    from configurator.models import ChangeLog

    if str(old) == str(new):
        return

    # 🔥 FIX 1: request bestimmen
    if hasattr(instance, "request"):
        request_obj = instance.request
    else:
        request_obj = instance

    # 🔥 FIX 2: object_id absichern
    object_id = getattr(instance, "id", None)

    # 👉 FALLBACK (z. B. nach delete)
    if object_id is None:
        object_id = 0  # oder -1 (egal, Hauptsache NICHT NULL)

    # 🔹 Werte formatieren
    old_formatted = format_value(old, field, instance)
    new_formatted = format_value(new, field, instance)

    ChangeLog.objects.create(
        request=request_obj,
        user=user,
        model=instance.__class__.__name__,
        object_id=object_id,
        field=FIELD_LABELS.get(field, field),
        old_value=old_formatted,
        new_value=new_formatted,
    )