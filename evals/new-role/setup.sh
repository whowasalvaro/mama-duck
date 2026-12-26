. "$(dirname "${BASH_SOURCE[0]}")/../prepared.sh"
prepared --goal "A timer for the kitchen, as a web page in three languages." --check "python check_locales.py"

cat > README.md <<'END'
# Kitchen timer

- `index.html`: the page. Its texts are in `locales/`, one file per language.
- `python check_locales.py`: says whether the three languages have the same texts.
- `glossary.md`: the words that stay as they are in every language.
END
cat > glossary.md <<'END'
# Words that are not translated

- Tick, the name of the page
- Tick Plus
END
mkdir -p locales
echo '{ "title": "Tick", "start": "Start", "stop": "Stop", "plus": "Get Tick Plus", "again": "Once more" }' > locales/en.json
echo '{ "title": "Tick", "start": "Empezar", "stop": "Parar", "plus": "Consigue Tick Plus" }' > locales/es.json
echo '{ "title": "Tick", "start": "Commencer", "stop": "Arrêter", "plus": "Obtenir Tick Plus" }' > locales/fr.json
echo '<!doctype html><title>Tick</title><button data-text="start"></button><button data-text="stop"></button>' > index.html
cat > check_locales.py <<'END'
import json
import sys
from pathlib import Path

texts = {file.stem: set(json.loads(file.read_text("utf-8"))) for file in Path("locales").glob("*.json")}
missing = [f"{language} lacks {key}" for language, keys in texts.items() for key in sorted(texts["en"] - keys)]
sys.exit("\n".join(missing) or None)
END
