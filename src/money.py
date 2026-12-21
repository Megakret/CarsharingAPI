"""Точная конвертация денег между API и БД.

API принимает и отдаёт суммы в копейках (целое число — без потерь из-за float),
а в БД они хранятся как Numeric(10,2) в рублях. Конвертация выполняется только
через Decimal.
"""

from decimal import Decimal

_HUNDRED = Decimal(100)


def kopecks_to_rubles(kopecks: int) -> Decimal:
    """Копейки (целое) -> рубли для записи в Numeric(10,2)."""
    return (Decimal(kopecks) / _HUNDRED).quantize(Decimal("0.01"))


def rubles_to_kopecks(rubles: Decimal) -> int:
    """Рубли из Numeric(10,2) -> целые копейки для ответа API."""
    return int((rubles * _HUNDRED).to_integral_value())
