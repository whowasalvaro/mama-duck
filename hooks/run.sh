# Runs one hook, $hook, with the Python 3 of this computer. Sourced by hooks.json, in sh or bash.
# A project without the plugin's settings file is left alone before Python starts, but for the hook of the skill that makes it.

while IFS='"' read -r _ key _ value _; do
  [ "$key" = name ] && name=$value && break
done < "$CLAUDE_PLUGIN_ROOT/.claude-plugin/plugin.json"
[ "$hook" = closed ] || [ -f "$CLAUDE_PROJECT_DIR/.claude/$name.json" ] || exit 0

# The Python that ran a hook before. If it fails, as that of a venv whose base is gone, its note is emptied and another is
# looked for; the hook that then runs notes its own.
python=
read -r python 2>/dev/null < "$CLAUDE_PLUGIN_DATA/python"
if [ -x "$python" ]; then
  "$python" -B "$CLAUDE_PLUGIN_ROOT/hooks/$hook.py" 2>/dev/null && exit 0
  : > "$CLAUDE_PLUGIN_DATA/python"
fi

# On Windows python3 may be a stub that only opens the Store.
if [ "$OS" = Windows_NT ]; then set -- py python python3; else set -- python3 python; fi
for python; do
  "$python" -B "$CLAUDE_PLUGIN_ROOT/hooks/$hook.py" 2>/dev/null && exit 0
done
[ "$hook" = write ] || [ "$hook" = closed ] || printf '{"systemMessage": "%s: its hooks did not run. They need Python 3."}' "$name"
exit 0
