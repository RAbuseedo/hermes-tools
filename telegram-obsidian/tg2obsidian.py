from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any


STATE_FILE = ".tg2obsidian-state.json"
DEFAULT_VAULT = "~/Obsidian"
DEFAULT_FOLDER = "DailyNotes/Telegram"
DEFAULT_DATE_FORMAT = "YYYY-MM-DD"
SOURCE_NAME = "telegram-saved-messages"
TAGS = "[daily, telegram, saved-messages]"

URL_RE = re.compile(r"https?://[^\s<>\]\)\"']+")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tg2obsidian",
        description="Convert Telegram Saved Messages JSON exports into Obsidian daily notes.",
    )
    parser.add_argument("result_json", type=Path, help="Path to Telegram result.json")
    parser.add_argument(
        "--vault",
        type=Path,
        default=Path(DEFAULT_VAULT),
        help=f"Obsidian vault path (default: {DEFAULT_VAULT})",
    )
    parser.add_argument(
        "--folder",
        default=DEFAULT_FOLDER,
        help=f"Folder inside the vault for daily notes (default: {DEFAULT_FOLDER})",
    )
    parser.add_argument(
        "--date-format",
        default=DEFAULT_DATE_FORMAT,
        help=f"Daily note filename/date format (default: {DEFAULT_DATE_FORMAT})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would happen without writing notes, media, or state.",
    )
    return parser.parse_args(argv)


def telegram_date_format_to_strftime(date_format: str) -> str:
    if "%" in date_format:
        return date_format
    replacements = (
        ("YYYY", "%Y"),
        ("YY", "%y"),
        ("MM", "%m"),
        ("DD", "%d"),
    )
    converted = date_format
    for token, strftime_token in replacements:
        converted = converted.replace(token, strftime_token)
    return converted


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def owner_names(data: dict[str, Any]) -> set[str]:
    info = data.get("personal_information")
    if not isinstance(info, dict):
        return set()

    names: set[str] = set()
    first_name = as_text(info.get("first_name")).strip()
    last_name = as_text(info.get("last_name")).strip()
    username = as_text(info.get("username")).strip()

    for name in (first_name, last_name, username):
        if name:
            names.add(name)
    if first_name and last_name:
        names.add(f"{first_name} {last_name}")
    return names


def saved_chat_score(chat: dict[str, Any], known_owner_names: set[str]) -> int:
    chat_type = as_text(chat.get("type"))
    name = chat.get("name")
    name_text = as_text(name).strip()
    name_lower = name_text.lower()

    if chat_type == "saved_messages":
        return 100
    if name_lower == "saved messages":
        return 95
    if chat_type == "personal_chat" and not name_text:
        return 90
    if chat_type == "personal_chat" and name_text in known_owner_names:
        return 85
    if chat_type == "personal_chat":
        return 50
    return -1


def find_saved_messages(data: dict[str, Any]) -> list[dict[str, Any]]:
    chats = data.get("chats")
    chat_list: Any = []
    if isinstance(chats, dict):
        chat_list = chats.get("list", [])
    if not isinstance(chat_list, list):
        raise ValueError("Expected Telegram export shape: chats.list[]")

    candidates: list[tuple[int, dict[str, Any]]] = []
    known_owner_names = owner_names(data)
    for chat in chat_list:
        if not isinstance(chat, dict):
            continue
        score = saved_chat_score(chat, known_owner_names)
        if score >= 0:
            candidates.append((score, chat))

    if not candidates:
        raise ValueError("Could not find a Saved Messages personal chat in the export")

    candidates.sort(key=lambda item: item[0], reverse=True)
    messages = candidates[0][1].get("messages", [])
    if not isinstance(messages, list):
        raise ValueError("Saved Messages chat does not contain a messages[] list")
    return [message for message in messages if isinstance(message, dict)]


