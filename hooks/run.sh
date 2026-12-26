# Runs one hook, $hook, with the Python 3 of this computer. Sourced by hooks.json, in sh or bash.
# A project without the plugin's settings file is left alone before Python starts.

while IFS='"' read -r _ key _ value _; do
  [ "$key" = name ] && name=$value && break
done < "$CLAUDE_PLUGIN_ROOT/.claude-plugin/plugin.json"
[ -f "$CLAUDE_PROJECT_DIR/.claude/$name.json" ] || exit 0

# On Windows python3 may be a stub that only opens the Store.
if [ "$OS" = Windows_NT ]; then set -- py python python3; else set -- python3 python; fi
for python; do
  "$python" -B "$CLAUDE_PLUGIN_ROOT/hooks/$hook.py" 2>/dev/null && exit 0
done
[ "$hook" = write ] || printf '{"systemMessage": "%s: its hooks did not run. They need Python 3."}' "$name"
exit 0
