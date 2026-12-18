from dataclasses import dataclass
from uuid import uuid4


@dataclass
class PaymentResult:
    status: str
    provider: str
    reference: str


class BasePaymentProvider:
    def charge(self, amount: float) -> PaymentResult:
        raise NotImplementedError


class MockPaymentProvider(BasePaymentProvider):
    def charge(self, amount: float) -> PaymentResult:
        return PaymentResult(status="MOCK_SUCCEEDED", provider="mock", reference=f"mock_{uuid4()}")