"""Проверки свободных ответов без подключения к реальной модели."""
import json
import unittest
from unittest.mock import patch, Mock

import ai_assistant as ai
import lookup
import test_movewise as base


QUESTION = "Сколько мне нужно денег за жильё на 5 месяцев? Рассчитай общую сумму"
TOTAL = "37 000 ₽ × 5 = 185 000 ₽"


def reply(text):
    response = Mock()
    response.json.return_value = {"message": {"content": json.dumps({"Ответ": text})}}
    return response


class QwenTests(unittest.TestCase):
    @patch("requests.post")
    def test_retry(self, post):
        post.side_effect = [reply("Умножьте стоимость на 5."), reply(TOTAL)]
        self.assertEqual(ai.analyze({}, QUESTION, custom=True), {"Ответ": TOTAL})
        self.assertEqual(post.call_count, 2)

    @patch("requests.post")
    def test_retry_limit(self, post):
        post.return_value = reply("Умножьте месячную ставку на срок.")
        self.assertIn("Примечание", ai.analyze({}, QUESTION, custom=True))
        self.assertEqual(post.call_count, 2)

    @patch("requests.post")
    def test_missing_data(self, post):
        post.return_value = reply("Какая ставка указана в вашем договоре?")
        ai.analyze({}, QUESTION, custom=True)
        self.assertEqual(post.call_count, 1)

    @patch("requests.get")
    @patch("requests.post")
    def test_question_and_model_switch(self, post, get):
        self.assertEqual(lookup.topic(QUESTION), "plan")
        get.return_value.json.return_value = {"models": [{"name": m} for m in ai.MODELS]}
        post.return_value = reply(TOTAL)
        ui = base.InterfaceTests("test_question_and_task")
        self.addCleanup(ui.doCleanups)
        ui.setUp()
        ui.visit("auto_awesome")
        a = ui.app
        a.text_area[0].set_value(QUESTION)
        ui.click_label("Спросить ИИ")
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["model"], "qwen3:4b-instruct")
        self.assertIn("37000", payload["messages"][1]["content"])
        self.assertIn(TOTAL, ui.html())
        self.assertFalse(any(b.label == "Добавить в чек-лист" for b in a.button))
        a.radio(key="qwen-model").set_value("qwen2.5:3b").run()
        self.assertNotIn(TOTAL, ui.html())
        ui.click_label("Спросить ИИ")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "qwen2.5:3b")
