from .clients import ClientsRepository
from .bookings import BookingsRepository
from .orders import OrdersRepository
from .cosmetics import CosmeticsRepository
from .services import ServicesRepository
from .sessions import SessionsRepository
from .analytics import AnalyticsRepository
from .telephony import TelephonyRepository
from .users import UsersRepository
from .few_shot import FewShotRepository
from .regulations import RegulationsRepository

__all__ = [
    "ClientsRepository",
    "BookingsRepository",
    "OrdersRepository",
    "CosmeticsRepository",
    "ServicesRepository",
    "SessionsRepository",
    "AnalyticsRepository",
    "TelephonyRepository",
    "UsersRepository",
    "FewShotRepository",
    "RegulationsRepository",
]
