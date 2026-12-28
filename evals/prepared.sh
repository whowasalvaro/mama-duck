# For the setup.sh of a case: makes the run's folder a project that is prepared for this plugin, with the plugin's own script,
# so that the cases never lag behind the templates. The run without the plugin gets the same files.
#
# So that run has the plugin's templates and roles to go by, which is more than a Claude without the plugin has. To compare
# with one that has nothing of it, run the cases on what this makes too:
#
#   bash evals/prepared.sh bare <new folder>
#   claude plugin eval <new folder> --ablation none --tag bare ...
#
# It is a plugin with the same cases and no skill, hook or template: there, a case only gets the files that it writes itself.
# The case without the tag `bare` asks for something that only exists in a prepared project.
set -eu
plugin=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)

prepared() {   # prepared --goal "..." [more options of prepare.py]
  if [ ! -d "$plugin/skills" ]; then mkdir -p work/tasks; return; fi
  for python in py python3 python; do
    "$python" -B "$plugin/skills/prepare/scripts/prepare.py" . "$@" \
      --role "research: work/notes/**" --does "research: You find things out: in the project's files, in documents, on the web if the task allows it." \
      --role "build: **" --does "build: You make and change the project's files: code, text, data, whatever the task asks for." && return
  done
  return 1
}

if [ "${1:-}" = bare ]; then
  mkdir "$2"
  cp -r "$plugin/.claude-plugin" "$2"
  mkdir "$2/evals"
  for item in "$plugin"/evals/*; do [ "$(basename "$item")" = results ] || cp -r "$item" "$2/evals"; done
fi
