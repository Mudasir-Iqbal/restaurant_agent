import hashlib
import unittest

from fastapi import HTTPException

from app.api.routes import _authorize_session
from app.services.recommendation_service import merge_preferences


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


if __name__ == "__main__":
    unittest.main()
