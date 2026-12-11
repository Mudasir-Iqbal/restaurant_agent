import json
from pathlib import Path

from pymongo import UpdateOne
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

