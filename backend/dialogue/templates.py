"""
All response templates for Hindi, Hinglish, Tamil, and Marathi.
Every string is validated to <=15 spoken words per sentence.
Templates use {slot} placeholders — filled by engine.py.
"""
from __future__ import annotations
from .. import config
from .formatter import digits_spaced, chars_spaced, format_amount, format_eta

# ---------------------------------------------------------------------------
# Opening
# ---------------------------------------------------------------------------

OPENING_HI = "Namaste!"
OPENING_TA = "வணக்கம்!"
OPENING_MR = "नमस्कार!"
OPENING = OPENING_HI


def greeting_known(name: str, lang: str) -> str:
    if config.SPEC_STRICT_GREETING:
        if lang == "ta":
            return f"Namaste! வணக்கம்! {name} அவர்களே, எப்படி உதவலாம்?"
        if lang == "mr":
            return f"Namaste! வணக்கம்! {name} जी, मी कशी मदत करू?"
        if lang == "hinglish":
            return f"Namaste! {name} bhai, kya help chahiye?"
        return f"Namaste! வணக்கம்! {name} ji, kaise madad karun aapki?"
    if lang == "ta":
        return f"வணக்கம்! {name} அவர்களே, நான் எப்படி உதவலாம்?"
    if lang == "mr":
        return f"नमस्कार! {name} जी, मी कशी मदत करू?"
    if lang == "hinglish":
        return f"Namaste! {name} bhai, kya help chahiye?"
    return f"Namaste! {name} ji, kaise madad karun aapki?"


def greeting_unknown(lang: str) -> str:
    if config.SPEC_STRICT_GREETING:
        if lang == "ta":
            return "Namaste! வணக்கம்! உங்கள் பெயர் என்ன?"
        if lang == "mr":
            return "Namaste! வணக்கம்! तुमचे नाव काय आहे?"
        if lang == "hinglish":
            return "Namaste! Aapka naam kya hai?"
        return "Namaste! வணக்கம்! Aapka naam kya hai, ji?"
    if lang == "ta":
        return "வணக்கம்! உங்கள் பெயர் என்ன?"
    if lang == "mr":
        return "नमस्कार! तुमचे नाव काय आहे?"
    if lang == "hinglish":
        return "Namaste! Aapka naam kya hai?"
    return "Namaste! Aapka naam kya hai, ji?"


def ask_service(lang: str) -> str:
    if lang == "ta":
        return "சவாரி, உணவு, அல்லது ரேஷன் கார்டு — எது வேண்டும்?"
    if lang == "mr":
        return "रिक्षा, जेवण, रेशन कार्ड, विमा किंवा क्लिनिक — काय हवे?"
    if lang == "hinglish":
        return "Ride, food, ya paperwork — kya chahiye?"
    return "Aapko ride, khana, ya kagaz mein se kya chahiye?"


def service_obscured_retry(lang: str) -> str:
    """First unclear/low-confidence service utterance -> short clarification."""
    if lang == "ta":
        return "மன்னிக்கவும், தெளிவாக புரியவில்லை.\nசவாரி, உணவு, அல்லது ரேஷன் கார்டு — எது வேண்டும்?"
    if lang == "mr":
        return "माफ करा, नीट ऐकू आले नाही.\nरिक्षा, जेवण, किंवा रेशन कार्ड — काय हवे?"
    if lang == "hinglish":
        return "Samajh nahi aaya.\nRide, food, ya ration card — kya chahiye?"
    return "Thoda samajh nahi aaya.\nRide, khana, ya kagaz — kya chahiye?"


def service_choice_labels(lang: str) -> list[str]:
    if lang == "ta":
        return ["சவாரி", "உணவு", "ரேஷன் அட்டை"]
    if lang == "mr":
        return ["रिक्षा", "जेवण", "रेशन कार्ड"]
    if lang == "hinglish":
        return ["Ride", "Food", "Ration card"]
    return ["Ride", "Khana", "Ration card"]


# ---------------------------------------------------------------------------
# Ride flow
# ---------------------------------------------------------------------------

def ride_ask_pickup(lang: str) -> str:
    if lang == "ta":
        return "சரி. எங்கிருந்து ஏற வேண்டும்?"
    if lang == "mr":
        return "ठीक आहे. तुम्ही कुठून बसणार आहात?"
    if lang == "hinglish":
        return "Theek hai. Kahan se pickup karein?"
    return "Theek hai. Aap kahan se sawaar honge?"


def ride_ask_pickup_landmark(lang: str, is_home: bool = False) -> str:
    """When pickup is vague/unknown — ask for a nearby landmark."""
    if is_home:
        if lang == "ta":
            return "உங்கள் வீட்டின் அருகில் உள்ள இடம் எது?"
        if lang == "mr":
            return "तुमच्या घराजवळची कोणती प्रसिद्ध जागा आहे?"
        return "Aapke ghar ke paas kaunsa landmark hai?"
    if lang == "ta":
        return "அருகில் உள்ள இடத்தின் பெயர் சொல்லுங்கள்."
    if lang == "mr":
        return "जवळची कोणतीही ओळखीची जागा सांगा — जसे मंदिर किंवा स्टेशन."
    if lang == "hinglish":
        return "Koi nearby landmark bataiye — jaise mandir ya station."
    return "Koi paas ka landmark bataiye — jaise mandir ya station."


def ride_confirm_local_landmark(landmark_name: str, lang: str) -> str:
    """When a fixture landmark carries an unrecognized qualifier, verify Indirapuram vs another city."""
    if lang == "ta":
        return f"இது இந்திராபுரம் {landmark_name} ஆ, அல்லது வேறு ஊரா?"
    if lang == "mr":
        return f"हे इंदिरापुरम मधील {landmark_name} आहे, की दुसऱ्या शहरातील?"
    return f"Indirapuram waala {landmark_name}, ya kisi aur shehar ka?"


