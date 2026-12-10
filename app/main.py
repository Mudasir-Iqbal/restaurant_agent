from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import router
from app.core.config import APP_NAME, FRONTEND_ORIGINS
from app.db.mongo import check_database, close_database, get_database
from app.services.menu_service import seed_menu_if_empty

@asynccontextmanager
async def lifespan(app: FastAPI):
    if check_database():
        try:
            seeded = seed_menu_if_empty(get_database())
            print(f"MongoDB connected. Seeded {seeded} menu items.")
        except Exception as exc:
            print("Menu seeding skipped:", exc)
    else:
        print("MongoDB is not connected. Add MONGO_URI to .env.")
    yield
    close_database()

app = FastAPI(title=APP_NAME, version="1.0.0", lifespan=lifespan)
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
