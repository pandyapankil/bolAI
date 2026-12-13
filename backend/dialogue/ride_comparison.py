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


_CHEAP = {'cheap', 'cheaper', 'cheapest', 'sasta', 'sasti', 'saste', 'sastaa', 'bachane', 'bachana',
          'सस्ता', 'सस्ती', 'सस्ते', 'बचाने', 'स्वस्त', 'குறைவு', 'மலிவான', 'மலிவு'}
_FAST = {'fastest', 'faster', 'soonest', 'sooner', 'first', 'quickest', 'jaldi', 'jaldiwala', 'urgent', 'pakadni',
         'जल्दी', 'लवकर', 'வேகமாக', 'சீக்கிரம்', 'விரைவாக'}
_PRICE = {'cost', 'costs', 'fare', 'fares', 'price', 'prices', 'rate', 'rates', 'eta', 'expensive',
          'mehengi', 'mehenga', 'mahanga', 'mahenga', 'kitna', 'kitni', 'kitne', 'kiraya', 'bhada',
          'कितना', 'कितनी', 'किराया', 'महंगी', 'महंगा', 'किती', 'भाडे', 'எவ்வளவு', 'கட்டணம்'}
_DIFF = {'difference', 'antar', 'farak', 'fark', 'फर्क', 'फ़र्क', 'अंतर', 'फरक', 'வித்தியாசம்'}

_SPOKEN_NUM_MAP = (
    (r'(?<!\S)(?:ek\s+hazaar|one\s+thousand|hazaar|एक\s+हज़ार)(?!\S)', '1000'),
    (r'(?<!\S)(?:do\s+sau|two\s+hundred|दो\s+सौ|दोनशे)(?!\S)', '200'),
    (r'(?<!\S)(?:teen\s+sau|three\s+hundred|तीन\s+सौ)(?!\S)', '300'),
    (r'(?<!\S)(?:dedh\s+sau|डेढ़\s+सौ)(?!\S)', '150'),
    (r'(?<!\S)(?:ek\s+sau|one\s+hundred|sau|एक\s+सौ|सौ|शंभर|நூறு)(?!\S)', '100'),
    (r'(?<!\S)(?:nabbe|ninety|नब्बे)(?!\S)', '90'),
    (r'(?<!\S)(?:assi|eighty|अस्सी)(?!\S)', '80'),
    (r'(?<!\S)(?:sattar|seventy|सत्तर)(?!\S)', '70'),
    (r'(?<!\S)(?:saath|sixty|साठ)(?!\S)', '60'),
    (r'(?<!\S)(?:pachaas|pachas|fifty|पचास)(?!\S)', '50'),
)


def _normalize_spoken_numbers(text: str) -> str:
    out = nlu.normalize_indic(text).lower()
    for pattern, repl in _SPOKEN_NUM_MAP:
        out = re.sub(pattern, repl, out)
    return out


def _budget(text: str) -> int | None:
    normalized = _normalize_spoken_numbers(text)
    match = re.search(r'\d{1,6}', normalized)
    if not match or not re.search(r'₹|rs\b|rupee|rup[ai]|under|within|below|budget|andar|less than|up to|se kam|रुप|अंदर|बजट|आत|रूप|ரூபா|க்குள்', normalized):
        return None
    limit = int(match.group())
    return limit - 1 if re.search(r'\b(under|below|less than|se kam)\b', normalized) else limit


