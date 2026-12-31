"""Prepares a project for this plugin: python prepare.py <project> --goal "..." --role "<name>: <patterns>" --does "<name>: ..."

Writes the settings file and the files that the sessions share, from the plugin's templates, with the roles that the user
accepted. It only adds: a file that exists is kept, and a project that is already prepared is checked and gets what it
lacks. There, --role, --model, --commits and --parallel change what they name, and leave the rest as it is. With --try it
writes nothing, and says which files of the project each role could write.
"""
import argparse
import json
import re
import sys
from itertools import combinations
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
sys.dont_write_bytecode = True
sys.path.insert(0, str(PLUGIN / "hooks"))
from common import BrokenSettings, Project, pattern  # noqa: E402
from look import few, listed  # noqa: E402


def named(text):
    """`<role>: <something>`, as --role and --does take it."""
    name, _, rest = text.partition(":")
    if not re.fullmatch(r"\w([\w.-]*\w)?", name.strip()) or not rest.strip():
        raise argparse.ArgumentTypeError('write it as "<role>: ...", with a role of one word')
    return name.strip(), rest.strip()


def model(text):
    role, _, name = text.partition("=")
    if not role or not name:
        raise argparse.ArgumentTypeError("write it as <role>=<model>")
    return role, name


def globs(patterns, settings, is_lead=False):
    """What a role may write: what was asked, its report, and never the settings nor what only the lead keeps. The lead writes
    in all that the sessions share."""
    asked = [glob.strip() for glob in re.split(r",(?![^{]*\})", patterns) if glob.strip()]
    state, folders = Path(settings["state"]), {key: path.strip("/") for key, path in settings.get("folders", {}).items()}
    shared = [(state.parent / name).as_posix() for name in (state.name, "decisions.md", "rules.md")]
    if "roles" in folders:
        shared.append(f"{folders['roles']}/**")

    def reaches(glob):
        examples = [re.sub(r"\*+$", name, glob).replace("*", "x") for name in ("x", "x.md", "x.json")]
        return any(re.fullmatch(pattern(one), file) for one in asked if not one.startswith("!") for file in examples)

    if is_lead:
        shared = [f"{state.parent.as_posix()}/**"] if state.parent.name else shared
        needed, kept = [*shared, *(f"{path}/**" for path in folders.values() if not f"{path}/".startswith(f"{state.parent.as_posix()}/"))], [".claude/**"]
    else:
        needed, kept = [f"{folders['tasks']}/*.md"] if "tasks" in folders else [], [".claude/**", *shared]
    return [*asked, *(glob for glob in needed if not reaches(glob)), *(f"!{glob}" for glob in kept if reaches(glob))]


def parallel(options):
    return {"parallel": options.parallel == "yes"} if options.parallel else {}


def first_settings(options):
    """The settings of a project that has none."""
    folder, models, roles = options.folder.rstrip("/"), dict(options.model), dict(options.role)
    if len(roles) < len(options.role) or options.lead in roles:
        raise BrokenSettings(f"two roles have the same name; the one that directs is {options.lead} and needs no --role")
    for role in (*models, *dict(options.does)):
        if role not in (options.lead, *roles):
            raise BrokenSettings(f"{role} is not one of the roles")
    settings = {
        "state": f"{folder}/state.md",
        **({"language": options.language} if options.language else {}),
        "folders": {"roles": f"{folder}/roles", "tasks": f"{folder}/tasks"},
        "lead": options.lead,
        "commits": [options.lead] if options.commits is None else options.commits,
        **parallel(options),
    }
    writes = {options.lead: [f"{folder}/**"], **{role: globs(patterns, settings) for role, patterns in roles.items()}}
    return {**settings, "roles": {role: {**({"model": models[role]} if role in models else {}), "writes": may} for role, may in writes.items()}}


def changed_settings(settings, options):
    """The settings of a prepared project with what was asked for its roles, and the rest as it is."""
    asked, lead = dict(options.role), settings.get("lead", options.lead)
    if len(asked) < len(options.role):
        raise BrokenSettings("two roles have the same name")
    roles = {role: dict(rule) for role, rule in settings.get("roles", {}).items()}
    if asked and not roles:
        roles[lead] = {"writes": globs("", settings, is_lead=True)}
    for role, patterns in asked.items():
        roles.setdefault(role, {})["writes"] = globs(patterns, settings, role == lead)
    for role in (*dict(options.model), *dict(options.does)):
        if role not in roles:
            raise BrokenSettings(f"{role} is not one of the roles")
    for role, name in options.model:
        roles[role]["model"] = name
    return {**settings, **({"lead": lead, "roles": roles} if roles else {}), **({"commits": options.commits} if options.commits is not None else {}), **parallel(options)}