def ride_obscured_retry(lang: str) -> str:
    """First obscured pickup -> narrower question."""
    if lang == "ta":
        return "மன்னிக்கவும், தெளிவாக புரியவில்லை. அருகில் என்ன இடம் உள்ளது?"
    if lang == "mr":
        return "माफ करा, नीट ऐकू आले नाही. जवळ कोणती जागा आहे?"
    if lang == "hinglish":
        return "Samajh nahi aaya. Paas mein kya landmark hai?"
    return "Samajh nahi aaya. Aapke paas kaunsa landmark hai?"


def ride_offer_landmarks(landmarks: list[str], lang: str) -> str:
    """Second obscured pickup -> offer exactly two numbered landmarks."""
    opts = "\n".join(f"{i+1}. {lm}" for i, lm in enumerate(landmarks[:2]))
    if lang == "ta":
        return f"இந்த இரண்டில் எது அருகில் உள்ளது?\n{opts}"
    if lang == "mr":
        return f"यापैकी कोणती जागा जवळ आहे?\n{opts}"
    if lang == "hinglish":
        return f"In mein se kaunsa paas hai?\n{opts}"
    return f"In mein se kaunsa landmark paas hai?\n{opts}"


def ride_obscured_pickup_choice_hint(landmark_name: str, option_num: int, lang: str) -> str:
    """When pickup choices are active and noisy/low-conf speech matches one offered landmark."""
    if lang == "ta":
        num_word = {1: "ஒன்று", 2: "இரண்டு", 3: "மூன்று"}.get(option_num, str(option_num))
        return f"ஒருவேளை {landmark_name} கேட்டேனா. {num_word} சொல்லுங்கள் அல்லது {option_num} அழுத்துங்கள்."
    if lang == "mr":
        num_word = {1: "एक", 2: "दोन", 3: "तीन"}.get(option_num, str(option_num))
        return f"कदाचित {landmark_name} ऐकले का. {num_word} बोला किंवा {option_num} दाबा."
    num_word = {1: "One", 2: "Two", 3: "Three"}.get(option_num, str(option_num))
    return f"Shayad maine {landmark_name} suna. {num_word} boliye ya {option_num} dabaiye."


def ride_out_of_area(lang: str, asking_for: str = "pickup") -> str:
    """Honest Indirapuram boundary reply when caller names an unsupported city/route."""
    if lang == "ta":
        if asking_for == "destination":
            return "இந்த டெமோ இந்திராபுரத்திற்கு மட்டுமே.\nமந்திர், மெட்ரோ, அல்லது ரயில் நிலையம் — எங்கே போக வேண்டும்?"
        return "இந்த டெமோ இந்திராபுரத்திற்கு மட்டுமே.\nமந்திர், மெட்ரோ, அல்லது ரயில் நிலையம் — எங்கிருந்து ஏற வேண்டும்?"
    if lang == "mr":
        if asking_for == "destination":
            return "हा डेमो सध्या इंदिरापुरम पुरता आहे.\nमंदिर, मेट्रो किंवा रेल्वे स्टेशन — कुठे जायचे आहे?"
        return "हा डेमो सध्या इंदिरापुरम पुरता आहे.\nमंदिर, मेट्रो किंवा रेल्वे स्टेशन — कुठून बसणार?"
    if lang == "hinglish":
        if asking_for == "destination":
            return "Abhi demo Indirapuram ke liye hai.\nMandir, Metro, ya Railway Station — kahan jaana hai?"
        return "Abhi demo Indirapuram ke liye hai.\nMandir, Metro, ya Railway Station — kahan se ride chahiye?"
    if asking_for == "destination":
        return "Abhi demo sirf Indirapuram ke liye hai.\nMandir, Metro, ya Railway Station — kahan jaana chahte hain?"
    return "Abhi demo sirf Indirapuram ke liye hai.\nMandir, Metro, ya Railway Station — kahan se sawaar honge?"


def ride_same_destination(lang: str) -> str:
    if lang == "ta":
        return "இரண்டு இடங்களும் ஒன்றுதான். வேறு எங்கே செல்ல வேண்டும்?"
    if lang == "mr":
        return "दोन्ही ठिकाणं एकच आहेत. दुसरीकडे कुठे जायचं आहे?"
    return "Pickup aur drop ek hi jagah hain. Doosra drop landmark bataiye."


def ride_ask_destination(lang: str) -> str:
    if lang == "ta":
        return "சரி. எங்கே போக வேண்டும்?"
    if lang == "mr":
        return "ठीक आहे. तुम्हाला कुठे जायचे आहे?"
    if lang == "hinglish":
        return "Theek hai. Kahan jaana hai?"
    return "Theek hai. Aap kahan jaana chahte hain?"


def ride_slot_updated(slot: str, value: str, lang: str) -> str:
    if lang == "ta":
        label = "புறப்படும் இடம்" if slot == "pickup" else "செல்லும் இடம்"
        return f"{label} {value} ஆக மாற்றப்பட்டது."
    if lang == "mr":
        label = "पिकअप ठिकाण" if slot == "pickup" else "पोहोचण्याचे ठिकाण"
        return f"{label} बदलून {value} केले आहे."
    if lang == "hinglish":
        label = "Pickup" if slot == "pickup" else "Drop"
        return f"{label} update ho gaya: {value}."
    label = "Pickup" if slot == "pickup" else "Destination"
    return f"{label} badal kar {value} kar diya."


def ride_ambiguous_destination(matches: list[str], lang: str) -> str:
    opts = "\n".join(f"{i+1}. {m}" for i, m in enumerate(matches[:2]))
    if lang == "ta":
        return f"இரண்டு இடங்கள் உள்ளன, எது சரி?\n{opts}"
    if lang == "mr":
        return f"दोन ठिकाणे सापडली, कोणते बरोबर आहे?\n{opts}"
    if lang == "hinglish":
        return f"Do options hain, kaunsa sahi hai?\n{opts}"
    return f"Do jagah mil rahi hain, kaunsi sahi hai?\n{opts}"


