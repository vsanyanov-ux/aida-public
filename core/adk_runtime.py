"""
ADK Agent Runtime & Cognition Loop for CRM AI Administrator
===========================================================
Implements the core ADK execution engine:
 - Controlled Cognition Loop (Plan -> Action/Tool -> Feedback -> Response)
 - Native Function/Tool Dispatching with ADK Callbacks
 - State & Session Isolation
 - Telemetry & Event Audit
 - Full backward compatibility with legacy prompt triggers
"""

import logging
import json
import re
import time
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

from core.tools import execute_tool_call, get_agent_tool_declarations, TOOLS_REGISTRY
from core.adk_callbacks import before_tool_callback, after_tool_callback
from database import store
import llm

logger = logging.getLogger("ai_admin.adk_runtime")


@dataclass
class ADKAgentResult:
    reply_text: str = ""
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    order_created: bool = False
    order_data: Dict[str, Any] = field(default_factory=dict)
    is_handover: bool = False
    status: str = "ok"  # "ok", "handover", "paused", "error"


class ADKAgentRunner:
    """
    Standard ADK Agent Runner orchestrating the reasoning and action loops.
    """
    def __init__(self, business_type: str = "gladkaya", model_name: str = "gemini-3.7-flash"):
        self.business_type = business_type
        self.model_name = model_name

    def run_turn(
        self,
        session_id: str,
        user_message: str,
        history: List[Dict[str, str]],
        additional_context: Optional[str] = None,
        trace_id: Optional[str] = None
    ) -> ADKAgentResult:
        """
        Executes one turn of the agent cognition loop.
        """
        start_time = time.time()
        logger.info(f"[ADK Runner] ({self.business_type}) Starting turn for session: {session_id}")

        # 1. Prepare system instructions & dynamic state
        tool_declarations = get_agent_tool_declarations(self.business_type)

        # 2. Invoke LLM backend
        api_key = getattr(llm, "YANDEX_API_KEY", "")
        folder_id = getattr(llm, "YANDEX_FOLDER_ID", "")
        
        raw_reply = llm.call_yandex_gpt(
            api_key=api_key,
            folder_id=folder_id,
            history=history,
            business_type=self.business_type,
            session_id=session_id,
            trace_id=trace_id,
            additional_context=additional_context
        )

        result = ADKAgentResult(reply_text=raw_reply)

        # 3. Check for Handover ([TRANSFER_TO_HUMAN])
        if "[TRANSFER_TO_HUMAN]" in raw_reply:
            result.is_handover = True
            result.status = "handover"
            tool_res = execute_tool_call("request_human_handover", {"reason": "Запрос оператора из диалога"}, session_id=session_id, business_type=self.business_type)
            result.tool_calls.append({"tool": "request_human_handover", "result": tool_res})

        # 4. Check for Order / Booking actions
        order_data = llm.extract_order_json(raw_reply)
        if order_data:
            logger.info(f"[ADK Runner] Extracted tool payload: {order_data}")
            result.order_data = order_data
            
            # Determine appropriate ADK Tool
            tool_name = "create_cosmetic_order" if self.business_type in ("gladkaya", "salon", "cosmetology") and "items" in order_data else "book_cabinet_appointment"
            
            # Execute tool through ADK Pipeline (with before/after callbacks)
            tool_res = execute_tool_call(tool_name, order_data, session_id=session_id, business_type=self.business_type)
            result.tool_calls.append({"tool": tool_name, "args": order_data, "result": tool_res})

            if tool_res.get("status") == "success" or tool_res.get("result") == "success":
                result.order_created = True

        # 5. Check for Cancellation actions
        cancel_data = llm.extract_cancel_json(raw_reply)
        if cancel_data:
            logger.info(f"[ADK Runner] Extracted cancel payload: {cancel_data}")
            tool_res = execute_tool_call("cancel_appointment", cancel_data, session_id=session_id, business_type=self.business_type)
            result.tool_calls.append({"tool": "cancel_appointment", "args": cancel_data, "result": tool_res})

        # 6. Clean output text for user consumption
        result.reply_text = llm.clean_response_text(raw_reply)

        # 6.5. 152-ФЗ: Гарантированная правовая сноска на согласие на обработку персональных данных
        if result.order_created:
            from core.tenant import resolve_business_type
            biz_slug = resolve_business_type(business_type=self.business_type)
            legal_url = f"https://aidaplatform.ru/legal/{biz_slug}" if biz_slug and biz_slug != "gladkaya" else "https://aidaplatform.ru/legal"
            rep_low = result.reply_text.lower()
            if not any(kw in rep_low for kw in ("согласие на обработку", "обработку персональных данных", "персональных данных", "152-фз")):
                if "условия записи:" in rep_low:
                    result.reply_text = re.sub(
                        r"📄?\s*Условия записи:\s*https?://\S+",
                        f"📄 Записываясь, вы даёте согласие на обработку персональных данных: {legal_url}",
                        result.reply_text,
                        flags=re.IGNORECASE
                    )
                else:
                    is_cosm = self.business_type in ("gladkaya", "salon", "cosmetology") and "items" in (result.order_data or {})
                    consent_action = "Оформляя заказ" if is_cosm else "Записываясь"
                    result.reply_text += f"\n\n📄 {consent_action}, вы даёте согласие на обработку персональных данных: {legal_url}"

        # 7. Apply ADK Runtime Reflexion (In-Flight Critic & Self-Refine)
        try:
            from core.adk_reflexion import apply_runtime_reflexion
            result.reply_text = apply_runtime_reflexion(
                draft_response=result.reply_text,
                user_query=user_message,
                history=history,
                business_type=self.business_type
            )
        except Exception as ref_err:
            logger.warning(f"[ADK Runner] Runtime Reflexion error: {ref_err}")

        logger.info(f"[ADK Runner] Turn finished in {time.time() - start_time:.2f}s with status={result.status}, order_created={result.order_created}")
        return result
