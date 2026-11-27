"""
All response templates for Hindi, Hinglish, and Tamil.
Every string is validated to ≤15 spoken words per sentence.
Templates use {slot} placeholders — filled by engine.py.

Convention: functions return strings ready for TTS / display.
No external calls ever made here.
"""
from __future__ import annotations
from .formatter import digits_spaced, chars_spaced, format_amount, format_eta

# ---------------------------------------------------------------------------
# Opening
# ---------------------------------------------------------------------------

OPENING = "Namaste! வணக்கம்!"

def greeting_known(name: str, lang: str) -> str:
    if lang == "ta":
        return f"Namaste! வணக்கம்! {name} அவர்களே, நான் எப்படி உதவலாம்?"
    if lang == "hinglish":
        return f"Namaste! வணக்கம்! {name} bhai, kya help chahiye?"
    return f"Namaste! வணக்கம்! {name} ji, kaise madad karun aapki?"


def greeting_unknown(lang: str) -> str:
    if lang == "ta":
        return "வணக்கம்! உங்கள் பெயர் என்ன?"
    if lang == "hinglish":
        return "Namaste! வணக்கம்! Aapka naam kya hai?"
    return "Namaste! வணக்கம்! Aapka naam kya hai, ji?"


def ask_service(lang: str) -> str:
    if lang == "ta":
        return "சவாரி, உணவு, அல்லது ration card — எது வேண்டும்?"
    if lang == "hinglish":
        return "Ride, food, ya paperwork — kya chahiye?"
    return "Aapko kya chahiye? Ride, khana, ya koi kagaz?"


# ---------------------------------------------------------------------------
# Ride flow
# ---------------------------------------------------------------------------

def ride_ask_pickup(lang: str) -> str:
    if lang == "ta":
        return "சரி. எங்கிருந்து ஏற வேண்டும்?"
    if lang == "hinglish":
        return "Theek hai. Kahan se pickup karein?"
    return "Theek hai. Aap kahan se sawaar honge?"


def ride_ask_pickup_landmark(lang: str) -> str:
    """When pickup is vague — ask for a nearby landmark."""
    if lang == "ta":
        return "அருகில் உள்ள இடத்தின் பெயர் சொல்லுங்கள்."
    if lang == "hinglish":
        return "Koi nearby landmark bataiye — jaise mandir ya station."
    return "Koi paas ka landmark bataiye — jaise mandir ya station."


def ride_obscured_retry(lang: str) -> str:
    """First obscured pickup → narrower question."""
    if lang == "ta":
        return "மன்னிக்கவும், தெளிவாக புரியவில்லை. அருகில் என்ன இடம் உள்ளது?"
    if lang == "hinglish":
        return "Samajh nahi aaya. Paas mein kya landmark hai?"
    return "Samajh nahi aaya. Aapke paas kaunsa landmark hai?"


def ride_offer_landmarks(landmarks: list[str], lang: str) -> str:
    """Second obscured pickup → offer exactly two numbered landmarks."""
    if lang == "ta":
        opts = "\n".join(f"{i+1}. {lm}" for i, lm in enumerate(landmarks[:2]))
        return f"இந்த இரண்டில் எது அருகில் உள்ளது?\n{opts}"
    opts = "\n".join(f"{i+1}. {lm}" for i, lm in enumerate(landmarks[:2]))
    if lang == "hinglish":
        return f"In mein se kaunsa paas hai?\n{opts}"
    return f"In mein se kaunsa landmark paas hai?\n{opts}"


def ride_ask_destination(lang: str) -> str:
    if lang == "ta":
        return "சரி. எங்கே போக வேண்டும்?"
    if lang == "hinglish":
        return "Theek hai. Kahan jaana hai?"
    return "Theek hai. Aap kahan jaana chahte hain?"


def ride_ambiguous_destination(matches: list[str], lang: str) -> str:
    opts = "\n".join(f"{i+1}. {m}" for i, m in enumerate(matches[:2]))
    if lang == "ta":
        return f"இரண்டு இடங்கள் உள்ளன, எது சரி?\n{opts}"
    if lang == "hinglish":
        return f"Do options hain, kaunsa sahi hai?\n{opts}"
    return f"Do jagah mil rahi hain, kaunsi sahi hai?\n{opts}"


def ride_quote_options(rides: list, lang: str) -> str:
    """List ride options with fare and ETA — max 3."""
    lines = []
    for i, r in enumerate(rides[:3]):
        lines.append(f"{i+1}. {r.type.capitalize()} — {format_amount(r.fare)}, {format_eta(r.eta_minutes)}")
    opts = "\n".join(lines)
    if lang == "ta":
        return f"கீழே உள்ள வாகனங்கள் உள்ளன:\n{opts}\nஏது வேண்டும்?"
    if lang == "hinglish":
        return f"Options yeh hain:\n{opts}\nKaunsa lena hai?"
    return f"Yeh options hain:\n{opts}\nKaunsa lena chahenge aap?"


