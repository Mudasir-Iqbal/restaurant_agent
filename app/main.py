import os
import subprocess
import sys
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Request
from starlette.responses import JSONResponse

from app.api.routes import router
from app.core.config import APP_NAME, FRONTEND_ORIGINS
from app.db.mongo import check_database, close_database, get_database
from app.services.menu_service import seed_menu_if_empty, ensure_order_indexes

ROOT_DIR = Path(__file__).resolve().parents[1]


def _run_vector_ingestion():
    script = ROOT_DIR / "scripts" / "embed_to_mongo.py"
    try:
        print("Starting one-time Gemini embedding ingestion from data/json ...", flush=True)
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=ROOT_DIR,
            check=True,
            capture_output=True,
            text=True,
        )
        if result.stdout:
            print(result.stdout, flush=True)
        if result.stderr:
            print(result.stderr, flush=True)
        print("Vector ingestion process completed.", flush=True)
    except subprocess.CalledProcessError as exc:
        print(f"Vector ingestion failed with exit code {exc.returncode}.", flush=True)
        if exc.stdout:
            print(exc.stdout, flush=True)
        if exc.stderr:
            print(exc.stderr, flush=True)
    except Exception as exc:
        print(f"Vector ingestion could not start: {exc}", flush=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if check_database():
        try:
            db = get_database()
            seeded = seed_menu_if_empty(db)
            ensure_order_indexes(db)
            print(f"MongoDB connected. Inserted {seeded} missing menu items; order idempotency index is ready.", flush=True)
        except Exception as exc:
            print("Menu seeding failed:", exc, flush=True)

        if os.getenv("RUN_VECTOR_INGESTION_ON_STARTUP", "false").lower() == "true":
            if not os.getenv("GEMINI_API_KEY"):
                print("Vector ingestion skipped: GEMINI_API_KEY is missing.", flush=True)
            else:
                threading.Thread(target=_run_vector_ingestion, daemon=True).start()
    else:
        print("MongoDB is not connected. Add MONGO_URI to the service environment.", flush=True)
    yield
    close_database()


app = FastAPI(title=APP_NAME, version="1.0.0", lifespan=lifespan)

# In-process abuse guard. Use a shared Redis limiter before running multiple replicas.
_rate_buckets = defaultdict(deque)
@app.middleware("http")
async def basic_rate_limit(request: Request, call_next):
    if request.url.path == "/api/chat" or request.url.path.startswith("/api/session/"):
        now = time.monotonic()
        key = request.client.host if request.client else "unknown"
        bucket = _rate_buckets[key]
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= 30:
            return JSONResponse({"detail": "Too many chat requests. Please wait a minute."}, status_code=429)
        bucket.append(now)
    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in FRONTEND_ORIGINS if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.get("/")
def root():
    return {"name": APP_NAME, "docs": "/docs", "health": "/api/health"}
