import json

import tg2obsidian


def write_fixture(tmp_path):
    export_dir = tmp_path / "telegram-export"
    export_dir.mkdir()
    (export_dir / "voice_messages").mkdir()
    (export_dir / "photos").mkdir()
    (export_dir / "voice_messages" / "audio.ogg").write_bytes(b"voice")
    (export_dir / "photos" / "photo_2026-05-22_18-00.jpg").write_bytes(b"photo")

    result = {
        "personal_information": {
            "first_name": "Test",
            "last_name": "User",
            "username": "testuser",
        },
        "chats": {
            "list": [
                {
                    "type": "personal_chat",
                    "name": None,
                    "messages": [
                        {
                            "id": 1,
                            "type": "message",
                            "date": "2026-05-22T09:43:00",
                            "from": "Test User",
                            "text": "Quick note about the project idea.",
                        },
                        {
                            "id": 2,
                            "type": "message",
                            "date": "2026-05-22T10:00:00",
                            "from": "Test User",
                            "text": [
                                "This is ",
                                {"type": "bold", "text": "bold"},
                                " and ",
                                {"type": "italic", "text": "italic"},
                                " with ",
                                {"type": "code", "text": "code"},
                            ],
                        },
                        {
                            "id": 3,
                            "type": "message",
                            "date": "2026-05-22T10:15:00",
                            "from": "Test User",
                            "forwarded_from": "@username",
                            "text": "Original text quoted here",
                        },
                        {
                            "id": 4,
                            "type": "message",
                            "date": "2026-05-22T11:02:00",
                            "from": "Test User",
                            "text": [
                                "Read ",
                                {
                                    "type": "link",
                                    "text": "Example",
                                    "href": "https://example.com",
                                },
                            ],
                        },
                        {
                            "id": 5,
                            "type": "message",
                            "date": "2026-05-22T11:03:00",
                            "from": "Test User",
                            "text": "https://url-only.example/path",
                        },
                        {
                            "id": 6,
                            "type": "message",
                            "date": "2026-05-22T14:30:00",
                            "from": "Test User",
                            "media_type": "voice_message",
                            "duration_seconds": 23,
                            "file": "voice_messages/audio.ogg",
                            "text": "",
                        },
                        {
                            "id": 7,
                            "type": "message",
                            "date": "2026-05-22T18:00:00",
                            "from": "Test User",
                            "media_type": "photo",
                            "photo": "photos/photo_2026-05-22_18-00.jpg",
                            "text": "",
                        },
                        {
                            "id": 8,
                            "type": "service",
                            "date": "2026-05-22T19:00:00",
                            "text": "should be skipped",
                        },
                    ],
                }
            ]
        },
    }
    result_json = export_dir / "result.json"
    result_json.write_text(json.dumps(result), encoding="utf-8")
    return result_json


def test_import_writes_daily_note_media_and_state_idempotently(tmp_path):
    result_json = write_fixture(tmp_path)
    vault = tmp_path / "Vault"

    exit_code = tg2obsidian.main(
        [str(result_json), "--vault", str(vault), "--folder", "DailyNotes/Telegram"]
    )

    assert exit_code == 0
    note_path = vault / "DailyNotes" / "Telegram" / "2026-05-22.md"
    note = note_path.read_text(encoding="utf-8")

    assert "date: 2026-05-22" in note
    assert "source: telegram-saved-messages" in note
    assert "message_count: 7" in note
    assert "# 2026-05-22 — Telegram Saved Messages" in note
    assert "## 09:43\nQuick note about the project idea." in note
    assert "This is **bold** and *italic* with `code`" in note
    assert "> Forwarded from @username:\n> Original text quoted here" in note
    assert "Read [Example](https://example.com)" in note
    assert "Link: <https://url-only.example/path>" in note
    assert "🎤 **Voice message** — 23s — `_attachments/audio.ogg`" in note
    assert "_Transcription pending_" in note
    assert "![[_attachments/photo_2026-05-22_18-00.jpg]]" in note
    assert "should be skipped" not in note

    notes_dir = vault / "DailyNotes" / "Telegram"
    assert (notes_dir / "_attachments" / "audio.ogg").read_bytes() == b"voice"
    assert (notes_dir / "_attachments" / "photo_2026-05-22_18-00.jpg").read_bytes() == b"photo"

    state = json.loads((notes_dir / ".tg2obsidian-state.json").read_text(encoding="utf-8"))
    assert state == {"imported_ids": [1, 2, 3, 4, 5, 6, 7]}

    before = note_path.read_text(encoding="utf-8")
    second_exit_code = tg2obsidian.main(
        [str(result_json), "--vault", str(vault), "--folder", "DailyNotes/Telegram"]
    )
    after = note_path.read_text(encoding="utf-8")

    assert second_exit_code == 0
    assert after == before
    assert json.loads((notes_dir / ".tg2obsidian-state.json").read_text(encoding="utf-8")) == state

    data = json.loads(result_json.read_text(encoding="utf-8"))
    data["chats"]["list"][0]["messages"].append(
        {
            "id": 9,
            "type": "message",
            "date": "2026-05-22T20:00:00",
            "from": "Test User",
            "text": "Later growing export note.",
        }
    )
    result_json.write_text(json.dumps(data), encoding="utf-8")

    third_exit_code = tg2obsidian.main(
        [str(result_json), "--vault", str(vault), "--folder", "DailyNotes/Telegram"]
    )
    grown_note = note_path.read_text(encoding="utf-8")
    grown_state = json.loads((notes_dir / ".tg2obsidian-state.json").read_text(encoding="utf-8"))

    assert third_exit_code == 0
    assert grown_note.count("Quick note about the project idea.") == 1
    assert "message_count: 8" in grown_note
    assert "## 20:00\nLater growing export note." in grown_note
    assert grown_state == {"imported_ids": [1, 2, 3, 4, 5, 6, 7, 9]}


def test_dry_run_does_not_write(tmp_path, capsys):
    result_json = write_fixture(tmp_path)
    vault = tmp_path / "Vault"

    exit_code = tg2obsidian.main(
        [
            str(result_json),
            "--vault",
            str(vault),
            "--folder",
            "DailyNotes/Telegram",
            "--dry-run",
        ]
    )

    assert exit_code == 0
    assert "Dry run: 7 new message(s)" in capsys.readouterr().out
    assert not (vault / "DailyNotes" / "Telegram").exists()
