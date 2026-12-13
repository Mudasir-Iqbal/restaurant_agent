# Urban Tandoor | AI Waiter

A restaurant chatbot MVP with a polished React interface, FastAPI backend, and MongoDB persistence. The current milestone focuses on one workflow: browse the menu, build a cart through conversation, receive menu-grounded recommendations, and confirm an order.

> The included Urban Tandoor menu and prices are synthetic demo data. The API reports this provenance. Order submission is blocked unless both MENU_DATA_STATUS=verified and MongoDB's menu_catalog_meta.active_catalog marker is explicitly approved (`status=verified`, `verified=true`), or ALLOW_DEMO_ORDERS=true is explicitly enabled for a labelled demo environment. Replace the catalog with approved restaurant data before production use.

## Current scope

- React + Vite customer-facing chatbot UI.
- FastAPI endpoints for menu, chat sessions, and orders.
- MongoDB collections: `menu_items`, `chat_sessions`, and `orders`.
- Menu seeding from the committed JSON catalog when the menu collection is empty.
- Branch-aware availability and prices for PECHS and Gulshan-e-Iqbal.
- Persistent chat history and cart.
- Deterministic order actions: the bot only adds items present in the active menu and only places an order after explicit confirmation.
- Optional Gemini-powered, menu-grounded answers for general customer questions.
- Recommendations are selected from active, orderable menu items. Draft items are not offered as orderable products.

## Project structure

```text
restaurant_agent/
├── .github/workflows/ci.yml
├── app/
│   ├── api/routes.py
│   ├── core/config.py
│   ├── db/mongo.py
│   ├── services/
│   │   ├── chat_service.py
│   │   ├── llm_service.py
│   │   └── menu_service.py
│   └── main.py
├── data/json/
│   ├── Urban_Tandoor_Complete_Menu_Catalog.json
│   └── Urban_Tandoor_Two_Branch_Inventory_Dataset.json
├── frontend/
│   ├── src/
│   │   ├── lib/api.ts
│   │   ├── App.tsx
│   │   ├── main.tsx
│   │   ├── styles.css
│   │   └── vite-env.d.ts
│   ├── package.json
│   └── vite.config.ts
├── scripts/                 # Existing data and vector-pipeline utilities retained for later
├── .env.example
└── requirements.txt
```



To promote a catalog, first replace the demo menu records with an approved restaurant catalog and validate every branch price/orderability field. Only after that audit, set `MENU_DATA_STATUS=verified` and update `menu_catalog_meta` document `_id=active_catalog` to `{status: "verified", verified: true}`. Setting the environment variable alone does not unlock checkout.

## 1. Backend setup

Python 3.11+ is recommended.

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

Copy the environment template:

```bash
# Windows
copy .env.example .env

# macOS / Linux
cp .env.example .env
```

Set your MongoDB Atlas connection string in `.env`:

```env
MONGO_URI=mongodb+srv://<username>:<password>@<cluster>/?retryWrites=true&w=majority
MONGO_DB=urban_tandoor
FRONTEND_ORIGINS=http://localhost:5173
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_CHAT_MODEL=gemini-2.5-flash
```

Never commit `.env` or share database credentials in chat. In Atlas, create a database user with the minimum required permissions and allow the development machine's IP address.

Start the API from the repository root:

```bash
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs  
Health: http://localhost:8000/api/health

On startup, the backend seeds the committed synthetic catalog only while `MENU_DATA_STATUS=synthetic_demo`. When set to `verified`, it will not add synthetic records to the operational menu. It does not overwrite existing menu records.

## 2. Frontend setup

Open a second terminal:

```bash
cd frontend
npm install
```

Create `frontend/.env` from `frontend/.env.example` if the API is not running at the default URL.

```bash
npm run dev
```

Open http://localhost:5173.

Create a production build:

```bash
npm run build
```

## 3. Chat and order flow

1. Customer selects PECHS or Gulshan-e-Iqbal.
2. The UI loads active menu items and branch-specific prices from MongoDB.
3. Customer asks for a dish, for example: `Chicken Biryani`.
4. The backend adds the matching orderable item to the persisted session cart.
5. The waiter suggests a drink only if it exists and is orderable at that branch.
6. Customer can accept or decline the suggestion.
7. The waiter shows the current subtotal and waits for explicit `confirm order`.
8. Only then is a document inserted into `orders`; the session cart is cleared.

If a requested item such as raita or chaas is not in the active catalog, the assistant says so instead of inventing a product or price.

## 4. MongoDB collections

| Collection | Purpose |
|---|---|
| `menu_items` | Active menu items, branch prices, orderable variants and availability |
| `chat_sessions` | Session history, current cart, selected branch and conversation state |
| `orders` | Confirmed customer orders, items, subtotal, branch and timestamp |

The current chatbot uses normal MongoDB queries for menu lookup and operational order data. Vector search / RAG is deliberately not part of this milestone. The existing vector-pipeline scripts are retained for a later phase and are not required to run the chatbot.

## 5. API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | MongoDB connectivity |
| GET | `/api/menu?branch=PECHS` | Active menu for a branch |
| POST | `/api/chat` | Send a message and receive the updated cart |
| GET | `/api/session/{session_id}` | Restore persisted chat/cart |
| POST | `/api/session/{session_id}/reset` | Clear a session cart and history |
| GET | `/api/orders` | Recent confirmed orders |

## 6. Current limitations

- The menu catalog is synthetic demo data, not verified live restaurant data. Checkout remains disabled until an approved catalog is loaded and `MENU_DATA_STATUS=verified` is configured.
- Checkout currently records an order in MongoDB; payment, delivery dispatch, kitchen POS integration and customer identity are not implemented.
- Cart updates and order placement are deterministic and backend-validated. Gemini is optional and used only for grounded general menu questions in this iteration.
- Inventory quantities and allergen information are not treated as live or verified checkout guarantees.