def extract_session_preferences(text: str) -> dict:
    """
    Extract persistent within-session constraints from declarative preference utterances
    (ignoring pure questions ending with '?' or standalone bare numeric probes like '₹1').
    Returns dict with optional keys: 'max_budget', 'priority', 'preferred_vehicle', 'excluded_vehicle'.
    """
    raw = nlu.normalize_indic(text).strip()
    if not raw or '?' in raw or '？' in raw:
        return {}
    words = _words(raw)
    tokens = set(words.split())
    prefs: dict = {}

    # Persist budget on explicit budget statements ('mere paas sirf 100 rupaye hain', 'budget 150 hai', 'sau rupaye ke andar')
    budget_val = _budget(raw)
    has_rupee_under = bool(re.search(r'(?:rupee|rup[ai]|रुप|ரூபா).*ke\s+andar|ke\s+andar\b', words))
    is_budget_stmt = bool(
        re.search(r'\b(mere paas|paas|budget|sirf|hain|hai|chahiye|बजट|पास|सिर्फ|हैं|है|चाहिए)\b', words)
        or has_rupee_under
        or any(k in raw.lower() for k in ('बजट', 'पास', 'सिर्फ', 'के अंदर', 'रुपये हैं', 'रुपए हैं'))
    )
    if budget_val is not None and is_budget_stmt:
        prefs['max_budget'] = budget_val

    if (
        tokens & {'sasta', 'sabse sasta', 'bachane', 'bachana', 'cheapest', 'सस्ता', 'बचाने', 'स्वस्त'}
        or any(p in words for p in ('paise bachane', 'paise bachana', 'sabse sasta', 'kam paise', 'save money', 'lowest fare'))
    ):
        prefs['priority'] = 'cheapest'
    elif (
        tokens & {'jaldi', 'urgent', 'fastest', 'quickest', 'pakadni', 'जल्दी', 'लवकर'}
        or any(p in words for p in ('jaldi jaana', 'jaldi pahunchna', 'train pakadni', 'asap', 'in a hurry'))
    ):
        prefs['priority'] = 'fastest'

    excl = nlu.parse_excluded_vehicle(raw)
    if excl:
        prefs['excluded_vehicle'] = excl
        prefs['preferred_vehicle'] = 'auto' if excl == 'car' else 'car'
    elif tokens & {'hi', 'only', 'sirf', 'ही', 'सिर्फ'}:
        veh = nlu.parse_vehicle_preference(raw)
        if veh:
            prefs['preferred_vehicle'] = veh
    return prefs


def _rank(quotes: list[RideOption], cheap: bool) -> RideOption:
    return min(quotes, key=lambda q: (q.fare, q.eta_minutes) if cheap else (q.eta_minutes, q.fare))


def eligible_quotes(
    quotes: list[RideOption],
    *,
    max_budget: int | None = None,
    preferred_vehicle: str | None = None,
    excluded_providers: list[str] | None = None,
) -> list[RideOption]:
    """Single authoritative eligibility filter. Never falls back to ineligible quotes."""
    excluded = {p.strip().lower() for p in (excluded_providers or []) if p and p.strip()}
    pool = [q for q in quotes if q.fare is not None]
    if excluded:
        pool = [q for q in pool if not (q.provider and q.provider.lower() in excluded)]
    if preferred_vehicle:
        pool = [q for q in pool if q.type == preferred_vehicle]
    if max_budget is not None:
        pool = [q for q in pool if q.fare <= max_budget]
    return pool


