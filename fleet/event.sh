#!/bin/sh
#
# fleet/event.sh — hook for the agents fleet starts (bin/fleet gives it to them with --settings, on
# SessionStart, Notification, Stop and SessionEnd). One line per event to <out>/events.jsonl:
#   {"t": unix time, "sid": session id, "ev": event, "kind": notification_type | reason | source, "msg": …}
# msg is the notification's text, or the start of the agent's last message on Stop.
# Never in the agent's way: always exits 0, writes nothing to stdout.
#
# Usage (as a hook): event.sh <out dir>

out="${1:-$HOME/.cache/fleet}"
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"  # jq, also when claude runs the hook without my shell's PATH
command -v jq >/dev/null 2>&1 || exit 0
mkdir -p "$out" 2>/dev/null || exit 0
jq -c '{t: (now | floor), sid: .session_id, ev: .hook_event_name,
        kind: (.notification_type // .reason // .source // null),
        msg: ((.message // .last_assistant_message // "") | .[0:400])}' \
  >> "$out/events.jsonl" 2>/dev/null
exit 0
