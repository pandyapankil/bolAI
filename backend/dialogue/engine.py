"""
Pure-Python dialogue state machine.
Implements all SPEC §2–4 rules + Round 3 declarative workflow packs & Marathi support.
No external API calls. All core data from fixtures.json & packs/*.json.
"""
from __future__ import annotations
import re
import uuid
import time
from typing import Optional

from .models import DialogueSession, DialogueState
from .fixtures_loader import (
    LANDMARKS, RIDES, RESTAURANTS, DRIVER, PAPERWORK, PAPERWORK_FIELDS,
    RideOption, demo_ride_quotes,
    PAPERWORK_LABELS, PAPERWORK_LABELS_TAMIL, PAPERWORK_LABELS_MARATHI,
    resolve_landmark, ambiguous_landmarks, is_vague_pickup, has_external_place, has_unknown_place_tokens,
    inspect_landmark_candidate, is_home_pickup, is_local_confirmation, is_external_confirmation,
    resolve_restaurant, resolve_ride,
    find_caller_by_phone, find_caller_by_name, normalize_phone,
)
from .language import update_session_language, is_language_switch_only
from .formatter import digits_spaced, chars_spaced, clamp_spoken_sentences
from . import nlu, ride_comparison as comparison
from . import pack_runner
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
                 call_ended: bool = False,
                 guardrail: Optional[dict] = None):
        self.reply = reply
        self.session = session
        self.receipt = receipt
        self.sms = sms
        self.ration_draft = ration_draft
        self.callback_record = callback_record
        self.call_ended = call_ended
        self.guardrail = guardrail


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

    @staticmethod
    def _paperwork_label(field_name: str, lang: str) -> str:
        if lang == "ta":
            return PAPERWORK_LABELS_TAMIL.get(field_name, field_name)
        if lang == "mr":
            return PAPERWORK_LABELS_MARATHI.get(field_name, field_name)
        return PAPERWORK_LABELS.get(field_name, field_name)

    @staticmethod
    def _reply_turn(
        reply: str,
        session: DialogueSession,
        receipt: Optional[dict] = None,
        sms: Optional[str] = None,
        ration_draft: Optional[dict] = None,
        callback_record: Optional[dict] = None,
        call_ended: bool = False,
        guardrail: Optional[dict] = None,
        remember_reply: bool = True,
    ) -> TurnResult:
        clamped = clamp_spoken_sentences(reply, max_words=15)
        if remember_reply:
            session.last_reply = clamped
        return TurnResult(
            reply=clamped,
            session=session,
            receipt=receipt,
            sms=sms,
            ration_draft=ration_draft,
            callback_record=callback_record,
            call_ended=call_ended,
            guardrail=guardrail,
        )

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
        return self._reply_turn(reply, session)

    def _detect_any_intent(self, text: str) -> str:
        pack_intent = pack_runner.detect_pack_intent(text)
        if pack_intent:
            return pack_intent
        return nlu.detect_intent(text)

    def process_turn(self, session: DialogueSession, text: str,
                     confidence: Optional[float] = None,
                     is_obscured: bool = False,
                     input_source: str = "voice") -> TurnResult:
        """Main dispatcher for every caller utterance."""
        session.touch()
        if text and text.strip():
            # Only two consecutive unanswered silences may end the call.
            session.silence_timeout_count = 0

        src = (input_source or "voice").strip().lower()
        is_valid_digital_menu_input = bool(re.fullmatch(r"[0-9#*]{1,2}", (text or "").strip()))
        if src in ("keypad", "dtmf") and is_valid_digital_menu_input:
            confidence = 1.0
            is_obscured = False
        elif confidence is None:
            confidence = nlu.compute_confidence(text, is_obscured=is_obscured)
        low_conf = confidence < 0.7 or is_obscured

        # Update language from this turn's input
        new_lang, switched = update_session_language(text, session.language)
        if switched:
            session.language = new_lang

        lang = session.language

        # Pure language-switch requests switch language and re-prompt active step
        if is_language_switch_only(text) and session.state != DialogueState.COMPLETED:
            return self._reply_turn(self._reprompt_current_step(session), session)

        # Read-only prompt replay (never alters state, slots, cart, or booking consent)
        if not is_obscured and nlu.is_repeat_request(text):
            replay = session.last_reply or self._reprompt_current_step(session)
            return self._reply_turn(
                replay,
                session,
                remember_reply=False,
                guardrail={
                    "kind": "repeat_readonly",
                    "label": "Read-Only Repeat",
                    "detail": "Replayed exact last prompt without changing state or booking",
                },
            )

        # Pending mid-flow task-switch cancellation confirmation
        if session.pending_cancel_confirm and session.active_flow:
            if low_conf:
                return self._reply_turn(
                    T.finish_current_first(session.active_flow, lang),
                    session,
                    guardrail={
                        "kind": "task_switch_guard",
                        "label": "Task Isolation Guard",
                        "detail": f"Confirming finish/cancel of {session.active_flow} before switching",
                    },
                )
            session.pending_cancel_confirm = False
            next_intent = session.pending_next_intent
            session.pending_next_intent = None
            if nlu.is_affirmative(text) or nlu.is_cancel_request(text):
                self._reset_active_flow(session)
                if next_intent and not nlu.is_cancel_request(text):
                    return self._start_intent(session, next_intent, "")
                return self._reply_turn(T.cancel_draft_abandoned(lang), session)
            return self._reply_turn(self._reprompt_current_step(session), session)

        # Explicit cancellation across no-draft / unconfirmed-draft / already-confirmed states
        if not low_conf and nlu.is_cancel_request(text):
            if session.state == DialogueState.COMPLETED or session.is_task_finished():
                return self._reply_turn(
                    T.cancel_already_confirmed(lang),
                    session,
                    guardrail={
                        "kind": "cancel_blocked",
                        "label": "Completed Booking Guard",
                        "detail": "Already confirmed — no external cancellation claimed",
                    },
                )
            if session.state in (
                DialogueState.RIDE_FLOW,
                DialogueState.FOOD_FLOW,
                DialogueState.PAPERWORK_FLOW,
                DialogueState.PACK_FLOW,
                DialogueState.RESUME_AFTER_DROP,
            ):
                self._reset_active_flow(session)
                return self._reply_turn(
                    T.cancel_draft_abandoned(lang),
                    session,
                    guardrail={
                        "kind": "consent_blocked",
                        "label": "Draft Cancelled Safely",
                        "detail": "Unconfirmed draft abandoned — 0 records committed",
                    },
                )
            return self._reply_turn(
                T.cancel_no_active(lang),
                session,
                guardrail={
                    "kind": "cancel_no_active",
                    "label": "No Active Draft",
                    "detail": "No active booking to cancel — 0 rides started",
                },
            )

        # Read-only coverage & capabilities explanations
        if not low_conf and nlu.is_coverage_request(text):
            return self._reply_turn(
                T.coverage_reply(lang),
                session,
                guardrail={
                    "kind": "coverage_info",
                    "label": "Demo Coverage Info",
                    "detail": "Explained Indirapuram landmarks without mutating state",
                },
            )
        if not low_conf and nlu.is_help_request(text):
            return self._reply_turn(
                T.capabilities_reply(lang),
                session,
                guardrail={
                    "kind": "capabilities_info",
                    "label": "Capabilities Info",
                    "detail": "Explained supported services without mutating state",
                },
            )

        # Mid-flow task-switch guard (SPEC §2: "Finish one task before starting another")
        if not low_conf and session.active_flow and session.state in (
            DialogueState.RIDE_FLOW,
            DialogueState.FOOD_FLOW,
            DialogueState.PAPERWORK_FLOW,
            DialogueState.PACK_FLOW,
        ):
            detected_intent = self._detect_any_intent(text)
            flow_intent_map = {
                "ride_flow": "ride",
                "food_flow": "food",
                "paperwork_flow": "paperwork",
                "pack_flow": f"pack:{session.active_pack_id}" if session.active_pack_id else "pack",
            }
            current_intent = flow_intent_map.get(session.active_flow)
            is_known_intent = detected_intent in ("ride", "food", "paperwork") or detected_intent.startswith("pack:")
            if (
                is_known_intent
                and detected_intent != current_intent
                and not self._utterance_fits_current_step(session, text)
            ):
                session.pending_cancel_confirm = True
                session.pending_next_intent = detected_intent
                return self._reply_turn(
                    T.finish_current_first(session.active_flow, lang),
                    session,
                )

        # Tentative low-confidence numbered choice confirmation (never commits a booking/order)
        if session.tentative_choice:
            tentative_resp = self._handle_tentative_choice(session, text, low_conf)
            if tentative_resp:
                return tentative_resp

        # Route to current state handler
        state = session.state
        if state == DialogueState.GREETING:
            return self._handle_greeting(session, text, confidence, is_obscured)
        if state == DialogueState.RESUME_AFTER_DROP:
            return self._handle_resume(session, text, confidence, is_obscured)
        if state == DialogueState.RIDE_FLOW:
            return self._handle_ride(session, text, confidence, is_obscured)
        if state == DialogueState.FOOD_FLOW:
            return self._handle_food(session, text, confidence, is_obscured)
        if state == DialogueState.PAPERWORK_FLOW:
            return self._handle_paperwork(session, text, confidence, is_obscured)
        if state == DialogueState.PACK_FLOW:
            return self._handle_pack(session, text, confidence, is_obscured)
        if state == DialogueState.RECOVERY:
            return self._handle_recovery(session, text, confidence, is_obscured)
        if state == DialogueState.COMPLETED:
            if not low_conf:
                idem_guard = {
                    "kind": "idempotent_guard",
                    "label": "Idempotent Booking Guard",
                    "detail": "Duplicate approval blocked — receipt already issued",
                }
                if session.active_flow == "ride_flow" and session.booking_committed and nlu.is_affirmative(text):
                    return self._reply_turn(T.already_booked(lang), session, guardrail=idem_guard)
                if session.active_flow == "food_flow" and session.food_ordered and nlu.is_affirmative(text):
                    return self._reply_turn(T.already_booked(lang), session, guardrail=idem_guard)
                if session.active_flow == "pack_flow" and session.pack_committed and nlu.is_affirmative(text):
                    return self._reply_turn(T.already_booked(lang), session, guardrail=idem_guard)
                new_intent = self._detect_any_intent(text)
                if new_intent in ("ride", "food", "paperwork") or new_intent.startswith("pack:"):
                    self._reset_active_flow(session)
                    return self._start_intent(session, new_intent, text)

        return self._reply_turn(T.ask_service(lang), session)

    def process_silence_timeout(self, session: DialogueSession) -> TurnResult:
        """Called when the 5-second silence timer fires."""
        session.silence_timeout_count += 1
        lang = session.language
        if session.silence_timeout_count == 1:
            reply = T.silence_reprompt(lang)
            return self._reply_turn(reply, session)
        reply = T.silence_goodbye(lang)
        callback = {
            "caller_phone": session.caller_phone,
            "caller_name": session.caller_name,
            "language": lang,
            "pending_step": f"{session.active_flow or 'greeting'}:{session.sub_step}",
            "reason": "double_silence_timeout",
        }
        session.dropped_at = time.time()
        return self._reply_turn(
            reply,
            session,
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
        if session.state == DialogueState.PACK_FLOW and session.active_pack_id:
            pack = pack_runner.PACKS.get(session.active_pack_id)
            if pack and session.sub_step != "confirm_pack":
                steps = pack.get("steps", [])
                if 0 <= session.pack_step_index < len(steps):
                    if pack_runner.match_step_option(steps[session.pack_step_index], text) is not None:
                        return True
        return False

    def _reset_active_flow(self, session: DialogueSession):
        session.state = DialogueState.GREETING
        session.active_flow = None
        session.sub_step = "ask_service"
        session.pickup = None
        session.destination = None
        session.ride_type = None
        session.preferred_vehicle = None
        session.max_budget = None
        session.ride_priority = None
        session.last_recommended_provider = ""
        session.last_recommended_type = None
        session.excluded_providers = []
        session.pending_recommendation = None
        session.pending_budget_conflict = None
        session.ride_provider = ""
        session.provider_quotes = []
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
        session.active_pack_id = None
        session.pack_step_index = 0
        session.pack_slots = {}
        session.pack_committed = False
        session.pending_choices = []
        session.pending_slot = None
        session.slot_retry_counts = {}
        session.choice_retry_counts = {}
        session.tentative_choice = None
        session.obscured_pickup_count = 0

    def _menu_prompt_for_slot(self, session: DialogueSession, slot: str) -> str:
        lang = session.language
        if slot == "service":
            session.pending_choices = ["ride", "food", "paperwork"]
            session.pending_slot = "service"
            return T.confidence_retry_choices(T.service_choice_labels(lang), lang)
        if slot == "pickup_choice":
            choices = session.pending_choices or LANDMARKS[:2]
            session.pending_choices = choices
            session.pending_slot = "pickup_choice"
            return T.ride_offer_landmarks([lm.name for lm in choices], lang)
        if slot == "dest_choice":
            dest_choices = [lm for lm in LANDMARKS if lm.name != session.pickup][:3]
            choices = session.pending_choices or dest_choices
            session.pending_choices = choices
            session.pending_slot = "dest_choice"
            return T.confidence_retry_choices([lm.name for lm in choices], lang)
        if slot == "restaurant":
            choices = session.pending_choices or RESTAURANTS[:3]
            session.pending_choices = choices
            session.pending_slot = "restaurant"
            return T.confidence_retry_choices([r.name for r in choices], lang)
        if slot in ("vehicle", "provider"):
            return self._ride_menu(session)
        return self._reprompt_current_step(session)

    def _apply_menu_choice(self, session: DialogueSession, slot: str, idx: int) -> TurnResult:
        lang = session.language
        session.choice_retry_counts.pop(slot, None)
        session.tentative_choice = None

        if slot == "service":
            intents = ["ride", "food", "paperwork"]
            chosen_intent = intents[idx]
            session.slot_retry_counts.pop("service", None)
            session.pending_choices = []
            session.pending_slot = None
            return self._start_intent(session, chosen_intent, "")

        if slot == "pickup_choice":
            choices = session.pending_choices or LANDMARKS[:2]
            lm = choices[idx]
            session.pickup = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.obscured_pickup_count = 0
            session.slot_retry_counts["pickup"] = 0
            if session.destination and session.ride_type:
                return self._ride_read_back(session)
            if session.destination:
                return self._ride_offer_vehicles(session)
            session.sub_step = "ask_destination"
            return self._reply_turn(T.ride_ask_destination(lang), session)

        if slot == "dest_choice":
            dest_choices = [lm for lm in LANDMARKS if lm.name != session.pickup][:3]
            choices = session.pending_choices or dest_choices
            lm = choices[idx]
            session.destination = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.slot_retry_counts["destination"] = 0
            return self._ride_offer_vehicles(session)

        if slot == "restaurant":
            choices = session.pending_choices or RESTAURANTS[:3]
            r = choices[idx]
            session.restaurant = r.name
            session.restaurant_eta = r.prep_minutes
            session.pending_slot = None
            session.pending_choices = []
            session.slot_retry_counts["restaurant"] = 0
            session.sub_step = "add_items"
            reply = T.food_ask_items(r.name, lang) + "\n" + T.food_menu_list(r.menu, lang)
            return self._reply_turn(reply, session)

        if slot in ("vehicle", "provider"):
            options = session.ride_options
            if idx < 0 or idx >= len(options):
                return self._ride_offer_vehicles(session)
            return self._select_quote(session, options[idx])

        return self._reply_turn(self._reprompt_current_step(session), session)

    def _handle_tentative_choice(self, session: DialogueSession, text: str, low_conf: bool) -> Optional[TurnResult]:
        tc = session.tentative_choice
        if not tc:
            return None
        slot = tc["slot"]
        idx = tc["index"]
        if low_conf:
            session.tentative_choice = None
            return None
        if nlu.is_affirmative(text) and not nlu.is_wait_or_deferral(text):
            return self._apply_menu_choice(session, slot, idx)
        is_pure_reject = (
            (nlu.is_negative(text) or nlu.is_none_of_these(text))
            and not (nlu.is_correction(text) and any(nlu.extract_correction_parts(text)))
            and not nlu.parse_vehicle_preference(text)
            and not nlu.parse_slot_change_request(text)
        )
        if is_pure_reject:
            session.tentative_choice = None
            return self._reply_turn(self._menu_prompt_for_slot(session, slot), session)
        session.tentative_choice = None
        return None

    def _handle_low_conf_menu_choice(
        self,
        session: DialogueSession,
        slot: str,
        text: str,
        confidence: float,
        is_obscured: bool,
        labels: list[str],
        default_menu_reply: str,
        guardrail: Optional[dict] = None,
    ) -> TurnResult:
        lang = session.language
        idx = nlu.parse_numbered_choice(text, labels)
        if is_obscured:
            session.choice_retry_counts[slot] = session.choice_retry_counts.get(slot, 0) + 1
        else:
            tentative_key = f"{slot}:tentative"
            tent_tries = session.choice_retry_counts.get(tentative_key, 0) + 1
            session.choice_retry_counts[tentative_key] = tent_tries
            if idx is not None and confidence < 0.7 and tent_tries == 1:
                session.tentative_choice = {"slot": slot, "index": idx, "label": labels[idx]}
                return self._reply_turn(
                    T.tentative_choice_confirm(labels[idx], lang),
                    session,
                    guardrail={
                        "kind": "low_conf_retry",
                        "label": "Tentative Choice Clarification",
                        "detail": f"Low-confidence choice {idx + 1} ({labels[idx]}) — awaiting explicit confirmation",
                    },
                )
            session.choice_retry_counts[slot] = session.choice_retry_counts.get(slot, 0) + 1

        return self._reply_turn(
            T.choice_keypad_recovery(labels, lang),
            session,
            guardrail=guardrail or {
                "kind": "low_conf_retry",
                "label": "Keypad Recovery Suggested",
                "detail": f"Repeated unclear choice on {slot} — keypad input suggested",
            },
        )

    def _reprompt_current_step(self, session: DialogueSession) -> str:
        lang = session.language
        if session.state == DialogueState.RESUME_AFTER_DROP:
            return T.resume_summary(session.active_flow or "", session.sub_step, self._session_slots(session), lang)
        if session.state == DialogueState.RIDE_FLOW:
            if session.sub_step == "ask_pickup":
                if session.pending_slot == "pickup_choice" and session.pending_choices:
                    return T.ride_offer_landmarks([c.name for c in session.pending_choices], lang)
                return T.ride_ask_pickup(lang)
            if session.sub_step == "ask_destination":
                if session.pending_slot == "dest_choice" and session.pending_choices:
                    return T.confidence_retry_choices([c.name for c in session.pending_choices], lang)
                return T.ride_ask_destination(lang)
            if session.sub_step == "select_vehicle":
                return self._ride_menu(session)
            if session.sub_step == "confirm_booking":
                return self._ride_confirmation_text(session)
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
                if session.paper_editing_field:
                    idx = session.paper_field_index
                    field_name = PAPERWORK_FIELDS[idx]
                    label = self._paperwork_label(field_name, lang)
                    return T.paperwork_ask_field_edit(label, lang)
                return self._paperwork_field_question(session)
        if session.state == DialogueState.PACK_FLOW and session.active_pack_id:
            pack = pack_runner.PACKS.get(session.active_pack_id)
            if pack:
                if session.sub_step == "confirm_pack":
                    return pack_runner.format_confirm_read_back(pack, session.pack_slots, lang)
                steps = pack.get("steps", [])
                if steps:
                    idx = max(0, min(session.pack_step_index, len(steps) - 1))
                    return pack_runner.format_step_prompt(pack, idx, lang)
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
        caller = find_caller_by_phone(norm_phone) if norm_phone else None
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
                preferred_vehicle=dropped_session.get("preferred_vehicle"),
                max_budget=dropped_session.get("max_budget"),
                ride_priority=dropped_session.get("ride_priority"),
                last_recommended_provider=dropped_session.get("last_recommended_provider", ""),
                last_recommended_type=dropped_session.get("last_recommended_type"),
                excluded_providers=list(dropped_session.get("excluded_providers", []) or []),
                ride_provider=dropped_session.get("ride_provider", ""),
                provider_quotes=[RideOption(**q) for q in dropped_session.get("provider_quotes", [])],
                booking_committed=dropped_session.get("booking_committed", False),
                restaurant=dropped_session.get("restaurant"),
                restaurant_eta=dropped_session.get("restaurant_eta", 0),
                cart=dropped_session.get("cart", []),
                delivery_address=dropped_session.get("delivery_address"),
                food_ordered=dropped_session.get("food_ordered", False),
                paper_field_index=dropped_session.get("paper_field_index", 0),
                paperwork_done=dropped_session.get("paperwork_done", False),
                active_pack_id=dropped_session.get("active_pack_id"),
                pack_step_index=dropped_session.get("pack_step_index", 0),
                pack_slots=dropped_session.get("pack_slots", {}) or {},
                pack_committed=dropped_session.get("pack_committed", False),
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
            opening = T.OPENING_TA if lang == "ta" else (T.OPENING_MR if lang == "mr" else T.OPENING_HI)
            if opening not in summary:
                return f"{opening} {summary}"
            return summary

        if session.caller_name:
            return T.greeting_known(session.caller_name, lang)
        return T.greeting_unknown(lang)

    # -----------------------------------------------------------------------
    # GREETING state
    # -----------------------------------------------------------------------

    def _handle_greeting(self, session: DialogueSession, text: str,
                         confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language
        low_conf = confidence < 0.7 or is_obscured

        if not session.caller_name:
            if low_conf or text.strip() in ("", "..."):
                return self._reply_turn(T.greeting_unknown(lang), session)

            if self._detect_any_intent(text) != "unknown":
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
            return self._reply_turn(T.ask_service(lang), session)

        punctuation_only = not text.strip(" .,?!…-\t\n")
        if (low_conf or punctuation_only) and session.sub_step in ("start", "ask_service"):
            session.sub_step = "ask_service"
            if session.pending_slot == "service" and session.pending_choices:
                labels = T.service_choice_labels(lang)
                return self._handle_low_conf_menu_choice(
                    session,
                    "service",
                    text,
                    confidence,
                    is_obscured,
                    labels,
                    T.confidence_retry_choices(labels, lang),
                )
            retries = session.slot_retry_counts.get("service", 0) + 1
            session.slot_retry_counts["service"] = retries
            guard = {
                "kind": "low_conf_retry",
                "label": "Low-Confidence Guard",
                "detail": f"Unclear service request blocked (attempt {retries}) — clarifying intent",
            }
            if retries >= 2:
                session.pending_choices = ["ride", "food", "paperwork"]
                session.pending_slot = "service"
                return self._reply_turn(
                    T.confidence_retry_choices(T.service_choice_labels(lang), lang),
                    session,
                    guardrail=guard,
                )
            return self._reply_turn(T.service_obscured_retry(lang), session, guardrail=guard)

        if session.sub_step == "ask_service":
            choice_idx = nlu.parse_numbered_choice(text, ["ride", "food", "paperwork"])
            if choice_idx is not None:
                return self._apply_menu_choice(session, "service", choice_idx)
            if nlu.is_affirmative(text) and not session.tentative_choice:
                if session.pending_slot == "service" and session.pending_choices:
                    return self._reply_turn(
                        T.confidence_retry_choices(T.service_choice_labels(lang), lang),
                        session,
                    )
                return self._reply_turn(T.ask_service(lang), session)

        return self._route_intent(session, text, confidence)

    # -----------------------------------------------------------------------
    # RESUME_AFTER_DROP state
    # -----------------------------------------------------------------------

    def _handle_resume(self, session: DialogueSession, text: str,
                       confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language

        if confidence < 0.7 or is_obscured:
            slots = self._session_slots(session)
            reply = T.resume_summary(session.active_flow or "", session.sub_step, slots, lang)
            return self._reply_turn(
                reply, session,
                guardrail={
                    "kind": "low_conf_retry",
                    "label": "Low-Confidence Guard",
                    "detail": "Noisy/low-confidence reply blocked — re-confirming resume",
                },
            )

        if nlu.is_affirmative(text):
            if not session.resumed:
                session.resumed = True
                tr = self._resume_to_pending_step(session)
                tr.guardrail = {
                    "kind": "resume_guard",
                    "label": "2-Step Resume Guard",
                    "detail": "Restored pending step without auto-committing; separate approval required",
                }
                return tr
            session.state = DialogueState(session.active_flow or "ride_flow")
            return self.process_turn(session, text, confidence=confidence, is_obscured=is_obscured)

        if nlu.is_negative(text):
            self._reset_active_flow(session)
            return self._reply_turn(T.resume_declined(lang), session)

        slots = self._session_slots(session)
        reply = T.resume_summary(session.active_flow or "", session.sub_step, slots, lang)
        return self._reply_turn(
            reply, session,
            guardrail={
                "kind": "consent_blocked",
                "label": "Consent Gate Blocked",
                "detail": "Unclear reply could not confirm resume — re-asking",
            },
        )

    def _resume_to_pending_step(self, session: DialogueSession) -> TurnResult:
        lang = session.language
        flow = session.active_flow or "ride_flow"
        saved_step = session.sub_step
        session.state = DialogueState(flow)

        if flow == "ride_flow":
            if session.pickup and session.destination and session.ride_type:
                return self._ride_read_back(session)
            if session.pickup and session.destination:
                return self._ride_offer_vehicles(session)
            if session.pickup:
                session.sub_step = "ask_destination"
                return self._reply_turn(T.ride_ask_destination(lang), session)
            session.sub_step = "ask_pickup"
            return self._reply_turn(T.ride_ask_pickup(lang), session)

        if flow == "food_flow":
            if saved_step == "confirm_order" and session.restaurant and session.cart and session.delivery_address:
                session.sub_step = "confirm_order"
                rest = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                eta = rest.prep_minutes if rest else 30
                reply = T.food_confirm_read_back(
                    session.restaurant, session.cart_as_tuples(),
                    session.delivery_address, session.cart_total(), eta, lang
                )
                return self._reply_turn(reply, session)
            if saved_step == "confirm_address" and session.restaurant and session.cart:
                session.sub_step = "confirm_address"
                return self._reply_turn(T.food_ask_address(lang), session)
            if saved_step == "add_items" and session.restaurant:
                session.sub_step = "add_items"
                rest = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
                reply = T.food_ask_items(session.restaurant, lang)
                if rest:
                    reply += "\n" + T.food_menu_list(rest.menu, lang)
                return self._reply_turn(reply, session)
            if saved_step == "list_restaurants" or (session.delivery_address and not session.restaurant):
                session.sub_step = "list_restaurants"
                return self._reply_turn(T.food_list_restaurants(RESTAURANTS, lang), session)
            session.sub_step = "ask_area"
            return self._reply_turn(T.food_ask_area(lang), session)

        if flow == "paperwork_flow":
            if saved_step == "confirm_intent":
                session.sub_step = "confirm_intent"
                return self._reply_turn(T.paperwork_confirm_intent(lang), session)
            session.paper_field_index = max(0, min(session.paper_field_index, len(PAPERWORK_FIELDS) - 1))
            session.sub_step = f"confirm_field_{session.paper_field_index}"
            reply = self._paperwork_field_question(session)
            return self._reply_turn(reply, session)

        if flow == "pack_flow" and session.active_pack_id:
            pack = pack_runner.PACKS.get(session.active_pack_id)
            if pack and pack.get("steps"):
                steps = pack["steps"]
                if saved_step == "confirm_pack" or session.pack_step_index >= len(steps):
                    session.sub_step = "confirm_pack"
                    return self._reply_turn(pack_runner.format_confirm_read_back(pack, session.pack_slots, lang), session)
                idx = max(0, min(session.pack_step_index, len(steps) - 1))
                session.pack_step_index = idx
                session.sub_step = f"pack_step_{idx}_{steps[idx]['slot']}"
                return self._reply_turn(pack_runner.format_step_prompt(pack, idx, lang), session)

        session.sub_step = "ask_service"
        return self._reply_turn(T.ask_service(lang), session)

    # -----------------------------------------------------------------------
    # Intent router
    # -----------------------------------------------------------------------

    def _route_intent(self, session: DialogueSession, text: str, confidence: float) -> TurnResult:
        intent = self._detect_any_intent(text)
        return self._start_intent(session, intent, text)

    def _start_intent(self, session: DialogueSession, intent: str, text: str) -> TurnResult:
        lang = session.language

        if intent == "ride":
            session.state = DialogueState.RIDE_FLOW
            session.active_flow = "ride_flow"
            session.sub_step = "ask_pickup"
            route_pickup, route_dest = nlu.extract_route_landmarks(text, resolve_landmark) if text else (None, None)
            ride_opt = resolve_ride(text) if text else None
            pref_veh = nlu.parse_vehicle_preference(text) if text else None
            if pref_veh:
                session.preferred_vehicle = pref_veh
            elif ride_opt:
                session.preferred_vehicle = ride_opt.type
            init_prefs = comparison.extract_session_preferences(text) if text else {}
            if "max_budget" in init_prefs:
                session.max_budget = init_prefs["max_budget"]
            if "priority" in init_prefs:
                session.ride_priority = init_prefs["priority"]
            if "preferred_vehicle" in init_prefs:
                session.preferred_vehicle = init_prefs["preferred_vehicle"]

            if route_pickup and route_dest:
                session.pickup = route_pickup
                session.destination = route_dest
                if ride_opt:
                    session.ride_type = ride_opt.type
                    session.preferred_vehicle = ride_opt.type
                    tr = self._ride_read_back(session)
                    tr.guardrail = {
                        "kind": "multi_slot_extracted",
                        "label": "Multi-Slot Route NLU",
                        "detail": f"{route_pickup} → {route_dest} ({ride_opt.type}) extracted in 1 turn",
                    }
                    return tr
                tr = self._ride_offer_vehicles(session)
                tr.guardrail = {
                    "kind": "multi_slot_extracted",
                    "label": "Multi-Slot Route NLU",
                    "detail": f"{route_pickup} → {route_dest} extracted in 1 turn",
                }
                return tr

            if route_dest:
                session.destination = route_dest

            route_info = (
                nlu.extract_route_analysis(
                    text,
                    inspect_landmark_candidate,
                    is_vague_pickup,
                    has_external_place,
                    is_home_pickup,
                )
                if text
                else None
            )
            if route_info:
                if route_info["pickup"]:
                    session.pickup = route_info["pickup"]
                if route_info["destination"]:
                    session.destination = route_info["destination"]

                if route_info["pickup_external"] or route_info["dest_external"]:
                    asking_for = "destination" if (session.pickup and not session.destination) else "pickup"
                    session.sub_step = "ask_destination" if asking_for == "destination" else "ask_pickup"
                    return self._reply_turn(
                        T.ride_out_of_area(lang, asking_for),
                        session,
                        guardrail={
                            "kind": "out_of_area_guard",
                            "label": "Indirapuram Scope Guard",
                            "detail": "Requested external place outside Indirapuram fixtures",
                        },
                    )

                qual_name = route_info["pickup_qualified"] or route_info["dest_qualified"]
                if qual_name:
                    qual_slot = "pickup" if route_info["pickup_qualified"] else "destination"
                    session.pending_local_landmark = qual_name
                    session.pending_local_slot = qual_slot
                    session.sub_step = "ask_destination" if qual_slot == "destination" else "ask_pickup"
                    return self._reply_turn(T.ride_confirm_local_landmark(qual_name, lang), session)

                if route_info["pickup_vague"]:
                    session.sub_step = "ask_pickup"
                    session.slot_retry_counts["pickup"] = 1
                    return self._reply_turn(
                        T.ride_ask_pickup_landmark(lang, is_home=route_info["pickup_home"]),
                        session,
                    )

                if session.pickup and session.destination:
                    return self._ride_read_back(session) if session.ride_type else self._ride_offer_vehicles(session)
                if session.destination and not session.pickup:
                    session.sub_step = "ask_pickup"
                    return self._reply_turn(T.ride_ask_pickup_landmark(lang), session)
                if session.pickup and not session.destination:
                    session.sub_step = "ask_destination"
                    return self._reply_turn(T.ride_ask_destination(lang), session)
                session.sub_step = "ask_pickup"
                return self._reply_turn(T.ride_ask_pickup_landmark(lang), session)

            if text and is_vague_pickup(text):
                session.slot_retry_counts["pickup"] = 1
                return self._reply_turn(
                    T.ride_ask_pickup_landmark(lang, is_home=is_home_pickup(text)),
                    session,
                )

            if text and has_external_place(text):
                return self._reply_turn(
                    T.ride_out_of_area(lang, "pickup"),
                    session,
                    guardrail={
                        "kind": "out_of_area_guard",
                        "label": "Indirapuram Scope Guard",
                        "detail": "Requested external place outside Indirapuram fixtures",
                    },
                )

            if route_dest and not route_pickup:
                return self._reply_turn(
                    T.ride_ask_pickup(lang),
                    session,
                    guardrail={
                        "kind": "multi_slot_extracted",
                        "label": "Destination Pre-Filled",
                        "detail": f"Drop set to {route_dest}; asking only for pickup",
                    },
                )

            lm, qual = inspect_landmark_candidate(text) if text else (None, None)
            dest_cued = bool(text and any(w in text.lower() for w in ("jaana", "jana", "to ", "जाना", "जायचे", "जायचं", "போக")))
            if qual:
                slot = "destination" if dest_cued else "pickup"
                session.pending_local_landmark = qual
                session.pending_local_slot = slot
                session.sub_step = "ask_destination" if slot == "destination" else "ask_pickup"
                return self._reply_turn(T.ride_confirm_local_landmark(qual, lang), session)

            if lm and not dest_cued:
                session.pickup = lm.name
                session.sub_step = "ask_destination"
                return self._reply_turn(T.ride_ask_destination(lang), session)
            if text and has_unknown_place_tokens(text):
                choices = LANDMARKS[:2]
                session.pending_choices = choices
                session.pending_slot = "pickup_choice"
                return self._reply_turn(
                    T.ride_unknown_place_choices([c.name for c in choices], lang),
                    session,
                    guardrail={
                        "kind": "out_of_area_guard",
                        "label": "Unmatched Location Guard",
                        "detail": "Preserved ride flow and offered demo landmarks instead of guessing",
                    },
                )
            return self._reply_turn(T.ride_ask_pickup(lang), session)

        if intent == "food":
            session.state = DialogueState.FOOD_FLOW
            session.active_flow = "food_flow"
            session.sub_step = "ask_area"
            rest = resolve_restaurant(text) if text else None
            area_lm = resolve_landmark(text) if text else None
            items = nlu.parse_food_items(text) if text else []
            if rest:
                session.restaurant = rest.name
                session.restaurant_eta = rest.prep_minutes
                if area_lm:
                    session.delivery_address = area_lm.name
                added = False
                for item_name, qty in items:
                    mi = rest.find_item(item_name)
                    if mi:
                        session.cart.append({"name": mi.item, "price": mi.price, "qty": qty})
                        added = True
                session.sub_step = "add_items"
                if added:
                    return self._reply_turn(
                        T.food_cart_update(session.cart_as_tuples(), session.cart_total(), lang),
                        session,
                        guardrail={
                            "kind": "multi_slot_extracted",
                            "label": "Multi-Slot Food NLU",
                            "detail": f"{rest.name} + {len(session.cart)} item(s) added from 1 turn",
                        },
                    )
                reply = T.food_ask_items(rest.name, lang) + "\n" + T.food_menu_list(rest.menu, lang)
                return self._reply_turn(reply, session)
            return self._reply_turn(T.food_ask_area(lang), session)

        if intent == "paperwork":
            session.state = DialogueState.PAPERWORK_FLOW
            session.active_flow = "paperwork_flow"
            session.sub_step = "confirm_intent"
            return self._reply_turn(T.paperwork_confirm_intent(lang), session)

        if intent.startswith("pack:"):
            pack_id = intent.split(":", 1)[1]
            pack = pack_runner.PACKS.get(pack_id)
            if pack and pack.get("steps"):
                steps = pack["steps"]
                session.state = DialogueState.PACK_FLOW
                session.active_flow = "pack_flow"
                session.active_pack_id = pack_id
                session.pack_step_index = 0
                session.pack_slots = {}
                session.pack_committed = False
                session.sub_step = f"pack_step_0_{steps[0]['slot']}"

                first_opt = pack_runner.match_step_option(steps[0], text) if text else None
                if first_opt:
                    session.pack_slots[steps[0]["slot"]] = first_opt["value"]
                    if "amount" in first_opt:
                        session.pack_slots["_amount"] = first_opt["amount"]
                    if len(steps) > 1:
                        session.pack_step_index = 1
                        session.sub_step = f"pack_step_1_{steps[1]['slot']}"
                        return self._reply_turn(pack_runner.format_step_prompt(pack, 1, lang), session)
                    session.sub_step = "confirm_pack"
                    return self._reply_turn(pack_runner.format_confirm_read_back(pack, session.pack_slots, lang), session)

                return self._reply_turn(pack_runner.format_step_prompt(pack, 0, lang), session)

        helpline = PAPERWORK["helpline"]
        return self._reply_turn(T.unknown_task_helpline(helpline, lang), session)

    # -----------------------------------------------------------------------
    # RIDE_FLOW
    # -----------------------------------------------------------------------

    def _apply_ride_correction(self, session: DialogueSession, text: str) -> Optional[str]:
        """
        Apply a targeted correction ('Pickup Mandir nahi, Metro', 'Metro nahi, Station',
        'Auto nahi, Car') against the named or negated slot.
        Returns updated slot name ('pickup' | 'destination' | 'ride_type') or None.
        """
        negated, replacement = nlu.extract_correction_parts(text)
        slot_hint = nlu.extract_correction_slot_hint(text)
        target = replacement or text

        ride_new = resolve_ride(target)
        if ride_new and not session.provider_quotes and nlu.is_correction(text):
            session.ride_type = ride_new.type
            session.preferred_vehicle = ride_new.type
            return "ride_type"

        lm_new = resolve_landmark(target)
        if not lm_new:
            return None

        lm_old = resolve_landmark(negated) if negated else None
        if slot_hint == "pickup":
            session.pickup = lm_new.name
            return "pickup"
        if slot_hint == "destination":
            session.destination = lm_new.name
            return "destination"
        if lm_old and session.pickup and lm_old.name == session.pickup and (
            not session.destination or lm_old.name != session.destination
        ):
            session.pickup = lm_new.name
            return "pickup"
        if lm_old and session.destination and lm_old.name == session.destination:
            session.destination = lm_new.name
            return "destination"
        if session.destination:
            session.destination = lm_new.name
            return "destination"
        session.pickup = lm_new.name
        return "pickup"

    def _ride_apply_prefs_in_collection(self, session: DialogueSession, text: str) -> Optional[TurnResult]:
        """Remember budget/priority/vehicle constraints voiced during pickup or destination steps."""
        prefs = comparison.extract_session_preferences(text)
        if not prefs:
            return None
        lm, qual = inspect_landmark_candidate(text)
        route_p, route_d = nlu.extract_route_landmarks(text, resolve_landmark)
        if lm or qual or route_p or route_d or has_external_place(text):
            return None
        lang = session.language
        if "max_budget" in prefs:
            session.max_budget = prefs["max_budget"]
        if "priority" in prefs:
            session.ride_priority = prefs["priority"]
        if "preferred_vehicle" in prefs:
            session.preferred_vehicle = prefs["preferred_vehicle"]

        if session.max_budget is not None:
            ack = f"Theek hai, ₹{session.max_budget} budget yaad rakha."
        elif session.ride_priority == "fastest":
            ack = "Theek hai, sabse jaldi pickup dhoondhenge."
        elif session.ride_priority == "cheapest":
            ack = "Theek hai, sabse sasta option dhoondhenge."
        else:
            ack = T.ride_vehicle_preference_ack(session.preferred_vehicle or "auto", lang)
        prompt = self._reprompt_current_step(session)
        return self._reply_turn(
            f"{ack}\n{prompt}",
            session,
            guardrail={
                "kind": "fare_comparison",
                "label": "Preference Saved",
                "detail": "Session ride constraints saved without assuming missing location",
            },
        )

    def _ride_handle_slot_change(self, session: DialogueSession, text: str) -> Optional[TurnResult]:
        lang = session.language
        slot_req = nlu.parse_slot_change_request(text)
        if not slot_req:
            return None
        session.booking_committed = False
        session.pending_recommendation = None
        session.pending_budget_conflict = None
        session.pending_slot = None
        session.pending_choices = []
        if slot_req == "pickup":
            session.pickup = None
            session.ride_type = None
            session.ride_provider = ""
            session.slot_retry_counts["pickup"] = 0
            session.obscured_pickup_count = 0
            session.sub_step = "ask_pickup"
            return self._reply_turn(
                T.ride_ask_pickup(lang),
                session,
                guardrail={
                    "kind": "slot_corrected",
                    "label": "Pickup Edit Requested",
                    "detail": f"Asking new pickup (Drop preserved: {session.destination or 'none'})",
                },
            )
        if slot_req == "destination":
            session.destination = None
            session.ride_type = None
            session.ride_provider = ""
            session.slot_retry_counts["destination"] = 0
            session.sub_step = "ask_destination"
            return self._reply_turn(
                T.ride_ask_destination(lang),
                session,
                guardrail={
                    "kind": "slot_corrected",
                    "label": "Destination Edit Requested",
                    "detail": f"Asking new drop (Pickup preserved: {session.pickup or 'none'})",
                },
            )
        tr = self._ride_offer_vehicles(session)
        tr.guardrail = {
            "kind": "slot_corrected",
            "label": "Vehicle Edit Requested",
            "detail": "Refreshing available vehicle choices without erasing route",
        }
        return tr

    def _ride_ack_vehicle_preference(self, session: DialogueSession, vehicle: str) -> TurnResult:
        """Update remembered vehicle preference while preserving missing slot prompt & pending choices."""
        lang = session.language
        session.preferred_vehicle = vehicle
        if session.ride_type and session.ride_type != vehicle:
            session.ride_type = None
            session.ride_provider = ""
        ack = T.ride_vehicle_preference_ack(vehicle, lang)
        if session.sub_step == "ask_pickup":
            if session.pending_slot == "pickup_choice" and session.pending_choices:
                prompt = T.ride_pickup_prompt_with_choices([c.name for c in session.pending_choices], lang)
            else:
                prompt = T.ride_ask_pickup(lang)
        elif session.sub_step == "ask_destination":
            if session.pending_slot == "dest_choice" and session.pending_choices:
                prompt = T.confidence_retry_choices([c.name for c in session.pending_choices], lang)
            else:
                prompt = T.ride_ask_destination(lang)
        else:
            prompt = self._ride_menu(session)
        return self._reply_turn(
            f"{ack}\n{prompt}",
            session,
            guardrail={
                "kind": "slot_corrected",
                "label": "Vehicle Preference Updated",
                "detail": f"Preference → {vehicle}; pending slot & choices preserved",
            },
        )

    def _handle_ride(self, session: DialogueSession, text: str,
                     confidence: float, is_obscured: bool) -> TurnResult:
        lang = session.language
        step = session.sub_step
        low_conf = confidence < 0.7 or is_obscured

        if not low_conf and nlu.is_wait_or_deferral(text):
            return self._reply_turn(
                T.ride_wait_pending(lang),
                session,
                remember_reply=False,
                guardrail={
                    "kind": "consent_blocked",
                    "label": "Booking Paused Safely",
                    "detail": "Wait/deferral detected — route & choices kept pending, 0 bookings created",
                },
            )

        if step == "ask_pickup":
            return self._ride_handle_pickup(session, text, confidence, is_obscured)
        if step == "ask_destination":
            return self._ride_handle_destination(session, text, confidence, is_obscured)
        if step == "select_vehicle":
            return self._ride_handle_vehicle_select(session, text, confidence, is_obscured)
        if step == "confirm_booking":
            return self._ride_handle_confirm(session, text, confidence, is_obscured)

        session.sub_step = "ask_pickup"
        return self._reply_turn(T.ride_ask_pickup(lang), session)

    def _ride_handle_pickup(self, session: DialogueSession, text: str,
                            confidence: float, is_obscured: bool) -> TurnResult:
        lang = session.language
        low_conf = confidence < 0.7 or is_obscured

        if session.pending_local_slot == "pickup" and session.pending_local_landmark and not low_conf:
            cand = session.pending_local_landmark
            session.pending_local_landmark = None
            session.pending_local_slot = None
            if is_external_confirmation(text):
                return self._reply_turn(
                    T.ride_out_of_area(lang, "pickup"),
                    session,
                    guardrail={
                        "kind": "out_of_area_guard",
                        "label": "Indirapuram Scope Guard",
                        "detail": "Caller confirmed place is outside Indirapuram",
                    },
                )
            if is_local_confirmation(text):
                session.pickup = cand
                session.pending_slot = None
                session.pending_choices = []
                session.obscured_pickup_count = 0
                session.slot_retry_counts["pickup"] = 0
                if session.destination and session.ride_type:
                    return self._ride_read_back(session)
                if session.destination:
                    return self._ride_offer_vehicles(session)
                session.sub_step = "ask_destination"
                return self._reply_turn(T.ride_ask_destination(lang), session)

        if not low_conf and nlu.is_none_of_these(text):
            session.pending_slot = None
            session.pending_choices = []
            session.obscured_pickup_count = 0
            session.slot_retry_counts["pickup"] = 0
            return self._reply_turn(
                T.ride_none_of_these_rejected(lang),
                session,
                guardrail={
                    "kind": "out_of_area_guard",
                    "label": "Suggestion Rejected Safely",
                    "detail": "Rejected offered pickup choices — 0 bookings created",
                },
            )

        if session.pending_slot == "pickup_choice" and not low_conf:
            choices = session.pending_choices or LANDMARKS[:2]
            numbered_idx = nlu.parse_numbered_choice(text, choices)
            if numbered_idx is not None:
                return self._apply_menu_choice(session, "pickup_choice", numbered_idx)

        if low_conf:
            session.obscured_pickup_count += 1
            session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
            if session.pending_slot == "pickup_choice":
                choices = session.pending_choices or LANDMARKS[:2]
                cleaned = nlu.normalize_indic(text).lower().strip(" \t\r\n.,!?।")
                exact_matches = [
                    (idx, lm)
                    for idx, lm in enumerate(choices)
                    if cleaned and (cleaned == lm.name.lower() or any(a == cleaned for a in lm.aliases))
                ]
                if len(exact_matches) == 1:
                    idx, lm = exact_matches[0]
                    session.pending_choices = choices
                    session.pending_slot = "pickup_choice"
                    return self._reply_turn(
                        T.ride_obscured_pickup_choice_hint(lm.name, idx + 1, lang),
                        session,
                    )
                session.pending_choices = choices
                session.pending_slot = "pickup_choice"
                labels = [lm.name for lm in choices]
                return self._handle_low_conf_menu_choice(
                    session,
                    "pickup_choice",
                    text,
                    confidence,
                    is_obscured,
                    labels,
                    T.ride_offer_landmarks(labels, lang),
                )
            if session.obscured_pickup_count == 1:
                reply = T.ride_obscured_retry(lang)
            else:
                landmark_names = [lm.name for lm in LANDMARKS[:2]]
                reply = T.ride_offer_landmarks(landmark_names, lang)
                session.pending_choices = LANDMARKS[:2]
                session.pending_slot = "pickup_choice"
            return self._reply_turn(reply, session)

        slot_resp = self._ride_handle_slot_change(session, text)
        if slot_resp:
            return slot_resp

        pref_resp = self._ride_apply_prefs_in_collection(session, text)
        if pref_resp:
            return pref_resp

        route_info = nlu.extract_route_analysis(
            text, inspect_landmark_candidate, is_vague_pickup, has_external_place, is_home_pickup
        )
        route_pickup, route_dest = nlu.extract_route_landmarks(text, resolve_landmark)
        lm, qual = inspect_landmark_candidate(text)
        veh_pref = nlu.parse_vehicle_preference(text)
        dest_cued = bool(any(w in text.lower() for w in ("jaana", "jana", "jaunga", "jaungi", "drop", "destination", "to ", "जाना", "जायचे", "जायचं", "போக")))

        # Pure vehicle preference or correction while pickup (or pickup choices) is pending
        if (
            veh_pref
            and not lm
            and not qual
            and not route_pickup
            and not route_dest
            and not is_vague_pickup(text)
            and not has_external_place(text)
            and not has_unknown_place_tokens(text)
        ):
            return self._ride_ack_vehicle_preference(session, veh_pref)

        # Landmark correction while asking pickup (e.g. 'Pickup Station nahi Mandir')
        if nlu.is_correction(text):
            updated = self._apply_ride_correction(session, text)
            if updated == "pickup" and session.pickup:
                session.pending_slot = None
                session.pending_choices = []
                session.obscured_pickup_count = 0
                session.slot_retry_counts["pickup"] = 0
                if session.destination and session.ride_type:
                    return self._ride_read_back(session)
                if session.destination:
                    return self._ride_offer_vehicles(session)
                session.sub_step = "ask_destination"
                return self._reply_turn(
                    T.ride_slot_updated("pickup", session.pickup, lang) + " " + T.ride_ask_destination(lang),
                    session,
                    guardrail={"kind": "slot_corrected", "label": "Single-Slot Correction", "detail": f"Pickup → {session.pickup}"},
                )

        if route_pickup and route_dest:
            session.pickup = route_pickup
            session.destination = route_dest
            session.pending_slot = None
            session.pending_choices = []
            session.obscured_pickup_count = 0
            session.slot_retry_counts["pickup"] = 0
            ride_opt = resolve_ride(text) or (resolve_ride(session.ride_type) if session.ride_type else None)
            if veh_pref:
                session.preferred_vehicle = veh_pref
            if ride_opt:
                session.ride_type = ride_opt.type
                session.preferred_vehicle = ride_opt.type
                tr = self._ride_read_back(session)
            else:
                tr = self._ride_offer_vehicles(session)
            tr.guardrail = {
                "kind": "multi_slot_extracted",
                "label": "Multi-Slot Route NLU",
                "detail": f"{route_pickup} → {route_dest} extracted together",
            }
            return tr

        # Destination supplied before pickup (e.g. 'Railway Station jaana hai')
        if route_dest and not route_pickup and not (route_info and (route_info["pickup_vague"] or route_info["pickup_external"] or route_info["pickup_qualified"])):
            session.destination = route_dest
            if veh_pref:
                session.preferred_vehicle = veh_pref
            retry = self._check_ride_endpoints(session)
            if retry:
                return retry
            if session.pending_slot == "pickup_choice" and session.pending_choices:
                prompt = T.ride_dest_saved_ask_pickup(route_dest, lang) + "\n" + "\n".join(
                    f"{i+1}. {c.name}" for i, c in enumerate(session.pending_choices[:3])
                )
            else:
                prompt = T.ride_dest_saved_ask_pickup(route_dest, lang)
            return self._reply_turn(
                prompt,
                session,
                guardrail={
                    "kind": "multi_slot_extracted",
                    "label": "Destination Saved",
                    "detail": f"Drop set to {route_dest}; continuing pickup collection",
                },
            )

        if route_info and not (route_info["pickup"] and route_info["destination"]):
            if route_info["destination"]:
                session.destination = route_info["destination"]
            if veh_pref:
                session.preferred_vehicle = veh_pref
            if route_info["pickup_external"] or route_info["dest_external"]:
                return self._reply_turn(
                    T.ride_out_of_area(lang, "pickup"),
                    session,
                    guardrail={
                        "kind": "out_of_area_guard",
                        "label": "Indirapuram Scope Guard",
                        "detail": "Requested external place outside Indirapuram fixtures",
                    },
                )
            qual_name = route_info["pickup_qualified"] or route_info["dest_qualified"]
            if qual_name:
                qual_slot = "pickup" if route_info["pickup_qualified"] else "destination"
                session.pending_local_landmark = qual_name
                session.pending_local_slot = qual_slot
                return self._reply_turn(T.ride_confirm_local_landmark(qual_name, lang), session)
            if route_info["pickup"]:
                session.pickup = route_info["pickup"]
                session.pending_slot = None
                session.pending_choices = []
                session.obscured_pickup_count = 0
                session.slot_retry_counts["pickup"] = 0
                session.sub_step = "ask_destination"
                prefix = (T.ride_vehicle_preference_ack(veh_pref, lang) + "\n") if veh_pref else ""
                return self._reply_turn(
                    prefix + T.ride_ask_destination(lang),
                    session,
                    guardrail={
                        "kind": "multi_slot_extracted",
                        "label": "Pickup & Vehicle Extracted",
                        "detail": f"Pickup → {session.pickup}" + (f", pref → {veh_pref}" if veh_pref else ""),
                    },
                )
            if route_info["pickup_vague"]:
                session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
                return self._reply_turn(
                    T.ride_ask_pickup_landmark(lang, is_home=route_info["pickup_home"]),
                    session,
                )

        if is_vague_pickup(text):
            session.slot_retry_counts["pickup"] = session.slot_retry_counts.get("pickup", 0) + 1
            if session.slot_retry_counts["pickup"] >= 2:
                landmark_names = [lm.name for lm in LANDMARKS[:2]]
                reply = T.ride_offer_landmarks(landmark_names, lang)
                session.pending_choices = LANDMARKS[:2]
                session.pending_slot = "pickup_choice"
            else:
                reply = T.ride_ask_pickup_landmark(lang, is_home=is_home_pickup(text))
            return self._reply_turn(reply, session)

        matches = ambiguous_landmarks(text)
        if len(matches) > 1 and all(m.match_score(text) < 1.0 for m in matches):
            names = [m.name for m in matches[:2]]
            reply = T.ride_offer_landmarks(names, lang)
            session.pending_choices = matches[:2]
            session.pending_slot = "pickup_choice"
            return self._reply_turn(reply, session)

        if lm and not dest_cued:
            session.pickup = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.obscured_pickup_count = 0
            session.slot_retry_counts["pickup"] = 0
            if veh_pref:
                session.preferred_vehicle = veh_pref
            if session.destination and session.ride_type:
                return self._ride_read_back(session)
            if session.destination:
                return self._ride_offer_vehicles(session)
            session.sub_step = "ask_destination"
            prefix = (T.ride_vehicle_preference_ack(veh_pref, lang) + "\n") if veh_pref else ""
            return self._reply_turn(prefix + T.ride_ask_destination(lang), session)

        if lm and dest_cued:
            session.destination = lm.name
            if veh_pref:
                session.preferred_vehicle = veh_pref
            return self._reply_turn(T.ride_dest_saved_ask_pickup(lm.name, lang), session)

        if qual:
            session.pending_local_landmark = qual
            session.pending_local_slot = "pickup"
            return self._reply_turn(T.ride_confirm_local_landmark(qual, lang), session)

        if has_external_place(text):
            return self._reply_turn(
                T.ride_out_of_area(lang, "pickup"),
                session,
                guardrail={
                    "kind": "out_of_area_guard",
                    "label": "Indirapuram Scope Guard",
                    "detail": "Requested pickup outside Indirapuram fixtures",
                },
            )

        choices = LANDMARKS[:2]
        session.pending_choices = choices
        session.pending_slot = "pickup_choice"
        return self._reply_turn(
            T.ride_unknown_place_choices([c.name for c in choices], lang),
            session,
            guardrail={
                "kind": "out_of_area_guard",
                "label": "Unmatched Location Guard",
                "detail": "Offered demo landmarks without guessing unfamiliar place",
            },
        )

    def _ride_handle_destination(self, session: DialogueSession, text: str,
                                 confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language
        low_conf = confidence < 0.7 or is_obscured

        dest_choices = [lm for lm in LANDMARKS if lm.name != session.pickup][:3]

        if session.pending_local_slot == "destination" and session.pending_local_landmark and not low_conf:
            cand = session.pending_local_landmark
            session.pending_local_landmark = None
            session.pending_local_slot = None
            if is_external_confirmation(text):
                return self._reply_turn(
                    T.ride_out_of_area(lang, "destination"),
                    session,
                    guardrail={
                        "kind": "out_of_area_guard",
                        "label": "Indirapuram Scope Guard",
                        "detail": "Caller confirmed place is outside Indirapuram",
                    },
                )
            if is_local_confirmation(text):
                session.destination = cand
                session.pending_slot = None
                session.pending_choices = []
                session.slot_retry_counts["destination"] = 0
                if not session.pickup:
                    session.sub_step = "ask_pickup"
                    return self._reply_turn(T.ride_ask_pickup(lang), session)
                if session.ride_type:
                    return self._ride_read_back(session)
                return self._ride_offer_vehicles(session)

        if not low_conf and nlu.is_none_of_these(text):
            session.destination = None
            session.pending_slot = None
            session.pending_choices = []
            session.slot_retry_counts["destination"] = 0
            session.sub_step = "ask_destination"
            return self._reply_turn(
                T.ride_none_of_these_rejected(lang),
                session,
                guardrail={
                    "kind": "out_of_area_guard",
                    "label": "Suggestion Rejected Safely",
                    "detail": f"Pickup preserved ({session.pickup or 'none'}) — 0 receipts created",
                },
            )

        if session.pending_slot == "dest_choice" and not low_conf:
            choices = session.pending_choices or dest_choices
            numbered_idx = nlu.parse_numbered_choice(text, choices)
            if numbered_idx is not None:
                return self._apply_menu_choice(session, "dest_choice", numbered_idx)

        if low_conf:
            if session.pending_slot == "dest_choice":
                choices = session.pending_choices or dest_choices
                session.pending_choices = choices
                session.pending_slot = "dest_choice"
                labels = [lm.name for lm in choices]
                return self._handle_low_conf_menu_choice(
                    session,
                    "dest_choice",
                    text,
                    confidence,
                    is_obscured,
                    labels,
                    T.confidence_retry_choices(labels, lang),
                )
            session.slot_retry_counts["destination"] = session.slot_retry_counts.get("destination", 0) + 1
            if session.slot_retry_counts["destination"] >= 2:
                names = [lm.name for lm in dest_choices]
                reply = T.confidence_retry_choices(names, lang)
                session.pending_choices = dest_choices
                session.pending_slot = "dest_choice"
            else:
                reply = T.confidence_retry_narrow("destination", lang)
            return self._reply_turn(reply, session)

        slot_resp = self._ride_handle_slot_change(session, text)
        if slot_resp:
            return slot_resp

        pref_resp = self._ride_apply_prefs_in_collection(session, text)
        if pref_resp:
            return pref_resp

        lm, qual = inspect_landmark_candidate(text)
        veh_pref = nlu.parse_vehicle_preference(text)
        if (
            veh_pref
            and not lm
            and not qual
            and not has_external_place(text)
            and not has_unknown_place_tokens(text)
        ):
            return self._ride_ack_vehicle_preference(session, veh_pref)

        if nlu.is_correction(text):
            updated = self._apply_ride_correction(session, text)
            if updated == "pickup" and session.pickup:
                return self._reply_turn(
                    T.ride_slot_updated("pickup", session.pickup, lang) + " " + T.ride_ask_destination(lang),
                    session,
                    guardrail={"kind": "slot_corrected", "label": "Single-Slot Correction", "detail": f"Pickup → {session.pickup}"},
                )
            if updated == "destination":
                tr = self._ride_offer_vehicles(session)
                tr.guardrail = {"kind": "slot_corrected", "label": "Single-Slot Correction", "detail": f"Pickup kept ({session.pickup}), Drop → {session.destination}"}
                return tr
            if updated == "ride_type" and session.ride_type:
                return self._ride_ack_vehicle_preference(session, session.ride_type)

        matches = [lm for lm in ambiguous_landmarks(text) if lm.name != session.pickup]
        if len(matches) > 1 and all(m.match_score(text) < 1.0 for m in matches):
            names = [m.name for m in matches[:2]]
            reply = T.ride_ambiguous_destination(names, lang)
            session.pending_choices = matches[:2]
            session.pending_slot = "dest_choice"
            return self._reply_turn(reply, session)

        if lm:
            session.destination = lm.name
            session.pending_slot = None
            session.pending_choices = []
            session.slot_retry_counts["destination"] = 0
            if not session.pickup:
                session.sub_step = "ask_pickup"
                return self._reply_turn(T.ride_ask_pickup(lang), session)
            if session.ride_type:
                return self._ride_read_back(session)
            return self._ride_offer_vehicles(session)

        if qual:
            session.pending_local_landmark = qual
            session.pending_local_slot = "destination"
            return self._reply_turn(T.ride_confirm_local_landmark(qual, lang), session)

        if has_external_place(text):
            return self._reply_turn(
                T.ride_out_of_area(lang, "destination"),
                session,
                guardrail={
                    "kind": "out_of_area_guard",
                    "label": "Indirapuram Scope Guard",
                    "detail": "Requested destination outside Indirapuram fixtures",
                },
            )

        session.pending_choices = dest_choices
        session.pending_slot = "dest_choice"
        return self._reply_turn(
            T.ride_unknown_place_choices([lm.name for lm in dest_choices], lang),
            session,
            guardrail={
                "kind": "out_of_area_guard",
                "label": "Unmatched Location Guard",
                "detail": f"Pickup preserved ({session.pickup or 'none'}) — offered demo landmarks",
            },
        )

    def _check_ride_endpoints(self, session: DialogueSession) -> Optional[TurnResult]:
        if not session.pickup or session.pickup != session.destination:
            return None
        session.destination = None
        session.pending_slot = None
        session.pending_choices = []
        session.slot_retry_counts["destination"] = 0
        session.sub_step = "ask_destination"
        return self._reply_turn(T.ride_same_destination(session.language), session)

    @staticmethod
    def _ride_menu(session: DialogueSession) -> str:
        options = session.ride_options
        if not options:
            msg, _ = comparison.recommend_from_preferences(
                session.provider_quotes or RIDES,
                session.language,
                max_budget=session.max_budget,
                priority=session.ride_priority,
                preferred_vehicle=session.preferred_vehicle,
                excluded_providers=session.excluded_providers,
            )
            return msg
        menu_txt = (
            comparison.provider_menu(options, session.language)
            if session.provider_quotes
            else T.ride_quote_options(options, session.language)
        )
        if session.preferred_vehicle and not session.ride_type:
            note = T.ride_vehicle_preference_note(session.preferred_vehicle, session.language)
            return f"{note}\n{menu_txt}"
        return menu_txt

    @staticmethod
    def _ride_confirmation_text(session: DialogueSession) -> str:
        ride = session.selected_ride()
        if not ride:
            return DialogueEngine._ride_menu(session)
        vehicle = comparison.label(ride, session.language) if ride.provider else ride.type
        return T.ride_confirm_read_back(session.pickup, session.destination, vehicle, ride.fare, session.language)

    def _ride_offer_vehicles(self, session: DialogueSession) -> TurnResult:
        retry = self._check_ride_endpoints(session)
        if retry:
            return retry
        session.sub_step = "select_vehicle"
        session.ride_type = None
        session.ride_provider = ""
        session.pending_recommendation = None
        session.pending_budget_conflict = None
        if session.max_budget is not None or session.ride_priority is not None or session.excluded_providers:
            quotes = session.provider_quotes or demo_ride_quotes()
            if quotes:
                session.provider_quotes = quotes
            reply, rec = comparison.recommend_from_preferences(
                session.provider_quotes or RIDES,
                session.language,
                max_budget=session.max_budget,
                priority=session.ride_priority,
                preferred_vehicle=session.preferred_vehicle,
                excluded_providers=session.excluded_providers,
                previous_provider=session.last_recommended_provider,
            )
            session.last_recommended_provider = rec.provider if rec else ""
            session.last_recommended_type = rec.type if rec else None
            if rec and session.ride_priority in ("cheapest", "fastest"):
                session.pending_recommendation = {
                    "provider": rec.provider,
                    "type": rec.type,
                    "fare": rec.fare,
                }
            return self._reply_turn(reply, session)
        return self._reply_turn(self._ride_menu(session), session)

    def _ask_budget_conflict(self, session: DialogueSession, candidate: RideOption) -> TurnResult:
        lang = session.language
        lbl = comparison.label(candidate, lang) if candidate.provider else candidate.type.capitalize()
        session.pending_budget_conflict = {
            "target_fare": candidate.fare,
            "preferred_vehicle": candidate.type,
            "provider": candidate.provider,
        }
        session.pending_recommendation = None
        if lang == "ta":
            msg = f"{lbl} ₹{candidate.fare}. உங்கள் பட்ஜெட் ₹{session.max_budget}. பட்ஜெட்டை மாற்றவா?"
        elif lang == "mr":
            msg = f"{lbl} ₹{candidate.fare} ची आहे. तुमचे बजेट ₹{session.max_budget} आहे.\nबजेट बदलायचे का?"
        elif lang == "hi":
            msg = f"{lbl} ₹{candidate.fare} की है। आपका बजट ₹{session.max_budget} है।\nक्या आप बजट बदलना चाहेंगे?"
        else:
            msg = f"{lbl} ₹{candidate.fare} ki hai. Aapka budget ₹{session.max_budget} hai.\nKya aap budget badalna chahenge?"
        return self._reply_turn(
            msg,
            session,
            guardrail={
                "kind": "fare_comparison",
                "label": "Budget Conflict Guard",
                "detail": f"Blocked over-budget option (₹{candidate.fare} > ₹{session.max_budget}) — 0 bookings created",
            },
        )

    def _select_quote(self, session: DialogueSession, ride: RideOption) -> TurnResult:
        if session.max_budget is not None and ride.fare > session.max_budget:
            return self._ask_budget_conflict(session, ride)
        if ride.provider and ride.provider.lower() in {p.lower() for p in session.excluded_providers}:
            return self._ride_offer_vehicles(session)
        session.pending_recommendation = None
        session.pending_budget_conflict = None
        session.ride_type = ride.type
        session.ride_provider = ride.provider
        return self._ride_read_back(session)

    def _handle_ride_options(self, session: DialogueSession, text: str) -> Optional[TurnResult]:
        """Shared menu commands at selection and read-back. None of these can commit."""
        lang = session.language
        if nlu.is_wait_or_deferral(text):
            return self._reply_turn(
                T.ride_wait_pending(lang),
                session,
                remember_reply=False,
                guardrail={
                    "kind": "consent_blocked",
                    "label": "Booking Paused Safely",
                    "detail": "Wait/deferral detected — nothing selected or booked",
                },
            )

        inventory = session.provider_quotes or demo_ride_quotes() or RIDES
        options = session.ride_options

        # Handle explicit budget conflict confirmation ("Kya aap budget badalna chahenge?")
        if session.pending_budget_conflict:
            conflict = session.pending_budget_conflict
            if nlu.is_affirmative(text):
                session.pending_budget_conflict = None
                session.max_budget = max(session.max_budget or 0, int(conflict["target_fare"]))
                if conflict.get("preferred_vehicle"):
                    session.preferred_vehicle = conflict["preferred_vehicle"]
                prov = conflict.get("provider")
                match = next((q for q in session.ride_options if prov and q.provider == prov), None)
                if match:
                    return self._select_quote(session, match)
                return self._ride_offer_vehicles(session)
            if nlu.is_negative(text):
                session.pending_budget_conflict = None
                return self._ride_offer_vehicles(session)
            session.pending_budget_conflict = None

        # P0.4: Resolve provider negation & replacement BEFORE positive provider matching
        negated_providers, rhs_clean = comparison.detect_provider_negation(text, inventory)
        if negated_providers:
            existing_excl = {p.lower() for p in session.excluded_providers}
            for p in negated_providers:
                if p.lower() not in existing_excl:
                    session.excluded_providers.append(p)
                    existing_excl.add(p.lower())
            session.pending_recommendation = None
            if session.ride_provider and session.ride_provider.lower() in existing_excl:
                session.ride_type = None
                session.ride_provider = ""
            if not session.provider_quotes and inventory:
                session.provider_quotes = list(inventory)
            if rhs_clean:
                veh_rep = nlu.parse_vehicle_preference(rhs_clean)
                if veh_rep:
                    session.preferred_vehicle = veh_rep
                    elig = session.ride_options
                    if len(elig) == 1:
                        return self._select_quote(session, elig[0])
                    if not elig and session.max_budget is not None:
                        inv_veh = [q for q in inventory if q.type == veh_rep and q.provider.lower() not in existing_excl]
                        if inv_veh:
                            return self._ask_budget_conflict(session, min(inv_veh, key=lambda q: q.fare))
                    return self._ride_offer_vehicles(session)
                idx_rep = comparison.numbered_choice(rhs_clean, options)
                if idx_rep is not None:
                    chosen = options[idx_rep]
                    if chosen.provider.lower() not in existing_excl:
                        return self._select_quote(session, chosen)
                prov_rep = comparison.match_provider_choice(rhs_clean, [q for q in inventory if q.provider.lower() not in existing_excl])
                if len(prov_rep) == 1:
                    return self._select_quote(session, prov_rep[0])
            return self._ride_offer_vehicles(session)

        # P0.1: Explicit acceptance or rejection of a pending recommendation (never auto-commits)
        if session.sub_step == "select_vehicle" and session.pending_recommendation:
            rec_info = session.pending_recommendation
            if nlu.is_affirmative(text):
                session.pending_recommendation = None
                rec_opt = next(
                    (
                        q for q in options
                        if q.provider == rec_info.get("provider") and q.type == rec_info.get("type")
                    ),
                    None,
                )
                if rec_opt:
                    return self._select_quote(session, rec_opt)
                return self._ride_offer_vehicles(session)
            if nlu.is_negative(text) and not comparison.extract_session_preferences(text):
                session.pending_recommendation = None
                session.ride_priority = None
                return self._ride_offer_vehicles(session)

        if comparison.wants_providers(text):
            quotes = session.provider_quotes or demo_ride_quotes()
            if quotes:
                session.provider_quotes = quotes
                return self._ride_offer_vehicles(session)
            return self._reply_turn(comparison.unavailable(lang) + "\n" + self._reprompt_current_step(session), session)

        index = comparison.numbered_choice(text, options)
        if index is not None:
            return self._select_quote(session, options[index])
        choice = comparison.preference_selection(text, options)
        if choice:
            return self._select_quote(session, choice)

        words = comparison._words(text)
        if (
            session.sub_step == "select_vehicle"
            and session.last_recommended_provider
            and words in {"ye wala", "yeh wala", "yehi", "yahi", "yehi wala", "yahi wala", "this one", "theek hai ye wala", "theek hai yeh wala"}
        ):
            rec_opt = next((q for q in options if q.provider == session.last_recommended_provider), None)
            if rec_opt:
                return self._select_quote(session, rec_opt)

        # Named provider selection (e.g. 'Theek hai, Savera wala') — eligible only, or budget conflict
        provider_pool = session.provider_quotes or demo_ride_quotes()
        named_providers = comparison._named(text, provider_pool) if provider_pool else []
        if len(named_providers) == 1 and "?" not in text and "？" not in text and not (set(words.split()) & comparison._PRICE) and not (set(words.split()) & comparison._DIFF):
            if not session.provider_quotes and provider_pool:
                session.provider_quotes = provider_pool
            target = named_providers[0]
            if target.provider.lower() in {p.lower() for p in session.excluded_providers}:
                return self._ride_offer_vehicles(session)
            if session.max_budget is not None and target.fare > session.max_budget:
                return self._ask_budget_conflict(session, target)
            return self._select_quote(session, target)

        # Preference updates ('Mere paas sirf sau rupaye hain', 'Lekin mujhe jaldi jaana hai', 'Nahi, paise bachane hain')
        # Questions ('Car under ₹100?') are answered read-only by comparison.answer below.
        prefs = comparison.extract_session_preferences(text) if ("?" not in text and "？" not in text) else {}
        if prefs:
            session.pending_recommendation = None
            session.pending_budget_conflict = None
            if "max_budget" in prefs:
                session.max_budget = prefs["max_budget"]
            if "priority" in prefs:
                session.ride_priority = prefs["priority"]
            if "preferred_vehicle" in prefs:
                session.preferred_vehicle = prefs["preferred_vehicle"]
                if session.ride_type and session.ride_type != session.preferred_vehicle:
                    session.ride_type = None
                    session.ride_provider = ""
            if not session.provider_quotes:
                dq = demo_ride_quotes()
                if dq:
                    session.provider_quotes = dq
            reply, rec = comparison.recommend_from_preferences(
                session.provider_quotes or RIDES,
                lang,
                max_budget=session.max_budget,
                priority=session.ride_priority,
                preferred_vehicle=session.preferred_vehicle,
                excluded_providers=session.excluded_providers,
                previous_provider=session.last_recommended_provider,
            )
            session.last_recommended_provider = rec.provider if rec else ""
            session.last_recommended_type = rec.type if rec else None
            if rec and session.ride_priority in ("cheapest", "fastest"):
                session.pending_recommendation = {
                    "provider": rec.provider,
                    "type": rec.type,
                    "fare": rec.fare,
                }
            session.sub_step = "select_vehicle"
            session.ride_type = None
            session.ride_provider = ""
            return self._reply_turn(
                reply,
                session,
                guardrail={
                    "kind": "fare_comparison",
                    "label": "Dynamic Recommendation",
                    "detail": "Filtered & ranked from quotes — selection & approval still required",
                },
            )

        # Unaffordable explicit vehicle request when max_budget is active (e.g. "Car chahiye" with ₹100 budget)
        veh_req = nlu.parse_vehicle_preference(text)
        if veh_req and session.max_budget is not None and "?" not in text and "？" not in text:
            elig_veh = [q for q in options if q.type == veh_req]
            if not elig_veh:
                inv_veh = [q for q in inventory if q.type == veh_req and q.provider.lower() not in {p.lower() for p in session.excluded_providers}]
                if inv_veh:
                    session.preferred_vehicle = veh_req
                    return self._ask_budget_conflict(session, min(inv_veh, key=lambda q: q.fare))

        answer = comparison.answer(
            text,
            session.provider_quotes or RIDES,
            lang,
            max_budget=session.max_budget,
            priority=session.ride_priority,
            preferred_vehicle=session.preferred_vehicle,
            anchor_provider=session.last_recommended_provider,
            selected_ride=session.selected_ride(),
        )
        if answer:
            confirming = session.sub_step == "confirm_booking"
            if confirming:
                # Make clear which offer a subsequent yes would approve.
                answer += "\n" + self._ride_confirmation_text(session)
            return self._reply_turn(answer, session, guardrail={
                "kind": "consent_blocked" if confirming else "fare_comparison",
                "label": "Fare comparison", "detail": "Information only — no booking made",
            })
        if session.provider_quotes:
            _, replacement = nlu.extract_correction_parts(text)
            if not replacement and nlu.is_negative(text):
                return None
            matches = comparison.match_provider_choice(replacement or text, options)
            if len(matches) == 1:
                return self._select_quote(session, matches[0])
            if matches:
                return self._ride_offer_vehicles(session)
        return None

    def _ride_handle_vehicle_select(self, session: DialogueSession, text: str,
                                    confidence: float, is_obscured: bool = False) -> TurnResult:
        if confidence < 0.7 or is_obscured:
            options = session.ride_options
            labels = [
                f"{r.provider} {r.type.capitalize()}" if session.provider_quotes else r.type.capitalize()
                for r in options
            ]
            slot = "provider" if session.provider_quotes else "vehicle"
            return self._handle_low_conf_menu_choice(
                session,
                slot,
                text,
                confidence,
                is_obscured,
                labels,
                self._ride_menu(session),
            )
        slot_resp = self._ride_handle_slot_change(session, text)
        if slot_resp:
            return slot_resp
        result = self._handle_ride_options(session, text)
        if result:
            return result
        if nlu.is_correction(text):
            updated = self._apply_ride_correction(session, text)
            if updated in ("pickup", "destination"):
                return self._ride_offer_vehicles(session)
            if updated == "ride_type" and session.ride_type:
                return self._ride_read_back(session)
        if session.provider_quotes:
            return self._ride_offer_vehicles(session)
        ride = resolve_ride(text)
        if ride:
            return self._select_quote(session, ride)
        session.slot_retry_counts["ride_type"] = session.slot_retry_counts.get("ride_type", 0) + 1
        if not session.ride_options:
            return self._reply_turn(self._ride_menu(session), session)
        if session.slot_retry_counts["ride_type"] >= 2:
            labels = [
                f"{r.provider} {r.type.capitalize()}" if session.provider_quotes else r.type.capitalize()
                for r in session.ride_options
            ]
            reply = T.confidence_retry_choices(labels, session.language)
        else:
            reply = self._ride_menu(session)
        return self._reply_turn(reply, session)

    def _ride_read_back(self, session: DialogueSession) -> TurnResult:
        retry = self._check_ride_endpoints(session)
        if retry:
            return retry
        if not session.selected_ride():
            return self._ride_offer_vehicles(session)
        session.sub_step = "confirm_booking"
        return self._reply_turn(self._ride_confirmation_text(session), session)

    def _ride_handle_confirm(self, session: DialogueSession, text: str,
                             confidence: float, is_obscured: bool = False) -> TurnResult:
        retry = self._check_ride_endpoints(session)
        if retry:
            return retry
        lang = session.language

        ride = session.selected_ride()
        if not ride:
            return self._ride_offer_vehicles(session)
        if confidence < 0.7 or is_obscured:
            reply = self._ride_confirmation_text(session)
            return self._reply_turn(
                reply, session,
                guardrail={
                    "kind": "low_conf_retry",
                    "label": "Low-Confidence Guard",
                    "detail": "Low-confidence approval blocked — 0 bookings created",
                },
            )

        if nlu.is_wait_or_deferral(text):
            return self._reply_turn(
                T.ride_wait_pending(lang),
                session,
                remember_reply=False,
                guardrail={
                    "kind": "consent_blocked",
                    "label": "Booking Paused Safely",
                    "detail": "Wait/deferral detected — route & fare kept pending, 0 bookings created",
                },
            )

        slot_resp = self._ride_handle_slot_change(session, text)
        if slot_resp:
            return slot_resp

        result = self._handle_ride_options(session, text)
        if result:
            return result

        if nlu.is_ride_confirm_approval(text):
            if ride not in session.ride_options:
                return self._ride_offer_vehicles(session)
            if session.booking_committed:
                return self._reply_turn(T.already_booked(lang), session)
            session.booking_committed = True
            session.sub_step = "completed"
            session.state = DialogueState.COMPLETED

            booked_reply = T.ride_booked(DRIVER["name"], DRIVER["plate"], ride.eta_minutes, lang, fare=ride.fare)
            receipt_text = T.receipt_ride(
                DRIVER["name"], DRIVER["plate"],
                session.pickup, session.destination,
                ride.fare, ride.eta_minutes, lang
            )
            if ride.provider:
                service = comparison.label(ride, lang)
                booked_reply = f"{service}.\n{booked_reply}"
                receipt_text += f"\n{service} · Demo"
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
                    **({"provider": ride.provider} if ride.provider else {}),
                    "fare": ride.fare,
                    "eta_minutes": ride.eta_minutes,
                    "driver": DRIVER["name"],
                    "plate": DRIVER["plate"],
                },
                "receipt_text": receipt_text,
            }
            return self._reply_turn(booked_reply, session, receipt=receipt, sms=receipt_text, call_ended=True)

        if nlu.is_negative(text):
            updated = self._apply_ride_correction(session, text)
            if updated is not None:
                tr = self._ride_read_back(session)
                tr.guardrail = {
                    "kind": "slot_corrected",
                    "label": "Single-Slot Correction",
                    "detail": f"Updated {updated} before booking — re-confirming read-back",
                }
                return tr
            self._reset_active_flow(session)
            return self._reply_turn(
                T.ask_service(lang), session,
                guardrail={
                    "kind": "consent_blocked",
                    "label": "Booking Cancelled Safely",
                    "detail": "Negation detected — 0 bookings created",
                },
            )

        reply = self._ride_confirmation_text(session)
        return self._reply_turn(
            reply, session,
            guardrail={
                "kind": "consent_blocked",
                "label": "Consent Gate Blocked",
                "detail": "Quoted/questioning/ambiguous reply rejected — 0 bookings created",
            },
        )

    # -----------------------------------------------------------------------
    # FOOD_FLOW
    # -----------------------------------------------------------------------

    def _handle_food(self, session: DialogueSession, text: str,
                     confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language
        step = session.sub_step
        low_conf = confidence < 0.7 or is_obscured

        if step == "ask_area":
            if low_conf:
                session.slot_retry_counts["food_area"] = session.slot_retry_counts.get("food_area", 0) + 1
                if session.slot_retry_counts["food_area"] >= 2:
                    return self._reply_turn(
                        T.confidence_retry_choices([lm.name for lm in LANDMARKS[:3]], lang),
                        session,
                    )
                return self._reply_turn(T.confidence_retry_narrow("delivery area", lang), session)
            lm = resolve_landmark(text)
            area = lm.name if lm else text.strip()
            session.delivery_address = area
            session.sub_step = "list_restaurants"
            return self._reply_turn(T.food_list_restaurants(RESTAURANTS, lang), session)

        if step == "list_restaurants":
            rest_choices = RESTAURANTS[:3]
            if low_conf:
                rest_labels = [r.name for r in rest_choices]
                if (
                    session.pending_slot == "restaurant"
                    or session.slot_retry_counts.get("restaurant", 0) >= 2
                    or (not is_obscured and nlu.parse_numbered_choice(text, rest_choices) is not None)
                ):
                    session.pending_choices = rest_choices
                    session.pending_slot = "restaurant"
                    return self._handle_low_conf_menu_choice(
                        session,
                        "restaurant",
                        text,
                        confidence,
                        is_obscured,
                        rest_labels,
                        T.confidence_retry_choices(rest_labels, lang),
                    )
                session.slot_retry_counts["restaurant"] = session.slot_retry_counts.get("restaurant", 0) + 1
                if session.slot_retry_counts["restaurant"] >= 2:
                    session.pending_choices = rest_choices
                    session.pending_slot = "restaurant"
                    return self._reply_turn(
                        T.confidence_retry_choices(rest_labels, lang),
                        session,
                    )
                return self._reply_turn(T.confidence_retry_narrow("restaurant", lang), session)

            numbered_idx = nlu.parse_numbered_choice(text, RESTAURANTS)
            if numbered_idx is not None:
                session.pending_choices = RESTAURANTS
                return self._apply_menu_choice(session, "restaurant", numbered_idx)

            rest = resolve_restaurant(text)
            if rest:
                session.restaurant = rest.name
                session.restaurant_eta = rest.prep_minutes
                session.sub_step = "add_items"
                reply = T.food_ask_items(rest.name, lang) + "\n" + T.food_menu_list(rest.menu, lang)
                return self._reply_turn(reply, session)

            return self._reply_turn(T.food_list_restaurants(RESTAURANTS, lang), session)

        if step == "add_items":
            if low_conf:
                return self._reply_turn(T.confidence_retry_narrow("item", lang), session)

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
                    return self._reply_turn(reply, session)

                numbered_idx = nlu.parse_numbered_choice(text, rest_obj.menu)
                if numbered_idx is not None:
                    mi = rest_obj.menu[numbered_idx]
                    session.cart.append({"name": mi.item, "price": mi.price, "qty": 1})
                    reply = T.food_cart_update(session.cart_as_tuples(), session.cart_total(), lang)
                    return self._reply_turn(reply, session)

                # Proceed to address confirmation on "haan/done" OR "nahi/bas/illai" ("nothing else")
                if session.cart and (nlu.is_affirmative(text) or nlu.is_negative(text) or "bas" in text.lower() or "बस" in text):
                    session.sub_step = "confirm_address"
                    return self._reply_turn(T.food_ask_address(lang), session)

                if items:
                    reply = (
                        T.food_item_not_on_menu(rest_obj.name, lang)
                        + "\n"
                        + T.food_menu_list(rest_obj.menu, lang)
                    )
                    return self._reply_turn(reply, session)

            return self._reply_turn(T.food_ask_items(session.restaurant or "restaurant", lang), session)

        if step == "confirm_address":
            if low_conf:
                return self._reply_turn(T.food_ask_address(lang), session)

            lm = resolve_landmark(text)
            if lm:
                session.delivery_address = lm.name
            else:
                _, replacement = nlu.extract_correction_parts(text)
                if replacement:
                    session.delivery_address = replacement
                elif nlu.is_negative(text):
                    return self._reply_turn(T.food_ask_address(lang), session)
                elif text.strip() and not nlu.is_affirmative(text):
                    session.delivery_address = text.strip()

            session.sub_step = "confirm_order"
            rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
            eta = rest_obj.prep_minutes if rest_obj else 30
            reply = T.food_confirm_read_back(
                session.restaurant, session.cart_as_tuples(),
                session.delivery_address, session.cart_total(), eta, lang
            )
            return self._reply_turn(reply, session)

        if step == "confirm_order":
            rest_obj = next((r for r in RESTAURANTS if r.name == session.restaurant), None)
            eta = rest_obj.prep_minutes if rest_obj else 30

            if low_conf:
                reply = T.food_confirm_read_back(
                    session.restaurant, session.cart_as_tuples(),
                    session.delivery_address, session.cart_total(), eta, lang
                )
                return self._reply_turn(
                    reply, session,
                    guardrail={
                        "kind": "low_conf_retry",
                        "label": "Low-Confidence Guard",
                        "detail": "Low-confidence approval blocked — 0 orders created",
                    },
                )

            if nlu.is_affirmative(text):
                if session.food_ordered:
                    return self._reply_turn(T.already_booked(lang), session)
                session.food_ordered = True
                session.state = DialogueState.COMPLETED
                session.sub_step = "completed"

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
                return self._reply_turn(ordered_reply, session, receipt=receipt, sms=receipt_text)

            if nlu.is_negative(text):
                lower = text.lower()
                if any(w in lower for w in ("cancel", "band", "रद्द", "ரத்து")):
                    self._reset_active_flow(session)
                    return self._reply_turn(
                        T.ask_service(lang), session,
                        guardrail={"kind": "consent_blocked", "label": "Order Cancelled Safely", "detail": "0 orders placed"},
                    )
                session.sub_step = "add_items"
                return self._reply_turn(
                    T.food_ask_items(session.restaurant or "", lang), session,
                    guardrail={"kind": "slot_corrected", "label": "Order Returned to Items", "detail": "Modification requested before commit"},
                )

            reply = T.food_confirm_read_back(
                session.restaurant, session.cart_as_tuples(),
                session.delivery_address, session.cart_total(), eta, lang
            )
            return self._reply_turn(
                reply, session,
                guardrail={
                    "kind": "consent_blocked",
                    "label": "Consent Gate Blocked",
                    "detail": "Explicit order approval required — 0 orders placed",
                },
            )

        return self._reply_turn(T.food_ask_area(lang), session)

    # -----------------------------------------------------------------------
    # PAPERWORK_FLOW
    # -----------------------------------------------------------------------

    def _handle_paperwork(self, session: DialogueSession, text: str,
                          confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language
        step = session.sub_step
        low_conf = confidence < 0.7 or is_obscured

        if step == "confirm_intent":
            if low_conf:
                return self._reply_turn(T.paperwork_confirm_intent(lang), session)
            if nlu.is_affirmative(text):
                session.paper_field_index = 0
                session.paper_editing_field = False
                session.sub_step = "confirm_field_0"
                return self._reply_turn(self._paperwork_field_question(session), session)
            if nlu.is_negative(text):
                self._reset_active_flow(session)
                return self._reply_turn(T.ask_service(lang), session)
            return self._reply_turn(T.paperwork_confirm_intent(lang), session)

        if step.startswith("confirm_field_"):
            idx = session.paper_field_index
            field_name = PAPERWORK_FIELDS[idx]
            label = self._paperwork_label(field_name, lang)

            if low_conf:
                if session.paper_editing_field:
                    return self._reply_turn(T.paperwork_ask_field_edit(label, lang), session)
                return self._reply_turn(self._paperwork_field_question(session), session)

            if session.paper_editing_field:
                val = text.strip()
                if val:
                    session.paperwork_overrides[field_name] = val
                    session.paper_editing_field = False
                    return self._reply_turn(self._paperwork_field_question(session), session)
                return self._reply_turn(T.paperwork_ask_field_edit(label, lang), session)

            if nlu.is_affirmative(text):
                idx += 1
                session.paper_field_index = idx
                if idx >= len(PAPERWORK_FIELDS):
                    return self._paperwork_complete(session)
                session.sub_step = f"confirm_field_{idx}"
                return self._reply_turn(self._paperwork_field_question(session), session)

            if nlu.is_negative(text):
                _, replacement = nlu.extract_correction_parts(text)
                if replacement:
                    session.paperwork_overrides[field_name] = replacement
                    return self._reply_turn(self._paperwork_field_question(session), session)
                session.paper_editing_field = True
                return self._reply_turn(T.paperwork_ask_field_edit(label, lang), session)

            return self._reply_turn(self._paperwork_field_question(session), session)

        return self._reply_turn(T.paperwork_confirm_intent(lang), session)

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

        label = self._paperwork_label(field_name, lang)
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
        return self._reply_turn(
            reply, session,
            receipt=receipt, sms=receipt_text, ration_draft=ration_draft,
        )

    # -----------------------------------------------------------------------
    # PACK_FLOW (Declarative JSON Workflow Packs)
    # -----------------------------------------------------------------------

    def _handle_pack(self, session: DialogueSession, text: str,
                     confidence: float, is_obscured: bool = False) -> TurnResult:
        lang = session.language
        low_conf = confidence < 0.7 or is_obscured
        pack_id = session.active_pack_id or ""
        pack = pack_runner.PACKS.get(pack_id)
        if not pack or not pack.get("steps"):
            self._reset_active_flow(session)
            return self._reply_turn(T.ask_service(lang), session)

        steps = pack["steps"]

        if session.sub_step == "confirm_pack":
            if low_conf:
                return self._reply_turn(
                    pack_runner.format_confirm_read_back(pack, session.pack_slots, lang),
                    session,
                    guardrail={
                        "kind": "low_conf_retry",
                        "label": "Low-Confidence Guard",
                        "detail": "Low-confidence approval blocked — 0 records committed",
                    },
                )
            if nlu.is_affirmative(text):
                if session.pack_committed:
                    return self._reply_turn(T.already_booked(lang), session)
                session.pack_committed = True
                session.state = DialogueState.COMPLETED
                session.sub_step = "completed"

                spoken_reply = pack_runner.format_pack_committed(pack, lang)
                receipt_text = pack_runner.format_pack_receipt(pack, session.pack_slots, lang)
                title = pack_runner.localized_text(pack.get("title", {}), lang)
                clean_slots = {k: v for k, v in session.pack_slots.items() if not k.startswith("_")}
                receipt = {
                    "type": f"pack:{pack_id}",
                    "caller_phone": session.caller_phone,
                    "caller_name": session.caller_name,
                    "language": lang,
                    "summary": f"{title} — {', '.join(str(v) for v in clean_slots.values())}",
                    "spoken_text": spoken_reply,
                    "payload": {
                        "pack_id": pack_id,
                        "domain": pack.get("domain", "custom"),
                        "slots": clean_slots,
                        "amount": session.pack_slots.get("_amount"),
                        "reference": pack.get("reference_code"),
                        "helpline": pack.get("helpline"),
                    },
                    "receipt_text": receipt_text,
                }
                return self._reply_turn(spoken_reply, session, receipt=receipt, sms=receipt_text, call_ended=True)

            if nlu.is_negative(text):
                self._reset_active_flow(session)
                return self._reply_turn(
                    T.ask_service(lang),
                    session,
                    guardrail={
                        "kind": "consent_blocked",
                        "label": "Workflow Cancelled Safely",
                        "detail": "Negation detected — 0 records committed",
                    },
                )

            return self._reply_turn(
                pack_runner.format_confirm_read_back(pack, session.pack_slots, lang),
                session,
                guardrail={
                    "kind": "consent_blocked",
                    "label": "Consent Gate Blocked",
                    "detail": "Ambiguous/quoted reply rejected — explicit consent required",
                },
            )

        idx = max(0, min(session.pack_step_index, len(steps) - 1))
        step = steps[idx]

        if low_conf:
            return self._reply_turn(
                pack_runner.format_step_prompt(pack, idx, lang),
                session,
                guardrail={
                    "kind": "low_conf_retry",
                    "label": "Low-Confidence Guard",
                    "detail": f"Unclear selection for {step['slot']} — re-prompting options",
                },
            )

        if nlu.is_negative(text) and any(w in text.lower() for w in ("cancel", "band", "रद्द", "ரத்து")):
            self._reset_active_flow(session)
            return self._reply_turn(T.ask_service(lang), session)

        opt = pack_runner.match_step_option(step, text)
        if opt:
            session.pack_slots[step["slot"]] = opt["value"]
            if "amount" in opt:
                session.pack_slots["_amount"] = opt["amount"]
            next_idx = idx + 1
            session.pack_step_index = next_idx
            if next_idx < len(steps):
                session.sub_step = f"pack_step_{next_idx}_{steps[next_idx]['slot']}"
                return self._reply_turn(pack_runner.format_step_prompt(pack, next_idx, lang), session)
            session.sub_step = "confirm_pack"
            return self._reply_turn(pack_runner.format_confirm_read_back(pack, session.pack_slots, lang), session)

        return self._reply_turn(pack_runner.format_step_prompt(pack, idx, lang), session)

    # -----------------------------------------------------------------------
    # RECOVERY state
    # -----------------------------------------------------------------------

    def _handle_recovery(self, session: DialogueSession, text: str,
                         confidence: float, is_obscured: bool = False) -> TurnResult:
        if session.active_flow:
            session.state = DialogueState(session.active_flow)
            return self.process_turn(session, text, confidence=confidence, is_obscured=is_obscured)
        session.state = DialogueState.GREETING
        return self._reply_turn(T.ask_service(session.language), session)

    def _session_slots(self, session: DialogueSession) -> dict:
        pack_title = ""
        if session.active_pack_id and session.active_pack_id in pack_runner.PACKS:
            pack_title = pack_runner.localized_text(
                pack_runner.PACKS[session.active_pack_id].get("title", {}),
                session.language,
            )
        return {
            "pickup": session.pickup,
            "destination": session.destination,
            "ride_type": session.ride_type,
            "restaurant": session.restaurant,
            "delivery_address": session.delivery_address,
            "pack_title": pack_title,
        }
