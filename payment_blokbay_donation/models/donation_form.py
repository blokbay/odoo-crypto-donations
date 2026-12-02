# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
"""Checks of the public donation form (no Odoo import: tested on its own).

Nothing sent by the browser is trusted: the campaign (currency, suggested amounts, minimum, maximum, purposes) is read on the server,
the amount is parsed strictly with the decimals of the currency and must be one of the suggested amounts or, when custom amounts are
allowed, between the minimum and the maximum; the purpose must be one of those of the campaign.
"""
import re

DECIMALS = {'USD': 2, 'EUR': 2, 'GBP': 2, 'CHF': 2, 'JPY': 0, 'CAD': 2, 'AUD': 2, 'SGD': 2, 'HKD': 2, 'AED': 2}
EMAIL_RE = re.compile(r'^[^@\s<>"\'(),;:]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$')
CTRL_RE = re.compile(r'[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]')


def parse_minor(value, decimals):
    """ "25", "25.5", "25,50" -> minor units (2550 with 2 decimals); None when not valid (signs, letters, too many decimals). """
    s = str(value if value is not None else '').strip().replace(' ', '')
    if ',' in s and '.' not in s:
        s = s.replace(',', '.')
    m = re.match(r'^(\d{1,9})(?:\.(\d+))?$', s)
    if not m or (m.group(2) is not None and len(m.group(2)) > decimals) or (decimals == 0 and m.group(2) is not None):
        return None
    return int(m.group(1)) * 10 ** decimals + int((m.group(2) or '').ljust(decimals, '0') or 0)


def suggested_list(text, decimals):
    out = []
    for item in re.split(r'[\s,;|]+', str(text or '')):  # decimals with a dot: "5, 12.50, 25"
        v = parse_minor(item, decimals) if item.strip() else None
        if v and v not in out:
            out.append(v)
    return sorted(out)[:8]


def purposes_list(text):
    out = []
    for line in str(text or '').splitlines():
        line = clean(line, 80)
        if line and line not in out:
            out.append(line)
    return out[:20]


def clean(value, size):
    s = value if isinstance(value, str) else ''
    s = re.sub(r'<[^>]*>', '', s)
    s = CTRL_RE.sub('', s).replace('\r', ' ').replace('\n', ' ').strip()
    return s[:size]


def validate(campaign, form):
    """ campaign: {currency, suggested (minor list), min, max (minor), allow_custom, purposes (list)}; form: posted fields.
    Returns (values, errors); errors is a list of field names. """
    errors = []
    decimals = DECIMALS.get(campaign['currency'], 2)
    choice = str(form.get('amount_choice') or '').strip()
    amount = None
    if choice and choice != 'custom':
        amount = parse_minor(choice, decimals)
        if amount not in campaign['suggested']:
            amount = None
    elif campaign['allow_custom']:
        amount = parse_minor(form.get('amount_custom'), decimals)
        if amount is not None and not campaign['min'] <= amount <= campaign['max']:
            amount = None
    if amount is None or amount <= 0:
        errors.append('amount')
    purpose = clean(form.get('purpose'), 80)
    if campaign['purposes']:
        if purpose not in campaign['purposes']:
            errors.append('purpose')
    else:
        purpose = ''
    name = clean(form.get('name'), 80)
    if len(name) < 2:
        errors.append('name')
    email = clean(form.get('email'), 120).lower()
    if not EMAIL_RE.match(email):
        errors.append('email')
    message = clean(form.get('message'), 500)
    if re.search(r'https?://|www\.', message, re.I):
        errors.append('message')
    if str(form.get('website') or '').strip():  # hidden field: filled only by bots
        errors.append('bot')
    return {'amount_minor': amount, 'decimals': decimals, 'purpose': purpose, 'name': name, 'email': email, 'message': message,
            'anonymous': bool(form.get('anonymous'))}, errors
