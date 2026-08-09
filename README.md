# Academic File Bank Bot

A Telegram bot that lets students browse course materials through inline
buttons: **level → semester → course → category → files**.

## Setup

```bash
pip install -r requirements.txt
export BOT_TOKEN='123456:ABC-your-token-from-BotFather'
python bot.py
```

The bot refuses to start without `BOT_TOKEN`, so the token never has to live
in the source file.

## The file index

Materials are described by `file_index.json`, a four-level tree:

```json
{
  "100_Level": {
    "First_Semester": {
      "CSC101 Introduction to Computing": {
        "Lecture Notes": [
          { "title": "Week 1 — What is a Computer?", "link": "https://..." }
        ]
      }
    }
  }
}
```

Underscores in level and semester names are shown as spaces in the menus.

The file is re-read whenever it changes on disk, so you can add materials
without restarting the bot. Buttons created before a change keep working as
long as their section still exists; if it doesn't, the user is asked to send
`/start` again.

Point the bot at a different file with `FILE_INDEX_PATH=/path/to/index.json`.

## Notes on the implementation

Telegram caps `callback_data` at 64 bytes, which a path like
`cat|300_Level|First_Semester|CSC301 Data Structures|Past Questions` blows
past. Buttons therefore carry a 12-character hash of the path, and the bot
maps that hash back to the real path when the button is tapped.

Titles and links are HTML-escaped before rendering, and long category
listings are split across multiple messages rather than being rejected for
exceeding Telegram's 4096-character limit.

## Deployment

See [DEPLOY.md](DEPLOY.md) for a step-by-step Oracle Cloud Always Free setup
(systemd unit included in `deploy/`).
