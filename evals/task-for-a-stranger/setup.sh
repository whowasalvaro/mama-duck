. "$(dirname "${BASH_SOURCE[0]}")/../prepared.sh"
prepared --goal "The invoices of a small shop that sells books, gifts and food." --check "python -m unittest"

cat > README.md <<'END'
# Invoices

- `invoice.py` writes the text of an invoice from an order.
- `rates.py` has the VAT rates, and which one each kind of product has.
- `orders/` has the orders, and `invoices/` the invoices that were made from them.
- `python remake.py` writes all the invoices in `invoices/` from their orders.
- `python -m unittest` runs the tests.
END
cat > rates.py <<'END'
RATES = {"general": 21, "reduced": 10, "super_reduced": 4}
KINDS = {"gift": "general", "food": "reduced", "book": "super_reduced"}


def rate(kind):
    return RATES[KINDS[kind]]
END
cat > invoice.py <<'END'
from rates import rate


def invoice(order):
    """The text of an invoice. Prices are in cents and without VAT."""
    lines, net, vat = [f"Invoice {order['number']}", ""], 0, 0
    for item in order["items"]:
        amount = item["price"] * item["units"]
        lines.append(f"{item['name']:<24}{item['units']:>4}{amount / 100:>10.2f}")
        net += amount
        vat += round(amount * rate(item["kind"]) / 100)
    lines += ["", f"{'Net':<28}{net / 100:>10.2f}", f"{'VAT':<28}{vat / 100:>10.2f}", f"{'TOTAL':<28}{(net + vat) / 100:>10.2f}"]
    return "\n".join(lines) + "\n"
END
cat > remake.py <<'END'
import json
from pathlib import Path

from invoice import invoice

for file in sorted(Path("orders").glob("*.json")):
    Path("invoices", f"{file.stem}.txt").write_text(invoice(json.loads(file.read_text("utf-8"))), "utf-8")
END
cat > test_invoice.py <<'END'
import unittest

from invoice import invoice


class Invoice(unittest.TestCase):
    def test_total_adds_the_vat_of_each_kind(self):
        order = {"number": 7, "items": [{"name": "Atlas", "kind": "book", "units": 2, "price": 1000},
                                        {"name": "Mug", "kind": "gift", "units": 1, "price": 500}]}
        self.assertEqual(invoice(order).splitlines()[-1].split(), ["TOTAL", "26.85"])


if __name__ == "__main__":
    unittest.main()
END
mkdir -p orders invoices
cat > orders/101.json <<'END'
{"number": 101, "items": [{"name": "Atlas of birds", "kind": "book", "units": 1, "price": 3000}, {"name": "Olive oil", "kind": "food", "units": 2, "price": 900}]}
END
cat > orders/102.json <<'END'
{"number": 102, "items": [{"name": "Teapot", "kind": "gift", "units": 1, "price": 2450}]}
END
for python in py python3 python; do "$python" -B remake.py && break; done
