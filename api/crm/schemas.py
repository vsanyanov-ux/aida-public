# -*- coding: utf-8 -*-
"""Pydantic-схемы запросов для CRM API."""

from typing import Optional
from pydantic import BaseModel


class BookingCreateRequest(BaseModel):
    client_name: str
    client_phone: str
    service_name: str
    booking_date: str
    booking_time: str
    notes: str = ""
    status: str = "new"
    amount: float = 0.0
    source: str = "manual"
    business_type: Optional[str] = None


class BookingStatusRequest(BaseModel):
    status: str
    amount: Optional[float] = None
    business_type: Optional[str] = None


class BookingAmountUpdateRequest(BaseModel):
    amount: float
    business_type: Optional[str] = None


class BookingUpdateRequest(BaseModel):
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    service_name: Optional[str] = None
    booking_date: Optional[str] = None
    booking_time: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None
    amount: Optional[float] = None
    source: Optional[str] = None
    business_type: Optional[str] = None


class ClientCreateRequest(BaseModel):
    name: str
    phone: str
    balance: str = "0.00"
    source: str = "direct"
    skin_profile: Optional[str] = ""
    home_care: Optional[str] = ""
    birth_date: Optional[str] = ""
    notes: Optional[str] = ""
    photos_json: Optional[str] = "[]"
    business_type: Optional[str] = None


class ClientUpdateRequest(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    balance: Optional[str] = None
    source: Optional[str] = None
    skin_profile: Optional[str] = None
    home_care: Optional[str] = None
    birth_date: Optional[str] = None
    notes: Optional[str] = None
    photos_json: Optional[str] = None
    business_type: Optional[str] = None


class ServiceCreateRequest(BaseModel):
    name: str
    price: float
    price_max: Optional[float] = None
    category: str = "Услуги"
    duration_min: int = 60
    description: str = ""
    indications: str = ""
    contraindications: str = ""
    is_active: int = 1
    business_type: Optional[str] = None


class ServiceUpdateRequest(BaseModel):
    name: Optional[str] = None
    price: Optional[float] = None
    price_max: Optional[float] = None
    category: Optional[str] = None
    duration_min: Optional[int] = None
    description: Optional[str] = None
    indications: Optional[str] = None
    contraindications: Optional[str] = None
    is_active: Optional[int] = None
    business_type: Optional[str] = None


class CosmeticItemCreateRequest(BaseModel):
    brand: str
    name: str
    price: float
    product_type: str = "cream"
    volume: str = ""
    skin_types: str = ""
    active_ingredients: str = ""
    description: str = ""
    usage_protocol: str = ""
    lifecycle_days: int = 45
    image_url: Optional[str] = ""
    in_stock: int = 1
    business_type: Optional[str] = None


class CosmeticItemUpdateRequest(BaseModel):
    brand: Optional[str] = None
    name: Optional[str] = None
    price: Optional[float] = None
    product_type: Optional[str] = None
    volume: Optional[str] = None
    skin_types: Optional[str] = None
    active_ingredients: Optional[str] = None
    description: Optional[str] = None
    usage_protocol: Optional[str] = None
    lifecycle_days: Optional[int] = None
    image_url: Optional[str] = None
    in_stock: Optional[int] = None
    business_type: Optional[str] = None


class CosmeticSaleRequest(BaseModel):
    client_id: Optional[int] = None
    client_name: str
    client_phone: str
    product_name: str
    product_type: str = "cream"
    price: float = 0.0
    purchase_date: Optional[str] = None
    lifecycle_days: int = 45
    notes: str = ""
    business_type: Optional[str] = None
