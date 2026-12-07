#!/bin/bash
# Saves the feed's keys on the Pi, readable by this user only. Run it again to replace them.
# Nothing is shown while you paste. The two AI keys are optional: press Enter to leave one out.
read -rsp 'Paste the Discord bot token, then press Enter: ' discord; echo
read -rsp 'Paste the DeepSeek key (or just press Enter for none): ' deepseek; echo
read -rsp 'Paste the OpenRouter key (or just press Enter for none): ' openrouter; echo
clean() { printf '%s' "$1" | tr -d '[:space:]'; }
discord=$(clean "$discord"); deepseek=$(clean "$deepseek"); openrouter=$(clean "$openrouter")
[ -n "$discord" ] || { echo "No Discord token given: nothing saved."; exit 1; }
umask 077
printf "DISCORD_BOT_TOKEN='%s'\nDEEPSEEK_API_KEY='%s'\nOPENROUTER_API_KEY='%s'\n" "$discord" "$deepseek" "$openrouter" > "$HOME/.trade-feed-env.new"

# try each before keeping them; the answers show whether a key is accepted, never the key itself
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
listed = config.AI_MODELS
for provider in config.AI_PROVIDERS:
    key = os.environ.get(f"{provider.upper()}_API_KEY")
    if not key:
        print(f"{provider}: no key given.")
        continue
    config.AI_MODELS = [m for m in listed if m[0] == provider]  # ask this provider's models only
    text, model = feed.make_ask({provider: key})("Say in one short sentence that you are ready.")
    print(f"{provider}: {model} answered: {text[:120]}" if text
          else f"{provider}: no model answered (the lines above say why). Saved anyway; it is skipped until it works.")
EOF
mv "$HOME/.trade-feed-env.new" "$HOME/.trade-feed-env"
echo "Keys saved on the Pi."
