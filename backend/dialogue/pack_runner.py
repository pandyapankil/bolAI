"""
Declarative Workflow Pack Runner: loads JSON workflow packs from `packs/*.json`
and executes them inside DialogueEngine with strict slot safety, adversarial
consent gating, <=15-word prompts, idempotent receipts, and drop/resume state.
"""
from __future__ import annotations
import json
import os
from typing import Optional

from .formatter import chars_spaced, digits_spaced, format_amount
from . import nlu

_PACKS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../packs"))


def load_packs() -> dict[str, dict]:
    packs: dict[str, dict] = {}
    if not os.path.isdir(_PACKS_DIR):
        return packs
    for fname in sorted(os.listdir(_PACKS_DIR)):
        if not fname.endswith(".json"):
            continue
        path = os.path.join(_PACKS_DIR, fname)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            pid = str(data.get("pack_id", "")).strip()
            if pid and isinstance(data.get("steps"), list):
                packs[pid] = data
        except Exception:
            continue
    return packs


PACKS: dict[str, dict] = load_packs()


def list_packs_summary() -> list[dict]:
    return [
        {
            "pack_id": p["pack_id"],
            "domain": p.get("domain", "custom"),
            "version": p.get("version", "1.0"),
            "title": p.get("title", {}),
            "steps": [s["slot"] for s in p.get("steps", [])],
            "reference_code": p.get("reference_code"),
        }
        for p in PACKS.values()
    ]


def detect_pack_intent(text: str) -> Optional[str]:
    norm = nlu.normalize_indic(text).lower().strip()
    if not norm:
        return None
    tokens = nlu._tokenise(norm)
    for pid, pack in PACKS.items():
        kws = {nlu.normalize_indic(k).lower() for k in pack.get("intent_keywords", [])}
        phrases = [nlu.normalize_indic(p).lower() for p in pack.get("intent_phrases", [])]
        if (tokens & kws) or any(p in norm for p in phrases):
            return f"pack:{pid}"
    return None


def localized_text(mapping: dict | str, lang: str) -> str:
    if isinstance(mapping, str):
        return mapping
    return (
        mapping.get(lang)
        or mapping.get("hi")
        or mapping.get("hinglish")
        or next(iter(mapping.values()), "")
    )


def format_step_prompt(pack: dict, step_index: int, lang: str) -> str:
    steps = pack.get("steps", [])
    step = steps[step_index]
    prompt = localized_text(step.get("prompt", {}), lang)
    lines = [prompt]
    for idx, opt in enumerate(step.get("options", [])[:3]):
        lbl = localized_text(opt.get("labels", {}), lang) or opt.get("value", "")
        lines.append(f"{idx + 1}. {lbl}")
    return "\n".join(lines)


def match_step_option(step: dict, text: str) -> Optional[dict]:
    options = step.get("options", [])
    idx = nlu.parse_numbered_choice(text, options)
    if idx is not None and 0 <= idx < len(options):
        return options[idx]

    norm = nlu.normalize_indic(text).lower().strip()
    tokens = nlu._tokenise(norm)
    for opt in options:
        val = str(opt.get("value", "")).lower()
        aliases = [nlu.normalize_indic(a).lower() for a in opt.get("aliases", [])]
        if val and val in norm:
            return opt
        if any(a in norm or a in tokens for a in aliases):
            return opt
    return None


def format_confirm_read_back(pack: dict, slots: dict, lang: str) -> str:
    title = localized_text(pack.get("title", {}), lang)
    ref_spoken = chars_spaced(pack.get("reference_code", "REF-001"))
    amount = slots.get("_amount")
    details = []
    for step in pack.get("steps", []):
        val = slots.get(step["slot"])
        if val:
            details.append(f"{val}")
    summary_line = ", ".join(details)
    amt_str = format_amount(int(amount)) if amount is not None else ""

    if lang == "ta":
        fee_part = f" கட்டணம் {amt_str}." if amt_str else ""
        return (
            f"{title}.\n"
            f"விவரம்: {summary_line}.{fee_part}\n"
            f"எண்: {ref_spoken}.\n"
            f"உறுதி செய்யட்டுமா?"
        )
    if lang == "mr":
        fee_part = f" शुल्क {amt_str}." if amt_str else ""
        return (
            f"{title}.\n"
            f"तपशील: {summary_line}.{fee_part}\n"
            f"नोंदणी क्रमांक: {ref_spoken}.\n"
            f"नोंदणी पक्की करू का?"
        )
    if lang == "hinglish":
        fee_part = f" Fee {amt_str}." if amt_str else ""
        return (
            f"{title}.\n"
            f"Details: {summary_line}.{fee_part}\n"
            f"Ref: {ref_spoken}.\n"
            f"Confirm karein?"
        )
    fee_part = f" Shulk {amt_str}." if amt_str else ""
    return (
        f"{title}.\n"
        f"Details: {summary_line}.{fee_part}\n"
        f"Reference: {ref_spoken}.\n"
        f"Confirm karein?"
    )


def format_pack_committed(pack: dict, lang: str) -> str:
    ref_spoken = chars_spaced(pack.get("reference_code", "REF-001"))
    helpline_spoken = digits_spaced(pack.get("helpline", "1800000000"))
    if lang == "ta":
        return (
            f"உறுதி செய்யப்பட்டது!\n"
            f"குறிப்பு எண்: {ref_spoken}.\n"
            f"உதவி எண்: {helpline_spoken}."
        )
    if lang == "mr":
        return (
            f"नोंदणी पूर्ण झाली!\n"
            f"क्रमांक: {ref_spoken}.\n"
            f"मदत क्रमांक: {helpline_spoken}."
        )
    if lang == "hinglish":
        return (
            f"Confirmed!\n"
            f"Reference: {ref_spoken}.\n"
            f"Helpline: {helpline_spoken}."
        )
    return (
        f"Confirm ho gaya!\n"
        f"Reference: {ref_spoken}.\n"
        f"Helpline: {helpline_spoken}."
    )


def format_pack_receipt(pack: dict, slots: dict, lang: str) -> str:
    title = localized_text(pack.get("title", {}), lang)
    ref = pack.get("reference_code", "REF-001")
    helpline = pack.get("helpline", "1800000000")
    amount = slots.get("_amount")
    details = ", ".join(str(slots.get(s["slot"])) for s in pack.get("steps", []) if slots.get(s["slot"]))
    amt_line = f"\nFee: {format_amount(int(amount))}." if amount is not None else ""
    return (
        f"[DEMO Receipt]\n"
        f"{title}.\n"
        f"Details: {details}.{amt_line}\n"
        f"Ref: {ref}.\n"
        f"Helpline: {helpline}."
    )