def ride_quote_options(rides: list, lang: str) -> str:
    """List ride options with fare and ETA — max 3."""
    lines = []
    tamil_ride_names = {"auto": "ஆட்டோ", "car": "கார்"}
    marathi_ride_names = {"auto": "रिक्षा", "car": "गाडी"}
    for i, r in enumerate(rides[:3]):
        if lang == "ta":
            eta_str = f"{r.eta_minutes} நிமிடம்"
            r_label = tamil_ride_names.get(r.type.lower(), r.type.capitalize())
        elif lang == "mr":
            eta_str = f"{r.eta_minutes} मिनिटे"
            r_label = marathi_ride_names.get(r.type.lower(), r.type.capitalize())
        else:
            eta_str = format_eta(r.eta_minutes)
            r_label = r.type.capitalize()
        lines.append(f"{i+1}. {r_label} — {format_amount(r.fare)}, {eta_str}")
    opts = "\n".join(lines)
    if lang == "ta":
        return f"கீழே உள்ள வாகனங்கள் உள்ளன:\n{opts}\nமற்ற கட்டணங்களுக்கு “கட்டணங்களை ஒப்பிடு” என்று சொல்லுங்கள்.\nஎது வேண்டும்?"
    if lang == "mr":
        return f"हे पर्याय उपलब्ध आहेत:\n{opts}\nइतर दरांसाठी “भाडे तुलना करा” म्हणा.\nकोणती गाडी बुक करू?"
    if lang == "hinglish":
        return f"Options yeh hain:\n{opts}\nAur rates ke liye “Compare fares” boliye.\nKaunsa lena hai?"
    return f"Yeh options hain:\n{opts}\nAur kirayon ke liye “Compare fares” boliye.\nKaunsa lena chahenge aap?"


def ride_confirm_read_back(pickup: str, destination: str, ride_type: str, fare: int, lang: str) -> str:
    if lang == "ta":
        tamil_ride = {"auto": "ஆட்டோ", "car": "கார்"}.get(ride_type.lower(), ride_type)
        return (
            f"சரி, விவரம் இது.\n"
            f"புறப்படும் இடம்: {pickup}.\n"
            f"செல்லும் இடம்: {destination}.\n"
            f"வாகனம்: {tamil_ride}, கட்டணம் {format_amount(fare)}.\n"
            f"முன்பதிவு செய்யட்டுமா?"
        )
    if lang == "mr":
        mr_ride = {"auto": "रिक्षा", "car": "गाडी"}.get(ride_type.lower(), ride_type)
        return (
            f"तपशील तपासा.\n"
            f"पिकअप: {pickup}.\n"
            f"ठिकाण: {destination}.\n"
            f"वाहन: {mr_ride}, भाडे {format_amount(fare)}.\n"
            f"बुक करू का?"
        )
    if lang == "hinglish":
        return (
            f"Details yeh hai.\n"
            f"Pickup: {pickup}.\n"
            f"Drop: {destination}.\n"
            f"{ride_type.title()}, {format_amount(fare)}.\n"
            f"Book karun?"
        )
    return (
        f"Yeh rahi details.\n"
        f"Pickup: {pickup}.\n"
        f"Destination: {destination}.\n"
        f"{ride_type.title()}, {format_amount(fare)}.\n"
        f"Book karun, aap ke liye?"
    )


def ride_booked(driver: str, plate: str, eta: int, lang: str, fare: int | None = None) -> str:
    plate_spoken = chars_spaced(plate)
    if lang == "ta":
        receipt_line = f"\nரசீது அனுப்பப்பட்டது, கட்டணம் {format_amount(fare)}." if fare is not None else "\nரசீது அனுப்பப்பட்டது."
        return (
            f"முன்பதிவு முடிந்தது!\n"
            f"ஓட்டுநர் {driver} வருகிறார்.\n"
            f"வண்டி எண்: {plate_spoken}.\n"
            f"{eta} நிமிடத்தில் வருவார்."
            f"{receipt_line}"
        )
    if lang == "mr":
        receipt_line = f"\nपावती पाठवली आहे, भाडे {format_amount(fare)}." if fare is not None else "\nपावती पाठवली आहे."
        return (
            f"बुकिंग पक्की झाली!\n"
            f"ड्रायव्हर {driver} येत आहेत.\n"
            f"गाडी नंबर: {plate_spoken}.\n"
            f"{eta} मिनिटात येतील."
            f"{receipt_line}"
        )
    if lang == "hinglish":
        receipt_line = f"\nReceipt SMS bhej diya, fare {format_amount(fare)}." if fare is not None else "\nReceipt SMS bhej diya."
        return (
            f"Booked!\n"
            f"Driver {driver} aa rahe hain.\n"
            f"Plate: {plate_spoken}.\n"
            f"{format_eta(eta)} mein aayenge."
            f"{receipt_line}"
        )
    receipt_line = f"\nReceipt SMS bhej diya hai, kiraya {format_amount(fare)}." if fare is not None else "\nReceipt SMS bhej diya hai."
    return (
        f"Booking ho gayi!\n"
        f"Driver {driver} aa rahe hain.\n"
        f"Gaadi ka number: {plate_spoken}.\n"
        f"{format_eta(eta)} mein aayenge."
        f"{receipt_line}"
    )


def already_booked(lang: str) -> str:
    if lang == "ta":
        return "இந்த சவாரி ஏற்கனவே பதிவு ஆகிவிட்டது."
    if lang == "mr":
        return "ही नोंदणी आधीच पूर्ण झाली आहे."
    if lang == "hinglish":
        return "Yeh ride pehle se book ho chuki hai."
    return "Yeh sawari pehle se book ho chuki hai."


# ---------------------------------------------------------------------------
# Food flow
# ---------------------------------------------------------------------------

def food_ask_area(lang: str) -> str:
    if lang == "ta":
        return "சரி. எந்த பகுதியில் டெலிவரி வேண்டும்?"
    if lang == "mr":
        return "ठीक आहे. जेवण कुठे पोहोचवायचे?"
    if lang == "hinglish":
        return "Theek hai. Delivery kahan chahiye?"
    return "Theek hai. Delivery kahan chahiye aapko?"


