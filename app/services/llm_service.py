from google import genai
from app.core.config import GEMINI_API_KEY, GEMINI_CHAT_MODEL
from app.services.menu_service import get_branch_price

_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

def grounded_menu_answer(db, question, branch, history=None):
    if _client is None:
        return None
    items = list(db["menu_items"].find({"is_orderable": True}).limit(100))
    rows = []
    for item in items:
        price = get_branch_price(item, branch)
        if price is not None:
            rows.append(
                f'{item["name"]} | {item["category"]} | PKR {price} | {item.get("description", "")}'
            )
    context = "\n".join(rows)
    recent = "\n".join(
        f'{entry["role"]}: {entry["text"]}' for entry in (history or [])[-6:]
    )
    prompt = f"""You are a warm, concise restaurant waiter for Urban Tandoor & Grill.
Answer the customer's question using ONLY the menu facts below.
Use the same language as the customer (English or Roman Urdu).
Never invent a dish, price, ingredient, availability, discount, or restaurant policy.
Only recommend items listed below. If a requested item is absent, say it is not currently listed.
Do not claim an order was placed. Order placement is handled separately after explicit confirmation.
Selected branch: {branch}

ACTIVE MENU:
{context}

RECENT CONVERSATION:
{recent}

CUSTOMER:
{question}

WAITER REPLY:"""
    try:
        response = _client.models.generate_content(
            model=GEMINI_CHAT_MODEL,
            contents=prompt,
        )
        return (response.text or "").strip() or None
    except Exception:
        return None