def load_state(path: Path) -> set[str]:
    if not path.exists():
        return set()
    data = load_json(path)
    imported_ids = data.get("imported_ids", [])
    if not isinstance(imported_ids, list):
        raise ValueError(f"Invalid state file: {path}")
    return {str(message_id) for message_id in imported_ids}


def sort_message_ids(message_ids: set[str]) -> list[int | str]:
    def key(message_id: str) -> tuple[int, int | str]:
        if message_id.isdigit():
            return (0, int(message_id))
        return (1, message_id)

    sorted_ids = sorted(message_ids, key=key)
    return [int(message_id) if message_id.isdigit() else message_id for message_id in sorted_ids]


def save_state(path: Path, imported_ids: set[str]) -> None:
    path.write_text(
        json.dumps({"imported_ids": sort_message_ids(imported_ids)}, indent=2) + "\n",
        encoding="utf-8",
    )


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def parse_message_datetime(message: dict[str, Any]) -> datetime:
    raw_date = as_text(message.get("date")).strip()
    if raw_date:
        if raw_date.endswith("Z"):
            raw_date = raw_date[:-1] + "+00:00"
        return datetime.fromisoformat(raw_date)

    raw_unixtime = as_text(message.get("date_unixtime")).strip()
    if raw_unixtime:
        return datetime.fromtimestamp(int(raw_unixtime))

    raise ValueError(f"Message {message.get('id')} does not have a date")


def render_text_entity(entity: dict[str, Any]) -> str:
    kind = as_text(entity.get("type"))
    text = render_telegram_text(entity.get("text"))

    if kind in {"bold", "strong"}:
        return f"**{text}**"
    if kind in {"italic", "em"}:
        return f"*{text}*"
    if kind in {"code", "inline_code"}:
        return f"`{text}`"
    if kind in {"pre", "preformatted"}:
        return f"```\n{text}\n```"
    if kind in {"link", "text_link"}:
        href = as_text(entity.get("href") or entity.get("url")).strip()
        if href and href != text:
            return f"[{text}]({href})"
        return text
    if kind == "mention":
        return text if text.startswith("@") else f"@{text}"
    if kind == "hashtag":
        return text if text.startswith("#") else f"#{text}"
    return text


def render_telegram_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        rendered_parts: list[str] = []
        for part in value:
            if isinstance(part, dict):
                rendered_parts.append(render_text_entity(part))
            else:
                rendered_parts.append(as_text(part))
        return "".join(rendered_parts)
    if isinstance(value, dict):
        return render_text_entity(value)
    return as_text(value)


