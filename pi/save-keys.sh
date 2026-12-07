#!/bin/bash
# Saves the feed's two keys on the Pi, readable by this user only. Run it again to replace them.
# Nothing is shown while you paste. Leave the OpenRouter key empty to run without AI notes.
read -rsp 'Paste the Discord bot token, then press Enter: ' discord; echo
read -rsp 'Paste the OpenRouter key, then press Enter: ' openrouter; echo
discord=$(printf '%s' "$discord" | tr -d '[:space:]')
openrouter=$(printf '%s' "$openrouter" | tr -d '[:space:]')
[ -n "$discord" ] || { echo "No Discord token given: nothing saved."; exit 1; }
umask 077
printf "DISCORD_BOT_TOKEN='%s'\nOPENROUTER_API_KEY='%s'\n" "$discord" "$openrouter" > "$HOME/.trade-feed-env.new"

# try both before keeping them; the answers show whether each key is accepted, never the key itself
cd "$(dirname "$0")/.." || exit 1
set -a; . "$HOME/.trade-feed-env.new"; set +a
python3 - <<'EOF' || { rm -f "$HOME/.trade-feed-env.new"; echo "Nothing saved."; exit 1; }
import os, sys
import config, feed
try:
    feed.Discord(os.environ["DISCORD_BOT_TOKEN"]).call("GET", f"/guilds/{config.GUILD_ID}/channels")
    print("Discord: token accepted.")
except Exception as e:
    sys.exit(f"Discord refused the token: {str(e)[:150]}")
if os.environ.get("OPENROUTER_API_KEY"):
    text, model = feed.make_ask(os.environ["OPENROUTER_API_KEY"])("Say in one short sentence that you are ready.")
    print(f"OpenRouter: {model} answered: {text[:120]}" if text else "OpenRouter: no model answered (see the lines above). Saved anyway; AI notes will be skipped until one does.")
else:
    print("OpenRouter: no key given, AI notes stay off.")
EOF
mv "$HOME/.trade-feed-env.new" "$HOME/.trade-feed-env"
echo "Keys saved. The feed runs from the next full minute; its log is ~/.trade-feed.log"