def food_list_restaurants(restaurants: list, lang: str) -> str:
    lines = []
    for i, r in enumerate(restaurants[:3]):
        sample = r.menu[0]
        lines.append(f"{i+1}. {r.name} — {sample.item} {format_amount(sample.price)}")
    opts = "\n".join(lines)
    if lang == "ta":
        return f"இந்த உணவகங்கள் உள்ளன:\n{opts}\nஎது வேண்டும்?"
    if lang == "mr":
        return f"ही हॉटेल उपलब्ध आहेत:\n{opts}\nकोणते निवडायचे?"
    if lang == "hinglish":
        return f"Yeh restaurants hain:\n{opts}\nKahan se mangaana hai?"
    return f"Yeh restaurants hain:\n{opts}\nKahan se mangana chahenge?"


def food_ask_items(restaurant: str, lang: str) -> str:
    if lang == "ta":
        return f"{restaurant} தேர்ந்தெடுத்தீர்கள். என்ன வேண்டும்?"
    if lang == "mr":
        return f"{restaurant} निवडले. काय मागवायचे आहे?"
    if lang == "hinglish":
        return f"{restaurant} select kiya. Kya order karein?"
    return f"{restaurant} choose kiya. Kya mangana chahenge aap?"


def food_item_not_on_menu(restaurant: str, lang: str) -> str:
    if lang == "ta":
        return f"அது {restaurant} பட்டியலில் இல்லை. வேறு உணவு சொல்லுங்கள்."
    if lang == "mr":
        return f"हे {restaurant} च्या मेन्यूमध्ये नाही. दुसरे काही निवडा."
    if lang == "hinglish":
        return f"Yeh {restaurant} ke menu mein nahi hai. Kuch aur bataiye."
    return f"Yeh {restaurant} ke menu mein nahi hai. Kuch aur chunein."


def food_menu_list(menu: list, lang: str) -> str:
    lines = []
    for i, mi in enumerate(menu[:3]):
        lines.append(f"{i+1}. {mi.item} — {format_amount(mi.price)}")
    opts = "\n".join(lines)
    if lang == "ta":
        return f"பட்டியல்:\n{opts}"
    if lang == "mr":
        return f"मेन्यू:\n{opts}"
    return f"Menu:\n{opts}"


def food_cart_update(items: list[tuple[str, int]], total: int, lang: str) -> str:
    item_text = ", ".join(f"{name} {format_amount(price)}" for name, price in items)
    if lang == "ta":
        return f"பட்டியல்: {item_text}. மொத்தம் {format_amount(total)}. வேறு ஏதாவது வேண்டுமா?"
    if lang == "mr":
        return f"कार्ट: {item_text}. एकूण {format_amount(total)}. आणखी काही हवे का?"
    if lang == "hinglish":
        return f"Cart: {item_text}. Total {format_amount(total)}. Kuch aur?"
    return f"Abhi cart mein hai: {item_text}. Total {format_amount(total)}. Kuch aur chahiye?"


def food_ask_address(lang: str) -> str:
    if lang == "ta":
        return "உணவு எங்கே அனுப்பட்டும்? முகவரி சொல்லுங்கள்."
    if lang == "mr":
        return "जेवण कुठे पाठवायचे? पत्ता सांगा."
    if lang == "hinglish":
        return "Delivery kahan bhejein? Address bataiye."
    return "Delivery kahan karein? Apna address bataiye."


def food_confirm_read_back(restaurant: str, items: list[tuple[str, int]], address: str, total: int, eta: int, lang: str) -> str:
    item_text = ", ".join(f"{name} {format_amount(price)}" for name, price in items)
    if lang == "ta":
        return (
            f"ஆர்டர் விவரம்:\n"
            f"உணவகம்: {restaurant}.\n"
            f"உணவு: {item_text}.\n"
            f"முகவரி: {address}.\n"
            f"மொத்தம்: {format_amount(total)}.\n"
            f"வரும் நேரம்: {eta} நிமிடம்.\n"
            f"ஆர்டரை உறுதி செய்யட்டுமா?"
        )
    if lang == "mr":
        return (
            f"ऑर्डर तपशील:\n"
            f"हॉटेल: {restaurant}.\n"
            f"पदार्थ: {item_text}.\n"
            f"पत्ता: {address}.\n"
            f"एकूण: {format_amount(total)}.\n"
            f"वेळ: {eta} मिनिटे.\n"
            f"ऑर्डर पक्की करू का?"
        )
    if lang == "hinglish":
        return (
            f"Order details:\n"
            f"Restaurant: {restaurant}.\n"
            f"Items: {item_text}.\n"
            f"Address: {address}.\n"
            f"Total: {format_amount(total)}.\n"
            f"Delivery: {format_eta(eta)}.\n"
            f"Order karun?"
        )
    return (
        f"Order ki details:\n"
        f"Restaurant: {restaurant}.\n"
        f"Items: {item_text}.\n"
        f"Address: {address}.\n"
        f"Total: {format_amount(total)}.\n"
        f"Delivery: {format_eta(eta)}.\n"
        f"Order karein?"
    )


def food_ordered(restaurant: str, eta: int, lang: str) -> str:
    if lang == "ta":
        return f"ஆர்டர் உறுதியானது! {restaurant} இருந்து {eta} நிமிடத்தில் வரும்."
    if lang == "mr":
        return f"ऑर्डर पक्की झाली! {restaurant} कडून {eta} मिनिटात येईल."
    if lang == "hinglish":
        return f"Order ho gaya! {restaurant} se {format_eta(eta)} mein aayega."
    return f"Order ho gaya! {restaurant} se {format_eta(eta)} mein aayega."


# ---------------------------------------------------------------------------
# Paperwork flow
# ---------------------------------------------------------------------------

def paperwork_confirm_intent(lang: str) -> str:
    if lang == "ta":
        return "ரேஷன் கார்டு புதுப்பிப்பை உறுதி செய்யட்டுமா?"
    if lang == "mr":
        return "रेशन कार्ड नूतनीकरण सुरू करू का?"
    if lang == "hinglish":
        return "Ration card renewal karna hai, confirm karun?"
    return "Aap ration card renewal karwana chahte hain, confirm karein?"


