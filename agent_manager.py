import os
import yaml
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent / "config" / "agents_config.yaml"

class AgentConfig:
    def __init__(self, data: dict):
        self.name = data.get("name", "Unknown Agent")
        self.crm_connector = data.get("crm_connector", "frontpad")
        self.features = data.get("features", [])
        self.validation = data.get("validation", [])
        self.field_mapping = data.get("field_mapping", {})
        
        self.prompt_init_cart = data.get("prompt_init_cart", "<system_feedback>Инициализация чата с корзиной. Товары: {cart_items_desc}</system_feedback>")
        self.welcome_message = data.get("welcome_message", "Здравствуйте, {first_name}! Чем могу помочь?")
        self.status_text_new = data.get("status_text_new", "Новая заявка")
        self.status_suffix_success = data.get("status_suffix_success", "\n\n🤖 <i>Заявка успешно внесена.</i>")
        self.status_suffix_error = data.get("status_suffix_error", "\n\n⚠️ <i>Заявка сохранена локально.</i>")

class AgentManager:
    def __init__(self):
        self.agents = {}
        self.load_config()

    def load_config(self):
        if not CONFIG_PATH.exists():
            logger.error(f"Agent config file not found: {CONFIG_PATH}")
            return
            
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
                agents_data = data.get("agents", {})
                for key, val in agents_data.items():
                    self.agents[key] = AgentConfig(val)
            logger.info(f"Loaded {len(self.agents)} agents from config.")
        except Exception as e:
            logger.error(f"Error loading agent config: {e}")

    def get_agent(self, business_type: str) -> AgentConfig:
        if business_type in self.agents:
            return self.agents[business_type]
        if business_type in ("salon", "cosmetology"):
            if "gladkaya" in self.agents:
                return self.agents["gladkaya"]
        try:
            from core.tenant import get_all_tenants, resolve_business_type
            canon = resolve_business_type(business_type=business_type)
            tenants = get_all_tenants()
            if canon in tenants:
                cfg = tenants[canon]
                display_name = cfg.get("display_name") or canon
                return AgentConfig({
                    "name": f"Ассистент ({display_name})",
                    "crm_connector": cfg.get("crm_connector", "local"),
                    "features": cfg.get("features", ["check_slot", "kb"]),
                    "welcome_message": (
                        f"Здравствуйте, {{first_name}}! ✨ Вас приветствует виртуальный ассистент «{display_name}».\n\n"
                        "Помогу подобрать услугу и удобное время для записи. Чем могу помочь?"
                    ),
                    "status_text_new": f"Новая заявка ({display_name})",
                    "validation": [
                        {"field": "client_name", "min_length": 2, "error_msg": "Имя контакта отсутствует или слишком короткое."},
                        {"field": "phone", "min_length": 10, "error_msg": "Номер телефона отсутствует или введен некорректно."},
                        {"field": "service", "min_length": 2, "error_msg": "Услуга или выбранные средства отсутствуют."},
                    ],
                })
        except Exception as e:
            logger.debug(f"[AgentManager] Registry synthesis fallback failed for {business_type}: {e}")
        if "gladkaya" in self.agents:
            return self.agents["gladkaya"]
        if self.agents:
            return next(iter(self.agents.values()))
        return AgentConfig({})

agent_manager = AgentManager()
