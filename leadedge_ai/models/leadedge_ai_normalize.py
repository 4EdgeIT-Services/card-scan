"""Pure helpers that clean up what the AI read from a card.

No database access here, so the rules are easy to unit-test.
"""
import json
import re

# Personal mailbox domains: these say nothing about the company's website.
FREE_MAIL_DOMAINS = frozenset({
    'gmail.com', 'googlemail.com', 'yahoo.com', 'yahoo.in', 'yahoo.co.in',
    'hotmail.com', 'outlook.com', 'live.com', 'msn.com', 'rediffmail.com',
    'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com',
    'ymail.com', 'zoho.com', 'gmx.com', 'mail.com',
})

# Lower-case name particles that stay lower-case inside a name.
NAME_PARTICLES = frozenset({
    'al', 'bin', 'binti', 'da', 'das', 'de', 'del', 'della', 'der', 'di', 'do', 'dos',
    'du', 'el', 'la', 'le', 'van', 'von', 'y', 'zu',
})

CARD_TEXT_FIELDS = (
    'name', 'designation', 'company', 'website', 'address', 'tagline',
    'country', 'state', 'city',
)

RESEARCH_KEYS = (
    'linkedin', 'tenure', 'about', 'industry', 'founded',
    'employees', 'revenue', 'subsidiaries', 'management', 'products',
)

CONFIDENCE_LEVELS = ('high', 'medium', 'low', 'not_found')

LINKEDIN_URL_RE = re.compile(r'^https?://([\w-]+\.)?linkedin\.com/', re.IGNORECASE)
EMAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')

# Job titles that are senior management but not executive ownership.
FUNCTIONAL_DIRECTOR_RE = re.compile(
    r'^(technical|sales|operations|engineering|finance|marketing|production|'
    r'commercial|hr|human resources|it|quality|purchase|procurement|business development)'
    r' director$',
    re.IGNORECASE,
)


def text(value):
    """Return a stripped string, or '' for anything that is not a string."""
    return value.strip() if isinstance(value, str) else ''


def parse_json_object(raw):
    """Extract the first {...} object from model output (tolerates code fences)."""
    cleaned = re.sub(r'```(?:json)?', '', raw or '', flags=re.IGNORECASE)
    start, end = cleaned.find('{'), cleaned.rfind('}')
    if start < 0 or end <= start:
        raise ValueError('The AI response did not contain a JSON object')
    value = json.loads(cleaned[start:end + 1])
    if not isinstance(value, dict):
        raise ValueError('The AI response was not a JSON object')
    return value


def split_values(values, lower=False):
    """Turn a list or comma-separated string into a de-duplicated list."""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return []
    result, seen = [], set()
    for item in values:
        for part in text(item).split(','):
            part = part.strip()
            if lower:
                part = part.lower()
            key = part.lower()
            if part and key not in seen:
                seen.add(key)
                result.append(part)
    return result


def _is_single_case(word):
    """True when the word is all upper-case or all lower-case ('ß' has no capital)."""
    letters = word.replace('ß', '')
    return word.islower() or letters.isupper() or not any(c.isalpha() for c in letters)


def _capitalize_word(word):
    """'o'neil' -> "O'Neil", 'JEAN-LUC' -> 'Jean-Luc', 'ÉMILE' -> 'Émile'."""
    return re.sub(r"(^|[^\w])(\w)", lambda m: m.group(1) + m.group(2).upper(), word.lower())


def title_case_name(name):
    """Fix the capitalisation of names printed or read in a single case.

    'JOHN o'neil' -> "John O'Neil". A word that already mixes cases is kept as
    printed ('McDonald', 'DeVries'), and lower-case particles after the first
    word stay lower-case ('Ludwig van Beethoven').
    """
    words = text(name).split()
    result = []
    for index, word in enumerate(words):
        if not _is_single_case(word) or (index and word.islower() and word in NAME_PARTICLES):
            result.append(word)
        else:
            result.append(_capitalize_word(word))
    return ' '.join(result)


def _same_text(a, b):
    return ' '.join(a.split()).casefold() == ' '.join(b.split()).casefold()


def normalize_website(website):
    website = re.sub(r'\s+', '', text(website))
    if website and not re.match(r'^https?://', website, re.IGNORECASE):
        website = 'https://' + website
    return website


def website_from_emails(emails):
    """Guess the company website from the first business email domain."""
    for email in emails:
        domain = email.rpartition('@')[2].lower()
        if domain and domain not in FREE_MAIL_DOMAINS:
            return 'https://www.' + re.sub(r'^www\.', '', domain)
    return ''


def normalize_card(raw):
    """Clean the AI's card JSON. Returns (fields, website_source).

    Raises ValueError when nothing usable was read.
    """
    if not isinstance(raw, dict):
        raise ValueError('No card details were extracted')
    fields = {key: text(raw.get(key)) for key in CARD_TEXT_FIELDS}
    if fields['name'] and _same_text(fields['name'], fields['company']):
        # Only an organisation is printed: there is no person to create.
        fields['name'] = ''
    fields['name'] = title_case_name(fields['name'])
    fields['phones'] = split_values(raw.get('phones'))
    fields['emails'] = [e for e in split_values(raw.get('emails'), lower=True) if EMAIL_RE.match(e)]
    fields['location_inferred'] = raw.get('location_inferred') is True

    if not any(v for k, v in fields.items() if k != 'location_inferred'):
        raise ValueError('No card details were extracted')

    website_source = ''
    if fields['website']:
        fields['website'] = normalize_website(fields['website'])
        website_source = 'card'
    else:
        fields['website'] = website_from_emails(fields['emails'])
        website_source = 'email_domain' if fields['website'] else ''
    # Only an explicit false counts, so a model that leaves the key out does not trigger a warning.
    fields['is_business_card'] = raw.get('is_business_card') is not False
    return fields, website_source


def normalize_research(raw):
    """Clean the AI's research JSON into {key: {value, confidence, note}}."""
    raw = raw if isinstance(raw, dict) else {}
    research = {}
    for key in RESEARCH_KEYS:
        item = raw.get(key) if isinstance(raw.get(key), dict) else {}
        value = item.get('value')
        if isinstance(value, list):
            value = '; '.join(text(v) for v in value if text(v))
        else:
            value = text(value if isinstance(value, str) else ('' if value is None else str(value)))
        if key == 'linkedin' and value and not LINKEDIN_URL_RE.match(value):
            value = ''
        confidence = text(item.get('confidence')).lower().replace(' ', '_')
        if confidence not in CONFIDENCE_LEVELS:
            confidence = 'low' if value else 'not_found'
        if not value:
            confidence = 'not_found'
        research[key] = {'value': value, 'confidence': confidence, 'note': text(item.get('note'))}
    return research


def is_functional_director(designation):
    return bool(FUNCTIONAL_DIRECTOR_RE.match(text(designation)))