def detect_provider_negation(text: str, quotes: list[RideOption]) -> tuple[list[str], str]:
    """
    Detect negated provider names (e.g. 'Raahi nahi chahiye', 'Raahi mat book karo',
    'Raahi nahi, Savera chahiye', 'Raahi nahi car chahiye').
    Returns (excluded_provider_names, remaining_positive_text).
    """
    words = _words(text)
    neg_markers = ("nahi", "na", "mat", "नहीं", "मत", "வேண்டாம்", "नको", "dont", "don't", "not", "no")
    if not any(re.search(rf"(?<!\w){re.escape(m)}(?!\w)", words) for m in neg_markers):
        return [], ""

    providers = [q.provider for q in quotes if q.provider]
    if not providers:
        return [], ""

    # Split on negation keyword to inspect negated left-hand side vs positive right-hand side
    neg_re = re.compile(r"\b(?:nahi|na|mat|नहीं|मत|வேண்டாம்|नको|dont|don't|not|no)\b", re.IGNORECASE)
    parts = neg_re.split(words, maxsplit=1)
    if len(parts) < 2:
        return [], ""
    lhs, rhs = parts[0].strip(), parts[1].strip()

    # Check if a provider is negated on the left-hand side (e.g. "raahi nahi ...")
    lhs_tokens = set(lhs.split())
    negated = [p for p in providers if p.lower() in lhs_tokens]

    # Also handle "no raahi" / "mat book karo raahi" where provider appears on RHS right after neg marker
    if not negated:
        rhs_tokens = set(rhs.split())
        if any(m in words.split() for m in ("mat", "मत", "dont", "don't", "नको", "வேண்டாம்", "nahi")):
            negated = [p for p in providers if p.lower() in rhs_tokens]
            if negated and not any(w in rhs_tokens for w in ("car", "auto", "cab", "rickshaw", "doosra", "dusra", "second", "other") if w not in [p.lower() for p in negated]):
                rhs = ""

    # Strip filler words from rhs so replacement is clean (e.g. "chahiye", "book karo")
    rhs_clean = re.sub(r"^(?:chahiye|book karo|karo|lena hai|चाहिए|बुक करो)[,\s]*", "", rhs).strip()
    return list(dict.fromkeys(negated)), rhs_clean


