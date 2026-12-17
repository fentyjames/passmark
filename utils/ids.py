"""Parse client-supplied identifiers before they reach the ORM."""
import uuid


def parse_uuid(value):
    """Canonical UUID string for ``value``, or ``None`` when it is not a UUID.

    Use before ``.filter(pk=...)`` / ``get_object_or_404`` with a value taken from
    a request body or query string: a malformed id should read as "not found",
    not raise a ``ValidationError`` from the UUIDField.
    """
    if value is None or isinstance(value, (dict, list, bool)):
        return None
    try:
        return str(uuid.UUID(str(value).strip()))
    except (TypeError, ValueError, AttributeError):
        return None
