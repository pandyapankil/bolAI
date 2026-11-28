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
    find_caller_by_phone, find_caller_by_name, normalize_phone,
)
from .language import update_session_language, is_language_switch_only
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

    def start_call(
        self,
        caller_phone: str,
        dropped_session: Optional[dict] = None,
        caller_name: Optional[str] = None,
    ) -> TurnResult:
        """
        Called when a new call begins (or a redial arrives).
        Returns opening greeting and either routes to resume_after_drop or greeting state.
        """
        session = self._make_session(caller_phone, dropped_session, caller_name=caller_name)
        reply = self._opening_greeting(session, is_redial=(dropped_session is not None))
        return TurnResult(reply=reply, session=session)

    def process_turn(self, session: DialogueSession, text: str,
                     confidence: Optional[float] = None,
                     is_obscured: bool = False) -> TurnResult:
        """Main dispatcher for every caller utterance."""
        session.touch()

        if confidence is None:
            confidence = nlu.compute_confidence(text, is_obscured=is_obscured)

        # Update language from this turn's input
        new_lang, switched = update_session_language(text, session.language)
        if switched:
            session.language = new_lang

        lang = session.language

        # Pure language-switch requests switch language and re-prompt active step
        if is_language_switch_only(text) and session.state != DialogueState.COMPLETED:
            return TurnResult(reply=self._reprompt_current_step(session), session=session)

        # Pending mid-flow task-switch cancellation confirmation
        if session.pending_cancel_confirm and session.active_flow:
            session.pending_cancel_confirm = False
            next_intent = session.pending_next_intent
            session.pending_next_intent = None
            if nlu.is_affirmative(text):
                self._reset_active_flow(session)
                if next_intent:
                    return self._start_intent(session, next_intent, "")
                return TurnResult(reply=T.ask_service(lang), session=session)
            return TurnResult(reply=self._reprompt_current_step(session), session=session)

        # Mid-flow task-switch guard (SPEC §2: "Finish one task before starting another")
        if session.active_flow and session.state in (
            DialogueState.RIDE_FLOW,
            DialogueState.FOOD_FLOW,
            DialogueState.PAPERWORK_FLOW,
        ):
            detected_intent = nlu.detect_intent(text)
            flow_intent_map = {
                "ride_flow": "ride",
                "food_flow": "food",
                "paperwork_flow": "paperwork",
            }
            current_intent = flow_intent_map.get(session.active_flow)
            if (
                detected_intent in ("ride", "food", "paperwork")
                and detected_intent != current_intent
                and not self._utterance_fits_current_step(session, text)
            ):
                session.pending_cancel_confirm = True
                session.pending_next_intent = detected_intent
                return TurnResult(
                    reply=T.finish_current_first(session.active_flow, lang),
                    session=session,
                )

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
        if state == DialogueState.COMPLETED:
            if session.active_flow == "ride_flow" and session.booking_committed and nlu.is_affirmative(text):
                return TurnResult(reply=T.already_booked(lang), session=session)
            if session.active_flow == "food_flow" and session.food_ordered and nlu.is_affirmative(text):
                return TurnResult(reply=T.already_booked(lang), session=session)
            new_intent = nlu.detect_intent(text)
            if new_intent in ("ride", "food", "paperwork"):
                self._reset_active_flow(session)
                return self._start_intent(session, new_intent, text)

        return TurnResult(reply=T.ask_service(lang), session=session)

    def process_silence_timeout(self, session: DialogueSession) -> TurnResult:
        """Called when the 5-second silence timer fires."""
        session.silence_timeout_count += 1
        lang = session.language
        if session.silence_timeout_count == 1:
            reply = T.silence_reprompt(lang)
            return TurnResult(reply=reply, session=session)
        reply = T.silence_goodbye(lang)
        callback = {
            "caller_phone": session.caller_phone,
            "caller_name": session.caller_name,
            "language": lang,
            "pending_step": f"{session.active_flow or 'greeting'}:{session.sub_step}",
            "reason": "double_silence_timeout",
        }
        session.dropped_at = time.time()
        return TurnResult(
            reply=reply,
            session=session,
            callback_record=callback,
            call_ended=True,
        )

    def process_interrupt(self, session: DialogueSession) -> TurnResult:
        """Called when caller interrupts playback."""
        return TurnResult(reply="[Playback stopped]", session=session)

    def process_drop(self, session: DialogueSession) -> TurnResult:
        """Save dropped-call state (called by session_manager on call drop)."""
        session.dropped_at = time.time()
        return TurnResult(
            reply="[Call dropped — state saved 30 minutes]",
            session=session,
            call_ended=True,
        )

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _utterance_fits_current_step(self, session: DialogueSession, text: str) -> bool:
        if session.state == DialogueState.RIDE_FLOW:
            if session.sub_step in ("ask_pickup", "ask_destination") and (
                resolve_landmark(text) is not None or is_vague_pickup(text)
            ):
                return True
            if session.sub_step == "select_vehicle" and resolve_ride(text) is not None:
                return True
        if session.state == DialogueState.FOOD_FLOW:
            if session.sub_step in ("ask_area", "confirm_address") and resolve_landmark(text) is not None:
                return True
            if session.sub_step == "list_restaurants" and resolve_restaurant(text) is not None:
                return True
            if session.sub_step == "add_items" and bool(nlu.parse_food_items(text)):
                return True
        return False

    def _reset_active_flow(self, session: DialogueSession):
        session.state = DialogueState.GREETING
        session.active_flow = None
        session.sub_step = "ask_service"
        session.pickup = None
        session.destination = None
        session.ride_type = None
        session.booking_committed = False
        session.restaurant = None
        session.restaurant_eta = 0
        session.cart = []
        session.delivery_address = None
        session.food_ordered = False
        session.paper_field_index = 0
        session.paper_editing_field = False
        session.paperwork_overrides = {}
        session.paperwork_done = False
        session.pending_choices = []
        session.pending_slot = None
        session.slot_retry_counts = {}
        session.obscured_pickup_count = 0

    def _reprompt_current_step(self, session: DialogueSession) -> str:
        lang = session.language
        if session.state == DialogueState.RESUME_AFTER_DROP:
            return T.resume_summary(session.active_flow or "", session.sub_step, self._session_slots(session), lang)
        if session.state == DialogueState.RIDE_FLOW:
            if session.sub_step == "ask_pickup":
                return T.ride_ask_pickup(lang)
            if session.sub_step == "ask_destination":
                return T.ride_ask_destination(lang)
            if session.sub_step == "select_vehicle":
                return T.ride_quote_options(RIDES, lang)
            if session.sub_step == "confirm_booking":
                ride = next((r for r in RIDES if r.type == session.ride_type), RIDES[0])
                return T.ride_confirm_read_back(
                    session.pickup or "?", session.destination or "?",
                    ride.type, ride.fare, lang
                )
        if session.state == DialogueState.FOOD_FLOW:
            if session.sub_step == "ask_area":
                return T.food_ask_area(lang)
            if session.sub_step == "list_restaurants":
                return T.food_list_restaurants(RESTAURANTS, lang)
            if session.sub_step == "add_items":
                rest = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                msg = T.food_ask_items(session.restaurant or "", lang)
                if rest:
                    msg += "\n" + T.food_menu_list(rest.menu, lang)
                return msg
            if session.sub_step == "confirm_address":
                return T.food_ask_address(lang)
            if session.sub_step == "confirm_order":
                rest = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                eta = rest.prep_minutes if rest else 30
                return T.food_confirm_read_back(
                    session.restaurant or "", session.cart_as_tuples(),
                    session.delivery_address or "", session.cart_total(), eta, lang
                )
        if session.state == DialogueState.PAPERWORK_FLOW:
            if session.sub_step == "confirm_intent":
                return T.paperwork_confirm_intent(lang)
            if session.sub_step.startswith("confirm_field_"):
                return self._paperwork_field_question(session)
        return T.ask_service(lang)

    # -----------------------------------------------------------------------
    # Session factory
    # -----------------------------------------------------------------------

    def _make_session(
        self,
        caller_phone: str,
        dropped_session: Optional[dict],
        caller_name: Optional[str] = None,
    ) -> DialogueSession:
        norm_phone = normalize_phone(caller_phone)
        caller = find_caller_by_phone(norm_phone)
        lang = caller.lang_code if caller else "hi"

        if dropped_session:
            return DialogueSession(
                session_id=str(uuid.uuid4()),
                caller_phone=caller.phone if caller else norm_phone,
                caller_name=dropped_session.get("caller_name") or caller_name or (caller.name if caller else None),
                language=dropped_session.get("language", lang),
                state=DialogueState.RESUME_AFTER_DROP,
                active_flow=dropped_session.get("active_flow"),
                sub_step=dropped_session.get("sub_step", "start"),
                pickup=dropped_session.get("pickup"),
                destination=dropped_session.get("destination"),
                ride_type=dropped_session.get("ride_type"),
                booking_committed=dropped_session.get("booking_committed", False),
                restaurant=dropped_session.get("restaurant"),
                restaurant_eta=dropped_session.get("restaurant_eta", 0),
                cart=dropped_session.get("cart", []),
                delivery_address=dropped_session.get("delivery_address"),
                food_ordered=dropped_session.get("food_ordered", False),
                paper_field_index=dropped_session.get("paper_field_index", 0),
                paperwork_done=dropped_session.get("paperwork_done", False),
                resumed=False,
            )

        resolved_name = (caller_name.strip() if caller_name and caller_name.strip() else None) or (
            caller.name if caller else None
        )
        return DialogueSession(
            session_id=str(uuid.uuid4()),
            caller_phone=caller.phone if caller else norm_phone,
            caller_name=resolved_name,
            language=lang,
            state=DialogueState.GREETING,
            sub_step="start",
        )

    # -----------------------------------------------------------------------
    # Opening greeting
    # -----------------------------------------------------------------------

    def _opening_greeting(self, session: DialogueSession, is_redial: bool = False) -> str:
        lang = session.language
        if is_redial:
            summary = T.resume_summary(
                session.active_flow or "",
                session.sub_step,
                self._session_slots(session),
                lang,
            )
            if T.OPENING not in summary:
                return f"{T.OPENING} {summary}"
            return summary

        if session.caller_name:
            return T.greeting_known(session.caller_name, lang)
        return T.greeting_unknown(lang)

    # -----------------------------------------------------------------------
    # GREETING state
    # -----------------------------------------------------------------------

    def _handle_greeting(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        if not session.caller_name:
            if nlu.detect_intent(text) != "unknown":
                session.caller_name = "Caller"
                return self._route_intent(session, text, confidence)

            caller = find_caller_by_name(text.strip())
            if caller:
                session.caller_name = caller.name
                session.language = caller.lang_code
                lang = session.language
            else:
                cleaned = text.strip()
                for prefix in ("mera naam", "my name is", "i am", "main", "naam"):
                    if cleaned.lower().startswith(prefix):
                        cleaned = cleaned[len(prefix):].strip(" :,-")
                session.caller_name = cleaned.title() or "Caller"
            session.sub_step = "ask_service"
            return TurnResult(reply=T.ask_service(lang), session=session)

        return self._route_intent(session, text, confidence)

    # -----------------------------------------------------------------------
    # RESUME_AFTER_DROP state
    # -----------------------------------------------------------------------

    def _handle_resume(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        if nlu.is_affirmative(text):
            if not session.resumed:
                session.resumed = True
                return self._resume_to_pending_step(session)
            session.state = DialogueState(session.active_flow or "ride_flow")
            return self.process_turn(session, text)

        if nlu.is_negative(text):
            self._reset_active_flow(session)
            return TurnResult(reply=T.resume_declined(lang), session=session)

        slots = self._session_slots(session)
        reply = T.resume_summary(session.active_flow or "", session.sub_step, slots, lang)
        return TurnResult(reply=reply, session=session)

    def _resume_to_pending_step(self, session: DialogueSession) -> TurnResult:
        lang = session.language
        flow = session.active_flow or "ride_flow"
        session.state = DialogueState(flow)

        if flow == "ride_flow":
            if session.pickup and session.destination and session.ride_type:
                session.sub_step = "confirm_booking"
                ride = resolve_ride(session.ride_type)
                if ride:
                    reply = T.ride_confirm_read_back(
                        session.pickup, session.destination,
                        ride.type, ride.fare, lang
                    )
                    return TurnResult(reply=reply, session=session)
            if session.pickup and session.destination:
                return self._ride_offer_vehicles(session)
            if session.pickup:
                session.sub_step = "ask_destination"
                return TurnResult(reply=T.ride_ask_destination(lang), session=session)
            session.sub_step = "ask_pickup"
            return TurnResult(reply=T.ride_ask_pickup(lang), session=session)

        if flow == "food_flow":
            if session.restaurant and session.cart and session.delivery_address:
                session.sub_step = "confirm_order"
                rest = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                eta = rest.prep_minutes if rest else 30
                reply = T.food_confirm_read_back(
                    session.restaurant, session.cart_as_tuples(),
                    session.delivery_address, session.cart_total(), eta, lang
                )
                return TurnResult(reply=reply, session=session)
            session.sub_step = "ask_area"
            return TurnResult(reply=T.food_ask_area(lang), session=session)

        if flow == "paperwork_flow":
            session.sub_step = f"confirm_field_{session.paper_field_index}"
            reply = self._paperwork_field_question(session)
            return TurnResult(reply=reply, session=session)

        session.sub_step = "ask_service"
        return TurnResult(reply=T.ask_service(lang), session=session)

    # -----------------------------------------------------------------------
    # Intent router
    # -----------------------------------------------------------------------

    def _route_intent(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        intent = nlu.detect_intent(text)
        return self._start_intent(session, intent, text)

    def _start_intent(self, session: DialogueSession, intent: str, text: str) -> TurnResult:
        lang = session.language

        if intent == "ride":
            session.state = DialogueState.RIDE_FLOW
            session.active_flow = "ride_flow"
            session.sub_step = "ask_pickup"
            if text and is_vague_pickup(text):
                session.slot_retry_counts["pickup"] = 1
                return TurnResult(reply=T.ride_ask_pickup_landmark(lang), session=session)
            lm = resolve_landmark(text) if text else None
            if lm and not any(w in text.lower() for w in ("jaana", "jana", "to ")):
                session.pickup = lm.name
                session.sub_step = "ask_destination"
                return TurnResult(reply=T.ride_ask_destination(lang), session=session)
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

        helpline = PAPERWORK["helpline"]
        return TurnResult(reply=T.unknown_task_helpline(helpline, lang), session=session)

    # -----------------------------------------------------------------------
    # RIDE_FLOW
    # -----------------------------------------------------------------------

    def _handle_ride(self, session: DialogueSession, text: str,
                     confidence: float, is_obscured: bool) -> TurnResult:
        lang = session.language
        step = session.sub_step

        if step == "ask_pickup":
            return self._ride_handle_pickup(session, text, confidence, is_obscured)
        if step == "ask_destination":
            return self._ride_handle_destination(session, text, confidence, is_obscured)
        if step == "select_vehicle":
            return self._ride_handle_vehicle_select(session, text, confidence)
        if step == "confirm_booking":
            return self._ride_handle_confirm(session, text, confidence)

        session.sub_step = "ask_pickup"
        return TurnResult(reply=T.ride_ask_pickup(lang), session=session)

    def _ride_handle_pickup(self, session: DialogueSession, text: str,
                            confidence: float, is_obscured: bool) -> TurnResult:
        lang = session.language

        if session.pending_slot == "pickup_choice" and not is_obscured:
            choices = session.pending_choices or LANDMARKS[:2]
            numbered_idx = nlu.parse_numbered_choice(text, choices)
            if numbered_idx is not None:
                lm = choices[numbered_idx]
                session.pickup = lm.name
                session.pending_slot = None
                session.pending_choices = []
                session.obscured_pickup_count = 0
                session.slot_retry_counts["pickup"] = 0
                session.sub_step = "ask_destination"
                return TurnResult(reply=T.ride_ask_destination(lang), session=session)

        if confidence < 0.7 or is_obscured:
            session.obscured_pickup_count += 1
            session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
            if session.obscured_pickup_count == 1:
                reply = T.ride_obscured_retry(lang)
            else:
                landmark_names = [lm.name for lm in LANDMARKS[:2]]
                reply = T.ride_offer_landmarks(landmark_names, lang)
                session.pending_choices = LANDMARKS[:2]
                session.pending_slot = "pickup_choice"
            return TurnResult(reply=reply, session=session)

        if is_vague_pickup(text):
            session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
            if session.slot_retry_counts["pickup"] >= 2:
                landmark_names = [lm.name for lm in LANDMARKS[:2]]
                reply = T.ride_offer_landmarks(landmark_names, lang)
                session.pending_choices = LANDMARKS[:2]
                session.pending_slot = "pickup_choice"
            else:
                reply = T.ride_ask_pickup_landmark(lang)
            return TurnResult(reply=reply, session=session)

        matches = ambiguous_landmarks(text)
        if len(matches) > 1 and all(m.match_score(text) < 1.0 for m in matches):
            names = [m.name for m in matches[:2]]
            reply = T.ride_offer_landmarks(names, lang)
            session.pending_choices = matches[:2]
            session.pending_slot = "pickup_choice"
            return TurnResult(reply=reply, session=session)

        lm = resolve_landmark(text)
        if lm:
            session.pickup = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.obscured_pickup_count = 0
            session.slot_retry_counts["pickup"] = 0
            session.sub_step = "ask_destination"
            return TurnResult(reply=T.ride_ask_destination(lang), session=session)

        session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
        if session.slot_retry_counts["pickup"] >= 2:
            landmark_names = [lm.name for lm in LANDMARKS[:2]]
            reply = T.ride_offer_landmarks(landmark_names, lang)
            session.pending_choices = LANDMARKS[:2]
            session.pending_slot = "pickup_choice"
        else:
            reply = T.ride_ask_pickup_landmark(lang)
        return TurnResult(reply=reply, session=session)

    def _ride_handle_destination(self, session: DialogueSession, text: str,
                                 confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language

        if session.pending_slot == "dest_choice" and not is_obscured:
            choices = session.pending_choices or LANDMARKS[:3]
            numbered_idx = nlu.parse_numbered_choice(text, choices)
            if numbered_idx is not None:
                lm = choices[numbered_idx]
                session.destination = lm.name
                session.pending_slot = None
                session.pending_choices = []
                session.slot_retry_counts["destination"] = 0
                return self._ride_offer_vehicles(session)

        if confidence < 0.7 or is_obscured:
            session.slot_retry_counts["destination"] = session.slot_retry_counts.get("destination", 0) + 1
            if session.slot_retry_counts["destination"] >= 2:
                names = [lm.name for lm in LANDMARKS[:3]]
                reply = T.confidence_retry_choices(names, lang)
                session.pending_choices = LANDMARKS[:3]
                session.pending_slot = "dest_choice"
            else:
                reply = T.confidence_retry_narrow("destination", lang)
            return TurnResult(reply=reply, session=session)

        if nlu.is_correction(text):
            negated, replacement = nlu.extract_correction_parts(text)
            lm_new = resolve_landmark(replacement or text)
            lm_old = resolve_landmark(negated) if negated else None
            if lm_new:
                if lm_old and session.pickup and lm_old.name == session.pickup:
                    session.pickup = lm_new.name
                    return TurnResult(
                        reply=T.ride_slot_updated("pickup", lm_new.name, lang) + " " + T.ride_ask_destination(lang),
                        session=session,
                    )
                session.destination = lm_new.name
                return self._ride_offer_vehicles(session)

        matches = ambiguous_landmarks(text)
        if len(matches) > 1 and all(m.match_score(text) < 1.0 for m in matches):
            names = [m.name for m in matches[:2]]
            reply = T.ride_ambiguous_destination(names, lang)
            session.pending_choices = matches[:2]
            session.pending_slot = "dest_choice"
            return TurnResult(reply=reply, session=session)

        lm = resolve_landmark(text)
        if lm:
            session.destination = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.slot_retry_counts["destination"] = 0
            return self._ride_offer_vehicles(session)

        session.slot_retry_counts["destination"] = session.slot_retry_counts.get("destination", 0) + 1
        if session.slot_retry_counts["destination"] >= 2:
            names = [lm.name for lm in LANDMARKS[:3]]
            reply = T.confidence_retry_choices(names, lang)
            session.pending_choices = LANDMARKS[:3]
            session.pending_slot = "dest_choice"
        else:
            reply = T.confidence_retry_narrow("destination", lang)
        return TurnResult(reply=reply, session=session)

    def _ride_offer_vehicles(self, session: DialogueSession) -> TurnResult:
        lang = session.language
        session.sub_step = "select_vehicle"
        reply = T.ride_quote_options(RIDES, lang)
        return TurnResult(reply=reply, session=session)

    def _ride_handle_vehicle_select(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        lang = session.language

        if nlu.is_correction(text):
            negated, replacement = nlu.extract_correction_parts(text)
            lm_new = resolve_landmark(replacement or text)
            lm_old = resolve_landmark(negated) if negated else None
            if lm_new:
                if lm_old and session.pickup and lm_old.name == session.pickup:
                    session.pickup = lm_new.name
                else:
                    session.destination = lm_new.name
                return self._ride_offer_vehicles(session)

        numbered_idx = nlu.parse_numbered_choice(text, RIDES)
        if numbered_idx is not None:
            session.ride_type = RIDES[numbered_idx].type
            return self._ride_read_back(session)

        ride = resolve_ride(text)
        if ride:
            session.ride_type = ride.type
            return self._ride_read_back(session)

        session.slot_retry_counts["ride_type"] = session.slot_retry_counts.get("ride_type", 0) + 1
        if session.slot_retry_counts["ride_type"] >= 2:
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
            ride_new = resolve_ride(text)
            if ride_new and nlu.is_correction(text):
                session.ride_type = ride_new.type
                return self._ride_read_back(session)
            lm = resolve_landmark(text)
            if lm:
                session.destination = lm.name
                return self._ride_read_back(session)
            self._reset_active_flow(session)
            return TurnResult(reply=T.ask_service(lang), session=session)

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
            if confidence < 0.7:
                session.slot_retry_counts["food_area"] = session.slot_retry_counts.get("food_area", 0) + 1
                if session.slot_retry_counts["food_area"] >= 2:
                    return TurnResult(
                        reply=T.confidence_retry_choices([lm.name for lm in LANDMARKS[:3]], lang),
                        session=session,
                    )
                return TurnResult(reply=T.confidence_retry_narrow("delivery area", lang), session=session)
            lm = resolve_landmark(text)
            area = lm.name if lm else text.strip()
            session.delivery_address = area
            session.sub_step = "list_restaurants"
            return TurnResult(reply=T.food_list_restaurants(RESTAURANTS, lang), session=session)

        if step == "list_restaurants":
            numbered_idx = nlu.parse_numbered_choice(text, RESTAURANTS)
            if numbered_idx is not None:
                r = RESTAURANTS[numbered_idx]
                session.restaurant = r.name
                session.restaurant_eta = r.prep_minutes
                session.sub_step = "add_items"
                reply = T.food_ask_items(r.name, lang) + "\n" + T.food_menu_list(r.menu, lang)
                return TurnResult(reply=reply, session=session)

            if confidence < 0.7:
                session.slot_retry_counts["restaurant"] = session.slot_retry_counts.get("restaurant", 0) + 1
                if session.slot_retry_counts["restaurant"] >= 2:
                    return TurnResult(
                        reply=T.confidence_retry_choices([r.name for r in RESTAURANTS[:3]], lang),
                        session=session,
                    )
                return TurnResult(reply=T.confidence_retry_narrow("restaurant", lang), session=session)

            rest = resolve_restaurant(text)
            if rest:
                session.restaurant = rest.name
                session.restaurant_eta = rest.prep_minutes
                session.sub_step = "add_items"
                reply = T.food_ask_items(rest.name, lang) + "\n" + T.food_menu_list(rest.menu, lang)
                return TurnResult(reply=reply, session=session)

            return TurnResult(reply=T.food_list_restaurants(RESTAURANTS, lang), session=session)

        if step == "add_items":
            rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)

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

                numbered_idx = nlu.parse_numbered_choice(text, rest_obj.menu)
                if numbered_idx is not None:
                    mi = rest_obj.menu[numbered_idx]
                    session.cart.append({"name": mi.item, "price": mi.price, "qty": 1})
                    reply = T.food_cart_update(session.cart_as_tuples(), session.cart_total(), lang)
                    return TurnResult(reply=reply, session=session)

                # Proceed to address confirmation on "haan/done" OR "nahi/bas/illai" ("nothing else")
                if session.cart and (nlu.is_affirmative(text) or nlu.is_negative(text) or "bas" in text.lower()):
                    session.sub_step = "confirm_address"
                    return TurnResult(reply=T.food_ask_address(lang), session=session)

                if items:
                    reply = (
                        T.food_item_not_on_menu(rest_obj.name, lang)
                        + "\n"
                        + T.food_menu_list(rest_obj.menu, lang)
                    )
                    return TurnResult(reply=reply, session=session)

            if confidence < 0.7:
                return TurnResult(reply=T.confidence_retry_narrow("item", lang), session=session)

            return TurnResult(reply=T.food_ask_items(session.restaurant or "restaurant", lang), session=session)

        if step == "confirm_address":
            lm = resolve_landmark(text)
            if lm:
                session.delivery_address = lm.name
            elif text.strip() and not nlu.is_affirmative(text):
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
                session.paper_editing_field = False
                session.sub_step = "confirm_field_0"
                return TurnResult(reply=self._paperwork_field_question(session), session=session)
            if nlu.is_negative(text):
                self._reset_active_flow(session)
                return TurnResult(reply=T.ask_service(lang), session=session)
            return TurnResult(reply=T.paperwork_confirm_intent(lang), session=session)

        if step.startswith("confirm_field_"):
            idx = session.paper_field_index
            field_name = PAPERWORK_FIELDS[idx]
            label = (PAPERWORK_LABELS_TAMIL if lang == "ta" else PAPERWORK_LABELS).get(field_name, field_name)

            if session.paper_editing_field:
                val = text.strip()
                if val:
                    session.paperwork_overrides[field_name] = val
                    session.paper_editing_field = False
                    return TurnResult(reply=self._paperwork_field_question(session), session=session)
                return TurnResult(reply=T.paperwork_ask_field_edit(label, lang), session=session)

            if nlu.is_affirmative(text):
                idx += 1
                session.paper_field_index = idx
                if idx >= len(PAPERWORK_FIELDS):
                    return self._paperwork_complete(session)
                session.sub_step = f"confirm_field_{idx}"
                return TurnResult(reply=self._paperwork_field_question(session), session=session)

            if nlu.is_negative(text):
                _, replacement = nlu.extract_correction_parts(text)
                if replacement:
                    session.paperwork_overrides[field_name] = replacement
                    return TurnResult(reply=self._paperwork_field_question(session), session=session)
                session.paper_editing_field = True
                return TurnResult(reply=T.paperwork_ask_field_edit(label, lang), session=session)

            return TurnResult(reply=self._paperwork_field_question(session), session=session)

        return TurnResult(reply=T.paperwork_confirm_intent(lang), session=session)

    def _paperwork_field_question(self, session: DialogueSession) -> str:
        idx = session.paper_field_index
        field_name = PAPERWORK_FIELDS[idx]
        raw_value = session.paperwork_overrides.get(field_name, PAPERWORK[field_name])
        lang = session.language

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

        p = {**PAPERWORK, **session.paperwork_overrides}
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
    # RECOVERY state
    # -----------------------------------------------------------------------

    def _handle_recovery(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        if session.active_flow:
            session.state = DialogueState(session.active_flow)
            return self.process_turn(session, text, confidence)
        session.state = DialogueState.GREETING
        return TurnResult(reply=T.ask_service(session.language), session=session)

    def _session_slots(self, session: DialogueSession) -> dict:
        return {
            "pickup": session.pickup,
            "destination": session.destination,
            "ride_type": session.ride_type,
            "restaurant": session.restaurant,
            "delivery_address": session.delivery_address,
        }
