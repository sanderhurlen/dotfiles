#!/bin/sh
#
# fleet/attach.sh <agent id> — a fleet notification's click (bin/fleet notify_one, terminal-notifier
# -execute): `claude attach <id>` in a new split of Ghostty's front window, else a new Terminal window.

id="$1"
[ -n "$id" ] || exit 1
cmd="claude attach $id"

if pgrep -x ghostty >/dev/null 2>&1 && osascript - "$cmd" >/dev/null 2>&1 <<'APPLESCRIPT'
on run argv
  tell application "Ghostty"
    activate
    set t to selected tab of front window
    split (focused terminal of t) direction right with configuration {initial input:item 1 of argv & linefeed}
  end tell
end run
APPLESCRIPT
then
  exit 0
fi

osascript - "$cmd" >/dev/null 2>&1 <<'APPLESCRIPT'
on run argv
  tell application "Terminal"
    activate
    do script (item 1 of argv)
  end tell
end run
APPLESCRIPT
