# -*- coding: utf-8 -*-
import unittest
from unittest.mock import MagicMock, patch

from api.reactivation import generate_personalized_message_salon, StartReactivationRequest
from services.campaign_manager import generate_personal_message, _run_campaign_thread


class TestCustomBroadcast(unittest.TestCase):

    def setUp(self):
        self.client_anna = {
            "name": "Анна Смирнова",
            "phone": "79181112233",
            "balance": "Депозит: 1 500,00 р.",
            "previous_service": "Комбинированная чистка лица"
        }
        self.client_elena = {
            "name": "Елена",
            "phone": "79184445566",
            "balance": "Депозит: 0,00 р.",
            "previous_service": "Массаж лица"
        }
        self.client_noname = {
            "name": "",
            "phone": "79187778899",
            "balance": "Депозит: 0,00 р.",
            "previous_service": ""
        }

    def test_custom_text_with_name_variable(self):
        """Проверяем, что собственный текст пользователя сохраняется и подставляет {имя}."""
        user_prompt = "Привет, {имя}! У нас освободилось окошко на чистку в пятницу в 15:00 со скидкой 20%!"
        msg = generate_personalized_message_salon(self.client_anna, prompt=user_prompt)
        
        # Проверяем, что текст пользователя остался основой
        self.assertIn("Привет, Анна! У нас освободилось окошко на чистку в пятницу в 15:00 со скидкой 20%!", msg)
        # Проверяем наличие подвала со словом СТОП
        self.assertIn("СТОП", msg)

    def test_custom_text_adaptive_greeting_without_tag(self):
        """Если тег {имя} не указан, но есть 'Здравствуйте!', имя добавляется к приветствию."""
        user_prompt = "Здравствуйте! До конца недели дарим подарки каждому клиенту!"
        msg = generate_personalized_message_salon(self.client_anna, prompt=user_prompt)
        
        self.assertIn("Здравствуйте, Анна! До конца недели дарим подарки каждому клиенту!", msg)

    def test_custom_text_prepends_greeting_if_none(self):
        """Если в тексте нет приветствия вообще, оно добавляется автоматически."""
        user_prompt = "Спешим сообщить: наш салон открыл запись на праздничные дни!"
        msg = generate_personalized_message_salon(self.client_elena, prompt=user_prompt)
        
        self.assertTrue(msg.startswith("Здравствуйте, Елена! 🌸\n\nСпешим сообщить:"))

    def test_raw_mode_exact_text(self):
        """В raw_mode отправляется ровно текст пользователя без приветствия и подвала со СТОП."""
        user_prompt = "Девочки, завтра освободилось время на маникюр в 14:00."
        msg = generate_personalized_message_salon(self.client_anna, prompt=user_prompt, raw_mode=True)
        
        self.assertEqual(msg, "Девочки, завтра освободилось время на маникюр в 14:00.")

    def test_raw_mode_with_variable(self):
        """В raw_mode переменная {имя} подставляется, но лишние приветствия/подвалы не добавляются."""
        user_prompt = "Только для тебя, {имя}: спеццена 990 руб."
        msg = generate_personalized_message_salon(self.client_anna, prompt=user_prompt, raw_mode=True)
        
        self.assertEqual(msg, "Только для тебя, Анна: спеццена 990 руб.")

    def test_omit_footer_option(self):
        """При include_footer=False подвал со словом СТОП не добавляется."""
        user_prompt = "Здравствуйте, {имя}! Ждем вас на процедуру."
        msg = generate_personalized_message_salon(self.client_anna, prompt=user_prompt, include_footer=False)
        
        self.assertNotIn("Если вы отказываетесь получать сообщения", msg)
        self.assertIn("Здравствуйте, Анна! Ждем вас на процедуру.", msg)

    def test_variables_substitution(self):
        """Проверка переменных {баланс} и {процедура}."""
        user_prompt = "{имя}, у вас на счету {баланс}! Напоминаем про услугу {процедура}."
        msg = generate_personalized_message_salon(self.client_anna, prompt=user_prompt, raw_mode=True)
        
        self.assertIn("Анна, у вас на счету Депозит: 1 500,00 р.!", msg)
        self.assertIn("Напоминаем про услугу Комбинированная чистка лица.", msg)

    def test_legacy_keyword_promo(self):
        """Проверка обратной совместимости для кодового слова 'promo'."""
        msg = generate_personalized_message_salon(self.client_anna, prompt="promo")
        self.assertIn("Специальное предложение!", msg)

    @patch("services.whatsapp_service.send_whatsapp_message")
    @patch("services.campaign_manager.load_salon_clients")
    @patch("database.get_store")
    def test_run_campaign_thread_with_custom_prompt(self, mock_get_store, mock_load_clients, mock_send_wa):
        """Рассылка отправляет именно пользовательский текст с подставленными именами."""
        fake_store = MagicMock()
        fake_store.get_session_state.side_effect = lambda *a, **kw: {}
        fake_store.get_session_messages.side_effect = lambda *a, **kw: []
        fake_store.get_all_sessions.return_value = {}
        fake_store.get_all_session_states.return_value = {}
        fake_store.get_client_by_phone.return_value = None
        fake_store.get_setting.return_value = ""
        mock_get_store.return_value = fake_store
        mock_load_clients.return_value = [self.client_anna, self.client_elena]
        mock_send_wa.return_value = {"status": "success"}

        _run_campaign_thread(
            prompt="Специально для {имя}: весенняя акция!",
            delay_sec=0.01,
            limit=0,
            target_phones=["79181112233", "79184445566"],
            business_type="gladkaya",
            raw_mode=True
        )

        self.assertEqual(mock_send_wa.call_count, 2)
        call1_text = mock_send_wa.call_args_list[0][0][1]
        call2_text = mock_send_wa.call_args_list[1][0][1]

        self.assertEqual(call1_text, "Специально для Анна: весенняя акция!")
        self.assertEqual(call2_text, "Специально для Елена: весенняя акция!")

    def test_vladimir_phone_not_excluded_from_campaign(self):
        """Клиент Владимир (+79001312982) не должен отфильтровываться из списка рассылки."""
        from services.campaign_manager import _filter_campaign_clients

        clients = {
            "79001312982": {"name": "Владимир", "phone": "+79001312982", "notes": ""},
            "79997776655": {"name": "Заглушка", "phone": "79997776655", "notes": ""},
        }
        filtered = _filter_campaign_clients(clients)
        phones = [c["phone"] for c in filtered]
        self.assertIn("+79001312982", phones)
        self.assertNotIn("79997776655", phones)

    def test_promo_template_with_zapisatsya_still_includes_stop_footer(self):
        """Шаблон 'Акция' уже содержит 'Записаться...', но подпись салона и СТОП всё равно добавляются без дубля CTA."""
        promo_prompt = (
            "Здравствуйте, {имя}! 🌸\n\n"
            "Специальное предложение от студии красоты! 🔥\n"
            "🍀 Скидка 15% на комплексный уход за кожей лица при записи в этом месяце! 🌸\n"
            "🍀 Подбор домашнего ухода и консультация косметолога в ПОДАРОК! 🎁\n"
            "🍀 При записи вдвоем — дополнительный бонус для каждой! 👯‍♀️\n\n"
            "Записаться или задать вопрос можно прямо в ответном сообщении! ☝🏼"
        )
        client_vladimir = {
            "name": "Владимир",
            "phone": "79001312982",
            "balance": "Депозит: 0,00 р.",
        }
        msg = generate_personalized_message_salon(
            client_vladimir,
            prompt=promo_prompt,
            business_type="gladkaya",
            raw_mode=False,
            include_footer=True,
            include_name=True,
        )
        self.assertIn("Если вы отказываетесь получать сообщения, напишите СТОП", msg)
        self.assertIn("📍 ИП Гладкая", msg)
        self.assertEqual(msg.lower().count("записаться"), 1)

    def test_custom_text_with_zapisatsya_and_pin_still_gets_stop_footer(self):
        """Если в тексте есть и 'записаться', и '📍 адрес', строка СТОП добавляется, а '📍' не дублируется."""
        user_prompt = "Здравствуйте, {имя}! Ждем вас: 📍 пр. Строителей, 8. Записаться можно в ответном сообщении."
        msg = generate_personalized_message_salon(
            self.client_elena,
            prompt=user_prompt,
            business_type="gladkaya",
            include_footer=True,
        )
        self.assertIn("Если вы отказываетесь получать сообщения, напишите СТОП", msg)
        self.assertEqual(msg.count("📍"), 1)

    def test_stop_word_in_podology_or_promo_does_not_suppress_opt_out_footer(self):
        """Слово 'стоп' в контексте подологии ('Здоровье стоп') или промо ('СТОП-ЦЕНА') не подавляет подвал отписки."""
        podology_prompt = "Здравствуйте, {имя}! Здоровье стоп к осени: комплексный подологический педикюр! 🦶"
        msg_podology = generate_personalized_message_salon(
            self.client_elena,
            prompt=podology_prompt,
            business_type="test",
            include_footer=True,
        )
        self.assertIn("Если вы отказываетесь получать сообщения, напишите СТОП", msg_podology)

        promo_price_prompt = "Здравствуйте, {имя}! СТОП-ЦЕНА на чистку лица до конца недели!"
        msg_promo = generate_personalized_message_salon(
            self.client_elena,
            prompt=promo_price_prompt,
            business_type="gladkaya",
            include_footer=True,
        )
        self.assertIn("Если вы отказываетесь получать сообщения, напишите СТОП", msg_promo)

    def test_opt_out_footer_is_idempotent(self):
        """Если текст уже содержит инструкцию отписки со словом СТОП, дубль не добавляется."""
        user_prompt = (
            "Здравствуйте, {имя}! Спецпредложение.\n\n"
            "Записаться можно в ответном сообщении.\n"
            "📍 ИП Гладкая\n"
            "___\n"
            "Если вы отказываетесь получать сообщения, напишите СТОП"
        )
        msg = generate_personalized_message_salon(
            self.client_elena,
            prompt=user_prompt,
            business_type="gladkaya",
            include_footer=True,
        )
        self.assertEqual(msg.count("Если вы отказываетесь получать сообщения"), 1)

    def test_custom_text_does_not_inject_unwanted_cta_line(self):
        """Свой текст рассылки с include_footer=True не должен получать лишнюю приписку 'Записаться или задать вопрос...'."""
        user_prompt = (
            "Здравствуйте, {имя}! 🌸\n\n"
            "В кабинет Гладкой Татьяны поступили сыворотки с ретинолом.\n\n"
            "📩 Хотите узнать подробнее или подобрать уход? Просто ответьте на это сообщение! ☝️"
        )
        msg = generate_personalized_message_salon(
            self.client_elena,
            prompt=user_prompt,
            business_type="gladkaya",
            raw_mode=False,
            include_footer=True,
            include_name=True,
        )
        self.assertNotIn("Записаться или задать вопрос можно прямо в ответном сообщении", msg)
        self.assertIn("Просто ответьте на это сообщение!", msg)
        self.assertIn("📍 ИП Гладкая", msg)
        self.assertIn("Если вы отказываетесь получать сообщения, напишите СТОП", msg)

    def test_empty_and_legacy_prompts_respect_include_footer_false(self):
        """Пустой промпт и legacy-код 'promo' уважают include_footer=False."""
        msg_empty = generate_personalized_message_salon(self.client_elena, prompt="", include_footer=False)
        self.assertNotIn("СТОП", msg_empty)
        self.assertNotIn("📍", msg_empty)

        msg_legacy = generate_personalized_message_salon(self.client_elena, prompt="promo", include_footer=False)
        self.assertNotIn("СТОП", msg_legacy)
        self.assertNotIn("📍", msg_legacy)

    @patch("services.whatsapp_service.send_whatsapp_message")
    @patch("services.campaign_manager.load_salon_clients")
    @patch("database.get_store")
    def test_run_campaign_thread_promo_template_sends_stop_footer(self, mock_get_store, mock_load_clients, mock_send_wa):
        """Сквозной сценарий рассылки с шаблоном 'Акция' отправляет в WhatsApp сообщение со СТОП."""
        fake_store = MagicMock()
        fake_store.get_session_state.return_value = {}
        fake_store.get_session_messages.return_value = []
        fake_store.get_client_by_phone.return_value = None
        mock_get_store.return_value = fake_store

        client_vladimir = {
            "name": "Владимир",
            "phone": "+79001312982",
            "balance": "Депозит: 0,00 р.",
            "notes": "",
        }
        mock_load_clients.return_value = [client_vladimir]
        mock_send_wa.return_value = {"status": "success"}

        promo_prompt = (
            "Здравствуйте, {имя}! 🌸\n\n"
            "Специальное предложение от студии красоты! 🔥\n"
            "🍀 Скидка 15% на комплексный уход за кожей лица при записи в этом месяце! 🌸\n"
            "🍀 Подбор домашнего ухода и консультация косметолога в ПОДАРОК! 🎁\n"
            "🍀 При записи вдвоем — дополнительный бонус для каждой! 👯‍♀️\n\n"
            "Записаться или задать вопрос можно прямо в ответном сообщении! ☝🏼"
        )

        _run_campaign_thread(
            prompt=promo_prompt,
            delay_sec=0.0,
            limit=0,
            target_phones=["79001312982"],
            business_type="gladkaya",
            raw_mode=False,
            include_footer=True,
            include_name=True,
        )

        self.assertEqual(mock_send_wa.call_count, 1)
        sent_text = mock_send_wa.call_args_list[0][0][1]
        self.assertIn("Здравствуйте, Владимир!", sent_text)
        self.assertIn("Если вы отказываетесь получать сообщения, напишите СТОП", sent_text)
        self.assertIn("📍 ИП Гладкая", sent_text)
        self.assertEqual(sent_text.lower().count("записаться"), 1)

    def test_determine_client_status_not_falsely_paused_by_stale_alt_session(self):
        """Проверяем, что активная сессия рассылки не глушится старой паузой из другого канала."""
        from services.reactivation_service import determine_client_status
        fake_store = MagicMock()
        all_sessions = {
            "whatsapp_79001312982@c.us": [{"role": "assistant", "text": "Старое сообщение"}],
            "max_personal_79001312982": [{"role": "assistant", "text": "Свежая акция"}]
        }
        states = {
            "whatsapp_79001312982@c.us": {"ai_paused": True, "session_active": True},
            "max_personal_79001312982": {"ai_paused": False, "session_active": True, "last_campaign_send": 1795669094.0}
        }
        status = determine_client_status(
            phone="79001312982",
            normalized_phone="79001312982",
            reactivated_phones=set(),
            all_sessions=all_sessions,
            target_store=fake_store,
            states_cache=states
        )
        self.assertNotEqual(status, "paused")


if __name__ == "__main__":
    unittest.main()
