from pydantic import BaseModel, Field

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = None
    business_type: str = "gladkaya"
    cart: list | None = None # list of {"sku": int, "kol": int, "name": str}

class ResetRequest(BaseModel):
    session_id: str
