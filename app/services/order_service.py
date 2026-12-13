"""Safe, idempotent checkout operations."""
from uuid import uuid4
from datetime import datetime, timezone
from pymongo.errors import DuplicateKeyError

from app.core.config import MENU_DATA_STATUS, ALLOW_DEMO_ORDERS
from app.services.menu_service import get_branch_price, get_menu_data_status


def submit_order(db, session_id, branch, cart, session):
    """Validate and create one order per cart intent; safe under duplicate confirms."""
    if not cart:
        return {"status": "empty", "reason": "empty_cart", "cart": cart, "order": None}

    if get_menu_data_status(db) != "verified" and not ALLOW_DEMO_ORDERS:
        return {
            "status": "blocked",
            "reason": "menu_data_not_verified",
            "cart": cart,
            "order": None,
        }

    unavailable = []
    changed_prices = []
    for line in cart:
        item = db["menu_items"].find_one(
            {"_id": line.get("menu_item_id"), "is_orderable": True}
        )
        current_price = get_branch_price(item, branch) if item else None
        if current_price is None:
            unavailable.append(line.get("name", "Menu item"))
        elif float(current_price) != float(line.get("unit_price_pkr", 0)):
            line["unit_price_pkr"] = current_price
            changed_prices.append(line.get("name", "Menu item"))

    if unavailable:
        return {
            "status": "blocked",
            "reason": "items_no_longer_orderable",
            "items": unavailable,
            "cart": cart,
            "order": None,
        }
    if changed_prices:
        return {
            "status": "blocked",
            "reason": "price_changed",
            "items": changed_prices,
            "cart": cart,
            "subtotal_pkr": sum(
                line["unit_price_pkr"] * line["quantity"] for line in cart
            ),
            "order": None,
        }

    if not session.get("cart_intent_id"):
        session["cart_intent_id"] = uuid4().hex
    idempotency_key = f"{session_id}:{session['cart_intent_id']}"
    orders = db["orders"]
    existing = orders.find_one({"idempotency_key": idempotency_key})
    total = sum(line["unit_price_pkr"] * line["quantity"] for line in cart)

    if existing:
        existing_status = existing.get("status", "placed")
        return {
            "status": "duplicate" if existing_status == "placed" else "blocked",
            "reason": "already_processed" if existing_status == "placed" else "already_processed_terminal",
            "cart": [] if existing_status == "placed" else cart,
            "subtotal_pkr": existing.get("subtotal_pkr", total),
            "order": {
                "id": str(existing["_id"]),
                "status": existing_status,
                "total_pkr": existing.get("subtotal_pkr", total),
            },
        }

    order_doc = {
        "session_id": session_id,
        "branch": branch,
        "items": cart,
        "subtotal_pkr": total,
        "status": "placed",
        "created_at": datetime.now(timezone.utc),
        "idempotency_key": idempotency_key,
    }
    try:
        result = orders.insert_one(order_doc)
        order_id = result.inserted_id
        status = "success"
    except DuplicateKeyError:
        existing = orders.find_one({"idempotency_key": idempotency_key})
        if not existing:
            raise
        order_id = existing["_id"]
        total = existing.get("subtotal_pkr", total)
        if existing.get("status", "placed") != "placed":
            return {
                "status": "blocked",
                "reason": "already_processed_terminal",
                "cart": cart,
                "subtotal_pkr": total,
                "order": {
                    "id": str(order_id),
                    "status": existing.get("status"),
                    "total_pkr": total,
                },
            }
        status = "duplicate"
        order_doc = existing

    return {
        "status": status,
        "reason": "already_processed" if status == "duplicate" else None,
        "cart": [],
        "subtotal_pkr": total,
        "order": {
            "id": str(order_id),
            "status": order_doc.get("status", "placed"),
            "total_pkr": total,
        },
    }
