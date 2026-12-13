import unittest

from app.services.intent_service import classify_intent


class IntentClassificationTests(unittest.TestCase):
    def test_common_english_and_roman_urdu_phrases(self):
        cases = {
            "show me my basket": "view_cart",
            "mera cart dikhao": "view_cart",
            "make chicken biryani quantity 2": "update_quantity",
            "remove the mint margarita": "remove_item",
            "menu dikhao": "show_menu",
            "kya acha hai": "recommend",
            "please confirm order": "confirm_order",
            "salam": "greeting",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(classify_intent(message)["name"], expected)

    def test_unknown_message_is_not_forced_into_an_action(self):
        result = classify_intent("I am in the mood for something comforting")
        self.assertEqual(result["name"], "unknown")
        self.assertEqual(result["confidence"], 0.0)

    def test_order_item_name_is_not_misclassified_as_greeting(self):
        self.assertEqual(classify_intent("chicken biryani")["name"], "unknown")


if __name__ == "__main__":
    unittest.main()
