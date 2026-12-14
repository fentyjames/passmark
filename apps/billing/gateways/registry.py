"""Gateway registry for PassMark Online, ordered with Monime first for Sierra Leone & West Africa."""
from .flutterwave import FlutterwaveGateway
from .manual import AfrimoneyGateway, BankTransferGateway, OrangeMoneyGateway
from .monime import MonimeGateway
from .paypal import PayPalGateway
from .paystack import PaystackGateway
from .stripe import StripeGateway

GATEWAYS = {
    g.key: g
    for g in (
        MonimeGateway(),
        PaystackGateway(),
        FlutterwaveGateway(),
        StripeGateway(),
        PayPalGateway(),
        OrangeMoneyGateway(),
        AfrimoneyGateway(),
        BankTransferGateway(),
    )
}


def get(key: str):
    if key not in GATEWAYS:
        from .base import GatewayError
        raise GatewayError('unknown_gateway', f'Unknown payment gateway: {key}')
    return GATEWAYS[key]
