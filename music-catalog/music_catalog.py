#!/usr/bin/env python3
"""Scan a music folder and render a Markdown catalog."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence, TextIO


AUDIO_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aiff"}
DEFAULT_VAULT = Path("~/Obsidian")
CATALOG_RELATIVE_PATH = Path("Music") / "Catalog.md"
JSON_CATALOG_NAME = ".music-catalog.json"

AudioLoader = Callable[[Path], Any]
BpmKeyAnalyzer = Callable[[Path], tuple[Optional[float], Optional[str]]]


@dataclass(frozen=True)
class Track:
    relative_path: str
    title: str
    artist: Optional[str]
    album: Optional[str]
    genre: Optional[str]
    date: Optional[str]
    duration_seconds: float
    bitrate_kbps: Optional[int]
    sample_rate_hz: Optional[int]
    file_size_bytes: int
    file_size: str
    modified_date: str
    modified_timestamp: float
    bpm: Optional[float] = None
    key: Optional[str] = None


@dataclass(frozen=True)
class SkippedFile:
    relative_path: str
    error: str


@dataclass(frozen=True)
class Catalog:
    music_folder: str
    generated_at: str
    include_bpm_key: bool
    tracks: list[Track]
    skipped: list[SkippedFile]

    @property
    def total_duration_seconds(self) -> float:
        return sum(track.duration_seconds for track in self.tracks)


def default_music_folder() -> Path:
    suno_folder = Path("~/Music/Suno").expanduser()
    if suno_folder.exists():
        return suno_folder
    return Path("~/Music").expanduser()


def default_output_path(vault: Path) -> Path:
    return vault.expanduser() / CATALOG_RELATIVE_PATH


def iter_audio_files(music_folder: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(music_folder, followlinks=False):
        current_dir = Path(dirpath)
        dirnames[:] = sorted(
            dirname
            for dirname in dirnames
            if not dirname.startswith(".") and not (current_dir / dirname).is_symlink()
        )
        for filename in sorted(filenames):
            if filename.startswith("."):
                continue
            path = current_dir / filename
            if path.is_symlink() or path.suffix.lower() not in AUDIO_EXTENSIONS:
                continue
            yield path


def scan_music_folder(
    music_folder: Path,
    include_bpm_key: bool = False,
    err_stream: Optional[TextIO] = None,
    audio_loader: Optional[AudioLoader] = None,
    bpm_key_analyzer: Optional[BpmKeyAnalyzer] = None,
) -> Catalog:
    music_folder = music_folder.expanduser()
    err_stream = err_stream if err_stream is not None else sys.stderr
    loader = audio_loader if audio_loader is not None else load_audio_with_mutagen

    analyzer: Optional[BpmKeyAnalyzer] = None
    if include_bpm_key:
        analyzer = bpm_key_analyzer if bpm_key_analyzer is not None else build_bpm_key_analyzer(err_stream)

    tracks: list[Track] = []
    skipped: list[SkippedFile] = []
    snapshot_timestamps: list[float] = []

    for path in iter_audio_files(music_folder):
        relative_path = path.relative_to(music_folder).as_posix()
        try:
            track = read_track(path, music_folder, loader)
        except Exception as exc:  # mutagen can raise many format-specific exceptions
            skipped.append(SkippedFile(relative_path=relative_path, error=str(exc)))
            try:
                snapshot_timestamps.append(path.stat().st_mtime)
            except OSError:
                pass
            continue

        if analyzer is not None:
            try:
                bpm, key = analyzer(path)
                track = replace_bpm_key(track, bpm, key)
            except Exception as exc:  # keep the catalog useful even if analysis fails
                print(f"Could not analyze BPM/key for {relative_path}: {exc}", file=err_stream)

        tracks.append(track)
        snapshot_timestamps.append(track.modified_timestamp)

    tracks.sort(key=track_sort_key)
    skipped.sort(key=lambda skipped_file: natural_key(skipped_file.relative_path))

    generated_at = generated_timestamp(snapshot_timestamps)
    return Catalog(
        music_folder=str(music_folder),
        generated_at=generated_at,
        include_bpm_key=include_bpm_key,
        tracks=tracks,
        skipped=skipped,
    )


def replace_bpm_key(track: Track, bpm: Optional[float], key: Optional[str]) -> Track:
    data = asdict(track)
    data["bpm"] = round(float(bpm), 1) if bpm is not None else None
    data["key"] = clean_tag_value(key) if key else None
    return Track(**data)


def load_audio_with_mutagen(path: Path) -> Any:
    try:
        mutagen_module = importlib.import_module("mutagen")
    except ImportError as exc:
        raise RuntimeError("mutagen is required. Install it with: pip install mutagen") from exc

    audio = mutagen_module.File(str(path), easy=True)
    if audio is None:
        raise ValueError("mutagen could not identify this audio file")
    return audio


def read_track(path: Path, music_folder: Path, audio_loader: AudioLoader) -> Track:
    audio = audio_loader(path)
    stat = path.stat()
    relative_path = path.relative_to(music_folder).as_posix()
    title = first_tag(audio, "title") or path.stem
    artist = first_tag(audio, "artist")
    album = first_tag(audio, "album")
    genre = first_tag(audio, "genre")
    date = first_tag(audio, "date")
    info = getattr(audio, "info", None)

    duration_seconds = coerce_float(getattr(info, "length", None)) or 0.0
    bitrate = coerce_int(getattr(info, "bitrate", None))
    bitrate_kbps = int(round(bitrate / 1000)) if bitrate else None
    sample_rate_hz = coerce_int(getattr(info, "sample_rate", None))

    return Track(
        relative_path=relative_path,
        title=clean_tag_value(title) or path.stem,
        artist=clean_tag_value(artist),
        album=clean_tag_value(album),
        genre=clean_tag_value(genre),
        date=clean_tag_value(date),
        duration_seconds=duration_seconds,
        bitrate_kbps=bitrate_kbps,
        sample_rate_hz=sample_rate_hz,
        file_size_bytes=stat.st_size,
        file_size=human_size(stat.st_size),
        modified_date=datetime.fromtimestamp(stat.st_mtime).date().isoformat(),
        modified_timestamp=stat.st_mtime,
    )


def first_tag(audio: Any, key: str) -> Optional[str]:
    try:
        values = audio.get(key, [])
    except AttributeError:
        values = []

    if isinstance(values, str):
        return values
    if isinstance(values, Sequence):
        for value in values:
            text = str(value).strip()
            if text:
                return text
    return None


def clean_tag_value(value: Optional[Any]) -> Optional[str]:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def coerce_float(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def coerce_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def human_size(size_bytes: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(size_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size_bytes} B"


def generated_timestamp(timestamps: Sequence[float]) -> str:
    if not timestamps:
        return "1970-01-01T00:00:00Z"
    latest = max(timestamps)
    return datetime.fromtimestamp(latest, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build_bpm_key_analyzer(err_stream: TextIO) -> Optional[BpmKeyAnalyzer]:
    try:
        librosa = importlib.import_module("librosa")
    except ImportError:
        print("BPM/key analysis requires librosa. Install it with: pip install librosa", file=err_stream)
        return None

    def analyze(path: Path) -> tuple[Optional[float], Optional[str]]:
        y, sr = librosa.load(path, mono=True)
        tempo_result, _beats = librosa.beat.beat_track(y=y, sr=sr)
        bpm = coerce_first_float(tempo_result)
        chroma = librosa.feature.chroma_stft(y=y, sr=sr)
        chroma_vector = mean_chroma_vector(chroma)
        key = estimate_key_from_chroma(chroma_vector)
        return bpm, key

    return analyze


def coerce_first_float(value: Any) -> Optional[float]:
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        return coerce_float(value[0])
    if hasattr(value, "tolist"):
        list_value = value.tolist()
        if isinstance(list_value, list):
            if not list_value:
                return None
            return coerce_first_float(list_value[0])
        return coerce_float(list_value)
    return coerce_float(value)


def mean_chroma_vector(chroma: Any) -> list[float]:
    if hasattr(chroma, "mean"):
        mean_value = chroma.mean(axis=1)
        if hasattr(mean_value, "tolist"):
            return [float(value) for value in mean_value.tolist()]
    rows = list(chroma)
    means: list[float] = []
    for row in rows:
        values = [float(value) for value in row]
        means.append(sum(values) / len(values) if values else 0.0)
    return means


MAJOR_PROFILE = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
MINOR_PROFILE = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def estimate_key_from_chroma(chroma_vector: Sequence[float]) -> Optional[str]:
    if len(chroma_vector) < 12 or not any(chroma_vector[:12]):
        return None
    chroma_12 = [float(value) for value in chroma_vector[:12]]
    best_key: Optional[str] = None
    best_score: Optional[float] = None
    for tonic in range(12):
        major_score = pearson_correlation(chroma_12, rotate_profile(MAJOR_PROFILE, tonic))
        minor_score = pearson_correlation(chroma_12, rotate_profile(MINOR_PROFILE, tonic))
        for mode, score in (("major", major_score), ("minor", minor_score)):
            if best_score is None or score > best_score:
                best_score = score
                best_key = f"{NOTE_NAMES[tonic]} {mode}"
    return best_key


def rotate_profile(profile: Sequence[float], tonic: int) -> list[float]:
    return [profile[(index - tonic) % 12] for index in range(12)]


def pearson_correlation(left: Sequence[float], right: Sequence[float]) -> float:
    left_mean = sum(left) / len(left)
    right_mean = sum(right) / len(right)
    numerator = sum((a - left_mean) * (b - right_mean) for a, b in zip(left, right))
    left_var = sum((a - left_mean) ** 2 for a in left)
    right_var = sum((b - right_mean) ** 2 for b in right)
    denominator = (left_var * right_var) ** 0.5
    if denominator == 0:
        return 0.0
    return numerator / denominator


def render_markdown_catalog(catalog: Catalog) -> str:
    lines: list[str] = [
        "# Music Catalog",
        "",
        f"_Generated: {catalog.generated_at}_",
        f"_Total tracks: {len(catalog.tracks)}_",
        f"_Total duration: {format_duration(catalog.total_duration_seconds)}_",
        "",
    ]

    lines.extend(render_grouped_section("By Artist", grouped_tracks(catalog.tracks, "artist", skip_missing=True)))
    lines.extend(render_grouped_section("By Album", grouped_tracks(catalog.tracks, "album", missing_label="Unknown Album")))
    lines.extend(render_grouped_section("By Genre", grouped_tracks(catalog.tracks, "genre", missing_label="Unknown Genre")))

    if catalog.include_bpm_key:
        lines.extend(render_bpm_section(catalog.tracks))

    lines.extend(render_unknown_artist_section(catalog.tracks))
    if catalog.skipped:
        lines.extend(render_skipped_section(catalog.skipped))

    return "\n".join(lines).rstrip() + "\n"


def grouped_tracks(
    tracks: Sequence[Track],
    field_name: str,
    skip_missing: bool = False,
    missing_label: str = "Unknown",
) -> list[tuple[str, list[Track]]]:
    groups: dict[str, list[Track]] = {}
    for track in tracks:
        value = getattr(track, field_name)
        if value is None and skip_missing:
            continue
        label = value or missing_label
        groups.setdefault(label, []).append(track)
    return [
        (label, sorted(group_tracks, key=track_sort_key))
        for label, group_tracks in sorted(groups.items(), key=lambda item: natural_key(item[0]))
    ]


def render_grouped_section(section_title: str, groups: Sequence[tuple[str, Sequence[Track]]]) -> list[str]:
    lines = [f"## {section_title}", ""]
    if not groups:
        lines.extend(["No tracks found.", ""])
        return lines
    for label, tracks in groups:
        lines.extend([f"### {markdown_text(label)}", ""])
        for track in tracks:
            lines.extend(render_track_bullet(track))
        lines.append("")
    return lines


def render_bpm_section(tracks: Sequence[Track]) -> list[str]:
    lines = ["## By BPM", ""]
    bpm_tracks = [track for track in tracks if track.bpm is not None]
    if not bpm_tracks:
        lines.extend(["No BPM data available.", ""])
        return lines

    ranges: list[tuple[str, Callable[[float], bool]]] = [
        ("Under 60 BPM", lambda bpm: bpm < 60),
        ("60-89 BPM", lambda bpm: 60 <= bpm < 90),
        ("90-119 BPM", lambda bpm: 90 <= bpm < 120),
        ("120-149 BPM", lambda bpm: 120 <= bpm < 150),
        ("150 BPM and Up", lambda bpm: bpm >= 150),
    ]
    for label, predicate in ranges:
        matching = sorted(
            (track for track in bpm_tracks if track.bpm is not None and predicate(track.bpm)),
            key=lambda track: (track.bpm or 0, track_sort_key(track)),
        )
        if not matching:
            continue
        lines.extend([f"### {label}", ""])
        for track in matching:
            lines.extend(render_track_bullet(track))
        lines.append("")
    return lines


def render_unknown_artist_section(tracks: Sequence[Track]) -> list[str]:
    lines = ["## Untagged / Unknown Artist", ""]
    unknown_tracks = sorted((track for track in tracks if not track.artist), key=track_sort_key)
    if not unknown_tracks:
        lines.extend(["No tracks with missing artist tags.", ""])
        return lines
    for track in unknown_tracks:
        lines.extend(render_track_bullet(track))
    lines.append("")
    return lines


def render_skipped_section(skipped_files: Sequence[SkippedFile]) -> list[str]:
    lines = ["## Skipped", ""]
    for skipped_file in skipped_files:
        lines.append(f"- {inline_code(skipped_file.relative_path)}: {markdown_text(skipped_file.error)}")
    lines.append("")
    return lines


def render_track_bullet(track: Track) -> list[str]:
    details = [
        format_duration(track.duration_seconds),
        format_bitrate(track.bitrate_kbps),
        format_sample_rate(track.sample_rate_hz),
    ]
    if track.bpm is not None:
        details.append(format_bpm(track.bpm))
    if track.key:
        details.append(track.key)
    details.append(inline_code(track.relative_path))

    lines = [f"- **{markdown_text(track.title)}** - {' · '.join(details)}"]
    if track.artist:
        lines.append(f"  - Artist: {markdown_text(track.artist)}")
    if track.album:
        lines.append(f"  - Album: {markdown_text(track.album)}")
    if track.genre:
        lines.append(f"  - Genre: {markdown_text(track.genre)}")
    if track.date:
        lines.append(f"  - Date: {markdown_text(track.date)}")
    lines.append(f"  - File size: {track.file_size}")
    lines.append(f"  - Last modified: {track.modified_date}")
    return lines


def markdown_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("*", "\\*").replace("_", "\\_").replace("\n", " ").strip()


def inline_code(value: str) -> str:
    if "`" in value:
        return f"`` {value} ``"
    return f"`{value}`"


def format_duration(seconds: float) -> str:
    total_seconds = int(round(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_bitrate(bitrate_kbps: Optional[int]) -> str:
    if bitrate_kbps is None:
        return "unknown bitrate"
    return f"{bitrate_kbps}kbps"


def format_sample_rate(sample_rate_hz: Optional[int]) -> str:
    if sample_rate_hz is None:
        return "unknown sample rate"
    if sample_rate_hz % 1000 == 0:
        return f"{sample_rate_hz // 1000}kHz"
    return f"{sample_rate_hz / 1000:.1f}kHz"


def format_bpm(bpm: float) -> str:
    if float(bpm).is_integer():
        return f"{int(bpm)} BPM"
    return f"{bpm:.1f} BPM"


def natural_key(value: str) -> tuple[str, ...]:
    return tuple(part.casefold() for part in value.split("/"))


def track_sort_key(track: Track) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    return (
        natural_key(track.artist or "Unknown Artist"),
        natural_key(track.album or "Unknown Album"),
        natural_key(track.title),
        natural_key(track.relative_path),
    )


def catalog_to_dict(catalog: Catalog) -> dict[str, Any]:
    return {
        "generated_at": catalog.generated_at,
        "include_bpm_key": catalog.include_bpm_key,
        "music_folder": catalog.music_folder,
        "total_duration_seconds": round(catalog.total_duration_seconds, 3),
        "total_tracks": len(catalog.tracks),
        "tracks": [asdict(track) for track in catalog.tracks],
        "skipped": [asdict(skipped_file) for skipped_file in catalog.skipped],
    }


def write_catalog_outputs(catalog: Catalog, markdown_path: Path, json_path: Path) -> None:
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(render_markdown_catalog(catalog), encoding="utf-8")
    json_path.write_text(
        json.dumps(catalog_to_dict(catalog), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="music-catalog", description="Build a Markdown catalog for a music folder.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser("scan", help="scan a folder of audio files")
    scan_parser.add_argument(
        "music_folder",
        nargs="?",
        help="folder to scan; defaults to ~/Music/Suno if it exists, else ~/Music",
    )
    scan_parser.add_argument("--out", help="catalog Markdown output path")
    scan_parser.add_argument("--include-bpm-key", action="store_true", help="compute BPM and key with librosa")
    scan_parser.add_argument("--vault", default=str(DEFAULT_VAULT), help="Obsidian vault path for default output")
    scan_parser.set_defaults(func=run_scan_command)
    return parser


def run_scan_command(args: argparse.Namespace) -> int:
    music_folder = Path(args.music_folder).expanduser() if args.music_folder else default_music_folder()
    if not music_folder.exists() or not music_folder.is_dir():
        print(f"Music folder does not exist or is not a directory: {music_folder}", file=sys.stderr)
        return 2

    output_path = Path(args.out).expanduser() if args.out else default_output_path(Path(args.vault))
    json_path = music_folder / JSON_CATALOG_NAME

    start = time.perf_counter()
    catalog = scan_music_folder(music_folder, include_bpm_key=args.include_bpm_key)
    write_catalog_outputs(catalog, output_path, json_path)
    elapsed = time.perf_counter() - start

    total_scanned = len(catalog.tracks) + len(catalog.skipped)
    print(f"Scanned {total_scanned} audio files ({len(catalog.tracks)} cataloged, {len(catalog.skipped)} skipped)")
    print(f"Time taken: {elapsed:.2f}s")
    print(f"Markdown: {output_path}")
    print(f"JSON: {json_path}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
