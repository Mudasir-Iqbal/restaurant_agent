import hmac
import hashlib
import logging
from pymongo import ReturnDocument
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel, Field
from app.db.mongo import get_database
from app.core.config import ADMIN_API_TOKEN, MENU_DATA_STATUS
from app.services.chat_service import handle_chat, get_session, reset_session
from app.services.menu_service import get_branch_price, get_menu_data_status

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

def _authorize_session(db, session_id: str, session_token: str):
    if not session_token or len(session_token) < 32:
        raise HTTPException(status_code=401, detail="A valid session credential is required.")
    digest = hashlib.sha256(session_token.encode("utf-8")).hexdigest()
    session = db["chat_sessions"].find_one_and_update(
        {"_id": session_id},
        {"$setOnInsert": {"session_token_hash": digest}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    stored = session.get("session_token_hash")
    if not stored or not hmac.compare_digest(stored, digest):
        raise HTTPException(status_code=403, detail="This session credential is not authorized.")

class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=1000)
    branch: str = "PECHS"
    language: str = "en"

@router.get("/health")
def health():
    from app.db.mongo import check_database
    connected = check_database()
    return {"status": "ok" if connected else "database_disconnected", "database": connected}

@router.get("/menu")
def menu(branch: str = "PECHS", category: str | None = None, q: str | None = None):
    try:
        db = get_database()
        query = {"is_orderable": True}
        if category:
            query["category"] = {"$regex": category, "$options": "i"}
        if q:
            query["name"] = {"$regex": q, "$options": "i"}
        items = list(db["menu_items"].find(query, {"_id": 1, "name": 1, "category": 1, "description": 1, "branches": 1, "variants": 1}))
        response = []
        for item in items:
            price = get_branch_price(item, branch)
            if price is not None:
                response.append({"id": item["_id"], "name": item["name"], "category": item["category"],
                                 "description": item.get("description", ""), "price_pkr": price, "available": True})
        return {"branch": branch, "items": response, "data_status": get_menu_data_status(db)}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))

@router.post("/chat")
def chat(body: ChatRequest, x_session_token: str | None = Header(default=None, alias="X-Session-Token")):
    try:
        db = get_database()
        _authorize_session(db, body.session_id, x_session_token or "")
        return handle_chat(db, body.session_id, body.message, body.branch, body.language)
    except HTTPException:
        raise
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    except Exception:
        logger.exception("Unhandled error while processing /api/chat")
        raise HTTPException(500, "Chat processing failed. Please retry shortly.")

@router.get("/session/{session_id}")
def session_state(session_id: str, x_session_token: str | None = Header(default=None, alias="X-Session-Token")):
    try:
        db = get_database()
        _authorize_session(db, session_id, x_session_token or "")
        return get_session(db, session_id)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))

@router.post("/session/{session_id}/reset")
def session_reset(session_id: str, x_session_token: str | None = Header(default=None, alias="X-Session-Token")):
    try:
        db = get_database()
        _authorize_session(db, session_id, x_session_token or "")
        return reset_session(db, session_id)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))

@router.get("/orders")
def orders(limit: int = 20, x_admin_token: str | None = Header(default=None)):
    if not ADMIN_API_TOKEN or not x_admin_token or not hmac.compare_digest(x_admin_token, ADMIN_API_TOKEN):
        raise HTTPException(status_code=401, detail="Administrator authentication required.")
    try:
        db = get_database()
        result = list(db["orders"].find().sort("created_at", -1).limit(min(max(limit, 1), 100)))
        for order in result:
            order["id"] = str(order.pop("_id"))
        return {"orders": result}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
