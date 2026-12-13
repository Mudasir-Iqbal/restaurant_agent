import unittest
from unittest.mock import patch
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.services.order_service import submit_order


class FakeMenuCollection:
    def __init__(self, items):
        self.items = {item["_id"]: item for item in items}

    def find_one(self, query):
        item = self.items.get(query.get("_id"))
        if not item or query.get("is_orderable") and not item.get("is_orderable"):
            return None
        return item


class FakeOrdersCollection:
    def __init__(self):
        self.items = {}

    def find_one(self, query):
        return self.items.get(query.get("idempotency_key"))

    def insert_one(self, document):
        key = document["idempotency_key"]
        if key in self.items:
            raise DuplicateKeyError("duplicate idempotency key")
        order = dict(document)
        order["_id"] = ObjectId()
        self.items[key] = order
        return type("InsertResult", (), {"inserted_id": order["_id"]})()


class FakeDatabase:
    def __init__(self, items):
        self.menu = FakeMenuCollection(items)
        self.orders = FakeOrdersCollection()

    def __getitem__(self, name):
        if name == "menu_items":
            return self.menu
        if name == "orders":
            return self.orders
        raise KeyError(name)


class SafeCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.item = {
            "_id": "MENU001",
            "name": "Chicken Biryani",
            "is_orderable": True,
            "branches": [
                {"name": "PECHS", "enabled_for_order": True, "price_pkr": 450}
            ],
        }
        self.db = FakeDatabase([self.item])
        self.cart = [{
            "menu_item_id": "MENU001",
            "name": "Chicken Biryani",
            "quantity": 2,
            "unit_price_pkr": 450,
        }]
        self.session = {"cart_intent_id": "cart-intent-1"}
        self.menu_status_patch = patch("app.services.order_service.get_menu_data_status", return_value="verified")
        self.demo_orders_patch = patch("app.services.order_service.ALLOW_DEMO_ORDERS", False)
        self.menu_status_patch.start()
        self.demo_orders_patch.start()

    def tearDown(self):
        self.menu_status_patch.stop()
        self.demo_orders_patch.stop()

    def test_duplicate_confirmation_returns_existing_order(self):
        first = submit_order(self.db, "session-1", "PECHS", self.cart, self.session)
        second = submit_order(self.db, "session-1", "PECHS", self.cart, self.session)
        self.assertEqual(first["status"], "success")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(first["order"]["id"], second["order"]["id"])
        self.assertEqual(len(self.db.orders.items), 1)

    def test_synthetic_menu_blocks_real_checkout_by_default(self):
        with patch("app.services.order_service.get_menu_data_status", return_value="synthetic_demo"):
            result = submit_order(self.db, "session-1", "PECHS", self.cart, self.session)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "menu_data_not_verified")
        self.assertEqual(len(self.db.orders.items), 0)

    def test_unavailable_item_blocks_checkout(self):
        self.item["is_orderable"] = False
        result = submit_order(self.db, "session-1", "PECHS", self.cart, self.session)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "items_no_longer_orderable")
        self.assertEqual(len(self.db.orders.items), 0)

    def test_price_change_updates_cart_and_requires_reconfirmation(self):
        self.item["branches"][0]["price_pkr"] = 500
        result = submit_order(self.db, "session-1", "PECHS", self.cart, self.session)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "price_changed")
        self.assertEqual(self.cart[0]["unit_price_pkr"], 500)
        self.assertEqual(result["subtotal_pkr"], 1000)
        self.assertEqual(len(self.db.orders.items), 0)


if __name__ == "__main__":
    unittest.main()
