#!/bin/sh
# One run of the feed on the Raspberry Pi. Cron starts this every minute.
# Does nothing until the keys are saved (pi/save-keys.sh), so it can sit installed before the switch.
# New code is pulled by a second cron line, not here: git waits for the disk, and on a busy Pi that wait
# can last minutes, which must never hold up an alert.
cd "$(dirname "$0")/.." || exit 1
[ -r "$HOME/.trade-feed-env" ] || exit 0

set -a
. "$HOME/.trade-feed-env"
set +a

# A rate decision is read straight from the bank's own site by its own process, with its own lock: it asks every
# 2 seconds until its window closes (5 minutes; for the BoJ, 15:00 Tokyo), and neither it nor a slow feed run may
# hold up the other. Ends at once when none is due.
flock -n "$HOME/.trade-watch.lock" python3 watch.py &

# one run at a time: a slow run makes the next one skip, not pile up
exec 9> "$HOME/.trade-feed.lock"
flock -n 9 || exit 0

# The desk's pages read state.json from this small server; start it again when nothing listens on its port.
# (Asking the port, not the process list: any command that merely mentions the script would look like the server.)
ss -ltnH "sport = :8771" | grep -q . || setsid python3 pi/serve.py 8771 > /dev/null 2>&1 9>&- &

python3 feed.py

# keep the log short: once a day, drop all but the last 2000 lines
[ "$(date +%H%M)" = 0000 ] && tail -n 2000 "$HOME/.trade-feed.log" > "$HOME/.trade-feed.log.tmp" && mv "$HOME/.trade-feed.log.tmp" "$HOME/.trade-feed.log"
exit 0
