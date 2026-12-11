from google import genai
from google.genai import types

from app.core.config import GEMINI_API_KEY, GEMINI_CHAT_MODEL
from app.services.menu_service import get_branch_price

EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768
VECTOR_INDEX = "vector_index"

_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None


def _retrieve_knowledge(db, question):
    """Retrieve relevant menu/restaurant knowledge from Atlas Vector Search."""
    if _client is None:
        return []

    try:
        embedded = _client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=[question],
            config=types.EmbedContentConfig(
                task_type="RETRIEVAL_QUERY",
                output_dimensionality=EMBEDDING_DIMENSIONS,
            ),
        )
        query_vector = embedded.embeddings[0].values
        hits = db["documents"].aggregate([
            {
                "$vectorSearch": {
                    "index": VECTOR_INDEX,
                    "path": "embedding",
                    "queryVector": query_vector,
                    "numCandidates": 100,
                    "limit": 8,
                    "filter": {
                        "doc_type": {
                            "$in": ["menu_item", "branch", "category", "overview"]
                        }
                    },
                }
            },
            {
                "$project": {
                    "_id": 1,
                    "doc_type": 1,
                    "title": 1,
                    "text": 1,
                    "score": {"$meta": "vectorSearchScore"},
                }
            },
        ])
        return list(hits)
    except Exception as exc:
        print(f"Atlas vector retrieval unavailable; using menu fallback: {exc}")
        return []


def grounded_menu_answer(db, question, branch, history=None, response_language="en"):
    if _client is None:
        return None

    # Operational menu records remain authoritative for branch pricing/orderability.
    items = list(db["menu_items"].find({"is_orderable": True}).limit(150))
    rows = []
    for item in items:
        price = get_branch_price(item, branch)
        if price is not None:
            rows.append(
                f'{item["name"]} | {item["category"]} | PKR {price} | {item.get("description", "")}'
            )

    menu_context = "\n".join(rows)
    retrieved = _retrieve_knowledge(db, question)
    knowledge_context = "\n\n".join(
        f'[{hit.get("doc_type", "knowledge")}] {hit.get("title", "")}\n{hit.get("text", "")}'
        for hit in retrieved
    )
    recent = "\n".join(
        f'{entry["role"]}: {entry["text"]}' for entry in (history or [])[-6:]
    )

    prompt = f"""You are a warm, concise restaurant waiter for Urban Tandoor & Grill.
Reply strictly in {"Roman Urdu" if response_language == "roman_urdu" else "English"}, regardless of the language used in the customer's latest message. Sound like a warm, attentive human waiter: natural, concise, friendly, and never robotic.
Understand the customer's intent and conversational context before answering. Carry forward stated taste preferences (spicy, mild, creamy), budget, group size, and previous choices from RECENT CONVERSATION when relevant. If the request is ambiguous, ask only one short, useful clarification question instead of guessing.
Use sensory food language only when it is a reasonable description of the listed dish; do not invent preparation details or claim food is freshly made, popular, scarce, or a bestseller without verified data.
Do not upsell in every reply. Offer at most one relevant complementary suggestion when it genuinely improves the meal, and respect a decline without repeating the offer.
Use only the facts in ACTIVE MENU and RETRIEVED KNOWLEDGE. Never invent dishes, prices, ingredients, availability, discounts, or restaurant policies.
ACTIVE MENU is authoritative for item names, prices, and whether an item can be ordered at the selected branch.
Use retrieved knowledge only for relevant supporting information. Do not expose supplier or internal inventory information.
The source catalog is synthetic demo data, not a live restaurant feed. Never claim that stock quantities are live or guaranteed.
Dietary/allergen fields are unverified. Never promise an item is allergen-free or give definitive allergen assurances; direct the customer to confirm with restaurant staff.
Deals are not active unless explicitly present as orderable menu items. Do not advertise draft deals.
Only recommend items listed in ACTIVE MENU. If a requested item is absent, say it is not currently listed.
Do not claim an order was placed. Order placement is handled separately after explicit customer confirmation.
Selected branch: {branch}

ACTIVE MENU:
{menu_context}

RETRIEVED KNOWLEDGE (Atlas Vector Search):
{knowledge_context or "No matching knowledge documents were retrieved."}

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
    except Exception as exc:
        print(f"Gemini chat response failed: {exc}")
        return None
