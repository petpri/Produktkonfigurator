from django import template

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """
    Gibt ein Element aus einem Dictionary zurück.
    Wird im Template für Parameterwerte verwendet.
    """

    if not dictionary:
        return None

    return dictionary.get(key)