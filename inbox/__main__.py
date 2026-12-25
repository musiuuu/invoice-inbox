"""python -m inbox sample/invoices --suppliers sample/suppliers.csv"""

import argparse
from pathlib import Path

from .read import Reader
from .store import Store, process

parser = argparse.ArgumentParser(description="Read new invoices, check them, and hold the doubtful ones.")
parser.add_argument("folder", type=Path)
parser.add_argument("--suppliers", type=Path, required=True)
parser.add_argument("--work", type=Path, default=Path("work"), help="where the database and spreadsheet go")
args = parser.parse_args()
store = Store(args.work)
done = process(args.folder.glob("*.pdf"), store, args.suppliers, Reader())
print(
    f"{done['new']} new: {done['ready']} passed every check, {done['review']} waiting for a person. "
    f"{done['already_seen']} already seen.\nSpreadsheet: {args.work / 'approved.csv'}"
)
