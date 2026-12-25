import csv
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from inbox.checks import Supplier, check, load_suppliers
from inbox.read import Invoice, Line, Reading, differences, money, not_printed, pdf_text, printed_digits
from inbox.store import Store, process, safe

SUPPLIERS = {"oakandash": Supplier("Oak & Ash", "GBP", "4417")}


def invoice(**changes) -> Invoice:
    fields = {
        "kind": "Invoice",
        "supplier": "Oak & Ash",
        "number": "OA-1",
        "date": "2026-10-01",
        "due_date": "2026-10-31",
        "currency": "GBP",
        "subtotal": "90.00",
        "tax_rate": "20",
        "tax": "18.00",
        "total": "108.00",
        "account_ending": "4417",
        "lines": [
            Line(description="Paper", quantity="4", unit_price="25.00", amount="100.00"),
            Line(description="Discount", quantity=None, unit_price=None, amount="-10.00"),
        ],
    }
    return Invoice(**fields | changes)


def codes(inv, earlier=()):
    return [p.code for p in check(inv, SUPPLIERS, list(earlier))]


def test_a_correct_invoice_with_a_discount_passes():
    assert codes(invoice()) == []


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"subtotal": "99.00", "tax": "19.80", "total": "118.80"}, "subtotal"),
        ({"tax": "19.00", "total": "109.00"}, "tax"),
        ({"total": "180.00"}, "total"),
        ({"total": None}, "missing"),
        ({"number": None}, "missing"),
        ({"due_date": "2026-09-01"}, "date"),
        ({"supplier": "Someone Else"}, "supplier"),
        ({"currency": "USD"}, "currency"),
        ({"account_ending": "9999"}, "account"),
        ({"account_ending": None}, "account"),
        ({"kind": "Quotation"}, "kind"),
        ({"lines": []}, "subtotal"),
    ],
)
def test_each_problem_is_named(changes, code):
    assert codes(invoice(**changes)) == [code]


def test_a_wrong_line_is_named():
    line = Line(description="Paper", quantity="3", unit_price="30.00", amount="100.00")
    assert codes(invoice(lines=[line, invoice().lines[1]])) == ["line"]


def test_rounding_by_a_cent_is_not_a_problem():
    line = Line(description="Rope, per metre", quantity="3", unit_price="0.335", amount="1.01")
    assert codes(invoice(lines=[line], subtotal="1.01", tax="0.20", total="1.21")) == []


def test_duplicates_are_caught_by_number_or_by_contents():
    first = ("01.pdf", invoice())
    assert codes(invoice(number="oa 1", total="108.00"), [first]) == ["duplicate"]
    assert codes(invoice(number="OA-1B"), [first]) == ["duplicate"]
    assert codes(invoice(number="OA-2", date="2026-11-01", due_date=None), [first]) == []  # A normal monthly bill.


def test_money_rejects_what_is_not_a_number():
    assert money("1234.50") == Decimal("1234.50")
    assert money("1,234.50") is None and money("NaN") is None and money("") is None


def test_figures_match_in_any_number_format():
    for text in ("1.234,50 €", "1 234,50", "£1,234.50", "4 1,234.50 x"):
        assert "123450" in printed_digits(text)
    assert not_printed(invoice(), "100.00 -10.00 90.00 18.00 108.00") == []
    assert len(not_printed(invoice(), "100.00 -10.00 90.00 18.00 180.00")) == 1


def test_two_readings_of_a_scan_must_agree():
    assert differences(invoice(), invoice()) == []
    assert differences(invoice(), invoice(total="108")) == []
    assert len(differences(invoice(), invoice(total="103.00", account_ending="4477"))) == 2


def test_supplier_text_cannot_run_as_a_formula():
    assert safe('=HYPERLINK("x")').startswith("'") and safe("-10.00") == "-10.00" and safe(None) == ""


class FakeReader:
    """Stands in for the model: total 108.00 is a good invoice, and 02.pdf has a wrong total."""

    def read(self, path):
        wrong = path.stem == "02"
        return Reading(
            invoice(number=path.stem, date=f"2026-10-{path.stem}", due_date=None, total="180.00" if wrong else "108.00")
        )


@pytest.fixture
def folder(tmp_path):
    for name in ("01", "02", "03"):
        page = canvas.Canvas(str(tmp_path / f"{name}.pdf"))
        page.drawString(50, 700, f"Invoice {name}")
        page.save()
    (tmp_path / "suppliers.csv").write_text("name,currency,account_ending\nOak & Ash,GBP,4417\n")
    return tmp_path


def rows(store):
    with (store.folder / "approved.csv").open(encoding="utf-8-sig") as file:
        return [r["file"] for r in csv.DictReader(file)]


def run(folder, store):
    return process(folder.glob("*.pdf"), store, folder / "suppliers.csv", FakeReader())


def test_running_twice_changes_nothing(folder):
    store = Store(folder / "work")
    assert run(folder, store)["review"] == 1 and rows(store) == ["01.pdf", "03.pdf"]
    again = run(folder, store)
    assert again["new"] == 0 and again["already_seen"] == 3 and rows(store) == ["01.pdf", "03.pdf"]


def test_a_person_decides_once(folder, monkeypatch):
    monkeypatch.setenv("INBOX_WORK", str(folder / "work"))
    from inbox import app as web

    web.get_store.cache_clear()
    store = web.get_store()
    run(folder, store)
    client = TestClient(web.app)
    waiting = client.get("/waiting").json()
    assert [d["file"] for d in waiting["documents"]] == ["02.pdf"] and waiting["passed"] == 2
    digest = waiting["documents"][0]["hash"]
    assert client.get(f"/page/{digest}").headers["content-type"] == "image/png"
    assert client.post(f"/decide/{digest}", json={"approve": True}).status_code == 200
    assert client.post(f"/decide/{digest}", json={"approve": False}).status_code == 409
    assert rows(store) == ["01.pdf", "02.pdf", "03.pdf"]
    assert client.get("/page/unknown").status_code == 404


def test_many_files_can_be_read_side_by_side(folder):
    with ThreadPoolExecutor(8) as pool:
        texts = list(pool.map(pdf_text, [folder / "01.pdf", folder / "02.pdf"] * 60))
    assert all("Invoice 0" in text for text in texts)


def test_supplier_list_loads(folder):
    assert load_suppliers(folder / "suppliers.csv") == SUPPLIERS
