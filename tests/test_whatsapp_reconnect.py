import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from main import app
from core.security import create_session_token
from services.whatsapp_service import reset_whatsapp_bridge_session

client = TestClient(app)
client.cookies.set("crm_session", create_session_token(user_id=1, username="gladkaya", role="admin", business_type="gladkaya"))

def test_whatsapp_reset_session_route_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"status": "ok"}

    with patch("requests.post", return_value=mock_resp) as mock_post:
        response = client.post("/api/whatsapp/reset-session")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "Сессия сброшена" in data["message"]
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert "/logout" in args[0]


def test_whatsapp_reset_session_route_bridge_down():
    with patch("requests.post", side_effect=Exception("Connection refused")):
        response = client.post("/api/whatsapp/reset-session")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "error"
        assert "недоступен" in data["message"]
