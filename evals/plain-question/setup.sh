. "$(dirname "${BASH_SOURCE[0]}")/../prepared.sh"
prepared --goal "A program that downloads the weather maps every night."
echo '# Weather maps

`python download.py` brings the maps of the night. Its settings are in `config.ini`.' > README.md
printf '[download]\nfolder = maps\nwait = 12\n' > config.ini
cat > download.py <<'END'
import configparser
import time
import urllib.request

DEFAULTS = {"folder": "maps", "wait": "5", "tries": "4"}


def settings():
    config = configparser.ConfigParser()
    config["DEFAULT"] = DEFAULTS
    config.read("config.ini")
    return config["download"]


def download(address):
    """The bytes at an address. It waits `wait` seconds after each failure."""
    chosen = settings()
    for left in reversed(range(chosen.getint("tries"))):
        try:
            return urllib.request.urlopen(address, timeout=30).read()
        except OSError:
            if not left:
                raise
            time.sleep(chosen.getint("wait"))
END
