import hashlib
import unittest

from fastapi import HTTPException

from app.api.routes import _authorize_session
from app.services.recommendation_service import merge_preferences, get_smart_pairing


class FakeCollection:
    def __init__(self):
        self.documents = {}

    def find_one_and_update(self, query, update, upsert=False, return_document=None):
        session_id = query["_id"]
        if session_id not in self.documents and upsert:
            self.documents[session_id] = {"_id": session_id, **update.get("$setOnInsert", {})}
        return self.documents.get(session_id)


class FakeDatabase:
    def __init__(self):
        self.sessions = FakeCollection()

    def __getitem__(self, name):
        if name != "chat_sessions":
            raise KeyError(name)
        return self.sessions


class SessionAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDatabase()
        self.session_id = "guest-session-1"
        self.owner_token = "a" * 64

    def test_first_valid_credential_claims_new_session(self):
        _authorize_session(self.db, self.session_id, self.owner_token)
        stored = self.db["chat_sessions"].documents[self.session_id]["session_token_hash"]
        self.assertEqual(stored, hashlib.sha256(self.owner_token.encode()).hexdigest())
        self.assertNotEqual(stored, self.owner_token)

    def test_same_credential_can_reopen_session(self):
        _authorize_session(self.db, self.session_id, self.owner_token)
        _authorize_session(self.db, self.session_id, self.owner_token)

    def test_different_credential_is_rejected(self):
        _authorize_session(self.db, self.session_id, self.owner_token)
        with self.assertRaises(HTTPException) as error:
            _authorize_session(self.db, self.session_id, "b" * 64)
        self.assertEqual(error.exception.status_code, 403)

    def test_short_credential_is_rejected(self):
        with self.assertRaises(HTTPException) as error:
            _authorize_session(self.db, self.session_id, "short")
        self.assertEqual(error.exception.status_code, 401)

    def test_legacy_session_without_hash_cannot_be_claimed(self):
        self.db["chat_sessions"].documents[self.session_id] = {"_id": self.session_id, "cart": []}
        with self.assertRaises(HTTPException) as error:
            _authorize_session(self.db, self.session_id, self.owner_token)
        self.assertEqual(error.exception.status_code, 403)


class PreferenceMemoryTests(unittest.TestCase):
    def test_preferences_survive_follow_up_messages(self):
        first = merge_preferences({}, "I like spicy food and budget under 1500")
        second = merge_preferences(first, "we are 4 people")
        self.assertTrue(second["spicy"])
        self.assertEqual(second["budget"], 1500)
        self.assertEqual(second["group_size"], 4)


class FakeMenuCursor(list):
    def limit(self, count):
        return FakeMenuCursor(self[:count])


class FakeMenuCollection:
    def __init__(self, items):
        self.items = items

    def find(self, query):
        return FakeMenuCursor(self.items)


class FakeMenuDatabase:
    def __init__(self, items):
        self.collection = FakeMenuCollection(items)

    def __getitem__(self, name):
        if name != "menu_items":
            raise KeyError(name)
        return self.collection


class RecommendationIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.biryani = {"_id": "meal-1", "name": "Chicken Biryani"}
        self.items = [
            {"_id": "drink-1", "name": "Mint Margarita", "category": "Beverages",
             "description": "Chilled mint lime drink", "branches": [
                 {"name": "PECHS", "enabled_for_order": True, "price_pkr": 450}]},
            {"_id": "drink-2", "name": "Sweet Lassi", "category": "Beverages",
             "description": "Cool creamy yogurt drink", "branches": [
                 {"name": "PECHS", "enabled_for_order": True, "price_pkr": 350}]},
        ]
        self.db = FakeMenuDatabase(self.items)

    def test_pairing_uses_only_branch_available_menu_items(self):
        result = get_smart_pairing(self.db, self.biryani, "PECHS")
        self.assertIsNotNone(result)
        self.assertIn(result["item"]["_id"], {"drink-1", "drink-2"})
        self.assertGreater(result["price"], 0)

    def test_pairing_handles_empty_persisted_preferences(self):
        result = get_smart_pairing(
            self.db, self.biryani, "PECHS", customer_preferences={}
        )
        self.assertIsNotNone(result)

    def test_declined_pairing_is_excluded_from_next_recommendation(self):
        result = get_smart_pairing(self.db, self.biryani, "PECHS", exclude_ids=["drink-1"])
        self.assertIsNotNone(result)
        self.assertEqual(result["item"]["_id"], "drink-2")

    def test_no_pairing_is_returned_when_all_options_were_declined(self):
        result = get_smart_pairing(self.db, self.biryani, "PECHS", exclude_ids=["drink-1", "drink-2"])
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