def recommend_from_preferences(
    quotes: list[RideOption],
    lang: str,
    *,
    max_budget: int | None = None,
    priority: str | None = None,
    preferred_vehicle: str | None = None,
    excluded_providers: list[str] | None = None,
    previous_provider: str = '',
) -> tuple[str, RideOption | None]:
    """
    Deterministic quote filtering & ranking:
    1. Filter unavailable quotes (fare is None) and excluded providers.
    2. Apply mandatory vehicle constraints if present.
    3. Apply maximum budget without ever silently recommending over-budget options.
    4. Rank by caller priority ('fastest' vs 'cheapest') or list matching choices.
    Returns (reply_text, recommended_quote_or_none).
    """
    valid = eligible_quotes(quotes, excluded_providers=excluded_providers)
    if not valid:
        return unavailable(lang), None

    # Check mandatory vehicle constraint first
    veh_filtered = eligible_quotes(valid, preferred_vehicle=preferred_vehicle) if preferred_vehicle else valid
    if preferred_vehicle and not veh_filtered:
        return _say(lang, f'Abhi koi {preferred_vehicle} uplabdh nahi hai.', f'{preferred_vehicle} இல்லை.', f'{preferred_vehicle} उपलब्ध नाही.'), None

    if max_budget is not None:
        affordable = eligible_quotes(veh_filtered, max_budget=max_budget)
        if not affordable:
            cheapest_overall = _rank(valid, True)
            if preferred_vehicle:
                cheapest_veh = _rank(veh_filtered, True)
                msg = _say(
                    lang,
                    f'Aapke ₹{max_budget} budget mein koi {preferred_vehicle} nahi hai. {label(cheapest_veh, lang)} ₹{cheapest_veh.fare} ki hai.',
                    f'உங்கள் ₹{max_budget} பட்ஜெட்டில் {preferred_vehicle} இல்லை. {label(cheapest_veh, lang)} ₹{cheapest_veh.fare}.',
                    f'तुमच्या ₹{max_budget} बजेटमध्ये {preferred_vehicle} नाही. {label(cheapest_veh, lang)} ₹{cheapest_veh.fare} ला आहे.',
                )
                same_type_ok = [q for q in valid if q.fare <= max_budget]
                if same_type_ok:
                    alt = _rank(same_type_ok, True)
                    msg += ' ' + _say(
                        lang,
                        f'Budget mein {label(alt, lang)} ₹{alt.fare} uplabdh hai.',
                        f'பட்ஜெட்டில் {label(alt, lang)} ₹{alt.fare} உள்ளது.',
                        f'बजेटमध्ये {label(alt, lang)} ₹{alt.fare} उपलब्ध आहे.',
                    )
                return msg, None
            return _say(
                lang,
                f'Aapke ₹{max_budget} budget mein koi ride nahi hai. Sabse sasti {label(cheapest_overall, lang)} ₹{cheapest_overall.fare} ki hai.',
                f'உங்கள் ₹{max_budget} பட்ஜெட்டில் சவாரி இல்லை. குறைந்த கட்டணம் {label(cheapest_overall, lang)} ₹{cheapest_overall.fare}.',
                f'तुमच्या ₹{max_budget} बजेटमध्ये सवारी नाही. सर्वात स्वस्त {label(cheapest_overall, lang)} ₹{cheapest_overall.fare} आहे.',
            ), None
        pool = affordable
    else:
        pool = veh_filtered

    if priority in ('cheapest', 'fastest'):
        best = _rank(pool, cheap=(priority == 'cheapest'))
        unit = _say(lang, 'minutes', 'நிமிடம்', 'मिनिटे')
        if priority == 'fastest':
            scope = _say(lang, 'Aapke budget mein ', 'உங்கள் பட்ஜெட்டில் ', 'तुमच्या बजेटमध्ये ') if max_budget is not None else ''
            reply = _say(
                lang,
                f'{scope}{label(best, lang)} sabse jaldi aayega.\n₹{best.fare} lagenge, {best.eta_minutes} {unit} mein pickup. Kya yeh chunein?',
                f'{scope}{label(best, lang)} விரைவில் வரும்.\n₹{best.fare}, {best.eta_minutes} {unit} எடுக்கும். இதைத் தேர்ந்தெடுக்கவா?',
                f'{scope}{label(best, lang)} सर्वात लवकर येईल.\n₹{best.fare} लागतील, {best.eta_minutes} {unit}. हा पर्याय निवडू का?',
            )
        else:
            reply = _say(
                lang,
                f'{label(best, lang)} ₹{best.fare} mein milega. Pickup {best.eta_minutes} {unit} mein hoga.',
                f'{label(best, lang)} ₹{best.fare}. {best.eta_minutes} {unit} இல் வரும்.',
                f'{label(best, lang)} ₹{best.fare} मध्ये मिळेल. {best.eta_minutes} {unit} लागतील.',
            )
        return reply, best

    # Budget stated without priority yet: list matching options naturally with real numbers
    count = len(pool)
    if max_budget is not None:
        all_auto = all(q.type == 'auto' for q in pool)
        kind_lbl = 'auto' if all_auto else 'rides'
        header = _say(
            lang,
            f'Aapke budget mein {count} {kind_lbl} hain:' if count > 1 else f'Aapke budget mein ek hi option hai:',
            f'உங்கள் பட்ஜெட்டில் {count} தேர்வுகள் உள்ளன:',
            f'तुमच्या बजेटमध्ये {count} पर्याय आहेत:',
        )
        return f'{header}\n{menu(quotes, lang, pool)}', (pool[0] if count == 1 else None)
    return f'{menu(quotes, lang, pool)}', (pool[0] if count == 1 else None)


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


