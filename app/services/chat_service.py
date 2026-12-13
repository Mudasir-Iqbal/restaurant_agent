import re
from uuid import uuid4
from datetime import datetime, timezone
from app.core.config import MENU_DATA_STATUS
from app.services.action_contract import build_action_result
from app.services.order_service import submit_order
from app.services.menu_service import find_menu_item, get_recommendation, get_branch_price, get_menu_data_status
from app.services.llm_service import grounded_menu_answer, generate_action_reply
from app.services.recommendation_service import get_smart_pairing, merge_preferences
from app.services.intent_service import classify_intent

YES = {"yes", "y", "yeah", "yep", "yup", "haan", "han", "jee", "ji", "yes please", "haan please", "han please", "add it", "add kar do", "kar do"}
NO = {"no", "n", "nope", "nahi", "nahin", "skip", "no thanks", "rehne do"}
CONFIRM = {"confirm order", "place order", "finalize order", "order confirm", "submit order", "haan place kar do"}

def _clean(value):
    return re.sub(r"[^a-z0-9\s]", " ", (value or "").casefold()).strip()

def _is_yes(value):
    value = _clean(value)
    return value in YES or value.startswith(("yes ", "yeah ", "yep ", "haan ", "han ", "jee ", "add it", "add kar do"))

def _is_no(value):
    value = _clean(value)
    return value in NO or value.startswith(("no ", "nope ", "nahi ", "nahin ", "rehne do", "skip "))

def _is_greeting(value):
    # Match greeting words, not arbitrary substrings (e.g. "hi" inside "chicken").
    return bool(re.search(r"\b(?:hello|hi|hey|salam|assalam)(?:-o-alaikum)?\b", value))

def _cart_total(cart):
    return sum(line["unit_price_pkr"] * line["quantity"] for line in cart)

def _add_item(cart, item, price, quantity=1):
    for line in cart:
        if line["menu_item_id"] == item["_id"]:
            line["quantity"] += quantity
            return
    cart.append({"menu_item_id": item["_id"], "name": item["name"], "quantity": quantity, "unit_price_pkr": price})

def _normalize_cart(db, cart, branch):
    """Merge duplicate cart rows and refresh names/prices from the menu."""
    normalized = {}
    for line in cart or []:
        item_id = line.get("menu_item_id")
        item = db["menu_items"].find_one({"_id": item_id, "is_orderable": True}) if item_id is not None else None
        if not item and isinstance(item_id, str):
            try:
                from bson import ObjectId
                if ObjectId.is_valid(item_id):
                    item = db["menu_items"].find_one({"_id": ObjectId(item_id), "is_orderable": True})
            except Exception:
                item = None
        name = item.get("name") if item else line.get("name", "Menu item")
        price = get_branch_price(item, branch) if item else None
        if price is None:
            price = line.get("unit_price_pkr", 0)
        try:
            quantity = max(1, int(line.get("quantity", 1)))
        except (TypeError, ValueError):
            quantity = 1
        key = str(item_id) if item_id is not None else _clean(name)
        if key in normalized:
            normalized[key]["quantity"] += quantity
        else:
            normalized[key] = {
                "menu_item_id": item.get("_id", item_id) if item else item_id,
                "name": name,
                "quantity": quantity,
                "unit_price_pkr": price,
            }
    return list(normalized.values())

