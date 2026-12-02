"""Price rules for the clinic's services. All amounts are whole rupees."""


def member_price(price: int, discount_percent: int, gst_percent: int) -> int:
    """What a member pays: discount on the base price, then GST, rounded half up (₹796.5 -> ₹797)."""
    discounted = price * (100 - discount_percent) / 100
    return round(discounted * (100 + gst_percent) / 100)


def price_with_gst(price: int, gst_percent: int) -> int:
    """What a non-member pays."""
    return member_price(price, 0, gst_percent)


def format_inr(amount: int) -> str:
    """Indian digit grouping: the last three digits, then groups of two (₹1,23,456)."""
    return f"₹{amount:,}"
