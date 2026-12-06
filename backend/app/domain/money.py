from decimal import ROUND_HALF_UP, Decimal


def fen(value: Decimal) -> int:
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
