"""Unambiguous code alphabet (no O/0/I/1/L) for PassMark Online access & subscription codes."""

JOIN_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'


def normalise_code(raw) -> str:
    if not isinstance(raw, str):
        return ''
    return ''.join(raw.split()).upper()