def _difference(
    quotes: list[RideOption],
    named: list[RideOption],
    lang: str,
    *,
    anchor_provider: str = '',
    max_budget: int | None = None,
) -> str:
    if len(quotes) < 2:
        return _say(lang, 'Sirf ek option hai.', 'ஒரே தேர்வுதான்.', 'एकच पर्याय आहे.')

    # Compare the two active/budget options or recommended anchor vs closest alternative
    scoped = [q for q in quotes if max_budget is None or q.fare <= max_budget]
    if len(scoped) < 2:
        scoped = quotes

    a = _rank(scoped, True)
    b = _rank([q for q in scoped if q != a], False)
    if len(named) >= 2:
        a = _rank(named, True)
        # “Auto vs car” compares unlike vehicles, not the two autos.
        other = [q for q in named if q.type != a.type] or [q for q in named if q != a]
        b = _rank(other, True)
    elif named and named[0] != a:
        b = named[0]
    elif anchor_provider:
        anchor = next((q for q in scoped if q.provider == anchor_provider), None)
        if anchor:
            alt = next((q for q in scoped if q != anchor), None)
            if alt:
                a, b = (alt, anchor) if anchor.fare >= alt.fare else (anchor, alt)

    delta = a.eta_minutes - b.eta_minutes
    unit = _say(lang, 'minutes', 'நிமிடம்', 'मिनिटे')
    timing = (_say(lang, 'pehle', 'முன்னதாக', 'लवकर') if delta > 0
              else _say(lang, 'baad', 'பின்னர்', 'उशिरा'))
    extra = _say(lang, 'zyada', 'அதிகம்', 'जास्त')
    pair = f'{b.provider or label(b, lang)} vs {a.provider or label(a, lang)}'
    return f'{pair}: ₹{b.fare - a.fare} {extra}, {abs(delta)} {unit} {timing}.'


