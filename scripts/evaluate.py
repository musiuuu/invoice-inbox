"""Run the whole inbox on a set of invoices and compare every decision with what was planted.

Usage: python scripts/evaluate.py sample/invoices eval/truth.json [--save eval/results.json]
"""

import argparse
import json
import tempfile
from pathlib import Path

from inbox.checks import plain
from inbox.read import MODEL, Reader, money
from inbox.store import Store, process

PRICE_IN, PRICE_OUT = 0.10, 0.50  # USD per million tokens, Claude Haiku 5.5


def wrong_fields(truth: dict, read: dict | None) -> list[str]:
    if read is None:
        return ["everything"]
    wrong = [f for f in ("subtotal", "tax", "total") if money(truth[f]) != money(read[f])]
    wrong += [f for f in ("supplier", "number") if plain(truth[f]) != plain(read[f])]
    wrong += [f for f in ("date", "due_date", "currency", "account_ending") if truth[f] != read[f]]
    if [money(x) for x in truth["line_amounts"]] != [money(x["amount"]) for x in read["lines"]]:
        wrong.append("line_amounts")
    return wrong


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("truth", type=Path)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    truth = json.loads(args.truth.read_text())
    suppliers, files = args.folder.parent / "suppliers.csv", sorted(args.folder.glob("*.pdf"))
    with tempfile.TemporaryDirectory() as work:
        store = Store(Path(work))
        first = process(files, store, suppliers, Reader())
        sheet = (Path(work) / "approved.csv").read_text()
        second = process(files, store, suppliers, Reader())
        unchanged = sheet == (Path(work) / "approved.csv").read_text()
        read = {d["file"]: d for d in store.all("ready", "review")}
    rows = []
    for t in truth:
        d = read[t["file"]]
        codes = sorted({p["code"] for p in d["problems"]})
        rows.append(
            {
                "file": t["file"],
                "scan": t["scan"],
                "planted": t["planted"],
                "held": d["status"] == "review",
                "right_reason": t["expected"] in codes,
                "problems": [p["text"] for p in d["problems"]],
                "codes": codes,
                "misread": wrong_fields(t["fields"], d["invoice"]),
            }
        )
    bad, good = [r for r in rows if r["planted"]], [r for r in rows if not r["planted"]]
    cost = (first["tokens_in"] * PRICE_IN + first["tokens_out"] * PRICE_OUT) / 1e6
    summary = {
        "model": MODEL,
        "invoices": len(rows),
        "with_a_planted_problem": len(bad),
        "held": sum(r["held"] for r in bad),
        "held_for_the_right_reason": sum(r["held"] and r["right_reason"] for r in bad),
        "missed": [r["file"] for r in bad if not r["held"]],
        "correct_invoices": len(good),
        "passed": sum(not r["held"] for r in good),
        "held_by_mistake": [r["file"] for r in good if r["held"]],
        "fields_checked": len(rows) * 10,
        "fields_misread": sum(len(r["misread"]) for r in rows),
        "second_run_new_rows": second["new"],
        "spreadsheet_unchanged": unchanged,
        "cost_per_invoice_usd": round(cost / len(rows), 5),
    }
    if args.save:
        args.save.write_text(json.dumps({"summary": summary, "invoices": rows}, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1))
    for r in rows:
        if r["misread"] or (r["planted"] and not r["right_reason"]) or (r["held"] and not r["planted"]):
            print(
                r["file"],
                "scan" if r["scan"] else "",
                r["planted"],
                r["codes"],
                "misread:",
                r["misread"],
                r["problems"],
            )


if __name__ == "__main__":
    main()
