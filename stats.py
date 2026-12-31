"""Read-only statistics and Telegram pagination; no Hikka dependencies."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import asyncio

NANO = 1_000_000_000


class IncompleteHistory(RuntimeError):
    """Telegram did not return the complete list."""


def to_nanos(amount):
    if isinstance(amount, int):
        return amount * NANO
    if amount is None or not hasattr(amount, "amount"):
        raise ValueError("Missing StarsAmount")
    return int(amount.amount) * NANO + int(getattr(amount, "nanos", 0) or 0)


def fmt_stars(nanos):
    return format(Decimal(nanos) / NANO, "f").rstrip("0").rstrip(".") if nanos % NANO else str(nanos // NANO)


async def pages(request, field, *, delay=0.2, max_pages=10000):
    """Follow next_offset even when Telegram returns a short page."""
    offset = ""
    seen = {offset}
    for _ in range(max_pages):
        result = await request(offset)
        yield result, list(getattr(result, field, None) or [])
        offset = getattr(result, "next_offset", None)
        if not offset:
            return
        if offset in seen:
            raise IncompleteHistory("Repeated pagination offset")
        seen.add(offset)
        if delay:
            await asyncio.sleep(delay)
    raise IncompleteHistory("Pagination safety limit reached")


@dataclass
class Stars:
    transactions: int = 0
    sent: int = 0
    received: int = 0
    excluded: int = 0
    balance: int | None = None


async def collect_stars(request, *, delay=0.2):
    result = Stars()
    async for page, transactions in pages(request, "history", delay=delay):
        if result.balance is None:
            result.balance = to_nanos(page.balance)
        for tx in transactions:
            result.transactions += 1
            if getattr(tx, "pending", False) or getattr(tx, "failed", False):
                result.excluded += 1
                continue
            value = to_nanos(tx.amount)
            result.sent += max(-value, 0)
            result.received += max(value, 0)
    return result


@dataclass
class Gifts:
    regular: int = 0
    limited: int = 0
    unique: int = 0
    hidden: int = 0
    visible: int = 0
    max_regular: int = 0
    max_limited: int = 0
    total_stars: int = 0

    @property
    def total(self):
        return self.regular + self.limited + self.unique


def gift_counts(items):
    result = Gifts()
    unique_slugs = []
    for saved in items:
        gift = saved.gift
        if getattr(saved, "unsaved", False):
            result.hidden += 1
        else:
            result.visible += 1
        # Collectible gifts are a separate category; never count twice.
        if type(gift).__name__ == "StarGiftUnique" or getattr(gift, "slug", None):
            result.unique += 1
            unique_slugs.append(getattr(gift, "slug", None))
            continue
        price = int(getattr(gift, "stars", 0) or 0)
        result.total_stars += price
        if getattr(gift, "limited", False):
            result.limited += 1
            result.max_limited = max(result.max_limited, price)
        else:
            result.regular += 1
            result.max_regular = max(result.max_regular, price)
    return result, unique_slugs


async def collect_gifts(request, *, delay=0.2):
    items = []
    async for _, chunk in pages(request, "gifts", delay=delay):
        items.extend(chunk)
    return gift_counts(items)


# Explicit decimal units for common currencies. Unknown units are not guessed.
CURRENCY_DECIMALS = {"RUB": 2, "USD": 2, "EUR": 2, "GBP": 2, "UAH": 2,
                     "KZT": 2, "TRY": 2, "CNY": 2, "JPY": 0, "KRW": 0,
                     "KWD": 3, "BHD": 3, "TON": 9, "XTR": 0}


async def nft_value(slugs, request):
    if not slugs:
        return "нету NFT"
    totals = defaultdict(int)
    missing = 0
    for slug in slugs:
        try:
            if not slug:
                raise ValueError("No slug")
            value = await request(slug)
            currency = str(value.currency).upper()
            if currency not in CURRENCY_DECIMALS or value.value is None or value.value <= 0:
                raise ValueError("Unknown valuation")
            totals[currency] += int(value.value)
        except Exception:
            missing += 1
    if not totals:
        return f"нет данных ({missing} NFT)"
    values = []
    for currency, total in sorted(totals.items()):
        amount = Decimal(total).scaleb(-CURRENCY_DECIMALS[currency])
        values.append(f"{amount.normalize():f} {currency}")
    result = ", ".join(values)
    if missing:
        result += f" (оценка {len(slugs)-missing}/{len(slugs)} NFT)"
    return result


def render_stars(s):
    balance = fmt_stars(s.balance) if s.balance is not None else "н/д"
    text = (
        f"💰 Количество транзакций: {s.transactions}\n"
        f"├ Звезд отправлено: {fmt_stars(s.sent)}\n"
        f"└ Звезд получено: {fmt_stars(s.received)}\n"
        f"Баланс сейчас: {balance}"
    )
    if s.excluded:
        text += f"\n⏳ Незавершённые/неудачные: {s.excluded} (не входят в суммы)"
    return text


def render_gifts(name, g, value):
    regular = f"{g.max_regular} ⭐️" if g.regular else "нету"
    limited = f"{g.max_limited} ⭐️" if g.limited else "нету"
    return (
        f"🎁 Статистика подарков {name}:\n"
        f"• ℹ️ Всего подарков: {g.total}\n"
        f"• 🖌 Обычных подарков: {g.regular}\n"
        f"• 🖌 Лимитированных: {g.limited}\n"
        f"• 🏷 Самый дорогой обычный: {regular}\n"
        f"• 🏷 Самый дорогой лимитированный: {limited}\n"
        f"• ✨ NFT подарков: {g.unique}\n"
        f"• 👁 Скрытых: {g.hidden}\n"
        f"• 👁 Открытых: {g.visible}\n"
        f"• 👥 Общая стоимость подарков за звезды: {g.total_stars} ⭐️\n"
        f"• 💎 Общая стоимость NFT: {value}"
    )
