# Trade news feed

Every 5 minutes this repo reads an economic calendar and a few news feeds, then posts anything new into your Discord server. It makes the channels itself.

## Setup

1. Go to https://discord.com/developers, click New Application, open Bot, and click Reset Token. Copy the token.
2. Add the bot to your server (replace `YOUR_APP_ID` with the Application ID from the General Information page):
   `https://discord.com/oauth2/authorize?client_id=YOUR_APP_ID&scope=bot&permissions=19472`
   (permissions 19472 = View Channels, Manage Channels, Send Messages, Embed Links). The bot posts in the server whose ID is `GUILD_ID` in `config.py`.
3. Save the token as a secret. Run this in a terminal and paste the token when asked:
   `gh secret set DISCORD_BOT_TOKEN --repo helldock0/trade-news-feed`
4. On GitHub, open the Actions tab, pick "feed" and press Run workflow.
5. Optional, for AI notes: make an API key at DeepSeek (platform.deepseek.com), at OpenRouter (openrouter.ai), or both,
   and save each the same way:
   `gh secret set DEEPSEEK_API_KEY --repo helldock0/trade-news-feed`
   `gh secret set OPENROUTER_API_KEY --repo helldock0/trade-news-feed`
   Without a key the feed runs as before, with no AI notes. The models and their order are in `config.py`.

On the Raspberry Pi the keys live in a file instead: run `pi/save-keys.sh` there.

To change channels, keywords or which events get an alert, edit `config.py`.
