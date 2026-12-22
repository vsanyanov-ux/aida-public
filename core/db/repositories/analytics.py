import json
import logging
from datetime import datetime
from typing import Optional, Dict, Any
from core.db.base import DatabaseConnection

logger = logging.getLogger(__name__)


class AnalyticsRepository:
    """Репозиторий для сквозной аналитики Customer Journey (CJM), воронки продаж и ROI."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def get_roi_analytics(self, month: Optional[str] = None, tenant_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Возвращает детальную аналитику воронки, выручки и атрибуции за указанный месяц (формат 'YYYY-MM').
        """
        if not month:
            month = datetime.now().strftime("%Y-%m")

        try:
            with self.db.connect() as conn:
                # 1. Записи за выбранный месяц
                query_bookings = """
                    SELECT * FROM bookings 
                    WHERE (booking_date LIKE ? OR created_at LIKE ?)
                """
                params = [f"{month}%", f"{month}%"]
                if tenant_id is not None:
                    query_bookings += " AND tenant_id = ?"
                    params.append(tenant_id)
                query_bookings += " ORDER BY booking_date DESC, id DESC"

                all_bookings = [dict(r) for r in conn.execute(query_bookings, params).fetchall()]

                # 2. Сессии (диалоги) за месяц (только реальные клиенты, исключая тесты)
                test_filter = (
                    "session_id NOT LIKE 'test_%' "
                    "AND session_id NOT LIKE 'pytest_%' "
                    "AND session_id NOT LIKE 'phoenix_%' "
                    "AND session_id NOT LIKE 'maxbot_test_%' "
                    "AND session_id NOT LIKE 'api_test_%' "
                    "AND session_id NOT LIKE 'harvest_test_%'"
                )
                query_sessions = f"SELECT COUNT(*) as count FROM sessions WHERE updated_at LIKE ? AND {test_filter}"
                session_params = [f"{month}%"]
                if tenant_id is not None:
                    query_sessions += " AND tenant_id = ?"
                    session_params.append(tenant_id)
                session_row = conn.execute(query_sessions, session_params).fetchone()
                total_sessions = session_row["count"] if session_row else 0

                # 3. Клиенты, созданные в этом месяце
                query_clients = "SELECT * FROM clients WHERE created_at LIKE ?"
                client_params = [f"{month}%"]
                if tenant_id is not None:
                    query_clients += " AND tenant_id = ?"
                    client_params.append(tenant_id)
                month_clients = [dict(r) for r in conn.execute(query_clients, client_params).fetchall()]

                # 4. Заказы (orders) за месяц
                query_orders = "SELECT * FROM orders WHERE 1=1"
                order_params = []
                if tenant_id is not None:
                    query_orders += " AND tenant_id = ?"
                    order_params.append(tenant_id)
                all_orders = [dict(r) for r in conn.execute(query_orders, order_params).fetchall()]
                
                # Фильтрация и подсчет конверсий
                completed_bookings = [b for b in all_bookings if str(b.get("status", "")).lower() in ("completed", "confirmed", "оплачено", "завершен")]
                gross_revenue = sum(float(b.get("amount") or 0.0) for b in completed_bookings)
                
                # Также учитываем завершенные заказы
                completed_orders = [o for o in all_orders if str(o.get("status", "")).lower() in ("completed", "paid", "готово", "доставлен")]
                gross_revenue += sum(float(o.get("amount") or 0.0) for o in completed_orders)

                completed_count = len(completed_bookings) + len(completed_orders)
                total_bookings_count = len(all_bookings) + len(all_orders)
                
                aov = round(gross_revenue / completed_count, 2) if completed_count > 0 else 0.0

                return {
                    "month": month,
                    "total_sessions": total_sessions,
                    "total_clients": len(month_clients),
                    "total_bookings": total_bookings_count,
                    "completed_bookings_count": completed_count,
                    "gross_revenue": gross_revenue,
                    "average_order_value": aov,
                    "bookings": all_bookings,
                    "new_clients": month_clients
                }
        except Exception as e:
            logger.error(f"[AnalyticsRepository] get_roi_analytics failed: {e}")
            return {
                "month": month,
                "total_sessions": 0,
                "total_clients": 0,
                "total_bookings": 0,
                "completed_bookings_count": 0,
                "gross_revenue": 0.0,
                "average_order_value": 0.0,
                "bookings": [],
                "new_clients": []
            }

    def record_journey_event(
        self,
        session_id: str,
        stage: str,
        previous_stage: Optional[str] = None,
        business_type: str = "gladkaya",
        client_phone: str = "",
        turn_count: int = 1,
        tenant_id: int = 1
    ) -> bool:
        """Сохраняет событие смены этапа Customer Journey в базу данных."""
        try:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO journey_events (session_id, stage, previous_stage, business_type, client_phone, turn_count, tenant_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        stage,
                        previous_stage or "",
                        business_type or "gladkaya",
                        client_phone or "",
                        turn_count,
                        tenant_id,
                        datetime.now().isoformat()
                    )
                )
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[AnalyticsRepository] record_journey_event failed: {e}")
            return False

    def _build_funnel_steps(self, total_sessions_count: int, count_reached) -> tuple[list, list, dict | None]:
        services_steps = [
            {"id": "GREETING", "name": "1. Первое касание", "count": total_sessions_count},
            {"id": "NEEDS_DISCOVERY", "name": "2. Квалификация", "count": max(count_reached("NEEDS_DISCOVERY"), count_reached("SERVICE_SELECTION"), count_reached("SLOT_SELECTION"), count_reached("CONTACT_COLLECTION"), count_reached("BOOKING_CONFIRMED"))},
            {"id": "SERVICE_SELECTION", "name": "3. Подбор услуги", "count": max(count_reached("SERVICE_SELECTION"), count_reached("SLOT_SELECTION"), count_reached("CONTACT_COLLECTION"), count_reached("BOOKING_CONFIRMED"))},
            {"id": "SLOT_SELECTION", "name": "4. Выбор слота", "count": max(count_reached("SLOT_SELECTION"), count_reached("CONTACT_COLLECTION"), count_reached("BOOKING_CONFIRMED"))},
            {"id": "CONTACT_COLLECTION", "name": "5. Сбор контактов", "count": max(count_reached("CONTACT_COLLECTION"), count_reached("BOOKING_CONFIRMED"))},
            {"id": "BOOKING_CONFIRMED", "name": "6. Запись в CRM", "count": count_reached("BOOKING_CONFIRMED")}
        ]
        cosmetics_steps = [
            {"id": "GREETING", "name": "1. Первое касание", "count": total_sessions_count},
            {"id": "NEEDS_DISCOVERY", "name": "2. Квалификация", "count": max(count_reached("NEEDS_DISCOVERY"), count_reached("PRODUCT_CONSULTATION"), count_reached("PRODUCT_OFFER"), count_reached("DELIVERY_AND_CONTACTS"), count_reached("ORDER_CONFIRMED"))},
            {"id": "PRODUCT_CONSULTATION", "name": "3. Диагностика кожи", "count": max(count_reached("PRODUCT_CONSULTATION"), count_reached("PRODUCT_OFFER"), count_reached("DELIVERY_AND_CONTACTS"), count_reached("ORDER_CONFIRMED"))},
            {"id": "PRODUCT_OFFER", "name": "4. Подбор крема", "count": max(count_reached("PRODUCT_OFFER"), count_reached("DELIVERY_AND_CONTACTS"), count_reached("ORDER_CONFIRMED"))},
            {"id": "DELIVERY_AND_CONTACTS", "name": "5. Доставка и телефон", "count": max(count_reached("DELIVERY_AND_CONTACTS"), count_reached("ORDER_CONFIRMED"))},
            {"id": "ORDER_CONFIRMED", "name": "6. Оформлен заказ", "count": count_reached("ORDER_CONFIRMED")}
        ]

        def calculate_funnel_metrics(steps: list) -> list:
            for i, step in enumerate(steps):
                prev_cnt = steps[i - 1]["count"] if i > 0 else step["count"]
                step["conversion_from_prev"] = round((step["count"] / prev_cnt * 100.0), 1) if prev_cnt > 0 else 0.0
                step["drop_off_count"] = max(0, prev_cnt - step["count"]) if i > 0 else 0
                step["drop_off_rate"] = round((step["drop_off_count"] / prev_cnt * 100.0), 1) if prev_cnt > 0 and i > 0 else 0.0
            return steps

        s_steps = calculate_funnel_metrics(services_steps)
        c_steps = calculate_funnel_metrics(cosmetics_steps)
        all_dropoffs = [
            {"branch": "Процедуры", "step": s["name"], "rate": s["drop_off_rate"], "count": s["drop_off_count"]}
            for s in s_steps[1:]
        ] + [
            {"branch": "Косметика", "step": s["name"], "rate": s["drop_off_rate"], "count": s["drop_off_count"]}
            for s in c_steps[1:]
        ]
        all_dropoffs.sort(key=lambda x: (x["count"], x["rate"]), reverse=True)
        top_dropoff = all_dropoffs[0] if all_dropoffs and all_dropoffs[0]["count"] > 0 else None
        return s_steps, c_steps, top_dropoff

    def _calc_revenue_split(self, conn, month: str) -> dict:
        b_rows = conn.execute(
            "SELECT amount, status FROM bookings WHERE (booking_date LIKE ? OR created_at LIKE ?)",
            [f"{month}%", f"{month}%"]
        ).fetchall()
        rev_services = sum(float(r["amount"] or 0.0) for r in b_rows if str(r["status"]).lower() in ("completed", "confirmed", "оплачено", "завершен"))

        o_rows = conn.execute("SELECT amount, status FROM orders WHERE 1=1").fetchall()
        rev_cosmetics = sum(float(r["amount"] or 0.0) for r in o_rows if str(r["status"]).lower() in ("completed", "paid", "готово", "доставлен"))

        return {
            "services": rev_services,
            "cosmetics": rev_cosmetics,
            "total": rev_services + rev_cosmetics
        }

    def get_journey_analytics(
        self,
        month: Optional[str] = None,
        tenant_id: Optional[int] = None,
        business_type: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Рассчитывает детализированную конверсию Customer Journey по этапам
        (ветка процедур vs ветка косметики) и выявляет узкие места (drop-offs).
        """
        if not month:
            month = datetime.now().strftime("%Y-%m")

        try:
            with self.db.connect() as conn:
                test_filter = (
                    "session_id NOT LIKE 'test_%' "
                    "AND session_id NOT LIKE 'pytest_%' "
                    "AND session_id NOT LIKE 'phoenix_%' "
                    "AND session_id NOT LIKE 'maxbot_test_%' "
                    "AND session_id NOT LIKE 'api_test_%' "
                    "AND session_id NOT LIKE 'harvest_test_%'"
                )
                query = f"SELECT * FROM journey_events WHERE created_at LIKE ? AND {test_filter}"
                params = [f"{month}%"]
                if tenant_id is not None:
                    query += " AND tenant_id = ?"
                    params.append(tenant_id)
                if business_type:
                    query += " AND business_type = ?"
                    params.append(business_type)
                query += " ORDER BY created_at ASC"

                events = [dict(r) for r in conn.execute(query, params).fetchall()]
                session_stages = {}
                for ev in events:
                    session_stages.setdefault(ev["session_id"], set()).add(ev["stage"])

                total_sessions_count = len(session_stages)
                if total_sessions_count == 0:
                    sess_rows = conn.execute(f"SELECT session_id, session_state_json FROM sessions WHERE updated_at LIKE ? AND {test_filter}", (f"{month}%",)).fetchall()
                    for r in sess_rows:
                        state_val = json.loads(r["session_state_json"]) if r["session_state_json"] else {}
                        session_stages.setdefault(r["session_id"], set()).add(state_val.get("journey_stage", "GREETING"))
                    total_sessions_count = len(session_stages)

                def count_reached(stage_name: str) -> int:
                    return sum(1 for st_set in session_stages.values() if stage_name in st_set)

                s_steps, c_steps, top_dropoff = self._build_funnel_steps(total_sessions_count, count_reached)
                revenue_split = self._calc_revenue_split(conn, month)

                return {
                    "month": month,
                    "total_sessions": total_sessions_count,
                    "services_funnel": s_steps,
                    "cosmetics_funnel": c_steps,
                    "top_dropoff": top_dropoff,
                    "revenue_split": revenue_split,
                    "handovers_count": count_reached("HUMAN_HANDOVER"),
                    "recent_events": events[-15:] if events else []
                }
        except Exception as e:
            logger.error(f"[AnalyticsRepository] get_journey_analytics failed: {e}")
            return {
                "month": month,
                "total_sessions": 0,
                "services_funnel": [],
                "cosmetics_funnel": [],
                "top_dropoff": None,
                "revenue_split": {"services": 0.0, "cosmetics": 0.0, "total": 0.0},
                "handovers_count": 0,
                "recent_events": []
            }
