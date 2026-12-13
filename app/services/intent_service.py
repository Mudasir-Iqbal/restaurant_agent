"""Lightweight intent classification for the restaurant waiter."""
import re


def _normalize(value):
    value = (value or "").casefold().strip()
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    return " ".join(value.split())


_RULES = (
    ("clear_cart", r"\b(clear|empty|remove all|cancel all|sab cancel|saray items hata)\b"),
    ("view_cart", r"\b(show|view|display|review|check|what is in|whats in|mera|mere|my)\b.*\b(cart|basket|order)\b|\b(cart|basket) dikhao\b|\b(order|cart) ka total\b"),
    ("update_quantity", r"\b(set|change|update|make|quantity|qty|kar do|kardo)\b.*\b([0-9]+|one|two|three|four|five|ek|aik|do|teen|char|paanch)\b"),
    ("remove_item", r"\b(remove|delete|take off|hatao|nikal do)\b"),
    ("confirm_order", r"\b(confirm order|place order|submit order|finalize order|order confirm)\b|\border (confirm|place) kar do\b"),
    ("cancel_order", r"\b(cancel|cancellation|radd)\b"),
    ("show_menu", r"\b(menu|what do you have|show items|available items|kya available|menu dikhao)\b"),
    ("recommend", r"\b(recommend|suggest|suggestion|what should i eat|kya recommend|kya acha hai)\b"),
    ("greeting", r"^(hello|hi|hey|salam|assalam|assalam o alaikum|good morning|good evening)$"),
)


def classify_intent(message):
    """Classify a customer goal without executing any business action."""
    normalized = _normalize(message)
    for name, pattern in _RULES:
        if re.search(pattern, normalized):
            return {"name": name, "text": normalized, "confidence": 0.95, "source": "rules"}
    return {"name": "unknown", "text": normalized, "confidence": 0.0, "source": "fallback"}