def paperwork_field_question(label: str, value: str, lang: str) -> str:
    """Ask caller to confirm one field."""
    if lang == "ta":
        return f"உங்கள் {label}: {value}. சரியா?"
    if lang == "mr":
        return f"तुमचा {label}: {value}. बरोबर आहे का?"
    if lang == "hinglish":
        return f"Aapka {label}: {value}. Theek hai?"
    return f"Aapka {label}: {value}. Sahi hai?"


def paperwork_ask_field_edit(label: str, lang: str) -> str:
    if lang == "ta":
        return f"சரி. உங்கள் சரியான {label} சொல்லுங்கள்."
    if lang == "mr":
        return f"ठीक आहे. तुमचा बरोबर {label} सांगा."
    if lang == "hinglish":
        return f"Theek hai. Sahi {label} bataiye."
    return f"Theek hai. Aap sahi {label} bataiye."


def paperwork_all_confirmed(reference: str, helpline: str, lang: str) -> str:
    ref_spoken = chars_spaced(reference)
    helpline_spoken = digits_spaced(helpline)
    if lang == "ta":
        return (
            f"அனைத்தும் சேமிக்கப்பட்டது.\n"
            f"குறிப்பு எண்: {ref_spoken}.\n"
            f"அடுத்த கட்டம்: மாவட்ட அலுவலகம் செல்ல வேண்டும்.\n"
            f"உதவி எண்: {helpline_spoken}."
        )
    if lang == "mr":
        return (
            f"सर्व माहिती जतन झाली.\n"
            f"नोंदणी क्रमांक: {ref_spoken}.\n"
            f"पुढची पायरी: जिल्हा कार्यालयात जावे लागेल.\n"
            f"मदत क्रमांक: {helpline_spoken}."
        )
    if lang == "hinglish":
        return (
            f"Sab save ho gaya!\n"
            f"Reference: {ref_spoken}.\n"
            f"Next step: district office jaana hai.\n"
            f"Helpline: {helpline_spoken}."
        )
    return (
        f"Sab kuch save ho gaya.\n"
        f"Reference number: {ref_spoken}.\n"
        f"Agla kadam: district office jaana hoga.\n"
        f"Helpline: {helpline_spoken}."
    )


def unknown_task_helpline(helpline: str, lang: str) -> str:
    helpline_spoken = digits_spaced(helpline)
    if lang == "ta":
        return f"இதற்கு உதவி எண்ணை அழைக்கவும்.\nஎண்: {helpline_spoken}."
    if lang == "mr":
        return f"या कामासाठी मदत क्रमांकावर संपर्क साधा.\nक्रमांक: {helpline_spoken}."
    if lang == "hinglish":
        return f"Is kaam ke liye helpline pe call karein.\nNumber: {helpline_spoken}."
    return f"Is kaam ke liye helpline pe call karein.\nNumber hai: {helpline_spoken}."


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

def receipt_ride(driver: str, plate: str, pickup: str, destination: str, fare: int, eta: int, lang: str) -> str:
    if lang == "ta":
        return (
            f"[SMS Receipt]\n"
            f"சவாரி உறுதி ஆனது.\n"
            f"புறப்படும் இடம்: {pickup}.\n"
            f"செல்லும் இடம்: {destination}.\n"
            f"ஓட்டுநர்: {driver}.\n"
            f"வண்டி: {plate}.\n"
            f"கட்டணம்: {format_amount(fare)}, நேரம்: {eta} நிமிடம்."
        )
    if lang == "mr":
        return (
            f"[SMS Receipt]\n"
            f"प्रवास नोंदणी पूर्ण झाली.\n"
            f"पिकअप: {pickup}.\n"
            f"ठिकाण: {destination}.\n"
            f"ड्रायव्हर: {driver}.\n"
            f"गाडी: {plate}.\n"
            f"भाडे: {format_amount(fare)}, वेळ: {eta} मिनिटे."
        )
    if lang == "hinglish":
        return (
            f"[SMS Receipt]\n"
            f"Ride booked!\n"
            f"Pickup: {pickup}.\n"
            f"Drop: {destination}.\n"
            f"Driver: {driver}.\n"
            f"Plate: {plate}.\n"
            f"Fare: {format_amount(fare)}, ETA: {format_eta(eta)}."
        )
    return (
        f"[SMS Receipt]\n"
        f"Aapki sawari book ho gayi.\n"
        f"Pickup: {pickup}.\n"
        f"Destination: {destination}.\n"
        f"Driver: {driver}.\n"
        f"Gaadi: {plate}.\n"
        f"Kiraya: {format_amount(fare)}, Samay: {format_eta(eta)}."
    )


def receipt_food(restaurant: str, items: list[tuple[str, int]], address: str, total: int, eta: int, lang: str) -> str:
    item_text = ", ".join(f"{name} {format_amount(price)}" for name, price in items)
    if lang == "ta":
        return (
            f"[SMS Receipt]\n"
            f"ஆர்டர் உறுதி ஆனது.\n"
            f"உணவகம்: {restaurant}.\n"
            f"உணவு: {item_text}.\n"
            f"முகவரி: {address}.\n"
            f"மொத்தம்: {format_amount(total)}, நேரம்: {eta} நிமிடம்."
        )
    if lang == "mr":
        return (
            f"[SMS Receipt]\n"
            f"ऑर्डर पक्की झाली.\n"
            f"हॉटेल: {restaurant}.\n"
            f"पदार्थ: {item_text}.\n"
            f"पत्ता: {address}.\n"
            f"एकूण: {format_amount(total)}, वेळ: {eta} मिनिटे."
        )
    if lang == "hinglish":
        return (
            f"[SMS Receipt]\n"
            f"Order confirmed!\n"
            f"Restaurant: {restaurant}.\n"
            f"Items: {item_text}.\n"
            f"Address: {address}.\n"
            f"Total: {format_amount(total)}, ETA: {format_eta(eta)}."
        )
    return (
        f"[SMS Receipt]\n"
        f"Order confirm ho gaya.\n"
        f"Restaurant: {restaurant}.\n"
        f"Items: {item_text}.\n"
        f"Address: {address}.\n"
        f"Total: {format_amount(total)}, Delivery: {format_eta(eta)}."
    )