def ride_confirm_read_back(pickup: str, destination: str, ride_type: str, fare: int, lang: str) -> str:
    if lang == "ta":
        return (
            f"சரி, details இப்படி உள்ளது.\n"
            f"புறப்படும் இடம்: {pickup}.\n"
            f"செல்லும் இடம்: {destination}.\n"
            f"வாகனம்: {ride_type.capitalize()}, கட்டணம் {format_amount(fare)}.\n"
            f"Book செய்யட்டுமா?"
        )
    if lang == "hinglish":
        return (
            f"Details yeh hai.\n"
            f"Pickup: {pickup}.\n"
            f"Drop: {destination}.\n"
            f"{ride_type.capitalize()}, {format_amount(fare)}.\n"
            f"Book karun?"
        )
    return (
        f"Yeh rahi details.\n"
        f"Pickup: {pickup}.\n"
        f"Destination: {destination}.\n"
        f"{ride_type.capitalize()}, {format_amount(fare)}.\n"
        f"Book karun, aap ke liye?"
    )


def ride_booked(driver: str, plate: str, eta: int, lang: str) -> str:
    plate_spoken = chars_spaced(plate)
    if lang == "ta":
        return (
            f"Book ஆகிவிட்டது!\n"
            f"Driver {driver} வருகிறார்.\n"
            f"வண்டி எண்: {plate_spoken}.\n"
            f"{format_eta(eta)} இல் வருவார்."
        )
    if lang == "hinglish":
        return (
            f"Booked!\n"
            f"Driver {driver} aa raha hai.\n"
            f"Plate: {plate_spoken}.\n"
            f"{format_eta(eta)} mein aayega."
        )
    return (
        f"Booking ho gayi!\n"
        f"Driver {driver} aa rahe hain.\n"
        f"Gaadi ka number: {plate_spoken}.\n"
        f"{format_eta(eta)} mein aayenge."
    )


def already_booked(lang: str) -> str:
    if lang == "ta":
        return "இந்த சவாரி ஏற்கனவே book ஆகிவிட்டது."
    if lang == "hinglish":
        return "Yeh ride pehle se book ho chuki hai."
    return "Yeh sawari pehle se book ho chuki hai."


# ---------------------------------------------------------------------------
# Food flow
# ---------------------------------------------------------------------------

def food_ask_area(lang: str) -> str:
    if lang == "ta":
        return "சரி. எந்த பகுதியில் delivery வேண்டும்?"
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
        return f"இந்த உணவகங்கள் உள்ளன:\n{opts}\nஏது வேண்டும்?"
    if lang == "hinglish":
        return f"Yeh restaurants hain:\n{opts}\nKahan se mangaana hai?"
    return f"Yeh restaurants hain:\n{opts}\nKahan se mangana chahenge?"


def food_ask_items(restaurant: str, lang: str) -> str:
    if lang == "ta":
        return f"{restaurant} தேர்ந்தெடுத்தீர்கள். என்ன வேண்டும்?"
    if lang == "hinglish":
        return f"{restaurant} select kiya. Kya order karein?"
    return f"{restaurant} choose kiya. Kya mangana chahenge aap?"


def food_menu_list(menu: list, lang: str) -> str:
    lines = []
    for i, mi in enumerate(menu[:3]):
        lines.append(f"{i+1}. {mi.item} — {format_amount(mi.price)}")
    opts = "\n".join(lines)
    if lang == "ta":
        return f"Menu:\n{opts}"
    return f"Menu:\n{opts}"


def food_cart_update(items: list[tuple[str, int]], total: int, lang: str) -> str:
    item_text = ", ".join(f"{name} {format_amount(price)}" for name, price in items)
    if lang == "ta":
        return f"Cart: {item_text}. மொத்தம் {format_amount(total)}. வேறு ஏதாவது வேண்டுமா?"
    if lang == "hinglish":
        return f"Cart: {item_text}. Total {format_amount(total)}. Kuch aur?"
    return f"Abhi cart mein hai: {item_text}. Total {format_amount(total)}. Kuch aur chahiye?"


def food_ask_address(lang: str) -> str:
    if lang == "ta":
        return "Delivery எங்கே அனுப்பட்டும்? முகவரி சொல்லுங்கள்."
    if lang == "hinglish":
        return "Delivery kahan bhejein? Address bataiye."
    return "Delivery kahan karein? Apna address bataiye."


