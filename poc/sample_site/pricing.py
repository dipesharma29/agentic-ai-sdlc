"""Price rules for the clinic's services. All amounts are whole rupees."""


import decimal


def member_price(price: int, discount_percent: int, gst_percent: int) -> int:
    """What a member pays: discount on the base price, then GST, rounded half up (₹796.5 -> ₹797)."""
    p = decimal.Decimal(str(price))
    d = decimal.Decimal(str(discount_percent))
    g = decimal.Decimal(str(gst_percent))
    discounted = p * (decimal.Decimal('100') - d) / decimal.Decimal('100')
    total = discounted * (decimal.Decimal('100') + g) / decimal.Decimal('100')
    return int(total.to_integral_value(rounding=decimal.ROUND_HALF_UP))


def price_with_gst(price: int, gst_percent: int) -> int:
    """What a non-member pays."""
    p = decimal.Decimal(str(price))
    g = decimal.Decimal(str(gst_percent))
    total = p * (decimal.Decimal('100') + g) / decimal.Decimal('100')
    return int(total.to_integral_value(rounding=decimal.ROUND_HALF_UP))


def format_inr(amount: int) -> str:
    """Indian digit grouping: the last three digits, then groups of two (₹1,23,456)."""
    s = str(amount)
    if len(s) <= 3:
        return f"₹{s}"
    last_three = s[-3:]
    remaining = s[:-3]
    groups = []
    while len(remaining) > 2:
        groups.insert(0, remaining[-2:])
        remaining = remaining[:-2]
    if remaining:
        groups.insert(0, remaining)
    return f"₹{','.join(groups + [last_three])}"
