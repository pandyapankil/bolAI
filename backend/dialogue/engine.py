"""
Pure-Python dialogue state machine.
Implements all SPEC §2–4 rules deterministically.
No external API calls. All content from fixtures.json.
"""
from __future__ import annotations
import uuid
import time
from typing import Optional

from .models import DialogueSession, DialogueState
from .fixtures_loader import (
    LANDMARKS, RIDES, RESTAURANTS, DRIVER, PAPERWORK, PAPERWORK_FIELDS,
    PAPERWORK_LABELS, PAPERWORK_LABELS_TAMIL,
    resolve_landmark, ambiguous_landmarks, is_vague_pickup,
    resolve_restaurant, resolve_ride,
    find_caller_by_phone, find_caller_by_name,
    CallerProfile,
)
from .language import update_session_language, is_explicit_tamil_switch
from .formatter import digits_spaced, chars_spaced
from . import nlu
from . import templates as T


# ---------------------------------------------------------------------------
# TurnResult
# ---------------------------------------------------------------------------

class TurnResult:
    def __init__(self, reply: str, session: DialogueSession,
                 receipt: Optional[dict] = None,
                 sms: Optional[str] = None,
                 ration_draft: Optional[dict] = None,
                 callback_record: Optional[dict] = None,
                 call_ended: bool = False):
        self.reply = reply
        self.session = session
        self.receipt = receipt
        self.sms = sms
        self.ration_draft = ration_draft
        self.callback_record = callback_record
        self.call_ended = call_ended


# ---------------------------------------------------------------------------
# DialogueEngine
# ---------------------------------------------------------------------------

