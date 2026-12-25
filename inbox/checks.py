"""Every rule that decides whether an invoice can go through without a person. Plain code, no model."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .read import Invoice, money

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Problem:
    code: str
    text: str


@dataclass(frozen=True)
class Supplier:
    name: str
    currency: str
    account_ending: str


def plain(name: str | None) -> str:
    """A name or number without case, spaces or punctuation, so “INV-0012” matches “inv 0012”."""
    return "".join(c for c in (name or "").casefold().replace("&", "and") if c.isalnum())


def load_suppliers(path: Path) -> dict[str, Supplier]:
    with path.open(newline="", encoding="utf-8") as file:
        return {plain(row["name"]): Supplier(**row) for row in csv.DictReader(file)}


def day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def sums(invoice: Invoice) -> list[Problem]:
    found, slack = [], CENT * max(1, len(invoice.lines))  # Each line may be rounded by up to a cent.
    line_total = Decimal(0)
    for n, line in enumerate(invoice.lines, 1):
        amount, quantity, price = money(line.amount), money(line.quantity), money(line.unit_price)
        if amount is None:
            found.append(Problem("line", f"Line {n} ({line.description}) has no readable amount."))
            continue
        line_total += amount
        if quantity is not None and price is not None and abs(quantity * price - amount) > CENT:
            found.append(
                Problem(
                    "line",
                    f"Line {n} ({line.description}): {quantity} × {price} is "
                    f"{quantity * price:.2f}, but the invoice says {amount:.2f}.",
                )
            )
    subtotal, tax, total, rate = (money(x) for x in (invoice.subtotal, invoice.tax, invoice.total, invoice.tax_rate))
    if not invoice.lines:
        found.append(Problem("subtotal", "No item lines were found, so the sums can't be checked."))
    elif subtotal is not None and abs(line_total - subtotal) > slack:
        found.append(Problem("subtotal", f"The lines add up to {line_total:.2f}, but the subtotal is {subtotal:.2f}."))
    base = line_total if subtotal is None else subtotal
    if rate is not None and tax is not None and abs(base * rate / 100 - tax) > slack:
        found.append(Problem("tax", f"{rate}% of {base:.2f} is {base * rate / 100:.2f}, but the tax is {tax:.2f}."))
    if total is None:
        found.append(Problem("missing", "No total is printed."))
    elif abs(base + (tax or 0) - total) > CENT:
        found.append(Problem("total", f"The amounts add up to {base + (tax or 0):.2f}, but the total is {total:.2f}."))
    return found


def check(invoice: Invoice, suppliers: dict[str, Supplier], earlier: list[tuple[str, Invoice]]) -> list[Problem]:
    """All problems with one invoice. earlier holds (file name, invoice) for everything already received."""
    if plain(invoice.kind) not in {"invoice", "taxinvoice"}:
        return [Problem("kind", f"This is a {invoice.kind.lower()}, not an invoice.")]
    found = sums(invoice)
    for label, value in (("invoice number", invoice.number), ("date", invoice.date), ("supplier", invoice.supplier)):
        if not value:
            found.append(Problem("missing", f"No {label} is printed."))
    issued, due = day(invoice.date), day(invoice.due_date)
    if issued and due and due < issued:
        found.append(Problem("date", f"It is due on {due}, before it was issued on {issued}."))

    supplier = suppliers.get(plain(invoice.supplier))
    if invoice.supplier and not supplier:
        found.append(Problem("supplier", f"{invoice.supplier} isn't on your supplier list."))
    if supplier:
        if invoice.currency != supplier.currency:
            found.append(
                Problem(
                    "currency",
                    f"It is in {invoice.currency or 'an unstated currency'}. "
                    f"{supplier.name} normally bills in {supplier.currency}.",
                )
            )
        if invoice.account_ending != supplier.account_ending:
            found.append(
                Problem(
                    "account",
                    f"It asks for payment to an account ending "
                    f"{invoice.account_ending or '(none printed)'}. Your records say "
                    f"{supplier.account_ending}. Call the supplier on a number you already "
                    "have before paying.",
                )
            )
    for name, other in earlier:
        if plain(other.supplier) != plain(invoice.supplier) or plain(other.kind) != plain(invoice.kind):
            continue
        if invoice.number and plain(other.number) == plain(invoice.number):
            found.append(Problem("duplicate", f"Invoice {invoice.number} already arrived as {name}."))
        elif (
            invoice.total
            and money(other.total) == money(invoice.total)
            and (
                [plain(x.description) for x in other.lines] == [plain(x.description) for x in invoice.lines]
                and other.date == invoice.date
            )
        ):
            found.append(
                Problem(
                    "duplicate",
                    f"Same supplier, date, items and total as {name}, which is numbered "
                    f"{other.number}. It may be the same bill sent twice.",
                )
            )
    return found
