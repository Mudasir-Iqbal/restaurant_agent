import json
from pathlib import Path

from pymongo import UpdateOne
from app.core.config import ROOT_DIR, MENU_DATA_STATUS

DATASET = ROOT_DIR / "data" / "json" / "Urban_Tandoor_Complete_Menu_Catalog.json"


def build_menu_documents():
    if not DATASET.exists():
        raise FileNotFoundError("Menu dataset is missing: " + str(DATASET))
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    branch_rows = data.get("Branch_Menu", [])
    variants_by_item = {}
    for variant in data.get("Variants", []):
        if variant.get("Approved_For_Orders") == "Yes":
            variants_by_item.setdefault(variant["Menu_ID"], []).append({
                "variant_id": variant["Variant_ID"],
                "name": variant["Variant_Name"],
                "price_pkr": variant["Price_PKR"],
            })

    documents = []
    for item in data.get("Menu_Items", []):
        branches = []
        for row in branch_rows:
            if row.get("Menu_ID") != item.get("Menu_ID"):
                continue
            enabled = row.get("Enabled_For_Order") == "Yes" and row.get("Base_Variant_Orderable") == "Yes"
            branches.append({
                "branch_id": row.get("Branch_ID"),
                "name": row.get("Branch_Name"),
                "enabled_for_order": enabled,
                "price_pkr": row.get("Price_PKR", item.get("Base_Price_PKR")),
            })
        documents.append({
            "_id": item["Menu_ID"],
            "item_id": item["Menu_ID"],
            "name": item["Item_Name"],
            "category": item.get("Category", "Other"),
            "description": item.get("Description", ""),
            "base_price_pkr": item.get("Base_Price_PKR", 0),
            "currency": item.get("Currency", "PKR"),
            "status": item.get("Catalog_Status", "Unknown"),
            "dietary": item.get("Dietary_Hint", ""),
            "allergen_note": item.get("Allergen_Hint", "Not verified"),
            "allergen_verified": item.get("Allergen_Verified", "Unverified"),
            "prep_time_min": item.get("Prep_Time_Min"),
            "branches": branches,
            "variants": variants_by_item.get(item["Menu_ID"], []),
            "is_orderable": item.get("Catalog_Status") == "Active" and any(b["enabled_for_order"] for b in branches),
        })
    return documents


def seed_menu_if_empty(db):
    """Seed only the explicitly synthetic demo catalog; never mix it into verified menu data."""
    if MENU_DATA_STATUS != "synthetic_demo":
        return 0
    db["menu_catalog_meta"].update_one(
        {"_id": "active_catalog"},
        {"$setOnInsert": {"status": "synthetic_demo", "verified": False}},
        upsert=True,
    )
    collection = db["menu_items"]
    collection.create_index([("name", "text"), ("category", "text")], name="menu_text_search")
    collection.create_index("is_orderable")

    operations = [
        UpdateOne(
            {"_id": document["_id"]},
            {"$setOnInsert": document},
            upsert=True,
        )
        for document in build_menu_documents()
    ]
    if not operations:
        return 0
    result = collection.bulk_write(operations, ordered=False)
    return len(result.upserted_ids)



def get_branch_price(item, branch):
    """Return the verified order price for a branch, or None if unavailable."""
    if not item:
        return None
    requested = (branch or "").strip().casefold()
    for row in item.get("branches", []):
        name = (row.get("name") or "").strip().casefold()
        if name == requested:
            if not row.get("enabled_for_order", False):
                return None
            price = row.get("price_pkr")
            return float(price) if price is not None else None
    return None


def find_menu_item(db, query, branch):
    """Find an orderable menu item by exact, partial, then token match."""
    import re

    raw = (query or "").strip()
    if not raw:
        return None

    items = list(db["menu_items"].find({"is_orderable": True}).limit(250))
    normalized = re.sub(r"[^a-z0-9 ]+", " ", raw.casefold())
    normalized = " ".join(normalized.split())
    if not normalized:
        return None

    ranked = []
    query_tokens = set(normalized.split())
    for item in items:
        name = (item.get("name") or "").casefold()
        name_normalized = " ".join(re.sub(r"[^a-z0-9 ]+", " ", name).split())
        if not name_normalized:
            continue
        if name_normalized == normalized:
            score = 100
        elif normalized in name_normalized or name_normalized in normalized:
            score = 80
        else:
            name_tokens = set(name_normalized.split())
            overlap = len(query_tokens & name_tokens)
            score = int(60 * overlap / max(len(query_tokens), 1)) if overlap else 0
        if score:
            price = get_branch_price(item, branch)
            if price is not None:
                ranked.append((score, item, price))

    if not ranked:
        return None
    ranked.sort(key=lambda row: (row[0], row[1].get("name", "")), reverse=True)
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0] and ranked[0][0] < 80:
        return None
    return ranked[0][1], ranked[0][2]


def get_recommendation(db, category, branch, exclude_ids=None):
    """Return the first orderable item in a requested category not already in cart."""
    import re

    excluded = set(exclude_ids or [])
    pattern = re.compile(re.escape(category or ""), re.IGNORECASE)
    candidates = db["menu_items"].find({"is_orderable": True}).limit(250)
    for item in candidates:
        if item.get("_id") in excluded:
            continue
        if not pattern.search(item.get("category", "")):
            continue
        price = get_branch_price(item, branch)
        if price is not None:
            return item, price
    return None



def ensure_order_indexes(db):
    """Create the unique idempotency index used to prevent duplicate checkout records."""
    db["orders"].create_index(
        "idempotency_key",
        unique=True,
        sparse=True,
        name="uniq_order_idempotency_key",
    )



def get_menu_data_status(db):
    """Require both deployment configuration and a database catalog approval marker."""
    if MENU_DATA_STATUS != "verified":
        return "synthetic_demo"
    marker = db["menu_catalog_meta"].find_one({"_id": "active_catalog"}) or {}
    return "verified" if marker.get("status") == "verified" and marker.get("verified") is True else "synthetic_demo"
