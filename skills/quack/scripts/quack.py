"""Draws the session that directs and the others, a duck and her ducklings:
python quack.py "<lead> = <what it is doing>" ["<name> = <what it is doing>" or "<name>", for each of the others]

A name alone is one that rests: all of those go in the last line. It may have a colon, as `data: charts`.
"""
import sys
import textwrap

WIDTH = 76
NAMES = 12   # the column where the names begin
LONGEST = 40   # of a name, so that what it is doing has room beside it
MOTHER = ("  __", "<(o )___", " ( ._> /", "  `---'")
DUCKLING = " <(.)"
RESTING = "  z z z"


def drawing(sessions):
    """The lines for some sessions, each a name and what it is doing, or nothing if it rests. The first is the lead."""
    lead, *others = [(name if len(name) <= LONGEST else f"{name[:LONGEST - 1]}…", doing) for name, doing in sessions]
    working = [one for one in others if one[1]]
    longest = max(len(name) for name, _ in (lead, *working))

    def beside(picture, name, doing):
        doing = textwrap.shorten(doing, WIDTH - NAMES - longest - 2, placeholder="…", break_on_hyphens=False)
        return f"{picture:<{NAMES}}{name:<{longest}}  {doing}".rstrip()

    lines = [MOTHER[0], beside(MOTHER[1], *lead), *MOTHER[2:], *(beside(DUCKLING, *one) for one in working)]
    resting = ", ".join(name for name, doing in others if not doing)
    return lines + textwrap.wrap(resting, WIDTH, initial_indent=f"{RESTING:<{NAMES}}", subsequent_indent=" " * NAMES, break_on_hyphens=False)


if __name__ == "__main__":
    if not sys.argv[1:]:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")   # not that of the console, which on Windows lacks letters
    named = (one.partition(" = ") for one in sys.argv[1:])
    print("\n".join(drawing([(name.strip(), doing.strip()) for name, _, doing in named])))
