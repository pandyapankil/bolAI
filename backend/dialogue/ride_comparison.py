"""Read-only questions about the current quote list. No booking or dispatch here."""
from __future__ import annotations

import re
from . import nlu
from .fixtures_loader import RideOption


def _say(lang: str, hi: str, ta: str, mr: str) -> str:
    return {'ta': ta, 'mr': mr}.get(lang, hi)


def _words(text: str) -> str:
    return ' '.join(nlu._tokenise_list(text))


def wants_providers(text: str) -> bool:
    words = _words(text).removeprefix('can you ').removeprefix('please ').removesuffix(' please')
    return words in {
        'compare', 'compare fare', 'compare fares', 'compare fairs', 'compare rides', 'compare prices', 'compare providers',
        'compare the fares', 'compare the prices', 'compare ride prices', 'show all prices', 'show me all fares',
        'compare all prices', 'compare all fares', 'compare all rides', 'compare costs', 'show all fares', 'compare options',
        'compare karo', 'price compare karo', 'fare compare karo', 'fares compare karo', 'sabke rate batao',
        'किराए की तुलना करो', 'किराये की तुलना करो', 'कम्पेयर फेयर्स', 'कंपेयर करो', 'कंपेयर फेयर', 'कंपेयर फेयर्स',
        'கட்டணங்களை ஒப்பிடு', 'भाडे तुलना करा',
    }


def label(q: RideOption, lang: str) -> str:
    vehicle = {'auto': _say(lang, 'Auto', 'ஆட்டோ', 'रिक्षा'),
               'car': _say(lang, 'Car', 'கார்', 'गाडी')}[q.type]
    return f'{q.provider} {vehicle}'.strip()


def menu(quotes: list[RideOption], lang: str, subset: list[RideOption] | None = None) -> str:
    unit = _say(lang, 'minutes', 'நிமிடம்', 'मिनिटे')
    # A filtered answer must retain the same numbers as the dashboard and keypad.
    return '\n'.join(f'{i}. {label(q, lang)} — ₹{q.fare}, {q.eta_minutes} {unit}.'
                     for i, q in enumerate(quotes, 1) if subset is None or q in subset)


def provider_menu(quotes: list[RideOption], lang: str) -> str:
    title = _say(lang, 'Demo fares:', 'மாதிரிக் கட்டணங்கள்:', 'नमुना भाडे:')
    if len(quotes) < 3:
        title = _say(lang, 'Kuch demo rates nahi mile.', 'சில கட்டணங்கள் கிடைக்கவில்லை.', 'काही दर मिळाले नाहीत.')
    choose = _say(lang, 'Kaunsa option chahiye?', 'எந்த எண் வேண்டும்?', 'कोणता पर्याय हवा?')
    return f'{title}\n{menu(quotes, lang)}\n{choose}'


def unavailable(lang: str) -> str:
    return _say(lang, 'Provider rates nahi mile. Pehle waale options:',
                'கட்டணங்கள் கிடைக்கவில்லை. முந்தைய தேர்வுகள்:', 'दर मिळाले नाहीत. आधीचे पर्याय:')


_CHEAP = {'cheap', 'cheaper', 'cheapest', 'sasta', 'sasti', 'saste', 'sastaa',
          'सस्ता', 'सस्ती', 'सस्ते', 'स्वस्त', 'குறைவு', 'மலிவான', 'மலிவு'}
_FAST = {'fastest', 'faster', 'soonest', 'sooner', 'first', 'quickest', 'jaldi', 'jaldiwala',
         'जल्दी', 'लवकर', 'வேகமாக', 'சீக்கிரம்', 'விரைவாக'}
_PRICE = {'cost', 'costs', 'fare', 'fares', 'price', 'prices', 'rate', 'rates', 'eta', 'expensive',
          'mehengi', 'mehenga', 'mahanga', 'mahenga', 'kitna', 'kitni', 'kitne', 'kiraya', 'bhada',
          'कितना', 'कितनी', 'किराया', 'महंगी', 'महंगा', 'किती', 'भाडे', 'எவ்வளவு', 'கட்டணம்'}
_DIFF = {'difference', 'antar', 'farak', 'fark', 'फर्क', 'फ़र्क', 'अंतर', 'फरक', 'வித்தியாசம்'}


def _budget(text: str) -> int | None:
    normalized = re.sub(r'(?<!\S)(?:one hundred|ek sau|sau|सौ|शंभर|நூறு)(?!\S)', '100', text.lower())
    match = re.search(r'\d{1,6}', normalized)
    if not match or not re.search(r'₹|rs\b|rupee|rup[ai]|under|within|below|budget|andar|less than|up to|se kam|रुप|अंदर|बजट|आत|रूप|ரூபா|க்குள்', normalized):
        return None
    limit = int(match.group())
    return limit - 1 if re.search(r'\b(under|below|less than|se kam)\b', normalized) else limit


def _rank(quotes: list[RideOption], cheap: bool) -> RideOption:
    return min(quotes, key=lambda q: (q.fare, q.eta_minutes) if cheap else (q.eta_minutes, q.fare))


