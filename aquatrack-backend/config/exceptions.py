"""DRF exception handler that includes a top-level detail message on validation errors."""
from rest_framework.views import exception_handler


def _flatten_messages(value):
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        items = []
        for entry in value:
            items.extend(_flatten_messages(entry))
        return items
    if isinstance(value, dict):
        items = []
        for field, nested in value.items():
            nested_items = _flatten_messages(nested)
            if not nested_items:
                continue
            if field in ("non_field_errors", "detail"):
                items.extend(nested_items)
            else:
                label = field.replace("_", " ").capitalize()
                items.append(f"{label}: {' '.join(nested_items)}")
        return items
    return []


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None
    if isinstance(response.data, dict) and "detail" not in response.data:
        messages = _flatten_messages(response.data)
        if messages:
            response.data = {**response.data, "detail": " ".join(messages)}
    elif isinstance(response.data, list):
        messages = _flatten_messages(response.data)
        if messages:
            response.data = {"non_field_errors": response.data, "detail": " ".join(messages)}
    return response
