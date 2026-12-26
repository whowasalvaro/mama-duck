"""Prepares a project for this plugin: python prepare.py <project> --goal "..." --language "..."

Writes the settings file and the files that the sessions share, from the plugin's templates. It only adds: a file that
exists is kept, and a project that is already prepared is checked and gets what it lacks.
"""
import argparse
import json
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PLUGIN / "hooks"))
from common import BrokenSettings, Project  # noqa: E402

LEAD, ROLES = "lead", ("lead", "research", "build")


def first_settings(options):
    """The settings of a project that has none: the lead writes what the sessions share, and `build` all the rest."""
    folder = options.folder.strip("/")
    writes = {
        "lead": [f"{folder}/**"],
        "research": [f"{folder}/notes/**", f"{folder}/tasks/*.md"],
        "build": ["**", "!.claude/**", *(f"!{folder}/{name}" for name in ("state.md", "decisions.md", "rules.md", "roles/**"))],
    }
    models = dict(options.model)
    return {
        "state": f"{folder}/state.md",
        **({"language": options.language} if options.language else {}),
        "folders": {"roles": f"{folder}/roles", "tasks": f"{folder}/tasks"},
        "lead": LEAD,
        "commits": options.commits,
        "roles": {role: {**({"model": models[role]} if role in models else {}), "writes": writes[role]} for role in ROLES},
    }


def wanted(settings):
    """The files of a prepared project, each with its template, or None if the plugin has none for it."""
    folder = Path(settings["state"]).parent
    folders = settings.get("folders", {})
    files = {settings["state"]: "state.md", folder / "decisions.md": "decisions.md", folder / "rules.md": "rules.md"}
    if "tasks" in folders:
        files[Path(folders["tasks"], "TEMPLATE.md")] = "task.md"
    if "roles" in folders:
        for role in settings.get("roles", {}):
            template = f"roles/{role}.md"
            files[Path(folders["roles"], f"{role}.md")] = template if (PLUGIN / "templates" / template).exists() else None
    return {Path(file).as_posix(): template for file, template in files.items()}


def add(root, file, text):
    """Writes a file that does not exist. False if it does."""
    path = root / file
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as opened:
            opened.write(text)
    except FileExistsError:
        return False
    return True


def pair(text):
    role, _, model = text.partition("=")
    if role not in ROLES or not model:
        raise argparse.ArgumentTypeError(f"write it as <role>=<model>, with one of {', '.join(ROLES)}")
    return role, model


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path)
    parser.add_argument("--goal", default="not written yet: ask the user")
    parser.add_argument("--check", action="append", default=[], metavar="COMMAND", help="a command that checks the work; one or more")
    parser.add_argument("--language", help="the language of the replies to the user")
    parser.add_argument("--folder", default="work", help="the folder of what the sessions share")
    parser.add_argument("--commits", nargs="+", choices=ROLES, default=[LEAD], help="the roles that may commit")
    parser.add_argument("--model", action="append", type=pair, default=[], metavar="ROLE=MODEL")
    options = parser.parse_args()
    if not options.project.is_dir():
        sys.exit(f"There is no folder {options.project}.")

    root, lines = options.project, []
    try:
        project = Project(root)
        if project.settings is None:
            if (root / options.folder).exists():
                sys.exit(f"Nothing was written: {options.folder} already exists and is something else. Choose another --folder.")
            add(root, project.file, json.dumps(first_settings(options), indent=2, ensure_ascii=False) + "\n")
            lines.append(("created", project.file))
            project = Project(root)
        else:
            lines.append(("kept", project.file))
    except BrokenSettings as error:
        sys.exit(f"Nothing was written: the settings file in .claude is not valid: {error}.")

    state = Path(project.settings["state"])
    values = {
        "{{goal}}": options.goal, "{{state}}": state.as_posix(), "{{folder}}/": "" if state.parent == Path() else f"{state.parent.as_posix()}/",
        "{{checks}}": "\n".join(["Run these before you report:", "", *(f"- `{command}`" for command in options.check)]) if options.check
        else "It has no command that checks the work: go by «Done when».",
    }
    for file, template in wanted(project.settings).items():
        if template is None:
            lines.append(("kept" if (root / file).exists() else "MISSING, write it", file))
            continue
        text = (PLUGIN / "templates" / template).read_text("utf-8")
        for mark, value in values.items():
            text = text.replace(mark, value)
        lines.append(("created" if add(root, file, text) else "kept", file))
    print("\n".join(f"{what}: {file}" for what, file in lines))
    print(f"The settings are valid. To begin: /{project.name}:direct <what you want done>")


if __name__ == "__main__":
    main()