def answer(
    text: str,
    quotes: list[RideOption],
    lang: str,
    *,
    max_budget: int | None = None,
    priority: str | None = None,
    preferred_vehicle: str | None = None,
    anchor_provider: str = '',
    selected_ride: RideOption | None = None,
) -> str | None:
    words = _words(text)
    tokens = set(words.split())
    if tokens & {'uber', 'ola', 'rapido', 'ओला', 'उबर', 'रैपिडो'}:
        return _say(lang, 'Live rates nahi hain. Sirf demo fares hain.',
                    'இவை மாதிரிக் கட்டணங்கள் மட்டுமே.', 'हे फक्त नमुना दर आहेत.')
    if tokens & {'ac', 'conditioned', 'एसी'}:
        return _say(lang, 'AC ki jaankari nahi hai.', 'ஏசி விவரம் இல்லை.', 'एसीची माहिती नाही.')
    if tokens & {'rating', 'ratings', 'stars', 'pahunchenge', 'pahunchega'} or any(p in words for p in ('driver rating', 'journey duration', 'travel time', 'trip duration')):
        if tokens & {'rating', 'ratings', 'stars'} or 'driver rating' in words:
            return _say(lang, 'Driver rating ki jaankari nahi hai.', 'ஓட்டுநர் மதிப்பீடு தகவல் இல்லை.', 'ड्रायव्हर रेटिंगची माहिती नाही.')
        return _say(lang, 'Safar ka samay uplabdh nahi hai. Sirf pickup time bataya hai.',
                    'பயண நேரம் இல்லை. பிக்கப் நேரம் மட்டுமே உள்ளது.', 'प्रवासाचा वेळ उपलब्ध नाही. फक्त पिकअप वेळ दिली आहे.')

    limit = _budget(text)
    requested = match_provider_choice(text, quotes)

    # Contextual follow-up: "Pehle wala kitne ka tha?"
    if any(p in words for p in ('pehle wala kitne', 'pehla wala kitne', 'first one how much', 'pehle wala kya rate')) and quotes:
        return menu(quotes, lang, [quotes[0]])

    # Contextual follow-up: "Aur sasta kuch hai?" / "Isse sasta koi hai?"
    if any(p in words for p in ('aur sasta', 'isse sasta', 'koi sasta', 'cheaper option', 'anything cheaper')):
        ref = selected_ride or next((q for q in quotes if q.provider == anchor_provider), None) or _rank(quotes, False)
        cheaper = [q for q in quotes if q.fare < ref.fare]
        if cheaper:
            best_c = _rank(cheaper, True)
            save = ref.fare - best_c.fare
            return _say(
                lang,
                f'Haan, {label(best_c, lang)} ₹{best_c.fare} mein milega (₹{save} sasta).',
                f'ஆம், {label(best_c, lang)} ₹{best_c.fare} (₹{save} குறைவு).',
                f'होय, {label(best_c, lang)} ₹{best_c.fare} मध्ये मिळेल (₹{save} स्वस्त).',
            )
        return _say(lang, 'Isse sasta koi option nahi hai.', 'இதை விட மலிவானது இல்லை.', 'यापेक्षा स्वस्त पर्याय नाही.')

    # Contextual follow-up: "Kitne paise bachenge?" / "Kitna time bachega?"
    if any(p in words for p in ('kitne paise bachenge', 'kitna paisa bachega', 'how much will i save', 'kitna bachega')):
        ref = selected_ride or next((q for q in quotes if q.provider == anchor_provider), None) or _rank(quotes, False)
        cheapest_q = _rank(quotes, True)
        save = max(0, ref.fare - cheapest_q.fare)
        if save > 0:
            return _say(lang, f'{label(cheapest_q, lang)} mein ₹{save} bachenge.',
                        f'{label(cheapest_q, lang)} ₹{save} மிச்சம்.', f'{label(cheapest_q, lang)} मध्ये ₹{save} वाचतील.')
        return _say(lang, 'Yeh sabse sasta option hai.', 'இதுவே குறைந்த கட்டணம்.', 'हा सर्वात स्वस्त पर्याय आहे.')

    if any(p in words for p in ('kitna time bachega', 'kitna samay bachega', 'how much time saved')):
        fastest_q = _rank(quotes, False)
        slower = [q for q in quotes if q.eta_minutes > fastest_q.eta_minutes]
        if slower:
            alt = min(slower, key=lambda q: q.eta_minutes) if not (selected_ride and selected_ride != fastest_q) else selected_ride
            mins = max(0, alt.eta_minutes - fastest_q.eta_minutes)
            unit = _say(lang, 'minutes', 'நிமிடம்', 'मिनिटे')
            return _say(lang, f'{label(fastest_q, lang)} mein pickup {mins} {unit} jaldi hoga.',
                        f'{label(fastest_q, lang)} {mins} {unit} முன்பே வரும்.',
                        f'{label(fastest_q, lang)} {mins} {unit} लवकर येईल.')
        return _say(lang, 'Yeh sabse jaldi pickup option hai.', 'இதுவே விரைவான தேர்வு.', 'हा सर्वात जलद पर्याय आहे.')

    # Contextual follow-up: "Mere budget mein kaunsa best hai?"
    if ('budget' in tokens and any(k in tokens for k in ('best', 'kaunsa', 'which', 'sahi', 'konsa'))) and limit is None:
        if max_budget is None:
            return _say(lang, 'Abhi koi budget set nahi hai. Kitna budget hai?',
                        'பட்ஜெட் கூறவில்லை. உங்கள் பட்ஜெட் எவ்வளவு?', 'अजून बजेट ठरवलेले नाही. बजेट किती आहे?')
        reply, _ = recommend_from_preferences(
            quotes, lang, max_budget=max_budget, priority=priority or 'cheapest', preferred_vehicle=preferred_vehicle,
        )
        return reply

    # Ambiguous comparison when >2 quotes and no budget/anchor/named pair
    if ('dono' in tokens or 'both' in tokens or words in {'compare karo', 'compare these'}) and not requested and not anchor_provider and len(quotes) > 2 and (max_budget is None or len([q for q in quotes if q.fare <= max_budget]) > 2):
        opts = ', '.join(f'{i}. {q.provider or label(q, lang)}' for i, q in enumerate(quotes, 1))
        return _say(lang, f'Kaunse do options compare karein: {opts}?',
                    f'எந்த இரண்டை ஒப்பிட வேண்டும்: {opts}?', f'कोणत्या दोन पर्यायांची तुलना करायची: {opts}?')

    if tokens & _DIFF or 'how much more' in words:
        return _difference(quotes, requested, lang, anchor_provider=anchor_provider, max_budget=max_budget)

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
