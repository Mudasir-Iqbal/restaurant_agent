"""Normalized, backend-authoritative outcomes for waiter actions."""


def build_action_result(
    *,
    action,
    status,
    branch,
    cart,
    subtotal_pkr,
    next_state,
    item=None,
    suggestion=None,
    order=None,
    reason=None,
    allowed_next_step=None,
    menu_data_status="synthetic_demo",
):
    """Build the stable contract consumed by the response LLM and API client."""
    return {
        "schema_version": 1,
        "action": action,
        "status": status,
        "backend_verified": True,
        "branch": branch,
        "item": item,
        "suggestion": suggestion,
        "cart": [
            {
                "name": line.get("name"),
                "quantity": int(line.get("quantity", 1)),
                "unit_price_pkr": line.get("unit_price_pkr"),
            }
            for line in (cart or [])
        ],
        "subtotal_pkr": subtotal_pkr,
        "order": order,
        "next_state": next_state,
        "allowed_next_step": allowed_next_step,
        "reason": reason,
        "menu_data_status": menu_data_status,
    }
