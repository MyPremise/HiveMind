#!/bin/bash
# Second check, set as CLAUDE_CODE_SHELL_PREFIX. Every command the hook has seen carries a
# one-time pass. No pass means the hook did not do its job, so nothing runs.
# Guards against mistakes, not attacks: permissions are the node's job.
# greedy: the last pass counts, which is the one the hook appended
if [[ $1 =~ .*hm-pass=([0-9a-f]{32}) ]] && rm "/var/lib/hm/pass/${BASH_REMATCH[1]}" 2>/dev/null; then
  exec bash -c "$1"
fi
# The prefix also wraps MCP servers; only ours may start.
[[ $1 =~ ^\'?/opt/hm/mcp.py\'?\ *$ ]] && exec /opt/hm/mcp.py
echo "HiveMind: this command was not routed, so it did NOT run anywhere. Try it again; if it keeps failing, tell the user that the HiveMind hook is broken." >&2
exit 126