def reach(project):
    """What each role could write of the files that there are: where two meet, and what is left to nobody."""
    own = Path(project.settings["state"]).parent.as_posix()
    files = [file for file in listed(project.root)[0] if not file.startswith((".claude/", f"{own}/"))]
    may = {role: [file for file in files if project.may_write(role, file)] for role in project.roles if role != project.lead}
    lines = [f"{role} may write {len(mine)} of the {len(files)} files: {few(mine, 5)}" for role, mine in may.items()]
    for one, other in combinations(may, 2):
        both = set(may[one]) & set(may[other])
        if both:
            lines.append(f"BOTH {one} and {other} may write {len(both)}: {few(both, 5)}")
    nobodys = [file for file in files if not any(project.may_write(role, file) for role in project.roles)]
    return lines + ([f"Nobody, the lead included, may write {len(nobodys)}: {few(nobodys, 5)}. Say so without asking."] if nobodys else [])


def wanted(settings, does):
    """The files of a prepared project, each with its template, or None for a role of which nobody said what it does."""
    folder = Path(settings["state"]).parent
    folders = settings.get("folders", {})
    files = {settings["state"]: "state.md", folder / "decisions.md": "decisions.md", folder / "rules.md": "rules.md"}
    if "tasks" in folders:
        files[Path(folders["tasks"], "TEMPLATE.md")] = "task.md"
    if "roles" in folders:
        for role, rule in settings.get("roles", {}).items():
            only_notes = all(glob.startswith((f"{folder.as_posix()}/", "!")) for glob in rule["writes"])
            files[Path(folders["roles"], f"{role}.md")] = (
                "roles/lead.md" if role == settings["lead"] else None if role not in does else "roles/research.md" if only_notes else "roles/build.md")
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


def fill(options, project):
    """Adds the files that the project lacks, and says of each whether it was there."""
    settings, does, lines = project.settings, dict(options.does), []
    state = Path(settings["state"])
    values = {
        "{{goal}}": options.goal, "{{state}}": state.as_posix(), "{{folder}}/": "" if state.parent == Path() else f"{state.parent.as_posix()}/",
        "{{checks}}": "\n".join(["Run these before you report:", "", *(f"- `{command}`" for command in options.check)]) if options.check
        else "It has no command that checks the work: go by «Done when».",
    }
    for file, template in wanted(settings, does).items():
        if template is None:
            lines.append(("kept" if (options.project / file).exists() else "MISSING, write it", file))
            continue
        role = Path(file).stem
        about = {"{{name}}": role[0].upper() + role[1:], "{{does}}": does.get(role, "")}
        if role in project.roles:
            about["{{notes}}"] = re.sub(r"\*.*", "", project.roles[role]["writes"][0])
        text = (PLUGIN / "templates" / template).read_text("utf-8")
        for mark, value in {**values, **about}.items():
            text = text.replace(mark, value)
        lines.append(("created" if add(options.project, file, text) else "kept", file))
    return lines


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path)
    parser.add_argument("--goal", default="not written yet: ask the user")
    parser.add_argument("--role", action="append", type=named, default=[], metavar='"NAME: PATTERN, PATTERN"', help="a role and what it may write; ! takes away")
    parser.add_argument("--does", action="append", type=named, default=[], metavar='"NAME: ..."', help="what that role does in this project")
    parser.add_argument("--lead", default="mama", metavar="NAME", help="the role that directs")
    parser.add_argument("--check", action="append", default=[], metavar="COMMAND", help="a command that checks the work; one or more")
    parser.add_argument("--language", help="the language of every reply; left out, the one the user writes in")
    parser.add_argument("--folder", default="work", help="the folder of what the sessions share")
    parser.add_argument("--commits", nargs="*", metavar="NAME", help="the roles that may commit: without names, none; the lead if left out")
    parser.add_argument("--parallel", choices=("yes", "no"), help="whether two sessions of one role may work at once; they may if left out")
    parser.add_argument("--model", action="append", type=model, default=[], metavar="NAME=MODEL")
    parser.add_argument("--try", action="store_true", dest="only_try", help="write nothing; say what each role could write")
    options = parser.parse_args()
    root, lines = options.project, []
    if not root.is_dir():
        sys.exit(f"There is no folder {root}.")
    try:
        project = Project(root)
        before = project.settings
        if before is None:
            if not options.role:
                sys.exit("Nothing was written: propose the roles to the user, and name those they accept with --role and --does.")
            if (root / options.folder).exists():
                sys.exit(f"Nothing was written: {options.folder} already exists and is something else. Choose another --folder.")
        settings = first_settings(options) if before is None else changed_settings(before, options)
        lacking = [role for role, _ in options.role if role not in (dict(options.does) if before is None else {**dict(options.does), **before.get("roles", {})})]
        if lacking and not options.only_try:
            sys.exit(f"Nothing was written: say with --does what these do: {', '.join(lacking)}.")
        project = Project(root, settings)
        if settings != before and not options.only_try:
            file = root / project.file
            file.parent.mkdir(exist_ok=True)
            with open(file, "w", encoding="utf-8", newline="\n") as opened:
                opened.write(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
        lines.append(("created" if before is None else "kept" if settings == before else "changed", project.file))
    except BrokenSettings as error:
        sys.exit(f"Nothing was written: the settings are not valid: {error}.")
    if options.only_try:
        print("\n".join(["Nothing was written.", *reach(project)]))
        return
    lines += fill(options, project)
    print("\n".join(f"{what}: {file}" for what, file in lines))
    print(f"The settings are valid. To begin: /{project.name}:mama <what you want done>")


if __name__ == "__main__":
    main()