class DialogueEngine:
    """
    One instance per application. Stateless across calls — session objects
    carry all state. The engine is called per-turn via process_turn().
    """

    def __init__(self):
        pass

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def start_call(self, caller_phone: str, dropped_session: Optional[dict] = None) -> TurnResult:
        """
        Called when a new call begins (or a redial arrives).
        Returns opening greeting and either routes to resume_after_drop or greeting state.
        """
        session = self._make_session(caller_phone, dropped_session)
        reply = self._opening_greeting(session, is_redial=(dropped_session is not None))
        return TurnResult(reply=reply, session=session)

    def process_turn(self, session: DialogueSession, text: str,
                     confidence: Optional[float] = None,
                     is_obscured: bool = False) -> TurnResult:
        """Main dispatcher for every caller utterance."""
        session.touch()

        # Compute confidence if not provided
        if confidence is None:
            confidence = nlu.compute_confidence(text, is_obscured=is_obscured)

        # Update language from this turn's input
        new_lang, switched = update_session_language(text, session.language)
        if switched:
            session.language = new_lang

        lang = session.language

        # Route to current state handler
        state = session.state
        if state == DialogueState.GREETING:
            return self._handle_greeting(session, text, confidence)
        if state == DialogueState.RESUME_AFTER_DROP:
            return self._handle_resume(session, text, confidence)
        if state == DialogueState.RIDE_FLOW:
            return self._handle_ride(session, text, confidence, is_obscured)
        if state == DialogueState.FOOD_FLOW:
            return self._handle_food(session, text, confidence)
        if state == DialogueState.PAPERWORK_FLOW:
            return self._handle_paperwork(session, text, confidence)
        if state == DialogueState.RECOVERY:
            return self._handle_recovery(session, text, confidence)

        # Fallback: ask what they need
        return TurnResult(reply=T.ask_service(lang), session=session)

    def process_silence_timeout(self, session: DialogueSession) -> TurnResult:
        """Called when the 5-second silence timer fires."""
        session.silence_timeout_count += 1
        lang = session.language
        if session.silence_timeout_count == 1:
            reply = T.silence_reprompt(lang)
            return TurnResult(reply=reply, session=session)
        else:
            # 2nd timeout: goodbye, save callback, end call
            reply = T.silence_goodbye(lang)
            callback = {
                "caller_phone": session.caller_phone,
                "caller_name": session.caller_name,
                "language": lang,
                "pending_step": f"{session.active_flow or 'greeting'}:{session.sub_step}",
                "reason": "double_silence_timeout",
            }
            session.dropped_at = time.time()
            return TurnResult(reply=reply, session=session,
                              callback_record=callback, call_ended=True)

    def process_interrupt(self, session: DialogueSession) -> TurnResult:
        """Called when caller interrupts playback."""
        # In text mode this is a no-op — the engine just returns current prompt
        lang = session.language
        return TurnResult(reply="[Playback stopped]", session=session)

    def process_drop(self, session: DialogueSession) -> TurnResult:
        """Save dropped-call state (called by session_manager on call drop)."""
        session.dropped_at = time.time()
        return TurnResult(reply="[Call dropped — state saved 30 minutes]",
                          session=session, call_ended=True)

    # -----------------------------------------------------------------------
    # Session factory
    # -----------------------------------------------------------------------

    def _make_session(self, caller_phone: str,
                      dropped_session: Optional[dict]) -> DialogueSession:
        caller = find_caller_by_phone(caller_phone)
        lang = "hi"
        if caller:
            lang = caller.lang_code

        if dropped_session:
            # Restore session from drop record
            s = DialogueSession(
                session_id=str(uuid.uuid4()),
                caller_phone=caller_phone,
                caller_name=dropped_session.get("caller_name") or (caller.name if caller else None),
                language=dropped_session.get("language", lang),
                state=DialogueState.RESUME_AFTER_DROP,
                active_flow=dropped_session.get("active_flow"),
                sub_step=dropped_session.get("sub_step", "start"),
                pickup=dropped_session.get("pickup"),
                destination=dropped_session.get("destination"),
                ride_type=dropped_session.get("ride_type"),
                booking_committed=dropped_session.get("booking_committed", False),
                restaurant=dropped_session.get("restaurant"),
                cart=dropped_session.get("cart", []),
                delivery_address=dropped_session.get("delivery_address"),
                paper_field_index=dropped_session.get("paper_field_index", 0),
                resumed=False,
            )
            return s

        s = DialogueSession(
            session_id=str(uuid.uuid4()),
            caller_phone=caller_phone,
            caller_name=caller.name if caller else None,
            language=lang,
            state=DialogueState.GREETING,
            sub_step="start",
        )
        return s

    # -----------------------------------------------------------------------
    # Opening greeting
    # -----------------------------------------------------------------------

    def _opening_greeting(self, session: DialogueSession, is_redial: bool = False) -> str:
        lang = session.language
        opening = T.OPENING + " "

        if is_redial:
            # Will be followed by resume summary in RESUME_AFTER_DROP handler
            if session.caller_name:
                return opening + T.resume_summary(
                    session.active_flow or "",
                    session.sub_step,
                    self._session_slots(session),
                    lang
                )
            return opening + T.resume_summary(
                session.active_flow or "", session.sub_step,
                self._session_slots(session), lang
            )

        if session.caller_name:
            return T.greeting_known(session.caller_name, lang)
        return T.greeting_unknown(lang)

    # -----------------------------------------------------------------------
    # GREETING state
    # -----------------------------------------------------------------------

    def _handle_greeting(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language
        t = text.strip().lower()

        # If we don't know the name yet, treat this as name response
        if not session.caller_name:
            # Try to match against known callers
            caller = find_caller_by_name(text.strip())
            if caller:
                session.caller_name = caller.name
                session.language = caller.lang_code
                lang = session.language
            else:
                # Accept whatever name they gave
                session.caller_name = text.strip().title() or "Caller"
            # Now ask what they need
            reply = T.ask_service(lang)
            session.sub_step = "ask_service"
            return TurnResult(reply=reply, session=session)

        # They already have a name — detect intent
        return self._route_intent(session, text, confidence)

    # -----------------------------------------------------------------------
    # RESUME_AFTER_DROP state
    # -----------------------------------------------------------------------

    def _handle_resume(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        if nlu.is_affirmative(text):
            if not session.resumed:
                # First yes: consent to resume — restore to pending step
                session.resumed = True
                return self._resume_to_pending_step(session)
            else:
                # Second yes: booking approval — handled by the sub-flow
                session.state = DialogueState(session.active_flow or "ride_flow")
                return self.process_turn(session, text)

        if nlu.is_negative(text):
            # Decline — start fresh
            session.active_flow = None
            session.state = DialogueState.GREETING
            session.sub_step = "ask_service"
            return TurnResult(reply=T.resume_declined(lang), session=session)

        # Unclear — re-ask
        slots = self._session_slots(session)
        reply = T.resume_summary(session.active_flow or "", session.sub_step, slots, lang)
        return TurnResult(reply=reply, session=session)

    def _resume_to_pending_step(self, session: DialogueSession) -> TurnResult:
        """
        After first resume consent, return to whatever step was pending.
        For ride: re-enter ride_flow at confirm_booking (read back + "Book karun?")
        For food: re-enter food_flow at confirm_order
        For paperwork: re-enter paperwork_flow at current field
        """
        lang = session.language
        flow = session.active_flow or "ride_flow"
        session.state = DialogueState(flow)

        if flow == "ride_flow":
            session.sub_step = "confirm_booking"
            ride = resolve_ride(session.ride_type or "auto")
            if ride and session.pickup and session.destination:
                reply = T.ride_confirm_read_back(
                    session.pickup, session.destination,
                    ride.type, ride.fare, lang
                )
            else:
                reply = T.ride_ask_pickup(lang)
                session.sub_step = "ask_pickup"
            return TurnResult(reply=reply, session=session)

        if flow == "food_flow":
            session.sub_step = "confirm_order"
            if session.restaurant and session.cart and session.delivery_address:
                rest = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                eta = rest.prep_minutes if rest else 30
                reply = T.food_confirm_read_back(
                    session.restaurant, session.cart_as_tuples(),
                    session.delivery_address, session.cart_total(), eta, lang
                )
            else:
                reply = T.food_ask_area(lang)
                session.sub_step = "ask_area"
            return TurnResult(reply=reply, session=session)

        if flow == "paperwork_flow":
            session.sub_step = f"confirm_field_{session.paper_field_index}"
            reply = self._paperwork_field_question(session)
            return TurnResult(reply=reply, session=session)

        # Fallback
        session.sub_step = "ask_service"
        return TurnResult(reply=T.ask_service(lang), session=session)

    # -----------------------------------------------------------------------
    # Intent router (from greeting or unknown state)
    # -----------------------------------------------------------------------

    def _route_intent(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language
        intent = nlu.detect_intent(text)

        # Task-switch guard
        if session.active_flow and intent in ("ride", "food", "paperwork"):
            flow_intent_map = {"ride_flow": "ride", "food_flow": "food", "paperwork_flow": "paperwork"}
            if flow_intent_map.get(session.active_flow) != intent:
                reply = T.finish_current_first(session.active_flow, lang)
                session.pending_cancel_confirm = True
                return TurnResult(reply=reply, session=session)

        if intent == "ride":
            session.state = DialogueState.RIDE_FLOW
            session.active_flow = "ride_flow"
            session.sub_step = "ask_pickup"
            return TurnResult(reply=T.ride_ask_pickup(lang), session=session)

        if intent == "food":
            session.state = DialogueState.FOOD_FLOW
            session.active_flow = "food_flow"
            session.sub_step = "ask_area"
            return TurnResult(reply=T.food_ask_area(lang), session=session)

        if intent == "paperwork":
            session.state = DialogueState.PAPERWORK_FLOW
            session.active_flow = "paperwork_flow"
            session.sub_step = "confirm_intent"
            return TurnResult(reply=T.paperwork_confirm_intent(lang), session=session)

        # Unknown
        helpline = PAPERWORK["helpline"]
        return TurnResult(reply=T.unknown_task_helpline(helpline, lang), session=session)

    # -----------------------------------------------------------------------
    # RIDE_FLOW
    # -----------------------------------------------------------------------

    def _handle_ride(self, session: DialogueSession, text: str,
                     confidence: float, is_obscured: bool) -> TurnResult:
        lang = session.language
        step = session.sub_step

        # --- ask_pickup ---
        if step == "ask_pickup":
            return self._ride_handle_pickup(session, text, confidence, is_obscured)

        # --- ask_destination ---
        if step == "ask_destination":
            return self._ride_handle_destination(session, text, confidence)

        # --- select_vehicle ---
        if step == "select_vehicle":
            return self._ride_handle_vehicle_select(session, text, confidence)

        # --- confirm_booking ---
        if step == "confirm_booking":
            return self._ride_handle_confirm(session, text, confidence)

        # Fallback: re-ask pickup
        session.sub_step = "ask_pickup"
        return TurnResult(reply=T.ride_ask_pickup(lang), session=session)

    def _ride_handle_pickup(self, session: DialogueSession, text: str,
                            confidence: float, is_obscured: bool) -> TurnResult:
        lang = session.language

        # Low confidence ladder
        if confidence < 0.7 or is_obscured:
            session.obscured_pickup_count += 1
            session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
            count = session.obscured_pickup_count

            if count == 1:
                reply = T.ride_obscured_retry(lang)
            else:
                # 2nd+ obscured: offer two landmarks
                landmark_names = [lm.name for lm in LANDMARKS[:2]]
                reply = T.ride_offer_landmarks(landmark_names, lang)
                session.pending_choices = LANDMARKS[:2]
                session.pending_slot = "pickup_choice"
            return TurnResult(reply=reply, session=session)

        # Vague pickup
        if is_vague_pickup(text):
            session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
            if session.slot_retry_counts.get("pickup", 0) >= 2:
                landmark_names = [lm.name for lm in LANDMARKS[:2]]
                reply = T.ride_offer_landmarks(landmark_names, lang)
                session.pending_choices = LANDMARKS[:2]
                session.pending_slot = "pickup_choice"
            else:
                reply = T.ride_ask_pickup_landmark(lang)
            return TurnResult(reply=reply, session=session)

        # Try to handle numbered choice if we're in obscured landmark mode
        numbered_idx = nlu.parse_numbered_choice(text, LANDMARKS[:2])
        if numbered_idx is not None and session.pending_slot == "pickup_choice":
            lm = LANDMARKS[numbered_idx]
            session.pickup = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.obscured_pickup_count = 0
            session.sub_step = "ask_destination"
            return TurnResult(reply=T.ride_ask_destination(lang), session=session)

        # Resolve landmark
        lm = resolve_landmark(text)
        if lm:
            session.pickup = lm.name
            session.obscured_pickup_count = 0
            session.sub_step = "ask_destination"
            return TurnResult(reply=T.ride_ask_destination(lang), session=session)

        # Ambiguous
        matches = ambiguous_landmarks(text)
        if len(matches) > 1:
            names = [m.name for m in matches[:2]]
            reply = T.ride_offer_landmarks(names, lang)
            session.pending_choices = matches[:2]
            session.pending_slot = "pickup_choice"
            return TurnResult(reply=reply, session=session)

        # Give up — retry
        session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
        if session.slot_retry_counts.get("pickup", 0) >= 2:
            landmark_names = [lm.name for lm in LANDMARKS[:2]]
            reply = T.ride_offer_landmarks(landmark_names, lang)
            session.pending_choices = LANDMARKS[:2]
            session.pending_slot = "pickup_choice"
        else:
            reply = T.ride_ask_pickup_landmark(lang)
        return TurnResult(reply=reply, session=session)

    def _ride_handle_destination(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        # Correction to pickup
        if nlu.is_correction(text) and session.pickup:
            lm = resolve_landmark(text)
            if lm:
                session.destination = lm.name
                # Confirm just destination changed
                return TurnResult(
                    reply=f"Destination changed to {lm.name}. " + T.ride_ask_destination(lang),
                    session=session
                )

        # Numbered choice if pending
        if session.pending_slot == "dest_choice":
            numbered_idx = nlu.parse_numbered_choice(text, session.pending_choices)
            if numbered_idx is not None:
                lm = session.pending_choices[numbered_idx]
                session.destination = lm.name
                session.pending_slot = None
                session.pending_choices = []
                return self._ride_offer_vehicles(session)

        lm = resolve_landmark(text)
        if lm:
            session.destination = lm.name
            return self._ride_offer_vehicles(session)

        matches = ambiguous_landmarks(text)
        if len(matches) > 1:
            names = [m.name for m in matches[:2]]
            reply = T.ride_ambiguous_destination(names, lang)
            session.pending_choices = matches[:2]
            session.pending_slot = "dest_choice"
            return TurnResult(reply=reply, session=session)

        # Low confidence
        if confidence < 0.7:
            session.slot_retry_counts["destination"] = session.slot_retry_counts.get("destination", 0) + 1
            if session.slot_retry_counts.get("destination", 0) >= 2:
                names = [lm.name for lm in LANDMARKS[:3]]
                reply = T.confidence_retry_choices(names, lang)
                session.pending_choices = LANDMARKS[:3]
                session.pending_slot = "dest_choice"
            else:
                reply = T.confidence_retry_narrow("destination", lang)
            return TurnResult(reply=reply, session=session)

        reply = T.confidence_retry_narrow("destination", lang)
        return TurnResult(reply=reply, session=session)

    def _ride_offer_vehicles(self, session: DialogueSession) -> TurnResult:
        lang = session.language
        session.sub_step = "select_vehicle"
        reply = T.ride_quote_options(RIDES, lang)
        return TurnResult(reply=reply, session=session)

    def _ride_handle_vehicle_select(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        # Handle correction of pickup or destination
        if nlu.is_correction(text):
            lm = resolve_landmark(text)
            if lm and session.pickup and session.destination:
                # Only correct destination (most common correction per SPEC call 3)
                session.destination = lm.name
                return self._ride_offer_vehicles(session)

        # Numbered choice
        numbered_idx = nlu.parse_numbered_choice(text, RIDES)
        if numbered_idx is not None:
            session.ride_type = RIDES[numbered_idx].type
            return self._ride_read_back(session)

        ride = resolve_ride(text)
        if ride:
            session.ride_type = ride.type
            return self._ride_read_back(session)

        # Retry
        session.slot_retry_counts["ride_type"] = session.slot_retry_counts.get("ride_type", 0) + 1
        if session.slot_retry_counts.get("ride_type", 0) >= 2:
            reply = T.confidence_retry_choices([r.type.capitalize() for r in RIDES], lang)
        else:
            reply = T.ride_quote_options(RIDES, lang)
        return TurnResult(reply=reply, session=session)

    def _ride_read_back(self, session: DialogueSession) -> TurnResult:
        lang = session.language
        session.sub_step = "confirm_booking"
        ride = next(r for r in RIDES if r.type == session.ride_type)
        reply = T.ride_confirm_read_back(
            session.pickup, session.destination, ride.type, ride.fare, lang
        )
        return TurnResult(reply=reply, session=session)

    def _ride_handle_confirm(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        if nlu.is_affirmative(text):
            if session.booking_committed:
                return TurnResult(reply=T.already_booked(lang), session=session)
            session.booking_committed = True
            session.sub_step = "completed"
            session.state = DialogueState.COMPLETED

            ride = next(r for r in RIDES if r.type == session.ride_type)
            booked_reply = T.ride_booked(DRIVER["name"], DRIVER["plate"], ride.eta_minutes, lang)

            # Build receipt
            receipt_text = T.receipt_ride(
                DRIVER["name"], DRIVER["plate"],
                session.pickup, session.destination,
                ride.fare, ride.eta_minutes, lang
            )
            receipt = {
                "type": "ride",
                "caller_phone": session.caller_phone,
                "caller_name": session.caller_name,
                "language": lang,
                "summary": f"Ride: {session.pickup} → {session.destination}",
                "spoken_text": booked_reply,
                "payload": {
                    "pickup": session.pickup,
                    "destination": session.destination,
                    "ride_type": ride.type,
                    "fare": ride.fare,
                    "eta_minutes": ride.eta_minutes,
                    "driver": DRIVER["name"],
                    "plate": DRIVER["plate"],
                },
                "receipt_text": receipt_text,
            }

            full_reply = booked_reply + "\n\n" + receipt_text
            return TurnResult(reply=full_reply, session=session,
                              receipt=receipt, sms=receipt_text)

        if nlu.is_negative(text):
            # Allow slot correction
            lm = resolve_landmark(text)
            if lm:
                session.destination = lm.name
                return self._ride_read_back(session)
            # Cancel
            session.state = DialogueState.GREETING
            session.active_flow = None
            session.sub_step = "ask_service"
            session.booking_committed = False
            return TurnResult(reply=T.ask_service(lang), session=session)

        # Unclear
        ride = next(r for r in RIDES if r.type == session.ride_type)
        reply = T.ride_confirm_read_back(
            session.pickup, session.destination, ride.type, ride.fare, lang
        )
        return TurnResult(reply=reply, session=session)

    # -----------------------------------------------------------------------
    # FOOD_FLOW
    # -----------------------------------------------------------------------

    def _handle_food(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language
        step = session.sub_step

        if step == "ask_area":
            # Accept any text as delivery area / landmark
            lm = resolve_landmark(text)
            area = lm.name if lm else text.strip()
            session.delivery_address = area
            session.sub_step = "list_restaurants"
            reply = T.food_list_restaurants(RESTAURANTS, lang)
            return TurnResult(reply=reply, session=session)

        if step == "list_restaurants":
            # Try numbered choice
            numbered_idx = nlu.parse_numbered_choice(text, RESTAURANTS)
            if numbered_idx is not None:
                r = RESTAURANTS[numbered_idx]
                session.restaurant = r.name
                session.restaurant_eta = r.prep_minutes
                session.sub_step = "add_items"
                reply = T.food_ask_items(r.name, lang) + "\n" + T.food_menu_list(r.menu, lang)
                return TurnResult(reply=reply, session=session)

            rest = resolve_restaurant(text)
            if rest:
                session.restaurant = rest.name
                session.restaurant_eta = rest.prep_minutes
                session.sub_step = "add_items"
                reply = T.food_ask_items(rest.name, lang) + "\n" + T.food_menu_list(rest.menu, lang)
                return TurnResult(reply=reply, session=session)

            # Not found — re-list
            reply = T.food_list_restaurants(RESTAURANTS, lang)
            return TurnResult(reply=reply, session=session)

        if step == "add_items":
            rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)

            # Check "confirm address" / "done" / "order" signals
            if nlu.is_affirmative(text) and session.cart:
                session.sub_step = "confirm_address"
                return TurnResult(reply=T.food_ask_address(lang), session=session)

            if rest_obj:
                items = nlu.parse_food_items(text)
                added = False
                for item_name, qty in items:
                    mi = rest_obj.find_item(item_name)
                    if mi:
                        session.cart.append({"name": mi.item, "price": mi.price, "qty": qty})
                        added = True
                if added:
                    reply = T.food_cart_update(session.cart_as_tuples(), session.cart_total(), lang)
                    return TurnResult(reply=reply, session=session)

                # Try numbered choice for menu item
                numbered_idx = nlu.parse_numbered_choice(text, rest_obj.menu)
                if numbered_idx is not None:
                    mi = rest_obj.menu[numbered_idx]
                    session.cart.append({"name": mi.item, "price": mi.price, "qty": 1})
                    reply = T.food_cart_update(session.cart_as_tuples(), session.cart_total(), lang)
                    return TurnResult(reply=reply, session=session)

            reply = T.food_ask_items(session.restaurant or "restaurant", lang)
            return TurnResult(reply=reply, session=session)

        if step == "confirm_address":
            # Accept any text as delivery address (or refine existing)
            lm = resolve_landmark(text)
            if lm:
                session.delivery_address = lm.name
            elif text.strip():
                session.delivery_address = text.strip()
            session.sub_step = "confirm_order"
            rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
            eta = rest_obj.prep_minutes if rest_obj else 30
            reply = T.food_confirm_read_back(
                session.restaurant, session.cart_as_tuples(),
                session.delivery_address, session.cart_total(), eta, lang
            )
            return TurnResult(reply=reply, session=session)

        if step == "confirm_order":
            if nlu.is_affirmative(text):
                if session.food_ordered:
                    return TurnResult(reply=T.already_booked(lang), session=session)
                session.food_ordered = True
                session.state = DialogueState.COMPLETED
                session.sub_step = "completed"

                rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                eta = rest_obj.prep_minutes if rest_obj else 30
                ordered_reply = T.food_ordered(session.restaurant, eta, lang)
                receipt_text = T.receipt_food(
                    session.restaurant, session.cart_as_tuples(),
                    session.delivery_address, session.cart_total(), eta, lang
                )
                receipt = {
                    "type": "food",
                    "caller_phone": session.caller_phone,
                    "caller_name": session.caller_name,
                    "language": lang,
                    "summary": f"Food: {session.restaurant}",
                    "spoken_text": ordered_reply,
                    "payload": {
                        "restaurant": session.restaurant,
                        "items": session.cart,
                        "address": session.delivery_address,
                        "total": session.cart_total(),
                        "eta_minutes": eta,
                    },
                    "receipt_text": receipt_text,
                }
                full_reply = ordered_reply + "\n\n" + receipt_text
                return TurnResult(reply=full_reply, session=session,
                                  receipt=receipt, sms=receipt_text)

            if nlu.is_negative(text):
                session.sub_step = "add_items"
                return TurnResult(reply=T.food_ask_items(session.restaurant or "", lang), session=session)

            # Re-read
            rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
            eta = rest_obj.prep_minutes if rest_obj else 30
            reply = T.food_confirm_read_back(
                session.restaurant, session.cart_as_tuples(),
                session.delivery_address, session.cart_total(), eta, lang
            )
            return TurnResult(reply=reply, session=session)

        return TurnResult(reply=T.food_ask_area(lang), session=session)

    # -----------------------------------------------------------------------
    # PAPERWORK_FLOW
    # -----------------------------------------------------------------------

    def _handle_paperwork(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language
        step = session.sub_step

        if step == "confirm_intent":
            if nlu.is_affirmative(text):
                session.paper_field_index = 0
                session.sub_step = f"confirm_field_0"
                reply = self._paperwork_field_question(session)
                return TurnResult(reply=reply, session=session)
            if nlu.is_negative(text):
                session.state = DialogueState.GREETING
                session.active_flow = None
                return TurnResult(reply=T.ask_service(lang), session=session)
            # Re-ask
            return TurnResult(reply=T.paperwork_confirm_intent(lang), session=session)

        # confirm_field_N steps
        if step.startswith("confirm_field_"):
            idx = session.paper_field_index
            field_name = PAPERWORK_FIELDS[idx]
            field_val = PAPERWORK[field_name]

            if nlu.is_affirmative(text):
                idx += 1
                session.paper_field_index = idx
                if idx >= len(PAPERWORK_FIELDS):
                    # All fields confirmed — save draft and complete
                    return self._paperwork_complete(session)
                session.sub_step = f"confirm_field_{idx}"
                reply = self._paperwork_field_question(session)
                return TurnResult(reply=reply, session=session)

            # Negative / unclear — re-ask same field
            reply = self._paperwork_field_question(session)
            return TurnResult(reply=reply, session=session)

        return TurnResult(reply=T.paperwork_confirm_intent(lang), session=session)

    def _paperwork_field_question(self, session: DialogueSession) -> str:
        idx = session.paper_field_index
        field_name = PAPERWORK_FIELDS[idx]
        raw_value = PAPERWORK[field_name]
        lang = session.language

        # Format value for speech
        if field_name in ("ration_card_number", "mobile"):
            spoken_value = digits_spaced(raw_value)
        elif field_name == "mock_id":
            spoken_value = chars_spaced(raw_value)
        else:
            spoken_value = raw_value

        label = (PAPERWORK_LABELS_TAMIL if lang == "ta" else PAPERWORK_LABELS).get(field_name, field_name)
        return T.paperwork_field_question(label, spoken_value, lang)

    def _paperwork_complete(self, session: DialogueSession) -> TurnResult:
        lang = session.language
        session.paperwork_done = True
        session.state = DialogueState.COMPLETED
        session.sub_step = "completed"

        p = PAPERWORK
        reply = T.paperwork_all_confirmed(p["reference"], p["helpline"], lang)
        receipt_text = T.receipt_paperwork(
            p["full_name"], p["ration_card_number"],
            p["reference"], p["helpline"], lang
        )
        receipt = {
            "type": "paperwork_demo",
            "caller_phone": session.caller_phone,
            "caller_name": session.caller_name,
            "language": lang,
            "summary": f"Ration card renewal — {p['full_name']}",
            "spoken_text": reply,
            "payload": {
                "full_name": p["full_name"],
                "ration_card_number": p["ration_card_number"],
                "address_landmark": p["address_landmark"],
                "mobile": p["mobile"],
                "mock_id": p["mock_id"],
                "reference": p["reference"],
                "helpline": p["helpline"],
            },
            "receipt_text": receipt_text,
        }
        ration_draft = {
            "caller_phone": session.caller_phone,
            "caller_name": session.caller_name,
            "full_name": p["full_name"],
            "ration_card_number": p["ration_card_number"],
            "address_landmark": p["address_landmark"],
            "mobile": p["mobile"],
            "mock_id": p["mock_id"],
            "reference": p["reference"],
            "helpline": p["helpline"],
            "status": "saved_demo",
        }
        full_reply = reply + "\n\n" + receipt_text
        return TurnResult(reply=full_reply, session=session,
                          receipt=receipt, sms=receipt_text, ration_draft=ration_draft)

    # -----------------------------------------------------------------------
    # RECOVERY state (generic slot recovery)
    # -----------------------------------------------------------------------

    def _handle_recovery(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        # Delegate back to the active flow
        if session.active_flow:
            session.state = DialogueState(session.active_flow)
            return self.process_turn(session, text, confidence)
        session.state = DialogueState.GREETING
        return TurnResult(reply=T.ask_service(session.language), session=session)

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _session_slots(self, session: DialogueSession) -> dict:
        return {
            "pickup": session.pickup,
            "destination": session.destination,
            "ride_type": session.ride_type,
            "restaurant": session.restaurant,
            "delivery_address": session.delivery_address,
        }