def food_confirm_read_back(restaurant: str, items: list[tuple[str, int]], address: str, total: int, eta: int, lang: str) -> str:
    item_text = ", ".join(f"{name} {format_amount(price)}" for name, price in items)
    if lang == "ta":
        return (
            f"Order details:\n"
            f"உணவகம்: {restaurant}.\n"
            f"Items: {item_text}.\n"
            f"முகவரி: {address}.\n"
            f"மொத்தம்: {format_amount(total)}.\n"
            f"வரும் நேரம்: {format_eta(eta)}.\n"
            f"Order confirm செய்யட்டுமா?"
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
        return f"Order ஆகிவிட்டது! {restaurant} இருந்து {format_eta(eta)} இல் வரும்."
    if lang == "hinglish":
        return f"Order ho gaya! {restaurant} se {format_eta(eta)} mein aayega."
    return f"Order ho gaya! {restaurant} se {format_eta(eta)} mein aayega."


# ---------------------------------------------------------------------------
# Paperwork flow
# ---------------------------------------------------------------------------

def paperwork_confirm_intent(lang: str) -> str:
    if lang == "ta":
        return "Ration card renewal confirm செய்யட்டுமா?"
    if lang == "hinglish":
        return "Ration card renewal karna hai, confirm karun?"
    return "Ration card renewal karna hai aapko? Confirm karein?"


def paperwork_field_question(label: str, value: str, lang: str) -> str:
    """Ask caller to confirm one field."""
    if lang == "ta":
        return f"உங்கள் {label}: {value}. சரியா?"
    if lang == "hinglish":
        return f"Aapka {label}: {value}. Theek hai?"
    return f"Aapka {label}: {value}. Sahi hai?"


def paperwork_all_confirmed(reference: str, helpline: str, lang: str) -> str:
    ref_spoken = chars_spaced(reference)
    helpline_spoken = digits_spaced(helpline)
    if lang == "ta":
        return (
            f"அனைத்தும் save ஆகிவிட்டது.\n"
            f"Reference number: {ref_spoken}.\n"
            f"அடுத்த கட்டம்: district office போக வேண்டும்.\n"
            f"Helpline: {helpline_spoken}."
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
        return f"இதற்கு helpline: {helpline_spoken} என்று அழைக்கவும்."
    if lang == "hinglish":
        return f"Is kaam ke liye helpline pe call karein: {helpline_spoken}."
    return f"Is kaam ke liye helpline pe call karein: {helpline_spoken}."


# ---------------------------------------------------------------------------
# Receipts
# ---------------------------------------------------------------------------

def receipt_ride(driver: str, plate: str, pickup: str, destination: str, fare: int, eta: int, lang: str) -> str:
    plate_spoken = chars_spaced(plate)
    if lang == "ta":
        return (
            f"[SMS Receipt]\n"
            f"சவாரி book ஆகிவிட்டது.\n"
            f"புறப்படும் இடம்: {pickup}.\n"
            f"செல்லும் இடம்: {destination}.\n"
            f"Driver: {driver}, வண்டி: {plate_spoken}.\n"
            f"கட்டணம்: {format_amount(fare)}, வரும் நேரம்: {format_eta(eta)}."
        )
    if lang == "hinglish":
        return (
            f"[SMS Receipt]\n"
            f"Ride booked!\n"
            f"Pickup: {pickup}.\n"
            f"Drop: {destination}.\n"
            f"Driver: {driver}, Plate: {plate_spoken}.\n"
            f"Fare: {format_amount(fare)}, ETA: {format_eta(eta)}."
        )
    return (
        f"[SMS Receipt]\n"
        f"Aapki sawari book ho gayi.\n"
        f"Pickup: {pickup}.\n"
        f"Destination: {destination}.\n"
        f"Driver: {driver}, Gaadi: {plate_spoken}.\n"
        f"Kiraya: {format_amount(fare)}, Samay: {format_eta(eta)}."
    )


def receipt_food(restaurant: str, items: list[tuple[str, int]], address: str, total: int, eta: int, lang: str) -> str:
    item_text = ", ".join(f"{name} {format_amount(price)}" for name, price in items)
    if lang == "ta":
        return (
            f"[SMS Receipt]\n"
            f"Order confirm.\n"
            f"உணவகம்: {restaurant}.\n"
            f"Items: {item_text}.\n"
            f"முகவரி: {address}.\n"
            f"மொத்தம்: {format_amount(total)}, வரும் நேரம்: {format_eta(eta)}."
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
    ref_spoken = chars_spaced(reference)
    helpline_spoken = digits_spaced(helpline)
    if lang == "ta":
        return (
            f"[DEMO Receipt]\n"
            f"Ration card renewal.\n"
            f"பெயர்: {name}.\n"
            f"Card எண்: {card_spoken}.\n"
            f"Reference: {ref_spoken}.\n"
            f"Helpline: {helpline_spoken}."
        )
    if lang == "hinglish":
        return (
            f"[DEMO Receipt]\n"
            f"Ration card renewal.\n"
            f"Naam: {name}.\n"
            f"Card number: {card_spoken}.\n"
            f"Reference: {ref_spoken}.\n"
            f"Helpline: {helpline_spoken}."
        )
    return (
        f"[DEMO Receipt]\n"
        f"Ration card renewal.\n"
        f"Naam: {name}.\n"
        f"Card number: {card_spoken}.\n"
        f"Reference number: {ref_spoken}.\n"
        f"Helpline: {helpline_spoken}."
    )


# ---------------------------------------------------------------------------
# Recovery & silence
# ---------------------------------------------------------------------------

def confidence_retry_narrow(slot: str, lang: str) -> str:
    if lang == "ta":
        return f"மன்னிக்கவும், {slot} தெளிவாக புரியவில்லை. மீண்டும் சொல்லுங்கள்."
    if lang == "hinglish":
        return f"Samajh nahi aaya. {slot} phir bataiye."
    return f"Thoda samajh nahi aaya. {slot} phir se bataiye."


def confidence_retry_choices(choices: list[str], lang: str) -> str:
    opts = "\n".join(f"{i+1}. {c}" for i, c in enumerate(choices[:3]))
    if lang == "ta":
        return f"இந்த options இல் ஒன்று தேர்ந்தெடுங்கள்:\n{opts}"
    if lang == "hinglish":
        return f"In mein se chunein:\n{opts}"
    return f"In mein se koi ek chunein:\n{opts}"


def silence_reprompt(lang: str) -> str:
    if lang == "ta":
        return "அங்கே இருக்கிறீர்களா? மீண்டும் சொல்லுங்கள்."
    if lang == "hinglish":
        return "Aap wahan hain? Kuch bataiye."
    return "Aap wahan hain? Kuch bataiye."


def silence_goodbye(lang: str) -> str:
    if lang == "ta":
        return "30 நிமிடத்தில் திரும்ப அழைக்கவும். அழைப்பை நிறுத்துகிறோம்."
    if lang == "hinglish":
        return "30 minute mein wapas call karein. Call band kar rahe hain."
    return "30 minute mein wapas call karein. Aapki jaankari save hai."


# ---------------------------------------------------------------------------
# Drop / Resume
# ---------------------------------------------------------------------------

def resume_summary(flow: str, step: str, slots: dict, lang: str) -> str:
    if flow == "ride_flow":
        pickup = slots.get("pickup", "?")
        destination = slots.get("destination", "?")
        if lang == "ta":
            return (
                f"வணக்கம்! உங்கள் பழைய சவாரி request இருக்கிறது.\n"
                f"Pickup: {pickup}, Destination: {destination}.\n"
                f"தொடரட்டுமா?"
            )
        if lang == "hinglish":
            return (
                f"Namaste! Aapki pehli ride request mili.\n"
                f"Pickup: {pickup}, Drop: {destination}.\n"
                f"Continue karein?"
            )
        return (
            f"Namaste! Aapki pehle wali request mili.\n"
            f"Pickup: {pickup}, Destination: {destination}.\n"
            f"Jaari rakhein?"
        )
    if flow == "food_flow":
        restaurant = slots.get("restaurant", "?")
        if lang == "ta":
            return f"உங்கள் {restaurant} order இருக்கிறது. தொடரட்டுமா?"
        if lang == "hinglish":
            return f"Aapka {restaurant} order tha. Continue karein?"
        return f"Aapka {restaurant} order tha. Jaari rakhein?"
    if flow == "paperwork_flow":
        if lang == "ta":
            return "Ration card renewal form தொடரட்டுமா?"
        if lang == "hinglish":
            return "Ration card renewal continue karein?"
        return "Ration card renewal jaari rakhein?"
    if lang == "ta":
        return "பழைய request இருக்கிறது. தொடரட்டுமா?"
    return "Pehle wali request mili. Jaari rakhein?"


def resume_declined(lang: str) -> str:
    if lang == "ta":
        return "சரி. புதிதாக தொடங்குவோம். என்ன வேண்டும்?"
    if lang == "hinglish":
        return "Theek hai. Nayi request batayein."
    return "Theek hai. Nayi request batayein."


def finish_current_first(flow: str, lang: str) -> str:
    names = {"ride_flow": "ride", "food_flow": "food order", "paperwork_flow": "ration card"}
    name = names.get(flow, "current task")
    if lang == "ta":
        return f"முதலில் இந்த {name} முடிக்க வேண்டும். Cancel செய்யட்டுமா?"
    if lang == "hinglish":
        return f"Pehle yeh {name} finish karein. Cancel karein?"
    return f"Pehle yeh {name} poora karein. Cancel karein?"
