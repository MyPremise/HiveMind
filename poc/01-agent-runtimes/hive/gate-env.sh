# Second check for Codex, read by bash before each command (BASH_ENV). Codex runs a command
# even when its hook failed, so a command without the hook's one-time pass ends here.
# Guards against mistakes, not attacks: permissions are the node's job.
if [[ $BASH_EXECUTION_STRING =~ .*hm-pass=([0-9a-f]{32}) ]] && rm "/var/lib/hm/pass/${BASH_REMATCH[1]}" 2>/dev/null; then
  unset BASH_ENV # shells started by the command itself are not checked
else
  echo "HiveMind: this command was not routed, so it did NOT run anywhere. Try it again; if it keeps failing, tell the user that the HiveMind hook is broken." >&2
  exit 126
fi
