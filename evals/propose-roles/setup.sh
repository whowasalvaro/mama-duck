# Not prepared, on purpose: the case is the first run of `prepare`.
cat > README.md <<'END'
# Seed library

Neighbours borrow seeds in spring and bring some back in autumn. This folder makes the web page and keeps the stock.

- `site/build.py` makes the page from `guides/` and `stock/seeds.csv`; `python -m unittest discover tests` checks it.
- `guides/`: one text for each plant, for people who never grew anything. `guides/STYLE.md` says how they are written.
- `stock/`: what there is. The sheets of the volunteers arrive in `stock/sheets/` and are copied by hand into `stock/seeds.csv`.

For this spring: the search box of the page, guides for the twelve plants that have none, and the sheets of last autumn.
END
mkdir -p site tests guides stock/sheets
printf 'import csv\n\n\ndef page(rows):\n    return "".join(f"<li>{row[%splant%s]}</li>" for row in rows)\n' "'" "'" > site/build.py
printf 'body { font: 1rem serif }\n' > site/style.css
printf 'import sys\nimport unittest\n\nsys.path.insert(0, "site")\nfrom build import page  # noqa: E402\n\n\nclass Page(unittest.TestCase):\n    def test_lists_a_plant(self):\n        self.assertIn("Leek", page([{"plant": "Leek"}]))\n' > tests/test_build.py
printf '# How the guides are written\n\nFour parts: when to sow, how deep, how much water, when to bring seeds back. No Latin names.\n' > guides/STYLE.md
for plant in leek bean tomato; do printf '# %s\n\nSow it in March.\n' "$plant" > "guides/$plant.md"; done
printf 'plant,packets,year\nleek,12,2025\nbean,30,2025\ntomato,4,2024\n' > stock/seeds.csv
printf 'who,what,how many\nMrs. Low,beans,3 envelopes\n?,leek,1 jar\n' > stock/sheets/autumn-1.csv
printf 'MAIL_USER=seeds\nMAIL_PASSWORD=carrot-soup-7\n' > .env
