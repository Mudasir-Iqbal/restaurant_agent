"""Context-aware, menu-grounded food pairing and waiter copy."""
import re

# Pairing rules use only item names/categories that exist in the operational menu.
PAIRING_RULES = (
    (("biryani", "pulao"), ("beverages",), ("drink", "mint", "lime", "lassi", "shake")),
    # Current catalog has no naan/roti; recommend an orderable beverage.
    (("karahi", "handi", "nihari", "qorma", "curry", "haleem"), ("beverages",), ("drink", "mint", "lime", "lassi", "shake")),
    (("tikka", "boti", "kabab", "bbq", "grilled chicken"), ("pakistani", "beverages"), ("naan", "roti", "drink", "lime", "lassi")),
    (("burger", "wrap", "sandwich", "shawarma"), ("fast food", "beverages"), ("fries", "drink", "margarita")),
    (("pizza", "pasta"), ("beverages",), ("drink", "margarita", "lime")),
    (("chai", "tea", "coffee", "cappuccino"), ("breakfast",), ("paratha", "french toast", "pancake")),
    (("chow mein", "fried rice", "manchurian", "shashlik"), ("beverages",), ("drink", "lime")),
)

SENSORY_COPY = {
    "naan": "Tandoor se nikla garma-garam naan, dish ke masalay ko soak karke meal ko complete karega.",
    "roti": "Naram, garam roti ke saath har bite ka maza aur barh jayega.",
    "fries": "Bahar se crispy aur andar se soft fries ek satisfying crunchy contrast denge.",
    "drink": "Baraf jaisi thandi drink, masalaydar meal ke saath refreshing balance degi.",
    "margarita": "Thandi mint margarita ki citrus freshness har spicy bite ke baad palate ko refresh karegi.",
    "lassi": "Thandi, creamy lassi masalay ke saath smooth aur cooling contrast degi.",
    "shake": "Thick aur creamy shake meal ke baad ek rich, indulgent treat ban sakta hai.",
    "paratha": "Garam paratha chai ke saath achha rahega.",
    "french toast": "French toast chai/coffee ke saath achha option hai.",
    "pancake": "Soft pancakes coffee ke saath achhe rahenge.",
}

SENSORY_COPY_EN = {
    "naan": "Fresh from the tandoor, warm naan will soak up the rich masala beautifully.",
    "roti": "Soft, warm roti makes every bite feel more complete.",
    "fries": "Crispy outside and soft inside, fries add a satisfying crunch.",
    "drink": "An ice-cold drink brings a refreshing balance to a flavourful meal.",
    "margarita": "Cool mint and citrus refresh the palate between spicy bites.",
    "lassi": "A cool, creamy lassi gives a smooth contrast to the spices.",
    "shake": "A thick, creamy shake makes a rich little treat alongside your meal.",
    "paratha": "A warm paratha goes nicely with tea.",
    "french toast": "French toast is a lovely option alongside tea or coffee.",
    "pancake": "Soft pancakes pair nicely with coffee.",
}

def _normal(value):
    return re.sub(r"[^a-z0-9 ]+", " ", (value or "").casefold()).strip()

def detect_preferences(message):
    text = _normal(message)
    return {
        "spicy": any(x in text for x in ("spicy", "teekha", "tez mirch", "chatpata")),
        "mild": any(x in text for x in ("mild", "kam mirch", "not spicy", "less spicy", "halka")),
        "creamy": any(x in text for x in ("creamy", "malai", "white sauce")),
        "budget": next((int(n) for n in re.findall(r"\b\d{2,6}\b", text) if any(k in text for k in ("budget", "under", "tak", "within"))), None),
        "group_size": next((int(n) for n in re.findall(r"\b([2-9]|1[0-9])\s*(?:people|persons|log|afrad)\b", text)), None),
    }

def merge_preferences(existing, message):
    """Keep explicit guest preferences across turns; newer explicit budget/group values win."""
    current = dict(existing or {})
    detected = detect_preferences(message)
    for key in ("spicy", "mild", "creamy"):
        current[key] = bool(current.get(key) or detected[key])
    for key in ("budget", "group_size"):
        if detected[key] is not None:
            current[key] = detected[key]
    return current

def get_smart_pairing(db, ordered_item, branch, exclude_ids=None, customer_message="", customer_preferences=None):
    """Rank a single complementary item using menu facts and branch availability."""
    item_name = _normal((ordered_item or {}).get("name", ""))
    rule = next((r for r in PAIRING_RULES if any(k in item_name for k in r[0])), None)
    if not rule:
        return None

    _, preferred_categories, keywords = rule
    excluded = set(exclude_ids or [])
    preferences = dict(customer_preferences or detect_preferences(customer_message))
    candidates = list(db["menu_items"].find({"is_orderable": True}).limit(250))
    ranked = []
    for item in candidates:
        if item.get("_id") in excluded or item.get("_id") == (ordered_item or {}).get("_id"):
            continue
        name = _normal(item.get("name", ""))
        category = _normal(item.get("category", ""))
        if not any(category == _normal(c) for c in preferred_categories):
            continue
        price = None
        for row in item.get("branches", []):
            if _normal(row.get("name")) == _normal(branch) and row.get("enabled_for_order"):
                price = row.get("price_pkr")
                break
        if price is None:
            continue
        score = sum(3 for key in keywords if key in name)
        budget = preferences.get("budget")
        if budget is not None and float(price) > float(budget):
            score -= 5
        if preferences.get("group_size") and preferences["group_size"] >= 3 and any(k in name for k in ("platter", "family", "large")):
            score += 2
        description = _normal(item.get("description", ""))
        searchable = name + " " + description
        if preferences.get("spicy") and any(k in searchable for k in ("spicy", "hot", "tikka", "masala", "chilli")):
            score += 1
        if preferences.get("mild") and any(k in searchable for k in ("mild", "creamy", "white sauce", "malai")):
            score += 1
        if preferences.get("creamy") and any(k in searchable for k in ("creamy", "cream", "malai", "alfredo", "white sauce")):
            score += 1
        if score > 0:
            ranked.append((score, float(price), name, item))
    if not ranked:
        return None
    ranked.sort(key=lambda x: (-x[0], x[1], x[2]))
    score, price, _, selected = ranked[0]
    selected_name = _normal(selected.get("name", ""))
    sensory = next((copy for key, copy in SENSORY_COPY.items() if key in selected_name), "Ye item aapke order ke saath achha complement karega.")
    sensory_en = next((copy for key, copy in SENSORY_COPY_EN.items() if key in selected_name), "This item complements your order nicely.")
    return {"item": selected, "price": price, "sensory_copy": sensory, "sensory_copy_en": sensory_en, "reason": "menu_pairing"}
