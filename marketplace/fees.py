"""
marketplace/fees.py
===================
Tiered & capped escrow fee calculator for TradeLink NG Tool & Equipment Marketplace.

Reduces fee leakage on high-value generators, welding machines, and solar rigs:
  • Under ₦100,000        → 5.0%
  • ₦100,000 – ₦500,000   → 3.0%
  • Above ₦500,000        → 2.0% (capped at ₦30,000)

All calculations use Decimal.
"""

from decimal import Decimal
from django.conf import settings

TIER_LOW_LIMIT  = Decimal('100000.00')
TIER_MID_LIMIT  = Decimal('500000.00')
RATE_LOW        = Decimal('5.00')
RATE_MID        = Decimal('3.00')
RATE_HIGH       = Decimal('2.00')
MAX_FEE_CAP_NGN = Decimal('30000.00')


def get_marketplace_fee_pct(price: Decimal) -> Decimal:
    """Return the effective platform fee percentage tier for a given item price."""
    amount = Decimal(str(price))
    if amount < TIER_LOW_LIMIT:
        return RATE_LOW
    if amount <= TIER_MID_LIMIT:
        return RATE_MID
    return RATE_HIGH


def calculate_marketplace_fee(price: Decimal) -> dict:
    """
    Compute transparent fee breakdown for a marketplace transaction.
    Returns:
      {
        'agreed_price': Decimal,
        'fee_pct': Decimal,           # nominal tier rate
        'effective_pct': Decimal,     # actual % after cap
        'platform_fee': Decimal,      # fee kept by TradeLink
        'seller_payout': Decimal,     # net amount transferred to seller
        'capped': bool,
      }
    """
    amount = Decimal(str(price)).quantize(Decimal('0.01'))
    pct = get_marketplace_fee_pct(amount)
    raw_fee = (amount * (pct / Decimal('100'))).quantize(Decimal('0.01'))
    capped = False
    if raw_fee > MAX_FEE_CAP_NGN:
        fee = MAX_FEE_CAP_NGN
        capped = True
    else:
        fee = raw_fee
    seller_payout = (amount - fee).quantize(Decimal('0.01'))
    effective_pct = (
        ((fee / amount) * Decimal('100')).quantize(Decimal('0.01'))
        if amount > 0 else Decimal('0.00')
    )
    return {
        'agreed_price': amount,
        'fee_pct': pct,
        'effective_pct': effective_pct,
        'platform_fee': fee,
        'seller_payout': seller_payout,
        'capped': capped,
    }


def get_inspection_fee_ngn() -> Decimal:
    """Flat fee for optional physical equipment inspection add-on."""
    return Decimal(str(getattr(settings, 'MARKETPLACE_INSPECTION_FEE_NGN', '2500.00')))


def get_default_delivery_fee_ngn() -> Decimal:
    """Default flat fee when a buyer requests managed delivery."""
    return Decimal(str(getattr(settings, 'MARKETPLACE_DELIVERY_FEE_NGN', '3500.00')))
