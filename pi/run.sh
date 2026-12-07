#!/bin/sh
# One run of the feed on the Raspberry Pi. Cron starts this every minute.
# Does nothing until the keys are saved (pi/save-keys.sh), so it can sit installed before the switch.
# New code is pulled by a second cron line, not here: git waits for the disk, and on a busy Pi that wait
# can last minutes, which must never hold up an alert.
cd "$(dirname "$0")/.." || exit 1
[ -r "$HOME/.trade-feed-env" ] || exit 0

# one run at a time: a slow run makes the next one skip, not pile up
exec 9> "$HOME/.trade-feed.lock"
flock -n 9 || exit 0

# the desk's pages read state.json from this small server; start it again if it is not running
pgrep -f "pi/serve.py" > /dev/null || setsid python3 pi/serve.py 8771 > /dev/null 2>&1 9>&- &

set -a
. "$HOME/.trade-feed-env"
set +a
python3 feed.py

# keep the log short: once a day, drop all but the last 2000 lines
[ "$(date +%H%M)" = 0000 ] && tail -n 2000 "$HOME/.trade-feed.log" > "$HOME/.trade-feed.log.tmp" && mv "$HOME/.trade-feed.log.tmp" "$HOME/.trade-feed.log"
exit 0
