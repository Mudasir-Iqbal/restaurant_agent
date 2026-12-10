from pymongo import MongoClient
from pymongo.errors import PyMongoError
from app.core.config import MONGO_URI, MONGO_DB

_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000) if MONGO_URI else None

def get_database():
    if _client is None:
        raise RuntimeError("MONGO_URI is missing. Add it to your .env file.")
    return _client[MONGO_DB]

def check_database():
    if _client is None:
        return False
    try:
        _client.admin.command("ping")
        return True
    except PyMongoError:
        return False

def close_database():
    if _client is not None:
        _client.close()