def receipt_paperwork(name: str, card_no: str, reference: str, helpline: str, lang: str) -> str:
    card_spoken = digits_spaced(card_no)
    helpline_spoken = digits_spaced(helpline)
    if lang == "ta":
        return (
            f"[DEMO Receipt]\n"
            f"ரேஷன் கார்டு புதுப்பிப்பு.\n"
            f"பெயர்: {name}.\n"
            f"அட்டை எண்: {card_spoken}.\n"
            f"குறிப்பு எண்: {reference}.\n"
            f"உதவி எண்: {helpline_spoken}."
        )
    if lang == "mr":
        return (
            f"[DEMO Receipt]\n"
            f"रेशन कार्ड नूतनीकरण.\n"
            f"नाव: {name}.\n"
            f"कार्ड नंबर: {card_spoken}.\n"
            f"नोंदणी क्रमांक: {reference}.\n"
            f"मदत क्रमांक: {helpline_spoken}."
        )
    if lang == "hinglish":
        return (
            f"[DEMO Receipt]\n"
            f"Ration card renewal.\n"
            f"Naam: {name}.\n"
            f"Card number: {card_spoken}.\n"
            f"Reference: {reference}.\n"
            f"Helpline: {helpline_spoken}."
        )
    return (
        f"[DEMO Receipt]\n"
        f"Ration card renewal.\n"
        f"Naam: {name}.\n"
        f"Card number: {card_spoken}.\n"
        f"Reference number: {reference}.\n"
        f"Helpline: {helpline_spoken}."
    )


# ---------------------------------------------------------------------------
# Recovery & silence
# ---------------------------------------------------------------------------

def confidence_retry_narrow(slot: str, lang: str) -> str:
    if lang == "ta":
        ta_slots = {
            "pickup": "புறப்படும் இடம்",
            "destination": "செல்லும் இடம்",
            "delivery area": "டெலிவரி பகுதி",
            "restaurant": "உணவகம்",
            "item": "உணவு",
        }
        slot_label = ta_slots.get(slot.lower(), slot)
        return f"மன்னிக்கவும், {slot_label} தெளிவாக புரியவில்லை. மீண்டும் சொல்லுங்கள்."
    if lang == "mr":
        mr_slots = {
            "pickup": "पिकअप ठिकाण",
            "destination": "जाण्याचे ठिकाण",
            "delivery area": "डिलिव्हरी परिसर",
            "restaurant": "हॉटेल",
            "item": "पदार्थ",
        }
        slot_label = mr_slots.get(slot.lower(), slot)
        return f"माफ करा, {slot_label} नीट समजले नाही. पुन्हा सांगा."
    if lang == "hinglish":
        return f"Samajh nahi aaya. {slot} phir bataiye."
    return f"Thoda samajh nahi aaya. {slot} phir se bataiye."


def confidence_retry_choices(choices: list[str], lang: str) -> str:
    opts = "\n".join(f"{i+1}. {c}" for i, c in enumerate(choices[:3]))
    if lang == "ta":
        return f"இதில் ஒன்றைத் தேர்ந்தெடுங்கள்:\n{opts}"
    if lang == "mr":
        return f"यापैकी एक निवडा:\n{opts}"
    if lang == "hinglish":
        return f"In mein se chunein:\n{opts}"
    return f"In mein se koi ek chunein:\n{opts}"


def silence_reprompt(lang: str) -> str:
    if lang == "ta":
        return "அங்கே இருக்கிறீர்களா? மீண்டும் சொல்லுங்கள்."
    if lang == "mr":
        return "तुम्ही तिथे आहात का? कृपया बोला."
    if lang == "hinglish":
        return "Aap wahan hain? Kuch bataiye."
    return "Aap wahan hain? Kuch bataiye."


def silence_goodbye(lang: str) -> str:
    if lang == "ta":
        return "30 நிமிடத்தில் திரும்ப அழைக்கவும். அழைப்பை நிறுத்துகிறோம்."
    if lang == "mr":
        return "30 मिनिटात पुन्हा कॉल करा. कॉल बंद करत आहोत."
    if lang == "hinglish":
        return "30 minute mein wapas call karein. Call band kar rahe hain."
    return "30 minute mein wapas call karein. Aapki jaankari save hai."


# ---------------------------------------------------------------------------
# Drop / Resume
# ---------------------------------------------------------------------------