def extract_urls(text: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for match in URL_RE.finditer(text):
        url = match.group(0).rstrip(".,;:!?")
        if url and url not in seen:
            urls.append(url)
            seen.add(url)
    return urls


def is_markdown_link_target(text: str, url: str) -> bool:
    return bool(re.search(r"\]\(" + re.escape(url) + r"\)", text))


def render_text_lines(text: str) -> list[str]:
    if not text.strip():
        return []

    urls = extract_urls(text)
    if len(urls) == 1 and text.strip() == urls[0]:
        return [f"Link: <{urls[0]}>"]

    lines = text.splitlines()
    for url in urls:
        if not is_markdown_link_target(text, url):
            lines.append(f"Link: <{url}>")
    return lines


def forwarded_sender(message: dict[str, Any]) -> str:
    for key in ("forwarded_from", "saved_from", "forwarded_from_id"):
        value = message.get(key)
        if isinstance(value, dict):
            username = as_text(value.get("username")).strip()
            if username:
                return username if username.startswith("@") else f"@{username}"
            name = as_text(value.get("name") or value.get("from")).strip()
            if name:
                return name
        else:
            text = as_text(value).strip()
            if text:
                return text
    return ""


def quote_lines(lines: list[str]) -> list[str]:
    quoted: list[str] = []
    for line in lines:
        quoted.append(">" if not line else f"> {line}")
    return quoted


def attachment_reference(message: dict[str, Any]) -> str:
    for key in ("file", "photo"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def resolve_attachment_path(export_dir: Path, reference: str) -> Path:
    path = Path(reference)
    if path.is_absolute():
        return path
    return export_dir / path


def attachment_destination(source: Path, attachments_dir: Path, message_id: str) -> Path:
    target = attachments_dir / source.name
    if target.exists() and source.exists() and target.stat().st_size != source.stat().st_size:
        target = attachments_dir / f"{message_id}_{source.name}"
    return target


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, target.open("wb") as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)


def is_voice_message(message: dict[str, Any], source: Path | None = None) -> bool:
    media_type = as_text(message.get("media_type"))
    if media_type in {"voice_message", "voice"}:
        return True
    if source is not None and source.suffix.lower() in {".ogg", ".oga", ".opus"}:
        return bool(message.get("duration") or message.get("duration_seconds"))
    return False


def is_photo_message(message: dict[str, Any], source: Path | None = None) -> bool:
    media_type = as_text(message.get("media_type"))
    if media_type == "photo" or message.get("photo"):
        return True
    if source is not None and source.suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp"}:
        return True
    return False


def duration_seconds(message: dict[str, Any]) -> int:
    for key in ("duration_seconds", "duration", "duration_s"):
        value = message.get(key)
        if isinstance(value, (int, float)):
            return int(value)
        text = as_text(value).strip()
        if text.isdigit():
            return int(text)
    return 0


def media_lines_and_copies(
    message: dict[str, Any],
    export_dir: Path,
    notes_dir: Path,
) -> tuple[list[str], list[tuple[Path, Path]]]:
    reference = attachment_reference(message)
    if not reference:
        return [], []

    source = resolve_attachment_path(export_dir, reference)
    message_id = as_text(message.get("id")) or "message"
    attachments_dir = notes_dir / "_attachments"
    target = attachment_destination(source, attachments_dir, message_id)
    relative_target = target.relative_to(notes_dir).as_posix()

    lines: list[str] = []
    if is_voice_message(message, source):
        lines.extend(
            [
                f"🎤 **Voice message** — {duration_seconds(message)}s — `{relative_target}`",
                "_Transcription pending_",
            ]
        )
    elif is_photo_message(message, source):
        lines.append(f"![[{relative_target}]]")
    else:
        lines.append(f"Attachment: [[{relative_target}]]")

    return lines, [(source, target)]


def render_message(
    message: dict[str, Any],
    message_time: str,
    export_dir: Path,
    notes_dir: Path,
) -> tuple[str, list[tuple[Path, Path]]]:
    text_lines = render_text_lines(render_telegram_text(message.get("text")))
    media_lines, copy_operations = media_lines_and_copies(message, export_dir, notes_dir)

    body_lines: list[str]
    sender = forwarded_sender(message)
    if sender:
        body_lines = [f"> Forwarded from {sender}:"]
        body_lines.extend(quote_lines(text_lines or ["[No text]"]))
        if media_lines:
            body_lines.append(">")
            body_lines.extend(quote_lines(media_lines))
    else:
        body_lines = text_lines + media_lines

    if not body_lines:
        body_lines = ["_[Empty message]_"]

    return f"## {message_time}\n" + "\n".join(body_lines), copy_operations


def update_message_count(content: str, added_count: int) -> str:
    pattern = re.compile(r"(?m)^message_count:\s*(\d+)\s*$")
    match = pattern.search(content)
    if not match:
        return content
    old_count = int(match.group(1))
    return pattern.sub(f"message_count: {old_count + added_count}", content, count=1)


def build_new_note(date_label: str, entries: list[str]) -> str:
    body = "\n\n".join(entries)
    return (
        "---\n"
        f"date: {date_label}\n"
        f"source: {SOURCE_NAME}\n"
        f"message_count: {len(entries)}\n"
        f"tags: {TAGS}\n"
        "---\n\n"
        f"# {date_label} — Telegram Saved Messages\n\n"
        f"{body}\n"
    )


def write_daily_note(note_path: Path, date_label: str, entries: list[str]) -> None:
    note_path.parent.mkdir(parents=True, exist_ok=True)
    if not note_path.exists():
        note_path.write_text(build_new_note(date_label, entries), encoding="utf-8")
        return

    content = update_message_count(note_path.read_text(encoding="utf-8"), len(entries))
    separator = "\n\n" if content.rstrip() else ""
    appended = content.rstrip() + separator + "\n\n".join(entries) + "\n"
    note_path.write_text(appended, encoding="utf-8")


def message_sort_key(message: dict[str, Any]) -> tuple[datetime, int, int | str]:
    message_id = as_text(message.get("id"))
    if message_id.isdigit():
        return (parse_message_datetime(message), 0, int(message_id))
    return (parse_message_datetime(message), 1, message_id)


def group_new_messages(
    messages: list[dict[str, Any]],
    imported_ids: set[str],
    strftime_format: str,
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for message in sorted(messages, key=message_sort_key):
        if message.get("type") != "message":
            continue
        message_id = as_text(message.get("id")).strip()
        if not message_id or message_id in imported_ids:
            continue

        date_label = parse_message_datetime(message).strftime(strftime_format)
        grouped.setdefault(date_label, []).append(message)
    return grouped


def ensure_sources_exist(copy_operations: list[tuple[Path, Path]]) -> None:
    for source, _target in copy_operations:
        if not source.exists():
            raise FileNotFoundError(f"Attachment file not found: {source}")


def run_import(
    result_json: Path,
    vault: Path,
    folder: str,
    date_format: str,
    dry_run: bool,
) -> int:
    result_json = result_json.expanduser().resolve()
    vault = vault.expanduser().resolve()
    notes_dir = vault / folder
    state_path = notes_dir / STATE_FILE
    strftime_format = telegram_date_format_to_strftime(date_format)

    data = load_json(result_json)
    messages = find_saved_messages(data)
    imported_ids = load_state(state_path)
    grouped = group_new_messages(messages, imported_ids, strftime_format)

    total_new = sum(len(day_messages) for day_messages in grouped.values())
    if dry_run:
        print(f"Dry run: {total_new} new message(s) would be imported into {notes_dir}")
    elif not grouped:
        print("No new messages to import.")
        return 0

    new_imported_ids = set(imported_ids)
    all_copy_operations: list[tuple[Path, Path]] = []
    rendered_by_date: dict[str, list[str]] = {}

    for date_label, day_messages in grouped.items():
        note_path = notes_dir / f"{date_label}.md"
        entries: list[str] = []
        for message in day_messages:
            timestamp = parse_message_datetime(message).strftime("%H:%M")
            entry, copy_operations = render_message(message, timestamp, result_json.parent, notes_dir)
            entries.append(entry)
            all_copy_operations.extend(copy_operations)
            new_imported_ids.add(as_text(message.get("id")))
        rendered_by_date[date_label] = entries

        if dry_run:
            print(f"Would write {len(entries)} message(s) to {note_path}")

    if dry_run:
        for source, target in all_copy_operations:
            print(f"Would copy {source} -> {target}")
        return 0

    ensure_sources_exist(all_copy_operations)
    notes_dir.mkdir(parents=True, exist_ok=True)
    for source, target in all_copy_operations:
        if not target.exists():
            copy_file(source, target)

    for date_label, entries in rendered_by_date.items():
        write_daily_note(notes_dir / f"{date_label}.md", date_label, entries)

    save_state(state_path, new_imported_ids)
    print(f"Imported {total_new} message(s) into {notes_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return run_import(
        result_json=args.result_json,
        vault=args.vault,
        folder=args.folder,
        date_format=args.date_format,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
