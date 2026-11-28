# Android AI Automation Bot

A lightweight, self-hosted AI assistant that runs directly on your Android phone inside [Termux](https://termux.dev/en/) and lets you control your device through a private Telegram bot using text messages or voice notes.

Built with **pure-Python `requests`** (zero Rust, `maturin`, or `pydantic-core` compilation required on Android) and powered by the [Gemini API](https://aistudio.google.com/docs/models) (`gemini-3.5-flash-lite` by default).

## Features

* **Text & Voice Note Control:** Send plain text or Telegram voice notes—Gemini transcribes audio natively and routes commands to the right phone tool.
* **On-Device Android Actions ([Termux:API](https://github.com/termux/termux-api)):** Check battery status, read active notifications, toggle the flashlight, adjust media/ring volume, send SMS, save local notes, and trigger scheduled reminders.
* **System & App Automation ([MacroDroid](https://play.google.com/store/apps/details?id=com.arlosoft.macrodroid&hl=en)):** Trigger Study Mode routines, toggle Do Not Disturb or Wi-Fi, and send WhatsApp replies via MacroDroid webhooks.
* **Built-In Safety Guardrails:** Locked to a single Telegram User ID, requires one-tap **Approve / Cancel** confirmation before sending messages or running UI macros, and blocks automation of banking, UPI, wallet, and OTP apps.
* **Daily Morning Summary & Admin Commands:** Automatically sends a daily digest (battery, saved notes, and unread notifications) at `07:00`, plus `/morning`, `/status`, `/logs`, and `/restart`.

## Prerequisites

1. **[Termux](https://termux.dev/en/)** and **[Termux:API](https://github.com/termux/termux-api)** installed from the same source (F-Droid or GitHub—do not mix Play Store and F-Droid builds).
2. **[MacroDroid](https://play.google.com/store/apps/details?id=com.arlosoft.macrodroid&hl=en)** (optional, for Wi-Fi, Do Not Disturb, routines, and WhatsApp UI replies).
3. A Telegram bot token from [`@BotFather`](https://core.telegram.org/bots/tutorial) and your numeric Telegram User ID.
4. A Gemini API key from [Google AI Studio](https://aistudio.google.com/docs/api-key).

## Quick Start (Termux)

```bash
pkg update -y && pkg install -y python termux-api
pip install requests
```

Copy `.env.example` to `~/.android_ai_bot.env`, fill in your own keys, lock its permissions, and start the bot:

```bash
cp .env.example ~/.android_ai_bot.env
chmod 600 ~/.android_ai_bot.env
# Edit ~/.android_ai_bot.env with your real keys, then run:
. ~/.android_ai_bot.env
termux-wake-lock
python android_ai_bot.py
```

## MacroDroid Webhook Setup (Optional)

In MacroDroid, first create three lowercase **String** variables: `value`, `contact`, and `message`. Then create Webhook (URL) triggers using these identifiers:

| Webhook Identifier | Variable(s) Used | Purpose |
| :--- | :--- | :--- |
| `setting_routine` | `value` (`study_mode` / `off`) | Toggle Study Mode (DND + mute volume) |
| `setting_dnd` | `value` (`on` / `off`) | Toggle Do Not Disturb |
| `setting_wifi` | `value` (`on` / `off`) | Toggle Wi-Fi (needs MacroDroid Helper on Android 10–14) |
| `send_whatsapp_reply` | `contact`, `message` | Open WhatsApp, search contact, paste message, tap Send |

Copy your base webhook URL (`https://trigger.macrodroid.com/<your_device_id>`) into `MACRODROID_WEBHOOK_URL` in `~/.android_ai_bot.env`.

## Telegram Commands

| Command | Description |
| :--- | :--- |
| `/start` | Confirm the bot is online and list available commands |
| `/morning` | Generate and send your morning summary immediately |
| `/status` | Show uptime, active Gemini model, battery, and schedule |
| `/logs [lines]` | View the latest lines from `~/.android_ai_bot/bot.log` (default 25) |
| `/restart` | Restart the bot process cleanly in place |

## Auto-Start on Reboot (Optional)

Install [Termux:Boot](https://wiki.termux.com/wiki/Termux:Boot) from the same source as Termux, open it once, disable Android battery optimization for Termux and Termux:Boot, and create `~/.termux/boot/start-ai-bot.sh`:

```bash
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
. "$HOME/.android_ai_bot.env"
(
  while true; do
    python "$HOME/android_ai_bot.py" >> "$HOME/.android_ai_bot/bot.log" 2>&1
    sleep 10
  done
) &
```

Make it executable with `chmod +x ~/.termux/boot/start-ai-bot.sh`. On Android 14+, also enable **Disable child process restrictions** under Developer Options to prevent background kills.

## Security Notes

* Never commit your real `.env` file, Telegram bot token, Gemini API key, or MacroDroid device ID to a public repository.
* Add `.env` and `*.env` to your `.gitignore` before pushing to GitHub.
* If a token is ever exposed in logs or screenshots, immediately revoke it via `/revoke` in `@BotFather` or regenerate it in Google AI Studio.
