from .models import ParameterDefinition, ParameterOption, ConfigOption
from .services.configurator_engine import get_visible_parameters


def get_parameter_options(selected_options):

    selected_ids = set(
        selected_options.values_list("id", flat=True)
    )

    parameters = get_visible_parameters(selected_options)

    parameter_options = {}

    for parameter in parameters:

        options = ParameterOption.objects.filter(parameter=parameter).prefetch_related(
            "required_config_options"
        )

        allowed = []

        for option in options:

            required_ids = set(
                option.required_config_options.values_list("id", flat=True)
            )

            # Option ohne Regel → immer erlaubt
            if not required_ids:
                allowed.append(option)
                continue

            # Regel erfüllt
            if required_ids.intersection(selected_ids):
                allowed.append(option)

        parameter_options[parameter.id] = allowed

    return parameter_options