# Urban Tandoor AI Waiter - Implementation Report

## 1. Objective
Build the first customer-facing restaurant assistant milestone: a conversational waiter that can browse the menu, recommend available pairings, maintain a cart, and create an order only after customer confirmation.

## 2. Architecture
React + Vite frontend -> FastAPI REST API -> MongoDB Atlas.

Optional Gemini calls are used for general menu questions. Cart mutations, menu availability checks, prices, and order confirmation are validated by backend logic.

## 3. Main modules
- Frontend: responsive chat workspace, branch selector, menu preview, conversation history, and order summary.
- API: health, menu, chat, session restore/reset, and recent orders.
- Database: menu_items, chat_sessions, and orders collections.
- Menu service: seeds the initial menu from the existing JSON catalog and applies branch-specific availability and prices.
- Chat service: handles menu matching, cart changes, recommendations, and explicit order confirmation.
- LLM service: optional Gemini responses grounded in active menu data.

## 4. Order workflow
1. Customer selects a branch.
2. Customer requests a menu item.
3. The backend verifies the item is active and orderable at that branch.
4. The item is added to the persisted session cart.
5. The waiter suggests an available drink or other pairing.
6. Customer accepts or declines.
7. Customer confirms the final order.
8. The backend stores the order and clears the session cart.

## 5. MongoDB schema
| Collection | Key fields |
|---|---|
| menu_items | item ID, name, category, branch availability, branch prices, variants |
| chat_sessions | session ID, branch, conversation history, cart, workflow stage |
| orders | session ID, branch, ordered items, subtotal, status, timestamp |

## 6. Cleanup and structure
- Added a dedicated frontend and separated backend configuration, API, database, and service modules.
- Removed one-byte placeholder files and the obsolete terminal chat client.
- Preserved the original menu and inventory JSON datasets.
- Preserved existing vector-pipeline utilities for a later RAG phase.

## 7. Limitations and next phase
The committed catalog is synthetic demo data. It must be replaced with verified restaurant data before production. Payment, delivery dispatch, kitchen POS, customer accounts, live inventory, and vector search are not part of this milestone. MongoDB credentials and Gemini API keys are supplied locally through environment files and are not committed.
