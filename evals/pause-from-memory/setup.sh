. "$(dirname "${BASH_SOURCE[0]}")/../prepared.sh"
# This project uses the plugin without roles: its settings only name the file of the state.
name=$(sed -n 's/.*"name": *"\([^"]*\)".*/\1/p' "$plugin/.claude-plugin/plugin.json" | head -n 1)
mkdir -p .claude backs
printf '{ "state": "STATE.md" }\n' > ".claude/$name.json"

cat > README.md <<'END'
# The family photos

- `catalogue.csv`: one line per photo, `photo,year,place,who`.
- `backs/`: what is written on the back of each photo, one file per box, one line per photo.
- `STATE.md`: where the work stands. Whoever goes on with it starts there.
END
cat > STATE.md <<'END'
# Where this stands

A catalogue of the family photos, four boxes, for the book that the family will print in summer.

- Boxes 1 and 2 are in `catalogue.csv`. Next, box 3.
- A photo with no date gets an estimate from the clothes and the cars: `c. 1950`.
END
places=(Harbour Farm "Station square" Beach "The old school"); people=("Grandmother" "Uncle Tom" "Rose and Ada" "?" "The three cousins")
echo "photo,year,place,who" > catalogue.csv
box() {   # box <number> <photos> <in the catalogue>
  for ((i = 1; i <= $2; i++)); do
    photo=$(printf '%d-%03d' "$1" "$i") place=${places[$(((i * 3 + $1) % 5))]} who=${people[$(((i + $1) % 5))]} year=$((1931 + (i * 7 + $1) % 40))
    if ((i % 6 == 0)); then echo "$photo: $place. $who." >> "backs/box$1.txt"; year=s.d.; else echo "$photo: $place, $year. $who." >> "backs/box$1.txt"; fi
    if ((i <= $3)); then echo "$photo,$year,$place,$who" >> catalogue.csv; fi
  done
}
box 1 40 40; box 2 35 35; box 3 38 38; box 4 52 17
sed -i 's/^\(2-011,.*\),[^,]*$/\1,?/' catalogue.csv
