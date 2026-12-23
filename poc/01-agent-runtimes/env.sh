# Sourced by the scripts, or by you: `. env.sh a`. Picks a variant; each has its own hive, nodes and network.
# cx-c and cx-d are variants c and d with Codex instead of Claude Code.
#   a  mount (sshfs)      b  shadow files (default)      c  MCP tools      d  shadow files, edits applied on the node
export HM_ENV="${1:-b}" HM_VARIANT="${1:-b}" HM_RUNTIME=claude MSYS_NO_PATHCONV=1 COMPOSE_PATH_SEPARATOR=:
case "$HM_ENV" in
  a) export HM_NET=172.31.76 COMPOSE_PROJECT_NAME=hm-poc1-a COMPOSE_FILE=compose.yaml:compose.mount.yaml ;;
  b) export HM_NET=172.31.77 COMPOSE_PROJECT_NAME=hm-poc1 COMPOSE_FILE=compose.yaml ;;
  c) export HM_NET=172.31.78 COMPOSE_PROJECT_NAME=hm-poc1-c COMPOSE_FILE=compose.yaml ;;
  d) export HM_NET=172.31.79 COMPOSE_PROJECT_NAME=hm-poc1-d COMPOSE_FILE=compose.yaml ;;
  cx-c) export HM_VARIANT=c HM_RUNTIME=codex HM_NET=172.31.80 COMPOSE_PROJECT_NAME=hm-poc1-cx-c COMPOSE_FILE=compose.yaml ;;
  cx-d) export HM_VARIANT=d HM_RUNTIME=codex HM_NET=172.31.81 COMPOSE_PROJECT_NAME=hm-poc1-cx-d COMPOSE_FILE=compose.yaml ;;
  *) echo "variant must be a, b, c, d, cx-c or cx-d" >&2; return 1 ;;
esac
