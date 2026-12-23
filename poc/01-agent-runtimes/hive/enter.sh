# Sourced in the agent's own shell, so that a remote `cd` also moves the shell's
# working directory. That is the only thing the runtime carries to the next command.
HM_OUT=$(mktemp)
/opt/hm/hm.py run "$1" "$HM_OUT"
HM_RC=$?
HM_DIR=$(cat "$HM_OUT"); rm -f "$HM_OUT"
if [ -n "$HM_DIR" ]; then mkdir -p "$HM_DIR" && cd "$HM_DIR"; fi
(exit $HM_RC)
