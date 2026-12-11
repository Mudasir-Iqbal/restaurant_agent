import json
from pathlib import Path
from app.core.config import ROOT_DIR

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
    """Idempotently add missing catalog items without overwriting admin-edited menu data."""
    collection = db["menu_items"]
    collection.create_index([("name", "text"), ("category", "text")], name="menu_text_search")
    collection.create_index("is_orderable")

    inserted = 0
    for document in build_menu_documents():
        result = collection.update_one(
            {"_id": document["_id"]},
            {"$setOnInsert": document},
            upsert=True,
        )
        collection.update_one(
            {"_id": document["_id"]},
            {"$set": {"item_id": document["_id"]}},
        )
        inserted += int(result.upserted_id is not None)
    return inserted


def get_branch_price(item, branch_name):
    for branch in item.get("branches", []):
        if branch.get("name", "").lower() == branch_name.lower() and branch.get("enabled_for_order"):
            return branch.get("price_pkr", item.get("base_price_pkr", 0))
    return None


def find_menu_item(db, query, branch_name="PECHS"):
    query = query.lower().strip()
    if not query:
        return None
    items = list(db["menu_items"].find({"is_orderable": True}))
    matches = []
    for item in items:
        name = item["name"].lower()
        if name in query or query in name:
            price = get_branch_price(item, branch_name)
            if price is not None:
                matches.append((len(name), item, price))
    if not matches:
        words = [w for w in query.replace(",", " ").split() if len(w) > 2]
        for item in items:
            name_words = set(item["name"].lower().split())
            overlap = len(set(words) & name_words)
            if overlap >= max(1, min(2, len(name_words))):
                price = get_branch_price(item, branch_name)
                if price is not None:
                    matches.append((overlap, item, price))
    if not matches:
        return None
    matches.sort(key=lambda x: (x[0], x[1]["name"]), reverse=True)
    _, item, price = matches[0]
    return item, price


def get_recommendation(db, category, branch_name, exclude_ids=None):
    exclude_ids = exclude_ids or []
    items = list(db["menu_items"].find({
        "is_orderable": True,
        "category": {"$regex": category, "$options": "i"},
        "_id": {"$nin": exclude_ids},
    }))
    for item in items:
        price = get_branch_price(item, branch_name)
        if price is not None:
            return item, price
    return None
