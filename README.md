# MultiTool-Bot Railway Deploy

## Files
- `main.py` — bot code
- `requirements.txt` — Python dependencies
- `Procfile` — Railway start command
- `runtime.txt` — Python version
- `.env.example` — variables example

## Railway Variables
Add this variable in Railway:

```txt
BOT_TOKEN=your_telegram_bot_token_here
```

Optional:

```txt
TIMEZONE=Asia/Dushanbe
DATA_FILE=tasks.json
```

## GitHub + Railway
1. Create a GitHub repository.
2. Upload all files from this folder.
3. In Railway: New Project → Deploy from GitHub repo.
4. Add `BOT_TOKEN` in Variables.
5. Redeploy.

## Important
Do not put your real token inside `main.py`.
