# tg2obsidian

Convert a Telegram **Saved Messages** JSON export into Obsidian daily notes.

`tg2obsidian` is a single-file Python CLI with no runtime dependencies outside the standard library. It reads Telegram's `result.json`, groups Saved Messages by date, copies media into the vault, and keeps a small state file so repeated imports do not duplicate messages.

## Export Saved Messages from Telegram

Telegram Desktop can export Saved Messages as JSON.

1. Open Telegram Desktop and go to **Settings**.
2. Choose **Advanced**.
3. Select **Export Telegram data**.
4. In the export dialog, include **Personal chats** or **Saved Messages**, and include media types you want copied into Obsidian, such as photos and voice messages.
5. Set the format to **Machine-readable JSON**.
6. Start the export and wait for Telegram to create the export folder.
7. Open the generated export folder. The file this tool needs is named `result.json`.

Screenshot guide in words:

- Settings screen: the **Advanced** row is below common account and chat settings.
- Advanced screen: **Export Telegram data** appears near the bottom of the list.
- Export dialog: choose JSON, enable the message/media types you want, then start the export.

## Usage

```bash
python tg2obsidian.py <path-to-result.json> [--vault PATH] [--folder DailyNotes/Telegram] [--date-format YYYY-MM-DD] [--dry-run]
```

Defaults:

- Vault: `~/Obsidian`
- Folder: `DailyNotes/Telegram`
- Date format: `YYYY-MM-DD`

Examples:

```bash
python tg2obsidian.py ~/Downloads/TelegramExport/result.json
python tg2obsidian.py ~/Downloads/TelegramExport/result.json --vault ~/Notes --folder DailyNotes/Telegram
python tg2obsidian.py ~/Downloads/TelegramExport/result.json --dry-run
```

## What Gets Created

For each date in Saved Messages, the tool writes one note:

```text
<vault>/DailyNotes/Telegram/2026-05-22.md
<vault>/DailyNotes/Telegram/_attachments/audio.ogg
<vault>/DailyNotes/Telegram/_attachments/photo_2026-05-22_18-00.jpg
<vault>/DailyNotes/Telegram/.tg2obsidian-state.json
```

Sample note:

```markdown
---
date: 2026-05-22
source: telegram-saved-messages
message_count: 4
tags: [daily, telegram, saved-messages]
---

# 2026-05-22 — Telegram Saved Messages

## 09:43
Quick note about the project idea.

## 10:15
> Forwarded from @username:
> Original text quoted here

## 11:02
Link: <https://example.com>

## 14:30
🎤 **Voice message** — 23s — `_attachments/audio.ogg`
_Transcription pending_
```

Plain text, formatted Telegram entities, forwarded messages, URL-only messages, photos, and voice messages are rendered into Markdown. URLs are not fetched; the note only records the URL.

## State and Re-Runs

The importer writes this file inside the target folder:

```text
.tg2obsidian-state.json
```

It contains imported Telegram message IDs:

```json
{
  "imported_ids": [123, 456]
}
```

Running the importer again against the same export, or a later growing export, skips IDs already in that file and appends only new messages to the daily notes.

To reset imports, delete `.tg2obsidian-state.json`. Existing Markdown notes are not deleted, so resetting can duplicate old messages unless you also remove or edit the affected daily notes.

## Development

Run the tests with:

```bash
pytest test_tg2obsidian.py
```