def preference_selection(text: str, quotes: list[RideOption]) -> RideOption | None:
    """Only explicit selections, not questions. Selection still requires a separate yes."""
    if '?' in text or '？' in text:
        return None
    words = _words(text)
    if words in {'sasta wala book karo', 'sasta wala', 'sabse sasta wala', 'sabse sasta book karo',
                 'book the cheapest', 'book the cheapest one', 'book cheapest', 'cheapest one',
                 'cheapest wala', 'sabse sasta wala book karo', 'सस्ता वाला', 'सस्ता वाला बुक करो', 'स्वस्त वाला', 'மலிவானதை தேர்வு செய்'}:
        return _rank(quotes, True)
    if words in {'jaldi wala book karo', 'jaldi wala', 'fastest wala', 'book the fastest', 'book the fastest one',
                 'book fastest', 'fastest one', 'जल्दी वाला', 'जल्दी वाला बुक करो'}:
        return _rank(quotes, False)
    return None


def numbered_choice(text: str, quotes: list[RideOption]) -> int | None:
    # Voice recognition often produces "option two" rather than "option 2".
    if '?' in text or '？' in text or '₹' in text:
        return None
    words = _words(text)
    words = re.sub(r'^(option|number|choice|ऑप्शन|नंबर|पर्याय|நம்பர்) ', '', words)
    return nlu.parse_numbered_choice(words, quotes)


def _named(text: str, quotes: list[RideOption]) -> list[RideOption]:
    tokens = set(_words(text).split())
    return [q for q in quotes if q.provider and q.provider.lower() in tokens]


def match_provider_choice(text: str, quotes: list[RideOption]) -> list[RideOption]:
    # A provider name is more specific than "Auto", which can match two offers.
    return _named(text, quotes) or [q for q in quotes if q.matches(text)]


def _difference(quotes: list[RideOption], named: list[RideOption], lang: str) -> str:
    if len(quotes) < 2:
        return _say(lang, 'Sirf ek option hai.', 'ஒரே தேர்வுதான்.', 'एकच पर्याय आहे.')
    # Without an explicit pair, compare the lowest fare with the quickest alternative.
    a = _rank(quotes, True)
    b = _rank([q for q in quotes if q != a], False)
    if len(named) >= 2:
        a = _rank(named, True)
        # “Auto vs car” compares unlike vehicles, not the two autos.
        other = [q for q in named if q.type != a.type] or [q for q in named if q != a]
        b = _rank(other, True)
    elif named and named[0] != a:
        b = named[0]
    delta = a.eta_minutes - b.eta_minutes
    unit = _say(lang, 'minutes', 'நிமிடம்', 'मिनिटे')
    timing = (_say(lang, 'pehle', 'முன்னதாக', 'लवकर') if delta > 0
              else _say(lang, 'baad', 'பின்னர்', 'उशिरा'))
    extra = _say(lang, 'zyada', 'அதிகம்', 'जास्त')
    pair = f'{b.provider or label(b, lang)} vs {a.provider or label(a, lang)}'
    return f'{pair}: ₹{b.fare - a.fare} {extra}, {abs(delta)} {unit} {timing}.'


def answer(text: str, quotes: list[RideOption], lang: str) -> str | None:
    words = _words(text)
    tokens = set(words.split())
    if tokens & {'uber', 'ola', 'rapido', 'ओला', 'उबर', 'रैपिडो'}:
        return _say(lang, 'Live rates nahi hain. Sirf demo fares hain.',
                    'இவை மாதிரிக் கட்டணங்கள் மட்டுமே.', 'हे फक्त नमुना दर आहेत.')
    if tokens & {'ac', 'conditioned', 'एसी'}:
        return _say(lang, 'AC ki jaankari nahi hai.', 'ஏசி விவரம் இல்லை.', 'एसीची माहिती नाही.')
    limit = _budget(text)
    requested = match_provider_choice(text, quotes)
    if tokens & _DIFF or 'how much more' in words:
        return _difference(quotes, requested, lang)
    cheap = bool(tokens & _CHEAP) or 'lowest fare' in words or 'kam paise' in words
    fast = bool(tokens & _FAST)
    question = '?' in text or '？' in text or bool(tokens & {'which', 'how', 'what', 'kaunsa', 'kya', 'क्या'})
    if not (cheap or fast or limit is not None or tokens & _PRICE or (question and requested)):
        return None
    available = [q for q in (requested or quotes) if limit is None or q.fare <= limit]
    if not available:
        return _say(lang, 'Is budget mein koi ride nahi mili.', 'இந்தத் தொகையில் சவாரி இல்லை.', 'या बजेटमध्ये सवारी नाही.')
    if len(available) == 1 and tokens & {'expensive', 'mehengi', 'mehenga', 'महंगी', 'महंगा'}:
        if available[0].fare > min(q.fare for q in quotes):
            return menu(quotes, lang, available) + '\n' + _difference(quotes, available, lang)
    if cheap != fast:
        prefix = (_say(lang, 'Sabse sasta', 'குறைந்த கட்டணம்', 'सर्वात स्वस्त') if cheap
                  else _say(lang, 'Sabse jaldi', 'முதலில் வரும்', 'सर्वात लवकर'))
        return prefix + ': ' + menu(quotes, lang, [_rank(available, cheap)])
    return menu(quotes, lang, available)
