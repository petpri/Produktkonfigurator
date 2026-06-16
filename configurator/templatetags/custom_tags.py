from django import template

register = template.Library()

@register.filter
def get_item(dictionary, key):
    if dictionary:
        return dictionary.get(key)
    return None

@register.filter
def endswith(value, arg):
    if value:
        return str(value).lower().endswith(arg)
    return False

