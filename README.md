# invoice-inbox

Reads supplier invoices from a folder, checks the sums and the supplier, and writes the good ones to a spreadsheet. **Anything doubtful waits for a person, with the reason in plain words.**

## Results

Scored on 40 invented invoices the program had never seen: 22 correct, and 18 with one planted problem each. Six are crooked scans.

| | |
|---|---|
| Planted problems held for a person | **18 of 18** |
| Held for the right reason | **18 of 18** |
| Correct invoices passed | **22 of 22** |
| Fields read correctly | 398 of 400 |
| Rows added by running it a second time | **0** |
| Model cost | about $0.0006 an invoice |

The two misread fields are on one invoice, where a British supplier had billed in dollars and 08/09/2026 was read the American way round.

**These invoices are tidier than real ones,** and I chose problems I knew the checks look for. So I also turned a fresh set of 40 into poor scans: small, blotchy and crooked.

| On 40 poor scans | |
|---|---|
| Planted problems held | 18 of 18, one of them for a different reason |
| Correct invoices passed | 16 of 22 |
| Passed with a misread invoice number | **2** |
| Fields read correctly | 387 of 400 |

On bad scans it asks for help too often, and a wrong invoice number can slip through. Every amount that was misread was held. Every decision is in [`eval/`](eval).

## What it catches

- Line totals, subtotals, tax or the final total that don't add up
- The same invoice sent twice, even with a new number
- A bank account that differs from your records, which is how payment fraud usually looks
- Suppliers that aren't on your list, and an unexpected currency
- Missing numbers, dates or totals, and quotes sent as invoices

## How it works

1. **Copy.** Claude Haiku 5.5 reads the PDF and copies what is printed. It is told never to correct a sum, and it is never asked whether the invoice is right.
2. **Confirm.** If the PDF has text, every amount must appear in it. If it is a scan, the model reads it twice and both readings must agree.
3. **Check.** Ordinary code applies the rules above. A note inside an invoice can't talk its way past them; one test invoice tries.
4. **Decide.** Clean invoices go to `approved.csv`. The rest wait on a page showing the document beside the reason, with Approve and Reject.

Each file is remembered by its contents, so running it again never adds a row twice.

## Run it

Needs Python 3.11+ and an Anthropic API key.

```bash
pip install -e .
export ANTHROPIC_API_KEY=...
python -m inbox sample/invoices --suppliers sample/suppliers.csv
uvicorn inbox.app:app
```

Open http://localhost:8000 to approve or reject what's waiting.

**Your own invoices:** put the PDFs in a folder and list your suppliers in a CSV with `name`, `currency` and `account_ending`.

**Score it again:** `pip install -e ".[dev]"`, then `python scripts/evaluate.py sample/invoices eval/truth.json`. It takes about a minute and costs about 3 cents. The poor scans come from `python scripts/make_invoices.py work/rough/invoices work/rough/truth.json --seed 5 --rough`.

## Limits

- The approval page has no login. Run it on your own machine or put it behind one.
- It records approvals. It doesn't pay anyone.
- It compares the last four digits of a bank account, not the whole number.
- It checks one tax rate per invoice. Invoices with several rates will be held.
- It has only been scored on invented invoices. Try 20 of your own before relying on it.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

They need no API key.

Every company, invoice and account number here is invented. MIT licence.

Built with [Claude Code](https://claude.com/claude-code).
