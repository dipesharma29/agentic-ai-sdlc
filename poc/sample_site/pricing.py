"""Price rules for the clinic's services. All amounts are whole rupees."""

from decimal import ROUND_HALF_UP, Decimal


def member_price(price: int, discount_percent: int, gst_percent: int) -> int:
    """What a member pays: discount on the base price, then GST, rounded half up (₹796.5 -> ₹797)."""
    discounted = Decimal(price) * (100 - discount_percent) / 100
    total = discounted * (100 + gst_percent) / 100
    return int(total.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def price_with_gst(price: int, gst_percent: int) -> int:
    """What a non-member pays."""
    return member_price(price, 0, gst_percent)


def format_inr(amount: int) -> str:
    """Indian digit grouping: the last three digits, then groups of two (₹1,23,456)."""
    digits = str(amount)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join(groups + [tail])
