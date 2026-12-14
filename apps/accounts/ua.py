"""Browser / OS / device-type labels from a User-Agent string.

Reported, not verified: a client can send any User-Agent. Small on purpose
(no dependency); anything unrecognised is "Other" / "unknown".
"""
import re

# Order matters: Edge, Opera and Samsung Internet also say "Chrome".
_BROWSERS = [(name, re.compile(p)) for name, p in (
    ('Edge', r'Edg(?:e|A|iOS)?/'),
    ('Opera', r'OPR/|Opera'),
    ('Samsung Internet', r'SamsungBrowser/'),
    ('Firefox', r'Firefox/|FxiOS/'),
    ('Chrome', r'Chrome/|CriOS/'),
    ('Safari', r'Version/[\d.]+.*Safari/'),
)]
# Order matters: iPhone UAs say "like Mac OS X", Android UAs say "Linux".
_OSES = [(name, re.compile(p)) for name, p in (
    ('iPadOS', r'iPad'),
    ('iOS', r'iPhone|iPod'),
    ('Android', r'Android'),
    ('ChromeOS', r'CrOS'),
    ('Windows', r'Windows'),
    ('macOS', r'Macintosh|Mac OS X'),
    ('Linux', r'Linux'),
)]
_DESKTOP = {'Windows', 'macOS', 'Linux', 'ChromeOS'}


def _first(table, text):
    return next((name for name, rx in table if rx.search(text)), 'Other')


def parse(user_agent):
    text = user_agent or ''
    browser = _first(_BROWSERS, text)
    os_name = _first(_OSES, text)
    if os_name == 'iPadOS' or 'Tablet' in text or (os_name == 'Android' and 'Mobile' not in text):
        device_type = 'tablet'
    elif os_name == 'iOS' or 'Mobi' in text:
        device_type = 'mobile'
    elif os_name in _DESKTOP:
        device_type = 'desktop'
    else:
        device_type = 'unknown'
    return {'browser': browser, 'os': os_name, 'device_type': device_type}