def resume_summary(flow: str, step: str, slots: dict, lang: str) -> str:
    if flow == "ride_flow":
        pickup = slots.get("pickup")
        destination = slots.get("destination")
        details = []
        if pickup:
            p_lbl = "புறப்படும் இடம்" if lang == "ta" else ("पिकअप" if lang == "mr" else "Pickup")
            details.append(f"{p_lbl}: {pickup}")
        if destination:
            d_lbl = "செல்லும் இடம்" if lang == "ta" else ("ठिकाण" if lang == "mr" else ("Drop" if lang == "hinglish" else "Destination"))
            details.append(f"{d_lbl}: {destination}")
        detail_line = f"\n{', '.join(details)}." if details else ""
        if lang == "ta":
            return (
                f"வணக்கம்! உங்கள் பழைய சவாரி கோரிக்கை உள்ளது."
                f"{detail_line}\n"
                f"தொடரட்டுமா?"
            )
        if lang == "mr":
            return (
                f"नमस्कार! तुमची आधीची प्रवास विनंती आहे."
                f"{detail_line}\n"
                f"सुरू ठेवू का?"
            )
        if lang == "hinglish":
            return (
                f"Namaste! Aapki pehli ride request mili."
                f"{detail_line}\n"
                f"Continue karein?"
            )
        return (
            f"Namaste! Aapki pehle wali request mili."
            f"{detail_line}\n"
            f"Jaari rakhein?"
        )
    if flow == "food_flow":
        restaurant = slots.get("restaurant")
        if lang == "ta":
            if restaurant:
                return f"வணக்கம்! உங்கள் {restaurant} ஆர்டர் உள்ளது. தொடரட்டுமா?"
            return "வணக்கம்! உங்கள் பழைய உணவு ஆர்டர் உள்ளது. தொடரட்டுமா?"
        if lang == "mr":
            if restaurant:
                return f"नमस्कार! तुमची {restaurant} ऑर्डर आहे. सुरू ठेवू का?"
            return "नमस्कार! तुमची आधीची जेवणाची ऑर्डर आहे. सुरू ठेवू का?"
        if lang == "hinglish":
            if restaurant:
                return f"Namaste! Aapka {restaurant} order tha. Continue karein?"
            return "Namaste! Aapka pehla food order tha. Continue karein?"
        if restaurant:
            return f"Namaste! Aapka {restaurant} order tha. Jaari rakhein?"
        return "Namaste! Aapka pehla khane ka order tha. Jaari rakhein?"
    if flow == "paperwork_flow":
        if lang == "ta":
            return "வணக்கம்! ரேஷன் கார்டு படிவம் தொடரட்டுமா?"
        if lang == "mr":
            return "नमस्कार! रेशन कार्ड अर्ज पुढे सुरू ठेवू का?"
        if lang == "hinglish":
            return "Namaste! Ration card renewal continue karein?"
        return "Namaste! Ration card renewal jaari rakhein?"
    if flow == "pack_flow":
        pack_title = slots.get("pack_title") or ""
        if lang == "ta":
            return "வணக்கம்! உங்கள் பழைய சேவை கோரிக்கை உள்ளது. தொடரட்டுமா?"
        if lang == "mr":
            return f"नमस्कार! तुमची आधीची {pack_title or 'सेवा'} विनंती आहे. सुरू ठेवू का?"
        if lang == "hinglish":
            return f"Namaste! Aapki {pack_title or 'service'} request mili. Continue karein?"
        return f"Namaste! Aapki {pack_title or 'service'} request mili. Jaari rakhein?"
    if lang == "ta":
        return "வணக்கம்! பழைய கோரிக்கை உள்ளது. தொடரட்டுமா?"
    if lang == "mr":
        return "नमस्कार! आधीची विनंती आहे. सुरू ठेवू का?"
    return "Namaste! Pehle wali request mili. Jaari rakhein?"


def resume_declined(lang: str) -> str:
    if lang == "ta":
        return "சரி. புதிதாக தொடங்குவோம். என்ன வேண்டும்?"
    if lang == "mr":
        return "ठीक आहे. नवीन काम सुरू करूया. काय हवे?"
    if lang == "hinglish":
        return "Theek hai. Nayi request batayein."
    return "Theek hai. Nayi request batayein."


def finish_current_first(flow: str, lang: str) -> str:
    names = {"ride_flow": "ride", "food_flow": "food order", "paperwork_flow": "ration card", "pack_flow": "service request"}
    ta_names = {"ride_flow": "சவாரி", "food_flow": "உணவு ஆர்டர்", "paperwork_flow": "ரேஷன் கார்டு", "pack_flow": "சேவை"}
    mr_names = {"ride_flow": "रिक्षा प्रवास", "food_flow": "जेवण ऑर्डर", "paperwork_flow": "रेशन कार्ड", "pack_flow": "सेवा विनंती"}
    if lang == "ta":
        name = ta_names.get(flow, "கோரிக்கையை")
        return f"முதலில் இந்த {name} முடிக்க வேண்டும். ரத்து செய்யட்டுமா?"
    if lang == "mr":
        name = mr_names.get(flow, "काम")
        return f"आधी हे {name} पूर्ण करूया. रद्द करू का?"
    name = names.get(flow, "current task")
    if lang == "hinglish":
        return f"Pehle yeh {name} finish karein. Cancel karein?"
    return f"Pehle yeh {name} poora karein. Cancel karein?"


# ---------------------------------------------------------------------------
# Cancellation, Capabilities, Coverage, and Rejection Recovery
# ---------------------------------------------------------------------------

def cancel_no_active(lang: str) -> str:
    if lang == "ta":
        return "ரத்து செய்ய செயலில் முன்பதிவு இல்லை. சவாரி, உணவு, அல்லது ரேஷன் — எது வேண்டும்?"
    if lang == "mr":
        return "रद्द करण्यासाठी कोणतीही सक्रिय नोंदणी नाही. रिक्षा, जेवण किंवा रेशन — काय हवे?"
    if lang == "hinglish":
        return "No active booking to cancel. Ride, food, ya ration card — kya chahiye?"
    return "Abhi koi active booking nahi hai. Ride, khana, ya ration card — kya chahiye?"


def cancel_draft_abandoned(lang: str) -> str:
    if lang == "ta":
        return "சரி, முடிக்காத கோரிக்கை ரத்து ஆனது. எந்த முன்பதிவும் இல்லை."
    if lang == "mr":
        return "ठीक आहे, अपूर्ण विनंती रद्द केली. कोणतीही नोंदणी झाली नाही."
    if lang == "hinglish":
        return "Theek hai, draft cancel kar diya. Koi booking nahi hui."
    return "Theek hai, adhoori request radd kar di. Koi booking nahi hui."


def cancel_already_confirmed(lang: str) -> str:
    if lang == "ta":
        return "இந்த முன்பதிவு ஏற்கனவே உறுதி ஆனது. இங்கிருந்து வெளி ரத்து செய்ய முடியாது."
    if lang == "mr":
        return "ही नोंदणी आधीच पक्की झाली आहे. बाहेरची रद्द प्रक्रिया येथून होत नाही."
    if lang == "hinglish":
        return "Booking already confirmed hai. External cancel yahan se nahi hota."
    return "Yeh booking pakki ho chuki hai. Bahar se cancel yahan nahi hota."


def capabilities_reply(lang: str) -> str:
    if lang == "ta":
        return "சவாரி, உணவு, ரேஷன் கார்டு உதவி செய்கிறேன்.\nமருத்துவமனை அல்லது காப்பீடும் கேட்கலாம்."
    if lang == "mr":
        return "मी रिक्षा, जेवण आणि रेशन कार्ड मदत करते.\nदवाखाना किंवा विमा देखील विचारू शकता."
    if lang == "hinglish":
        return "I help with rides, food, and ration card.\nYou can also ask for clinic or insurance."
    return "Main ride, khana, aur ration card mein madad karti hoon.\nClinic ya bima bhi bol sakte hain."


