"""
Session model and state machine enums.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Optional
import time

from .fixtures_loader import RIDES, RideOption


class DialogueState(str, Enum):
    GREETING = "greeting"
    LANGUAGE_SELECTION = "language_selection"
    RIDE_FLOW = "ride_flow"
    FOOD_FLOW = "food_flow"
    PAPERWORK_FLOW = "paperwork_flow"
    PACK_FLOW = "pack_flow"
    RECOVERY = "recovery"
    RESUME_AFTER_DROP = "resume_after_drop"
    COMPLETED = "completed"


@dataclass
class DialogueSession:
    session_id: str
    caller_phone: str
    caller_name: Optional[str] = None
    language: str = "hi"            # "hi" | "hinglish" | "ta" | "mr"
    state: DialogueState = DialogueState.GREETING
    active_flow: Optional[str] = None  # "ride_flow" | "food_flow" | "paperwork_flow" | "pack_flow"
    sub_step: str = "start"

    # Ride slots
    pickup: Optional[str] = None
    destination: Optional[str] = None
    ride_type: Optional[str] = None   # "auto" | "car"
    preferred_vehicle: Optional[str] = None  # remembered preference ("auto" | "car")
    max_budget: Optional[int] = None
    ride_priority: Optional[str] = None      # "cheapest" | "fastest" | None
    last_recommended_provider: str = ""
    last_recommended_type: Optional[str] = None
    excluded_providers: list[str] = field(default_factory=list)
    pending_recommendation: Optional[dict] = None
    pending_budget_conflict: Optional[dict] = None
    # Preserve the exact menu and DTMF numbering on redial, not just the vehicle type.
    provider_quotes: list[RideOption] = field(default_factory=list)
    ride_provider: str = ""
    booking_committed: bool = False

    # Food slots
    restaurant: Optional[str] = None
    restaurant_eta: int = 0
    cart: list = field(default_factory=list)   # list of {name, price, qty}
    delivery_address: Optional[str] = None
    food_ordered: bool = False

    # Paperwork
    paper_field_index: int = 0        # which of 5 fields we're confirming
    paper_editing_field: bool = False
    paperwork_overrides: dict = field(default_factory=dict)
    paperwork_done: bool = False

    # Declarative Pack Flow (BFSI, Healthcare, etc.)
    active_pack_id: Optional[str] = None
    pack_step_index: int = 0
    pack_slots: dict = field(default_factory=dict)
    pack_committed: bool = False

    # Recovery / retry
    slot_retry_counts: dict = field(default_factory=dict)   # slot -> count
    choice_retry_counts: dict = field(default_factory=dict) # menu slot -> failed choice attempts
    obscured_pickup_count: int = 0
    last_pending_slot: Optional[str] = None
    tentative_choice: Optional[dict] = None

    # Drop / resume
    resumed: bool = False
    dropped_at: Optional[float] = None

    # Silence timer
    silence_timeout_count: int = 0

    # For offer-choices recovery
    pending_choices: list = field(default_factory=list)
    pending_slot: Optional[str] = None
    pending_local_landmark: Optional[str] = None
    pending_local_slot: Optional[str] = None  # "pickup" | "destination"

    # For mid-flow task-switch guard
    pending_cancel_confirm: bool = False
    pending_next_intent: Optional[str] = None

    # Last spoken/rendered prompt for read-only repeat
    last_reply: Optional[str] = None

    # Timestamp
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)

    def touch(self):
        self.last_active = time.time()

    @property
    def ride_options(self) -> list[RideOption]:
        from backend.dialogue.ride_comparison import eligible_quotes
        inventory = self.provider_quotes or RIDES
        return eligible_quotes(
            inventory,
            max_budget=self.max_budget,
            preferred_vehicle=self.preferred_vehicle,
            excluded_providers=self.excluded_providers,
        )

    def selected_ride(self) -> Optional[RideOption]:
        return next((q for q in self.ride_options
                     if q.type == self.ride_type and q.provider == self.ride_provider), None)

    def cart_total(self) -> int:
        return sum(item["price"] * item.get("qty", 1) for item in self.cart)

    def cart_as_tuples(self) -> list[tuple[str, int]]:
        result = []
        for item in self.cart:
            qty = item.get("qty", 1)
            label = f"{qty}x {item['name']}" if qty > 1 else item['name']
            result.append((label, item["price"] * qty))
        return result

    def is_task_finished(self) -> bool:
        return (
            self.state == DialogueState.COMPLETED
            or self.booking_committed
            or self.food_ordered
            or self.paperwork_done
            or self.pack_committed
        )

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "caller_phone": self.caller_phone,
            "caller_name": self.caller_name,
            "language": self.language,
            "state": self.state.value,
            "active_flow": self.active_flow,
            "sub_step": self.sub_step,
            "pickup": self.pickup,
            "destination": self.destination,
            "ride_type": self.ride_type,
            "preferred_vehicle": self.preferred_vehicle,
            "max_budget": self.max_budget,
            "ride_priority": self.ride_priority,
            "excluded_providers": list(self.excluded_providers),
            "pending_recommendation": self.pending_recommendation,
            "ride_provider": self.ride_provider,
            "ride_options": [asdict(q) for q in self.ride_options]
            if self.state == DialogueState.RIDE_FLOW and self.sub_step in ("select_vehicle", "confirm_booking") else [],
            "booking_committed": self.booking_committed,
            "restaurant": self.restaurant,
            "restaurant_eta": self.restaurant_eta,
            "cart": self.cart,
            "delivery_address": self.delivery_address,
            "food_ordered": self.food_ordered,
            "paper_field_index": self.paper_field_index,
            "paperwork_done": self.paperwork_done,
            "active_pack_id": self.active_pack_id,
            "pack_step_index": self.pack_step_index,
            "pack_slots": self.pack_slots,
            "pack_committed": self.pack_committed,
            "silence_timeout_count": self.silence_timeout_count,
            "dropped_at": self.dropped_at,
            "created_at": self.created_at,
            "last_active": self.last_active,
        }
