"""init_schema

Revision ID: f37d5ee1965b
Revises: 
Create Date: 2026-11-23 22:25:44.077079

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f37d5ee1965b'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Users
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("username", sa.Text(), unique=True, nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("salon_address", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), server_default="master", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )

    # 2. Sessions
    op.create_table(
        "sessions",
        sa.Column("session_id", sa.Text(), primary_key=True),
        sa.Column("messages_json", sa.Text(), nullable=True),
        sa.Column("session_state_json", sa.Text(), nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("updated_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_sessions_updated_at", "sessions", ["updated_at"])
    op.create_index("idx_sessions_tenant", "sessions", ["tenant_id"])

    # 3. Orders
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_type", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("products_json", sa.Text(), nullable=True),
        sa.Column("descr", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("amount", sa.REAL(), server_default="0.0", nullable=True),
        sa.Column("source", sa.Text(), server_default="ai_assistant", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_orders_phone", "orders", ["phone"])
    op.create_index("idx_orders_status", "orders", ["status"])
    op.create_index("idx_orders_tenant", "orders", ["tenant_id"])

    # 4. Clients
    op.create_table(
        "clients",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("phone", sa.Text(), unique=True, nullable=True),
        sa.Column("balance", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), server_default="direct", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_clients_phone", "clients", ["phone"])
    op.create_index("idx_clients_tenant", "clients", ["tenant_id"])

    # 5. Bookings
    op.create_table(
        "bookings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.Integer(), nullable=True),
        sa.Column("client_name", sa.Text(), nullable=True),
        sa.Column("client_phone", sa.Text(), nullable=True),
        sa.Column("service_name", sa.Text(), nullable=True),
        sa.Column("booking_date", sa.Text(), nullable=True),
        sa.Column("booking_time", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="new", nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("amount", sa.REAL(), server_default="0.0", nullable=True),
        sa.Column("source", sa.Text(), server_default="ai_assistant", nullable=True),
        sa.Column("reminder_sent_24h", sa.Integer(), server_default="0", nullable=True),
        sa.Column("reminder_sent_2h", sa.Integer(), server_default="0", nullable=True),
        sa.Column("reminder_sent_noshow", sa.Integer(), server_default="0", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_bookings_phone", "bookings", ["client_phone"])
    op.create_index("idx_bookings_date", "bookings", ["booking_date"])
    op.create_index("idx_bookings_status", "bookings", ["status"])
    op.create_index("idx_bookings_tenant", "bookings", ["tenant_id"])

    # 6. Cosmetic Purchases
    op.create_table(
        "cosmetic_purchases",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("client_id", sa.Integer(), nullable=True),
        sa.Column("client_name", sa.Text(), nullable=True),
        sa.Column("client_phone", sa.Text(), nullable=True),
        sa.Column("product_name", sa.Text(), nullable=True),
        sa.Column("product_type", sa.Text(), server_default="cream", nullable=True),
        sa.Column("purchase_date", sa.Text(), nullable=True),
        sa.Column("lifecycle_days", sa.Integer(), server_default="45", nullable=True),
        sa.Column("reminder_date", sa.Text(), nullable=True),
        sa.Column("reminder_sent", sa.Integer(), server_default="0", nullable=True),
        sa.Column("reminder_sent_at", sa.TIMESTAMP(), nullable=True),
        sa.Column("status", sa.Text(), server_default="active", nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_cosmetics_phone", "cosmetic_purchases", ["client_phone"])
    op.create_index("idx_cosmetics_reminder", "cosmetic_purchases", ["reminder_date"])
    op.create_index("idx_cosmetics_status", "cosmetic_purchases", ["status"])
    op.create_index("idx_cosmetics_tenant", "cosmetic_purchases", ["tenant_id"])

    # 7. Dialog Logs
    op.create_table(
        "dialog_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("client_phone", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("channel", sa.Text(), server_default="unknown", nullable=True),
        sa.Column("business_type", sa.Text(), server_default="general", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_dialog_logs_session", "dialog_logs", ["session_id"])
    op.create_index("idx_dialog_logs_phone", "dialog_logs", ["client_phone"])
    op.create_index("idx_dialog_logs_created_at", "dialog_logs", ["created_at"])

    # 8. Journey Events
    op.create_table(
        "journey_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("previous_stage", sa.Text(), nullable=True),
        sa.Column("business_type", sa.Text(), server_default="gladkaya", nullable=True),
        sa.Column("client_phone", sa.Text(), nullable=True),
        sa.Column("turn_count", sa.Integer(), server_default="1", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_journey_events_session", "journey_events", ["session_id"])
    op.create_index("idx_journey_events_stage", "journey_events", ["stage"])
    op.create_index("idx_journey_events_created_at", "journey_events", ["created_at"])

    # 9. Call Bridge Events
    op.create_table(
        "call_bridge_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("caller_phone", sa.Text(), nullable=False),
        sa.Column("raw_phone", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), server_default="generic", nullable=True),
        sa.Column("call_type", sa.Text(), server_default="missed", nullable=True),
        sa.Column("status", sa.Text(), server_default="pending", nullable=True),
        sa.Column("channel_used", sa.Text(), nullable=True),
        sa.Column("message_sent", sa.Text(), nullable=True),
        sa.Column("business_type", sa.Text(), server_default="gladkaya", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_call_bridge_phone", "call_bridge_events", ["caller_phone"])
    op.create_index("idx_call_bridge_created", "call_bridge_events", ["created_at"])

    # 10. Call Bridge Settings
    op.create_table(
        "call_bridge_settings",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_type", sa.Text(), unique=True, nullable=False),
        sa.Column("enabled", sa.Integer(), server_default="1", nullable=True),
        sa.Column("preferred_channel", sa.Text(), server_default="whatsapp_first", nullable=True),
        sa.Column("sms_provider", sa.Text(), server_default="mock", nullable=True),
        sa.Column("sms_api_key", sa.Text(), server_default="", nullable=True),
        sa.Column("message_template", sa.Text(), server_default="", nullable=True),
        sa.Column("telegram_bot_username", sa.Text(), server_default="", nullable=True),
        sa.Column("whatsapp_phone", sa.Text(), server_default="", nullable=True),
        sa.Column("rate_limit_minutes", sa.Integer(), server_default="15", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("updated_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )

    # 11. Dialog Feedback
    op.create_table(
        "dialog_feedback",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("session_id", sa.Text(), nullable=True),
        sa.Column("message_id", sa.Text(), nullable=True),
        sa.Column("user_query", sa.Text(), nullable=True),
        sa.Column("dialog_context", sa.Text(), nullable=True),
        sa.Column("bot_response", sa.Text(), nullable=True),
        sa.Column("feedback_type", sa.Text(), server_default="positive", nullable=True),
        sa.Column("score", sa.REAL(), server_default="1.0", nullable=True),
        sa.Column("correction_text", sa.Text(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("operator_id", sa.Text(), nullable=True),
        sa.Column("business_type", sa.Text(), server_default="gladkaya", nullable=True),
        sa.Column("channel", sa.Text(), server_default="web", nullable=True),
        sa.Column("is_promoted_to_few_shot", sa.Integer(), server_default="0", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_dialog_feedback_session", "dialog_feedback", ["session_id"])
    op.create_index("idx_dialog_feedback_type", "dialog_feedback", ["feedback_type"])
    op.create_index("idx_dialog_feedback_created", "dialog_feedback", ["created_at"])

    # 12. Few-Shot Examples
    op.create_table(
        "few_shot_examples",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_type", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), server_default="general", nullable=True),
        sa.Column("user_query", sa.Text(), nullable=False),
        sa.Column("ideal_response", sa.Text(), nullable=False),
        sa.Column("tool_calls_json", sa.Text(), server_default="[]", nullable=True),
        sa.Column("quality_score", sa.REAL(), server_default="1.0", nullable=True),
        sa.Column("is_verified", sa.Integer(), server_default="1", nullable=True),
        sa.Column("source", sa.Text(), server_default="manual", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_few_shot_biz", "few_shot_examples", ["business_type"])
    op.create_index("idx_few_shot_category", "few_shot_examples", ["category"])
    op.create_index("idx_few_shot_verified", "few_shot_examples", ["is_verified"])

    # 13. Services Catalog
    op.create_table(
        "services",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_type", sa.Text(), server_default="gladkaya", nullable=True),
        sa.Column("category", sa.Text(), server_default="", nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("price", sa.REAL(), nullable=False),
        sa.Column("price_max", sa.REAL(), nullable=True),
        sa.Column("duration_min", sa.Integer(), server_default="60", nullable=True),
        sa.Column("description", sa.Text(), server_default="", nullable=True),
        sa.Column("indications", sa.Text(), server_default="", nullable=True),
        sa.Column("contraindications", sa.Text(), server_default="", nullable=True),
        sa.Column("is_active", sa.Integer(), server_default="1", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_services_biz", "services", ["business_type"])
    op.create_index("idx_services_category", "services", ["category"])
    op.create_index("idx_services_active", "services", ["is_active"])

    # 14. Cosmetics Catalog
    op.create_table(
        "cosmetics_catalog",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_type", sa.Text(), server_default="gladkaya", nullable=True),
        sa.Column("brand", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("product_type", sa.Text(), server_default="cream", nullable=True),
        sa.Column("volume", sa.Text(), server_default="", nullable=True),
        sa.Column("price", sa.REAL(), nullable=False),
        sa.Column("skin_types", sa.Text(), server_default="", nullable=True),
        sa.Column("active_ingredients", sa.Text(), server_default="", nullable=True),
        sa.Column("description", sa.Text(), server_default="", nullable=True),
        sa.Column("usage_protocol", sa.Text(), server_default="", nullable=True),
        sa.Column("lifecycle_days", sa.Integer(), server_default="45", nullable=True),
        sa.Column("image_url", sa.Text(), server_default="", nullable=True),
        sa.Column("in_stock", sa.Integer(), server_default="1", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_cosmetics_catalog_biz", "cosmetics_catalog", ["business_type"])
    op.create_index("idx_cosmetics_catalog_brand", "cosmetics_catalog", ["brand"])
    op.create_index("idx_cosmetics_catalog_type", "cosmetics_catalog", ["product_type"])

    # 15. RSI Iterations
    op.create_table(
        "rsi_iterations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_type", sa.Text(), nullable=False),
        sa.Column("iteration_number", sa.Integer(), server_default="1", nullable=True),
        sa.Column("status", sa.Text(), server_default="pending", nullable=True),
        sa.Column("baseline_score", sa.REAL(), server_default="0.0", nullable=True),
        sa.Column("candidate_score", sa.REAL(), server_default="0.0", nullable=True),
        sa.Column("regressions_count", sa.Integer(), server_default="0", nullable=True),
        sa.Column("hypothesis", sa.Text(), server_default="", nullable=True),
        sa.Column("mutation_summary", sa.Text(), server_default="", nullable=True),
        sa.Column("prompt_diff", sa.Text(), server_default="", nullable=True),
        sa.Column("previous_prompt_path", sa.Text(), server_default="", nullable=True),
        sa.Column("active_prompt_path", sa.Text(), server_default="", nullable=True),
        sa.Column("eval_results_json", sa.Text(), server_default="{}", nullable=True),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )
    op.create_index("idx_rsi_biz", "rsi_iterations", ["business_type"])
    op.create_index("idx_rsi_status", "rsi_iterations", ["status"])

    # 16. System Settings
    op.create_table(
        "system_settings",
        sa.Column("setting_key", sa.Text(), primary_key=True),
        sa.Column("setting_value", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.TIMESTAMP(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("system_settings")
    op.drop_table("rsi_iterations")
    op.drop_table("cosmetics_catalog")
    op.drop_table("services")
    op.drop_table("few_shot_examples")
    op.drop_table("dialog_feedback")
    op.drop_table("call_bridge_settings")
    op.drop_table("call_bridge_events")
    op.drop_table("journey_events")
    op.drop_table("dialog_logs")
    op.drop_table("cosmetic_purchases")
    op.drop_table("bookings")
    op.drop_table("clients")
    op.drop_table("orders")
    op.drop_table("sessions")
    op.drop_table("users")