def coverage_reply(lang: str) -> str:
    if lang == "ta":
        return "இந்த டெமோ இந்திராபுரம் இடங்களுக்கு மட்டுமே.\nமந்திர், மெட்ரோ, ரயில் நிலையம், கடை, அல்லது கேட்."
    if lang == "mr":
        return "हा डेमो फक्त इंदिरापुरम भागासाठी आहे.\nमंदिर, मेट्रो, रेल्वे स्टेशन, दुकान किंवा गेट."
    if lang == "hinglish":
        return "This demo covers Indirapuram landmarks only.\nMandir, Metro, Railway Station, Dukaan, or Gate."
    return "Demo sirf Indirapuram landmarks ke liye hai.\nMandir, Metro, Railway Station, Dukaan, ya Gate."


def ride_unknown_place_choices(landmarks: list[str], lang: str) -> str:
    opts = "\n".join(f"{i+1}. {lm}" for i, lm in enumerate(landmarks[:3]))
    if lang == "ta":
        return f"இந்த இடம் டெமோ பட்டியலில் இல்லை.\nஇதில் ஒன்றைத் தேர்ந்தெடுங்கள்:\n{opts}"
    if lang == "mr":
        return f"हे ठिकाण डेमो यादीत नाही.\nयापैकी एक निवडा:\n{opts}"
    if lang == "hinglish":
        return f"Yeh jagah demo list mein nahi mili.\nIn mein se chunein:\n{opts}"
    return f"Yeh jagah demo list mein nahi mili.\nIn mein se chunein:\n{opts}"


def ride_none_of_these_rejected(lang: str) -> str:
    if lang == "ta":
        return "இந்த இடம் டெமோ பட்டியலில் இல்லை. சவாரி பதிவு இல்லை.\nவேறு இடம் அல்லது ரத்து சொல்லுங்கள்."
    if lang == "mr":
        return "हे ठिकाण डेमो यादीत नाही. रिक्षा बुक नाही.\nदुसरे ठिकाण किंवा रद्द सांगा."
    if lang == "hinglish":
        return "Yeh jagah demo list mein nahi hai. Ride book nahi hui.\nDoosra landmark ya cancel bolein."
    return "Yeh jagah demo list mein nahi hai. Ride book nahi hui.\nDoosra landmark ya cancel bolein."


def ride_wait_pending(lang: str) -> str:
    if lang == "ta":
        return "சரி, காத்திருக்கிறேன். தயாரானதும் ஆம் அல்லது ரத்து என்று சொல்லுங்கள்."
    if lang == "mr":
        return "ठीक आहे, मी थांबते. तयार झाल्यावर होय किंवा रद्द सांगा."
    if lang == "hinglish":
        return "Theek hai, main rukti hoon. Taiyaar ho toh haan ya cancel bolein."
    return "Theek hai, main rukti hoon. Taiyaar hone par haan ya cancel bolein."


def ride_vehicle_preference_ack(vehicle: str, lang: str) -> str:
    if lang == "ta":
        v = "ஆட்டோ" if vehicle == "auto" else "கார்"
        return f"சரி, {v}வில் செல்லலாம்."
    if lang == "mr":
        v = "रिक्षा" if vehicle == "auto" else "गाडी"
        return f"ठीक आहे, {v}ने जाऊया."
    return f"Theek hai, {vehicle} se chalenge."


def ride_pickup_prompt_with_choices(landmarks: list[str], lang: str) -> str:
    opts = "\n".join(f"{i+1}. {lm}" for i, lm in enumerate(landmarks[:3]))
    if lang == "ta":
        return f"எங்கிருந்து ஏற வேண்டும்?\n{opts}"
    if lang == "mr":
        return f"पिकअप कुठून घ्यायचे?\n{opts}"
    return f"Pickup kahan se karein?\n{opts}"


def ride_dest_saved_ask_pickup(destination: str, lang: str) -> str:
    if lang == "ta":
        return f"சரி, {destination} செல்ல வேண்டும்.\nஎங்கிருந்து ஏற வேண்டும்?"
    if lang == "mr":
        return f"ठीक आहे, {destination} ला जायचे आहे.\nपिकअप कुठून घ्यायचे?"
    return f"Theek hai, {destination} jaana hai.\nPickup kahan se karein?"


def ride_vehicle_preference_note(vehicle: str, lang: str) -> str:
    if lang == "ta":
        v = "ஆட்டோ" if vehicle == "auto" else "கார்"
        return f"நீங்கள் {v} கேட்டீர்கள்."
    if lang == "mr":
        v = "रिक्षा" if vehicle == "auto" else "गाडी"
        return f"तुम्ही {v} सांगितले होते."
    return f"Aapne {vehicle} kaha tha."


def tentative_choice_confirm(label: str, lang: str) -> str:
    if lang == "ta":
        return f"உங்களுக்கு {label} வேண்டுமா, சரியா?"
    if lang == "mr":
        return f"तुम्हाला {label} हवे आहे का?"
    if lang == "hi":
        return f"आपको {label} चाहिए, सही है?"
    return f"Aapko {label} chahiye, sahi hai?"


def choice_keypad_recovery(choices: list[str], lang: str) -> str:
    opts = ", ".join(f"{i + 1} ({c})" for i, c in enumerate(choices[:3]))
    if lang == "ta":
        return f"குரல் தெளிவாக இல்லை. விசைப்பலகையில் {opts} அழுத்தவும்."
    if lang == "mr":
        return f"आवाज स्पष्ट आला नाही. कीपॅडवर {opts} दाबा."
    if lang == "hi":
        return f"आवाज़ साफ नहीं आई। कीपैड पर {opts} दबाइए।"
    return f"Awaaz saaf nahi aayi. Keypad par {opts} dabaiye."