def handle_chat(db, session_id, message, requested_branch="PECHS", response_language="en"):
    text = message.strip()
    lower = _clean(text)
    intent = classify_intent(text)
    action_name = None
    action_status = None
    action_reason = None
    action_item = None
    action_suggestion = None
    action_order = None
    allowed_next_step = None
    is_roman_urdu = response_language == "roman_urdu"
    if not text:
        return {"reply": "Apna message bhejein, main aapke order mein madad karunga." if is_roman_urdu else "Send me a message and I'll help with your order.", "cart": [], "subtotal_pkr": 0}

    sessions = db["chat_sessions"]
    session = sessions.find_one({"_id": session_id}) or {
        "_id": session_id, "branch": requested_branch, "cart": [],
        "stage": "ordering", "suggested_item_id": None, "suggested_kind": None,
        "declined_suggestions": [], "upsell_offered": [], "history": [], "preferences": {},
    }
    session["preferences"] = merge_preferences(session.get("preferences"), text)
    branch = requested_branch if requested_branch in {"PECHS", "Gulshan-e-Iqbal"} else session.get("branch", "PECHS")
    cart = _normalize_cart(db, session.get("cart", []), branch)
    if cart and not session.get("cart_intent_id"):
        session["cart_intent_id"] = uuid4().hex
    removed_items = []
    if branch != session.get("branch", branch):
        retained = []
        for line in cart:
            menu_item = db["menu_items"].find_one({"_id": line["menu_item_id"], "is_orderable": True})
            new_price = get_branch_price(menu_item, branch) if menu_item else None
            if new_price is not None:
                line["unit_price_pkr"] = new_price
                retained.append(line)
            else:
                removed_items.append(line["name"])
        cart = retained
    session["branch"] = branch
    stage = session.get("stage", "ordering")
    session.setdefault("declined_suggestions", [])
    session.setdefault("upsell_offered", [])
    reply = ""
    menu_options = []
    selected_item_override = None
    selection_error = False
    selection_prefix = "select menu item:"
    if text.casefold().startswith(selection_prefix):
        selected_id = text[len(selection_prefix):].strip()
        pending_ids = [str(value) for value in session.get("pending_menu_item_ids", [])]
        if selected_id in pending_ids:
            selected_item_override = db["menu_items"].find_one({"_id": selected_id, "is_orderable": True})
            if selected_item_override:
                text = selected_item_override["name"]
                lower = _clean(text)
        if not selected_item_override:
            selection_error = True
        session["pending_menu_item_ids"] = []

    def match_cart_lines(phrase):
        phrase = _clean(phrase)
        phrase = re.sub(r"^(?:the|my|a|an)\s+", "", phrase).strip()
        direct = []
        for line in cart:
            name = _clean(line.get("name", ""))
            if phrase and (phrase == name or phrase in name or name in phrase):
                direct.append(line)
        if direct:
            return direct

        category_aliases = {
            "drink": {"beverages", "beverage", "drink", "drinks"},
            "drinks": {"beverages", "beverage", "drink", "drinks"},
            "beverage": {"beverages", "beverage", "drink", "drinks"},
            "beverages": {"beverages", "beverage", "drink", "drinks"},
        }
        wanted_categories = category_aliases.get(phrase)
        if wanted_categories:
            matches = []
            for line in cart:
                item_id = line.get("menu_item_id")
                item = db["menu_items"].find_one({"_id": item_id}) if item_id is not None else None
                category = _clean(item.get("category", "")) if item else ""
                if category in wanted_categories:
                    matches.append(line)
            return matches
        return []

    def cart_review():
        if not cart:
            return "Aapka cart khaali hai." if is_roman_urdu else "Your cart is empty."
        rows = [f'- {line["name"]}: {line["quantity"]} × PKR {line["unit_price_pkr"]:,.0f} = PKR {line["unit_price_pkr"] * line["quantity"]:,.0f}' for line in cart]
        total = _cart_total(cart)
        prefix = "Aapka complete order:" if is_roman_urdu else "Here is your complete order:"
        suffix = "Kya main order finalize kar doon?" if is_roman_urdu else "Would you like to finalize it?"
        return prefix + "\n" + "\n".join(rows) + f"\nSubtotal: PKR {total:,.0f}\n" + suffix

    def offer_dessert():
        if "dessert" in session["upsell_offered"]:
            session["stage"] = "awaiting_confirmation"
            return None
        dessert = get_recommendation(db, "dessert", branch, [line["menu_item_id"] for line in cart])
        if not dessert:
            session["stage"] = "awaiting_confirmation"
            return None
        dessert_item, dessert_price = dessert
        session["suggested_item_id"] = dessert_item["_id"]
        session["suggested_kind"] = "dessert"
        session["stage"] = "awaiting_dessert"
        session["upsell_offered"].append("dessert")
        return (f'Meethay ke saath khana mukammal karein? {dessert_item["name"]} PKR {dessert_price:,.0f} mein available hai. Add kar doon?' if is_roman_urdu else f'Finish on a sweet note? {dessert_item["name"]} is available for PKR {dessert_price:,.0f}. Shall I add one?')

    if selection_error:
        session["stage"] = "ordering"
        reply = "Yeh selection ab available nahi. Menu se dobara item choose karein." if is_roman_urdu else "That selection is no longer available. Please choose an item again."
    elif stage == "awaiting_item_selection" and not selected_item_override and (_is_yes(lower) or _is_no(lower)):
        reply = "Neeche diye gaye options mein se ek dish select karein." if is_roman_urdu else "Please choose one of the menu options shown below."
    elif intent["name"] == "view_cart" or any(term in lower for term in ("show me our order", "show my order", "show order", "show cart", "review", "my cart", "cart dikhao", "cart mein kya", "cart me kya", "order dikhao", "order dikha")) or re.search(r"\b(?:what|whats|display|mera|mere|my)\b.*\b(?:cart|order)\b", lower):
        action_name = "view_cart"
        action_status = "success" if cart else "empty"
        allowed_next_step = "ask_for_checkout_confirmation" if cart else None
        reply = cart_review()

    elif intent["name"] == "clear_cart" or any(term in lower for term in ("cancel all", "all items cancel", "all order item cancel", "clear cart", "empty cart", "sab cancel", "saray items cancel")):
        if cart:
            cart = []
            session["stage"] = "ordering"
            session["suggested_item_id"] = None
            session["suggested_kind"] = None
            reply = "Aapka tamam unconfirmed cart clear kar diya hai." if is_roman_urdu else "I've cleared all items from your unconfirmed cart."
        else:
            reply = "Aapka cart pehle se khaali hai." if is_roman_urdu else "Your cart is already empty."

    elif intent["name"] == "remove_item" or any(term in lower for term in ("remove ", "delete ", "take off ", "hatao", "nikal do", "remove kar")):
        target = re.sub(r"^.*?\b(?:remove|delete|take off)\b", "", lower).strip()
        target = re.sub(r"\b(?:from my cart|from cart|please|kardo|kar do|plz)\b", "", target).strip()
        target = re.sub(r"^(?:the|my|a|an)\s+", "", target).strip()
        matched_lines = match_cart_lines(target)
        action_name = "remove_item"
        action_status = "not_found"
        if len(matched_lines) == 1:
            action_status = "success"
            line = matched_lines[0]
            name = line["name"]
            action_item = {"name": name, "quantity": line.get("quantity", 1), "unit_price_pkr": line.get("unit_price_pkr")}
            cart = [entry for entry in cart if entry is not line]
            session["stage"] = "ordering"
            reply = (f"{name} cart se remove kar diya hai. Subtotal PKR {_cart_total(cart):,.0f}." if is_roman_urdu else f"Removed {name} from your cart. Your subtotal is PKR {_cart_total(cart):,.0f}.")
        elif len(matched_lines) > 1:
            names = ", ".join(line["name"] for line in matched_lines)
            reply = (f"Cart mein multiple drinks hain: {names}. Kaunsa remove karna hai?" if is_roman_urdu else f"There is more than one drink in your cart: {names}. Which one should I remove?")
        else:
            reply = "Yeh item current cart mein nahi mila." if is_roman_urdu else "I couldn't match that item in your current cart."

    elif intent["name"] == "update_quantity" or (re.search(r"\b(?:set|make|change|quantity|qty|karo|kardo|kar do|total)\b", lower) and re.search(r"\b(?:[0-9]+|one|two|three|four|five|ek|aik|do|teen|char|paanch)\b", lower)):
        qty_match = re.search(r"\b([0-9]+)\b", lower)
        word_quantities = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "aik": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5}
        quantity = int(qty_match.group(1)) if qty_match else next((v for k, v in word_quantities.items() if re.search(r"\b" + k + r"\b", lower)), None)
        line = next((entry for entry in cart if _clean(entry.get("name", "")) in lower), None)
        if not line:
            line = next((entry for entry in cart if " ".join(_clean(entry.get("name", "")).split()[:2]) in lower), None)
        action_name = "update_quantity"
        action_status = "needs_clarification"
        if line and quantity is not None and 0 <= quantity <= 20:
            action_status = "success"
            action_item = {"name": line["name"], "quantity": quantity, "unit_price_pkr": line.get("unit_price_pkr")}
            if quantity == 0:
                cart = [entry for entry in cart if entry is not line]
                reply = (f'{line["name"]} cart se remove kar diya hai.' if is_roman_urdu else f'Removed {line["name"]} from your cart.')
            else:
                line["quantity"] = quantity
                reply = (f'{line["name"]} ki quantity {quantity} kar di hai. Subtotal PKR {_cart_total(cart):,.0f}.' if is_roman_urdu else f'Updated {line["name"]} to quantity {quantity}. Your subtotal is PKR {_cart_total(cart):,.0f}.')
            session["stage"] = "ordering"
        else:
            reply = "Quantity update ke liye item ka naam aur quantity batayein." if is_roman_urdu else "Please specify which cart item and the quantity you'd like."

    elif intent["name"] == "cancel_order" or re.search(r"\b(cancel|cancellation)\b", lower):
        # Draft carts can be edited freely; the 5-minute limit applies only
        # after explicit order confirmation.
        cancel_match = re.search(r"\bcancel\s+(?:my\s+)?(.+)$", lower)
        target = cancel_match.group(1).strip() if cancel_match else ""
        if cart:
            if not target or target in {"order", "my order", "everything", "all"}:
                cart = []
                reply = "Aapka cart clear kar diya hai. Ab aap kya order karna pasand karein ge?" if is_roman_urdu else "I've cleared your unconfirmed cart. What would you like instead?"
            else:
                kept, removed = [], []
                for line in cart:
                    item_name = _clean(line.get("name", ""))
                    if target in item_name or item_name in target:
                        removed.append(line.get("name", "this item"))
                    else:
                        kept.append(line)
                if removed:
                    cart = kept
                    reply = ", ".join(removed) + " aapke cart se remove kar diya hai." if is_roman_urdu else "I've removed " + ", ".join(removed) + " from your unconfirmed cart."
                else:
                    reply = "Yeh item aapke cart mein nahi mila. Item ka naam check kar lein." if is_roman_urdu else "I couldn't find that item in your current cart. Please check the item name."
        else:
            order = db["orders"].find_one(
                {"session_id": session_id},
                sort=[("created_at", -1)],
            )
            if not order or order.get("status") != "placed":
                reply = "Cancel karne ke liye koi active confirmed order nahi hai." if is_roman_urdu else "There is no active placed order to cancel."
            else:
                created_at = order.get("created_at")
                now = datetime.now(timezone.utc)
                if created_at and created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
                elapsed = now - created_at if created_at else None
                if elapsed is not None and 0 <= elapsed.total_seconds() <= 300:
                    db["orders"].update_one(
                        {"_id": order["_id"], "status": "placed"},
                        {"$set": {"status": "cancelled", "cancelled_at": now}},
                    )
                    reply = "Aapka order cancel kar diya gaya hai. Cancellation 5 minutes ke andar ki gayi thi." if is_roman_urdu else "Your order has been cancelled. The cancellation was requested within the 5-minute window."
                else:
                    reply = "Maazrat, order cancel karne ke 5 minutes guzar chuke hain. Ab yeh order cancel nahi ho sakta." if is_roman_urdu else "Sorry, the 5-minute cancellation window has expired. This order can no longer be cancelled."
    elif intent["name"] == "confirm_order" or lower in {_clean(x) for x in CONFIRM}:
        action_name = "place_order"
        if removed_items:
            action_status = "blocked"
            action_reason = "branch_items_unavailable"
            names = ", ".join(removed_items)
            reply = ("Branch change ke baad kuch items available nahi rahe: " + names + ". Updated cart review karke dobara confirm karein." if is_roman_urdu else "Some items became unavailable after the branch change: " + names + ". Please review the updated cart and confirm again.")
        else:
            outcome = submit_order(db, session_id, branch, cart, session)
            action_status = outcome["status"]
            action_reason = outcome.get("reason")
            if action_status in {"success", "duplicate"}:
                cart = []
                session["cart"] = []
                session["cart_intent_id"] = None
                session["stage"] = "ordering"
                session["suggested_item_id"] = None
                session["suggested_kind"] = None
                session["declined_suggestions"] = []
                session["upsell_offered"] = []
                action_order = outcome.get("order")
                if action_order:
                    session["last_order_id"] = action_order["id"]
                    order_number = action_order["id"][-6:].upper()
                    total = action_order["total_pkr"]
                    if action_order.get("status") == "placed":
                        reply = (f"Aapka order place ho gaya hai! Order #{order_number}, total PKR {total:,}." if is_roman_urdu else f"Your order is placed! Order #{order_number} for PKR {total:,}.")
                    else:
                        action_status = "blocked"
                        action_reason = "already_processed_terminal"
                        reply = ("Yeh order pehle process ho chuka tha aur ab active nahi hai. Naya order banane ke liye items dobara cart mein add karein." if is_roman_urdu else "This checkout was already processed and that order is no longer active. Add the items to your cart again to create a new order.")
            elif action_status == "empty":
                reply = "Aapka cart khaali hai. Pehle batayein kya order karna chahenge." if is_roman_urdu else "Your cart is empty. Tell me what you would like to order first."
            elif action_reason == "menu_data_not_verified":
                reply = ("Abhi order submit nahi hua, kyun ke menu aur prices demo data hain, verified restaurant data nahi. Approved menu verify hone ke baad real order confirmation enable hogi." if is_roman_urdu else "I have not submitted the order because this menu and its prices are synthetic demo data, not verified restaurant information. Order submission will be enabled after the approved restaurant menu is verified.")
            elif action_reason == "items_no_longer_orderable":
                names = ", ".join(outcome.get("items", []))
                reply = ("Order submit nahi hua. Yeh items ab is branch par orderable nahi hain: " + names + ". Cart review karke unavailable items remove karein." if is_roman_urdu else "I have not submitted the order. These items are no longer orderable at this branch: " + names + ". Please review the cart and remove them.")
            elif action_reason == "price_changed":
                total = outcome.get("subtotal_pkr", _cart_total(cart))
                reply = ("Menu prices update hui hain. Naya subtotal PKR " + f"{total:,.0f}" + " hai. Review karke dobara confirm karein." if is_roman_urdu else "Menu prices have changed. The updated subtotal is PKR " + f"{total:,.0f}" + ". Please review and confirm again.")
            else:
                reply = "Order abhi submit nahi hua. Cart review karke dobara confirm karein." if is_roman_urdu else "The order was not submitted. Please review the cart and try confirming again."
    elif stage in {"awaiting_drink_choice", "awaiting_recommendation", "awaiting_dessert"} and _is_no(lower):
        declined_id = session.get("suggested_item_id")
        if declined_id and declined_id not in session["declined_suggestions"]:
            session["declined_suggestions"].append(declined_id)
        declined_kind = session.get("suggested_kind") or ("dessert" if stage == "awaiting_dessert" else "pairing")
        session["suggested_item_id"] = None
        session["suggested_kind"] = None
        if declined_kind != "dessert":
            dessert_reply = offer_dessert()
            reply = ("Koi baat nahi, yeh add nahi karunga. " if is_roman_urdu else "No problem, I'll leave that out. ") + (dessert_reply or ("Kya aap order review karna chahenge?" if is_roman_urdu else "Would you like to review your order?"))
        else:
            session["stage"] = "awaiting_confirmation"
            reply = "Koi baat nahi, dessert add nahi karunga. Kya aap order review karna chahenge?" if is_roman_urdu else "No problem, I'll leave dessert out. Would you like to review your order?"

    elif any(re.search(r"\b" + word + r"\b", lower) for word in ("raita", "chaas", "chass")) and not find_menu_item(db, text, branch) and not re.search(r"\b(no|not|dont|don t|do not|nahi|nahin)\b.{0,20}\b(raita|chaas|chass)\b", lower):
        match = find_menu_item(db, "raita", branch)
        if match:
            _add_item(cart, match[0], match[1])
            reply = "Raita aapke order mein add kar diya hai." if is_roman_urdu else "I've added raita to your order."
        else:
            drink = find_menu_item(db, "lassi sweet", branch)
            if drink:
                session["suggested_item_id"] = drink[0]["_id"]
                session["stage"] = "awaiting_drink_choice"
                reply = (f"Raita aur chaas current menu mein nahi hain. Lekin {drink[0]['name']} PKR {drink[1]:,} mein available hai. Add kar doon?" if is_roman_urdu else "Raita and chaas aren't listed in the current menu, so I won't invent them. We do have " + drink[0]["name"] + f" for PKR {drink[1]:,}. Would you like me to add it?")
            else:
                reply = "Raita aur chaas filhaal menu mein nahi hain. Main available drinks dikha sakta hoon." if is_roman_urdu else "Raita and chaas aren't listed in the current menu at the moment. I can show you the available drinks instead."

    elif stage in {"awaiting_drink_choice", "awaiting_recommendation", "awaiting_dessert"} and _is_yes(lower):
        suggested_id = session.get("suggested_item_id")
        suggested = db["menu_items"].find_one({"_id": suggested_id, "is_orderable": True}) if suggested_id else None
        if suggested:
            price = get_branch_price(suggested, branch)
            if price is not None:
                _add_item(cart, suggested, price)
                accepted_kind = session.get("suggested_kind") or "pairing"
                session["suggested_item_id"] = None
                session["suggested_kind"] = None
                if accepted_kind != "dessert":
                    dessert_reply = offer_dessert()
                    reply = (f'{suggested["name"]} add kar diya hai. Aapka subtotal PKR {_cart_total(cart):,} hai. ' if is_roman_urdu else f'Added {suggested["name"]}. Your subtotal is PKR {_cart_total(cart):,}. ') + (dessert_reply or ("Kya aap order review karna chahenge?" if is_roman_urdu else "Would you like to review your order?"))
                else:
                    session["stage"] = "awaiting_confirmation"
                    reply = (f'{suggested["name"]} add kar diya hai. Aapka subtotal PKR {_cart_total(cart):,} hai. Kya aap order review karna chahenge?' if is_roman_urdu else f'Added {suggested["name"]}. Your subtotal is PKR {_cart_total(cart):,}. Would you like to review your order?')
            else:
                session["stage"] = "ordering"
                reply = "Yeh item is branch par available nahi hai. Aap aur kya lena chahenge?" if is_roman_urdu else "That item isn't available at this branch. What else can I get for you?"
        else:
            session["stage"] = "ordering"
            reply = "Menu mein yeh suggestion verify nahi ho saki. Aap aur kya lena chahenge?" if is_roman_urdu else "I couldn't verify that suggestion in the menu. What else would you like?"

    elif stage == "awaiting_confirmation" and _is_yes(lower):
        reply = "'confirm order' likh kar apna order submit kar dein." if is_roman_urdu else "Please confirm with 'confirm order' and I'll submit it."

    elif intent["name"] == "show_menu" or any(word in lower for word in ("menu", "what do you have", "show items", "kya available")):
        items = list(db["menu_items"].find({"is_orderable": True}).limit(8))
        lines = [f'- {item["name"]} — PKR {get_branch_price(item, branch):,}' for item in items if get_branch_price(item, branch) is not None]
        reply = (branch + " branch par yeh items available hain:\n" + "\n".join(lines) + "\nAap kya try karna pasand karein ge?" if is_roman_urdu else "Here are a few items available at " + branch + ":\n" + "\n".join(lines) + "\nTell me what you'd like.")

    elif intent["name"] == "recommend" or "recommend" in lower or "suggest" in lower:
        items = list(db["menu_items"].find({"is_orderable": True}).limit(5))
        lines = [f'- {item["name"]} — PKR {get_branch_price(item, branch):,}' for item in items if get_branch_price(item, branch) is not None]
        reply = ("Menu se yeh options achay rahenge:\n" + "\n".join(lines) + "\nAapke taste aur budget ke mutabiq bhi suggest kar sakta hoon. Aapko spicy pasand hai ya mild?" if is_roman_urdu else "Here are a few good options from the available menu:\n" + "\n".join(lines) + "\nI can narrow these down to your taste and budget. Do you prefer spicy or mild?")

    elif intent["name"] == "greeting" or _is_greeting(lower):
        reply = "Assalam-o-alaikum! Urban Tandoor mein khush aamdeed. Main aapka waiter hoon. Aaj kya khanay ka dil hai?" if is_roman_urdu else "Assalam-o-alaikum! Welcome to Urban Tandoor. I'm your waiter. What are you in the mood for today?"

    else:
        item_query = re.sub(
            r"\b(?:just|please|plz|mujhe|mere liye|i want|i would like|"
            r"add|order|kardo|kar do|karein|karen|karna|de dein|dedo|"
            r"do|ji|haan|han)\b",
            " ",
            lower,
        )
        item_query = " ".join(item_query.split())
        match = (selected_item_override, get_branch_price(selected_item_override, branch)) if selected_item_override else find_menu_item(db, text, branch)
        if not match and item_query:
            match = find_menu_item(db, item_query, branch)

        # A broad dish name (e.g. "karahi" or "biryani") can match several
        # orderable dishes. Never silently choose one: return explicit options.
        if not selected_item_override and item_query:
            query_tokens = set(item_query.split())
            candidates = []
            for candidate in db["menu_items"].find({"is_orderable": True}).limit(250):
                name_tokens = set(_clean(candidate.get("name", "")).split())
                if query_tokens and query_tokens.issubset(name_tokens):
                    candidate_price = get_branch_price(candidate, branch)
                    if candidate_price is not None:
                        candidates.append((candidate, candidate_price))
            if len(candidates) > 1:
                menu_options = [
                    {"id": str(candidate["_id"]), "name": candidate["name"], "price_pkr": candidate_price}
                    for candidate, candidate_price in candidates[:8]
                ]
                session["pending_menu_item_ids"] = [option["id"] for option in menu_options]
                session["stage"] = "awaiting_item_selection"
                reply = ("In mein se kaunsi dish chahiye? Neeche option select karein:" if is_roman_urdu else "Which one would you like? Choose an option below:")
                match = None
            else:
                session["pending_menu_item_ids"] = []
        if menu_options:
            pass
        elif match:
            item, price = match
            qty_match = re.search(r"\b(\d+)\b", lower)
            word_quantities = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "aik": 1, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5}
            word_qty = next((count for word, count in word_quantities.items() if re.search(r"\b" + word + r"\b", lower)), None)
            quantity = max(1, min(20, int(qty_match.group(1)))) if qty_match else (word_qty or 1)
            if not cart:
                session["cart_intent_id"] = uuid4().hex
            _add_item(cart, item, price, quantity)
            action_name = "add_item"
            action_status = "success"
            action_item = {"id": str(item["_id"]), "name": item["name"], "quantity": quantity, "unit_price_pkr": price}
            allowed_next_step = "ask_for_cart_review"
            # A new main dish starts a fresh pairing opportunity; do not let a
            # pairing offered for an earlier dish suppress this one.
            session["upsell_offered"] = [kind for kind in session.get("upsell_offered", []) if kind != "pairing"]
            pairing = None
            if "pairing" not in session["upsell_offered"]:
                pairing = get_smart_pairing(
                    db, item, branch,
                    [line["menu_item_id"] for line in cart] + session["declined_suggestions"],
                    customer_message=text,
                    customer_preferences=session.get("preferences", {}),
                )
            if pairing:
                suggested = pairing["item"]
                action_suggestion = {
                    "id": str(suggested["_id"]),
                    "name": suggested["name"],
                    "price_pkr": pairing["price"],
                    "sensory_copy": pairing["sensory_copy"] if is_roman_urdu else pairing["sensory_copy_en"],
                }
                session["suggested_item_id"] = suggested["_id"]
                session["suggested_kind"] = "pairing"
                session["stage"] = "awaiting_recommendation"
                allowed_next_step = "offer_pairing"
                session["upsell_offered"].append("pairing")
                if is_roman_urdu:
                    reply = (
                        f'Zabardast choice! 🔥 {quantity} × {item["name"]} cart mein add kar di. '
                        f'{pairing["sensory_copy"]} {suggested["name"]} PKR {pairing["price"]:,.0f} ka hai. '
                        f'{suggested["name"]} aapki {item["name"]} ke saath achhi pairing rahegi. Isay bhi saath rakh dein?'
                    )
                else:
                    reply = (
                        f'Great choice! {quantity} × {item["name"]} is in your cart. '
                        f'{pairing["sensory_copy_en"]} Would you like to add {suggested["name"]} '
                        f'for PKR {pairing["price"]:,.0f}. It would round off your meal nicely. Shall I include it with your order?'
                    )
            else:
                session["stage"] = "awaiting_confirmation"
                reply = (f'{quantity} × {item["name"]} aapke cart mein add kar diya hai. Kya aap order review karna chahenge?' if is_roman_urdu else f'Added {quantity} × {item["name"]}. Would you like to review your order?')
        elif _is_no(lower):
            session["stage"] = "ordering"
            session["suggested_item_id"] = None
            reply = "Koi baat nahi. Aap aur kya lena pasand karein ge?" if is_roman_urdu else "No problem. What else can I get for you?"
        else:
            reply = grounded_menu_answer(db, text, branch, session.get("history"), response_language) or ("Main menu dekhne aur order place karne mein madad kar sakta hoon. Chicken Biryani jaisi dish ka naam batayein ya menu dikhane ko kahein." if is_roman_urdu else "I can help you browse the menu and place an order. Try an item name such as Chicken Biryani, or ask me to show the menu.")

    if removed_items:
        removed = ", ".join(removed_items)
        notice = ("Branch " + branch + " select hui hai. Yeh unavailable items cart se remove kar diye hain: " + removed + ". Updated order check kar lein. " if is_roman_urdu else "Branch changed to " + branch + ". I removed these unavailable items from your cart: " + removed + ". Please review your updated order. ")
        reply = notice + reply

    cart = _normalize_cart(db, cart, branch)
    action_result = None
    if action_name:
        action_result = build_action_result(
            action=action_name,
            status=action_status or "info",
            branch=branch,
            cart=cart,
            subtotal_pkr=_cart_total(cart),
            next_state=session.get("stage", "ordering"),
            item=action_item,
            suggestion=action_suggestion,
            order=action_order,
            reason=action_reason,
            allowed_next_step=allowed_next_step,
            menu_data_status=get_menu_data_status(db),
        )
        generated_reply = generate_action_reply(action_result, text, session.get("history", []), response_language)
        if generated_reply:
            reply = generated_reply
    session["cart"] = cart
    session["history"] = (session.get("history", []) + [
        {"role": "user", "text": text, "at": datetime.now(timezone.utc)},
        {"role": "assistant", "text": reply, "at": datetime.now(timezone.utc)},
    ])[-20:]
    session["updated_at"] = datetime.now(timezone.utc)
    sessions.update_one({"_id": session_id}, {"$set": session}, upsert=True)
    response = {"reply": reply, "cart": cart, "subtotal_pkr": _cart_total(cart), "branch": branch, "stage": session.get("stage"), "options": menu_options}
    if action_result is not None:
        response["action_result"] = action_result
    return response

def get_session(db, session_id):
    session = db["chat_sessions"].find_one({"_id": session_id})
    if not session:
        return {"cart": [], "subtotal_pkr": 0, "history": [], "branch": "PECHS"}
    cart = _normalize_cart(db, session.get("cart", []), session.get("branch", "PECHS"))
    return {
        "cart": cart, "subtotal_pkr": _cart_total(cart),
        "history": [{"role": item["role"], "text": item["text"]} for item in session.get("history", [])],
        "branch": session.get("branch", "PECHS"),
        "stage": session.get("stage", "ordering"),
    }

def reset_session(db, session_id):
    db["chat_sessions"].update_one(
        {"_id": session_id},
        {"$set": {"cart": [], "history": [], "stage": "ordering", "suggested_item_id": None}},
        upsert=True,
    )
    return {"status": "reset"}
