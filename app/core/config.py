import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
load_dotenv(ROOT_DIR / ".env")

APP_NAME = os.getenv("APP_NAME", "Urban Tandoor Assistant")
MONGO_URI = os.getenv("MONGO_URI", "")
MONGO_DB = os.getenv("MONGO_DB", "urban_tandoor")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-2.5-flash")
FRONTEND_ORIGINS = os.getenv("FRONTEND_ORIGINS", "http://localhost:5173").split(",")

ADMIN_API_TOKEN = os.getenv("ADMIN_API_TOKEN", "")

# The committed menu is synthetic until an approved restaurant catalog is supplied.
MENU_DATA_STATUS = os.getenv("MENU_DATA_STATUS", "synthetic_demo").strip().casefold()
ALLOW_DEMO_ORDERS = os.getenv("ALLOW_DEMO_ORDERS", "false").strip().casefold() == "true"
