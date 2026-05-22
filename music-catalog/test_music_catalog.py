from __future__ import annotations

import importlib
import io
import json
from pathlib import Path
from typing import Any

import pytest

import music_catalog


class FakeInfo:
    def __init__(self, length: float = 120.0, bitrate: int = 192000, sample_rate: int = 44100) -> None:
        self.length = length
        self.bitrate = bitrate
        self.sample_rate = sample_rate


class FakeAudio(dict[str, list[str]]):
    def __init__(self, tags: dict[str, list[str]], info: FakeInfo | None = None) -> None:
        super().__init__(tags)
        self.info = info or FakeInfo()


def make_audio_loader(root: Path) -> music_catalog.AudioLoader:
    def load(path: Path) -> FakeAudio:
        relative = path.relative_to(root).as_posix()
        if relative == "bad.ogg":
            raise ValueError("broken test file")
        tags = {
            "title": [path.stem.title()],
            "artist": ["Test Artist"],
            "album": ["Test Album"],
            "genre": ["Synth Pop"],
            "date": ["2026"],
        }
        if relative == "sub/unknown.wav":
            tags.pop("artist")
        return FakeAudio(tags)

    return load


def write_file(path: Path, content: bytes = b"fake audio") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_recursive_walk_skips_hidden_symlink_and_records_skipped(tmp_path: Path) -> None:
    write_file(tmp_path / "alpha.mp3")
    write_file(tmp_path / "sub" / "unknown.wav")
    write_file(tmp_path / ".hidden.mp3")
    write_file(tmp_path / ".secret" / "ignored.flac")
    write_file(tmp_path / "notes.txt")
    write_file(tmp_path / "bad.ogg")
    try:
        (tmp_path / "linked.mp3").symlink_to(tmp_path / "alpha.mp3")
    except OSError:
        pass

    catalog = music_catalog.scan_music_folder(tmp_path, audio_loader=make_audio_loader(tmp_path))

    assert [track.relative_path for track in catalog.tracks] == ["alpha.mp3", "sub/unknown.wav"]
    assert [(skipped.relative_path, skipped.error) for skipped in catalog.skipped] == [("bad.ogg", "broken test file")]
    assert catalog.tracks[1].artist is None


def test_markdown_rendering_with_fixture_data() -> None:
    catalog = music_catalog.Catalog(
        music_folder="/music",
        generated_at="2026-05-22T10:00:00Z",
        include_bpm_key=True,
        tracks=[
            music_catalog.Track(
                relative_path="artist/song.mp3",
                title="Song One",
                artist="Artist A",
                album="Album A",
                genre="Pop",
                date="2026",
                duration_seconds=185,
                bitrate_kbps=256,
                sample_rate_hz=44100,
                file_size_bytes=4096,
                file_size="4.0 KB",
                modified_date="2026-05-21",
                modified_timestamp=1.0,
                bpm=122.0,
                key="C major",
            ),
            music_catalog.Track(
                relative_path="unknown.wav",
                title="Unknown",
                artist=None,
                album=None,
                genre=None,
                date=None,
                duration_seconds=65,
                bitrate_kbps=None,
                sample_rate_hz=None,
                file_size_bytes=10,
                file_size="10 B",
                modified_date="2026-05-20",
                modified_timestamp=2.0,
            ),
        ],
        skipped=[music_catalog.SkippedFile(relative_path="broken.flac", error="cannot read")],
    )

    markdown = music_catalog.render_markdown_catalog(catalog)

    assert markdown.startswith("# Music Catalog\n\n_Generated: 2026-05-22T10:00:00Z_")
    assert "_Total tracks: 2_" in markdown
    assert "_Total duration: 00:04:10_" in markdown
    assert "## By Artist" in markdown
    assert "### Artist A" in markdown
    assert "- **Song One** - 00:03:05 · 256kbps · 44.1kHz · 122 BPM · C major · `artist/song.mp3`" in markdown
    assert "## By BPM" in markdown
    assert "## Untagged / Unknown Artist" in markdown
    assert "`unknown.wav`" in markdown
    assert "## Skipped" in markdown
    assert "`broken.flac`: cannot read" in markdown


def test_bpm_analysis_is_optional_when_librosa_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    write_file(tmp_path / "alpha.mp3")
    real_import_module = importlib.import_module

    def fake_import_module(name: str, package: str | None = None) -> Any:
        if name == "librosa":
            raise ImportError("no librosa")
        return real_import_module(name, package)

    monkeypatch.setattr(music_catalog.importlib, "import_module", fake_import_module)
    err = io.StringIO()

    catalog = music_catalog.scan_music_folder(
        tmp_path,
        include_bpm_key=True,
        err_stream=err,
        audio_loader=make_audio_loader(tmp_path),
    )

    assert "pip install librosa" in err.getvalue()
    assert len(catalog.tracks) == 1
    assert catalog.tracks[0].bpm is None
    assert catalog.include_bpm_key is True


def test_key_estimation_fallback_prefers_c_major_profile() -> None:
    assert music_catalog.estimate_key_from_chroma(music_catalog.MAJOR_PROFILE) == "C major"


def test_idempotent_outputs_for_unchanged_folder(tmp_path: Path) -> None:
    music_dir = tmp_path / "music"
    vault_dir = tmp_path / "vault"
    write_file(music_dir / "alpha.mp3")
    write_file(music_dir / "sub" / "unknown.wav")

    loader = make_audio_loader(music_dir)
    first_catalog = music_catalog.scan_music_folder(music_dir, audio_loader=loader)
    music_catalog.write_catalog_outputs(first_catalog, vault_dir / "Music" / "Catalog.md", music_dir / ".music-catalog.json")
    first_markdown = (vault_dir / "Music" / "Catalog.md").read_bytes()
    first_json = (music_dir / ".music-catalog.json").read_bytes()

    second_catalog = music_catalog.scan_music_folder(music_dir, audio_loader=loader)
    music_catalog.write_catalog_outputs(second_catalog, vault_dir / "Music" / "Catalog.md", music_dir / ".music-catalog.json")
    second_markdown = (vault_dir / "Music" / "Catalog.md").read_bytes()
    second_json = (music_dir / ".music-catalog.json").read_bytes()

    assert first_markdown == second_markdown
    assert first_json == second_json
    parsed_json = json.loads(second_json)
    assert parsed_json["total_tracks"] == 2
