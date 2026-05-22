#!/usr/bin/env python3
"""Create an Obsidian note from a YouTube URL."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
import html
import os
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any, Sequence
from urllib.parse import parse_qs, urlparse

import requests


DEFAULT_VAULT = Path("~/Obsidian/Playlists")
OEMBED_ENDPOINT = "https://www.youtube.com/oembed"
APIFY_ENDPOINT = (
    "https://api.apify.com/v2/acts/"
    "pintostudio~youtube-transcript-scraper/run-sync-get-dataset-items"
)
TRANSIENT_STATUS_CODES = {408, 429, 500, 502, 503, 504}


@dataclass(frozen=True)
class YouTubeURL:
    original_url: str
    normalized_url: str
    video_id: str
    playlist_id: str | None = None
    is_playlist_only: bool = False


@dataclass(frozen=True)
class VideoMetadata:
    title: str
    channel: str
    duration: str = "unknown"


class InvalidYouTubeURLError(ValueError):
    pass


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="yt2obsidian",
        description="Create a formatted Obsidian note from a YouTube URL.",
    )
    parser.add_argument("youtube_url", help="YouTube video URL")
    parser.add_argument(
        "--vault",
        default=str(DEFAULT_VAULT),
        help="Obsidian vault path (default: ~/Obsidian/Playlists)",
    )
    parser.add_argument(
        "--folder",
        default=None,
        help="Vault subfolder (default: playlist folder when available, else Inbox)",
    )
    return parser.parse_args(argv)


def parse_youtube_url(raw_url: str) -> YouTubeURL:
    normalized_url = _normalize_url(raw_url)
    parsed = urlparse(normalized_url)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]

    query = parse_qs(parsed.query)
    playlist_id = _first_query_value(query, "list")
    path_parts = [part for part in parsed.path.split("/") if part]
    video_id: str | None = None
    is_playlist_only = False

    if host == "youtu.be":
        video_id = _clean_identifier(path_parts[0] if path_parts else None)
    elif _is_youtube_host(host):
        video_id = _first_query_value(query, "v")
        if not video_id and path_parts:
            first = path_parts[0].lower()
            if first in {"embed", "v", "shorts", "live"} and len(path_parts) >= 2:
                video_id = _clean_identifier(path_parts[1])
            elif first == "playlist" and playlist_id:
                video_id = _clean_identifier(playlist_id)
                is_playlist_only = True
    else:
        raise InvalidYouTubeURLError(f"Invalid YouTube URL: {raw_url}")

    video_id = _clean_identifier(video_id)
    playlist_id = _clean_identifier(playlist_id)
    if not video_id:
        raise InvalidYouTubeURLError(f"Could not find a video ID in URL: {raw_url}")

    return YouTubeURL(
        original_url=raw_url,
        normalized_url=normalized_url,
        video_id=video_id,
        playlist_id=playlist_id,
        is_playlist_only=is_playlist_only,
    )


def parse_video_id(raw_url: str) -> str:
    return parse_youtube_url(raw_url).video_id


def fetch_oembed_metadata(video_url: str, parsed_url: YouTubeURL) -> VideoMetadata:
    try:
        response = requests.get(
            OEMBED_ENDPOINT,
            params={"url": video_url, "format": "json"},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        if parsed_url.is_playlist_only:
            return VideoMetadata(
                title=f"YouTube Playlist {parsed_url.video_id}",
                channel="Unknown Channel",
            )
        raise RuntimeError(f"Failed to fetch YouTube metadata: {exc}") from exc

    title = _string_value(payload.get("title")) or f"YouTube Video {parsed_url.video_id}"
    channel = _string_value(payload.get("author_name")) or "Unknown Channel"
    duration = (
        _string_value(payload.get("duration"))
        or _string_value(payload.get("length"))
        or "unknown"
    )
    return VideoMetadata(title=title, channel=channel, duration=duration)


def fetch_playlist_name(playlist_id: str) -> str | None:
    playlist_url = f"https://www.youtube.com/playlist?list={playlist_id}"
    try:
        response = requests.get(playlist_url, timeout=10)
        response.raise_for_status()
    except requests.RequestException:
        return None

    text = response.text
    patterns = (
        r'<meta\s+property=["\']og:title["\']\s+content=["\']([^"\']+)["\']',
        r'<meta\s+content=["\']([^"\']+)["\']\s+property=["\']og:title["\']',
        r"<title>(.*?)</title>",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            title = html.unescape(re.sub(r"\s+", " ", match.group(1)).strip())
            return re.sub(r"\s+-\s+YouTube$", "", title, flags=re.IGNORECASE)
    return None


def fetch_transcript(video_url: str, token: str) -> tuple[str | None, str | None]:
    endpoint = f"{APIFY_ENDPOINT}?token={token}"
    last_error = "unknown error"

    for attempt in range(2):
        try:
            response = requests.post(
                endpoint,
                json={"videoUrl": video_url},
                timeout=90,
            )
            if response.status_code in TRANSIENT_STATUS_CODES:
                last_error = f"Apify returned HTTP {response.status_code}"
                if attempt == 0:
                    continue
                return None, f"Apify transcript fetch failed: {last_error}"

            try:
                response.raise_for_status()
            except requests.RequestException as exc:
                return None, f"Apify transcript fetch failed: {exc}"

            try:
                payload = response.json()
            except ValueError:
                return None, "Apify returned invalid JSON"

            transcript = extract_transcript_text(payload)
            if transcript:
                return transcript, None
            return None, "Apify returned no transcript"
        except requests.RequestException as exc:
            last_error = str(exc)
            if attempt == 0:
                continue
            return None, f"Apify transcript fetch failed: {last_error}"

    return None, f"Apify transcript fetch failed: {last_error}"


def extract_transcript_text(payload: Any) -> str | None:
    candidates: list[str] = []
    _collect_transcript_candidates(payload, candidates)
    for candidate in candidates:
        normalized = normalize_whitespace(candidate)
        if normalized:
            return normalized
    return None


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def paragraphize_transcript(text: str, sentences_per_paragraph: int = 8) -> str:
    cleaned = normalize_whitespace(text)
    if not cleaned:
        return "Transcript unavailable"

    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    sentences = [sentence.strip() for sentence in sentences if sentence.strip()]

    # Fallback: YouTube auto-captions often have no punctuation.
    # If we got only 1-2 "sentences" but the text is long, chunk by words.
    if len(sentences) <= 2 and len(cleaned.split()) > 80:
        words = cleaned.split()
        words_per_paragraph = 80
        paragraphs = [
            " ".join(words[i : i + words_per_paragraph])
            for i in range(0, len(words), words_per_paragraph)
        ]
        return "\n\n".join(paragraphs)

    if len(sentences) <= sentences_per_paragraph:
        return " ".join(sentences)

    paragraphs: list[str] = []
    for start in range(0, len(sentences), sentences_per_paragraph):
        paragraphs.append(" ".join(sentences[start : start + sentences_per_paragraph]))
    return "\n\n".join(paragraphs)


def sanitize_filename(title: str, max_chars: int = 80) -> str:
    ascii_title = (
        unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    )
    lowered = ascii_title.lower()
    hyphenated = re.sub(r"[^a-z0-9]+", "-", lowered)
    collapsed = re.sub(r"-+", "-", hyphenated).strip("-")
    if not collapsed:
        collapsed = "youtube-video"
    return collapsed[:max_chars].rstrip("-") or "youtube-video"


def channel_slug(channel: str) -> str:
    return sanitize_filename(channel, max_chars=64)


def build_frontmatter(
    parsed_url: YouTubeURL,
    metadata: VideoMetadata,
    added: date | None = None,
) -> str:
    added = added or date.today()
    slug = channel_slug(metadata.channel)
    lines = [
        "---",
        f"title: {yaml_scalar(metadata.title)}",
        "source: youtube",
        f"video_id: {yaml_scalar(parsed_url.video_id)}",
        f"video_url: {yaml_scalar(parsed_url.normalized_url)}",
        f"channel: {yaml_scalar(metadata.channel)}",
        f"duration: {yaml_scalar(metadata.duration)}",
        f"date_added: {added.isoformat()}",
        f"tags: [youtube, video, {slug}]",
        "---",
    ]
    return "\n".join(lines)


def build_note(
    parsed_url: YouTubeURL,
    metadata: VideoMetadata,
    transcript: str | None,
    added: date | None = None,
) -> str:
    added = added or date.today()
    transcript_text = (
        paragraphize_transcript(transcript)
        if transcript
        else "Transcript unavailable"
    )
    frontmatter = build_frontmatter(parsed_url, metadata, added)
    return (
        f"{frontmatter}\n\n"
        f"# {metadata.title}\n\n"
        f"**Channel:** [[{metadata.channel}]]\n"
        f"**URL:** [{parsed_url.normalized_url}]({parsed_url.normalized_url})\n"
        f"**Added:** {added.isoformat()}\n\n"
        "## Summary\n\n"
        "_Auto-summary placeholder — fill in after watching._\n\n"
        "## Transcript\n\n"
        f"{transcript_text}\n\n"
        "## Key Takeaways\n\n"
        "- \n"
        "- \n"
        "- \n\n"
        "## Related\n\n"
        f"- [[{metadata.channel}]]\n"
    )


def default_folder_for(parsed_url: YouTubeURL) -> str:
    if parsed_url.playlist_id:
        playlist_name = fetch_playlist_name(parsed_url.playlist_id)
        if playlist_name:
            return sanitize_filename(playlist_name)
        return sanitize_filename(f"playlist-{parsed_url.playlist_id}")
    return "Inbox"


def write_note(
    vault: str,
    folder: str,
    title: str,
    note: str,
) -> Path:
    vault_path = Path(vault).expanduser().resolve()
    folder_path = Path(folder)
    if folder_path.is_absolute() or ".." in folder_path.parts:
        raise ValueError("--folder must be a relative path inside the vault")

    output_dir = vault_path / folder_path
    output_dir.mkdir(parents=True, exist_ok=True)
    filename_base = sanitize_filename(title)
    output_path = unique_markdown_path(output_dir, filename_base)
    output_path.write_text(note, encoding="utf-8")
    return output_path.resolve()


def unique_markdown_path(directory: Path, filename_base: str) -> Path:
    base = filename_base[:80].rstrip("-") or "youtube-video"
    for index in range(1, 10_000):
        suffix = "" if index == 1 else f"-{index}"
        stem_limit = 80 - len(suffix)
        stem = (base[:stem_limit].rstrip("-") or "youtube-video") + suffix
        candidate = directory / f"{stem}.md"
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not find an available filename")


def yaml_scalar(value: str) -> str:
    if not value:
        return '""'
    lower = value.lower()
    reserved = {"null", "true", "false", "yes", "no", "on", "off"}
    needs_quotes = (
        lower in reserved
        or value[0] in "-?:,[]{}#&*!|>'\"%@`"
        or ": " in value
        or " #" in value
        or "\n" in value
        or not re.fullmatch(r"[A-Za-z0-9_./:?#&=%+@ -]+", value)
    )
    if not needs_quotes:
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        parsed_url = parse_youtube_url(args.youtube_url)
    except InvalidYouTubeURLError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        print("APIFY_TOKEN is required to fetch YouTube transcripts.", file=sys.stderr)
        print("Hint: export APIFY_TOKEN='your-apify-token'", file=sys.stderr)
        return 3

    try:
        metadata = fetch_oembed_metadata(parsed_url.normalized_url, parsed_url)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    folder = args.folder if args.folder is not None else default_folder_for(parsed_url)
    transcript, warning = fetch_transcript(parsed_url.normalized_url, token)
    if warning:
        print(f"Warning: {warning}", file=sys.stderr)

    note = build_note(parsed_url, metadata, transcript)
    try:
        output_path = write_note(args.vault, folder, metadata.title, note)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Failed to write Obsidian note: {exc}", file=sys.stderr)
        return 1

    print(str(output_path))
    return 0


def _normalize_url(raw_url: str) -> str:
    stripped = raw_url.strip()
    if not stripped:
        raise InvalidYouTubeURLError("Invalid YouTube URL: empty URL")
    parsed = urlparse(stripped)
    if not parsed.scheme:
        stripped = f"https://{stripped}"
        parsed = urlparse(stripped)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise InvalidYouTubeURLError(f"Invalid YouTube URL: {raw_url}")
    return stripped


def _is_youtube_host(host: str) -> bool:
    return (
        host == "youtube.com"
        or host.endswith(".youtube.com")
        or host == "youtube-nocookie.com"
        or host.endswith(".youtube-nocookie.com")
    )


def _first_query_value(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    if not values:
        return None
    return _clean_identifier(values[0])


def _clean_identifier(value: str | None) -> str | None:
    if not value:
        return None
    candidate = value.strip()
    candidate = candidate.split("?")[0].split("&")[0].strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{6,}", candidate):
        return candidate
    return None


def _string_value(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _collect_transcript_candidates(value: Any, candidates: list[str]) -> None:
    if isinstance(value, str):
        if value.strip():
            candidates.append(value)
        return

    if isinstance(value, list):
        text_parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                text_parts.append(item)
            elif isinstance(item, dict):
                for key in ("text", "sentence", "caption", "content"):
                    text = item.get(key)
                    if isinstance(text, str) and text.strip():
                        text_parts.append(text)
                        break
        if text_parts:
            candidates.append(" ".join(text_parts))
            return
        for item in value:
            _collect_transcript_candidates(item, candidates)
        return

    if isinstance(value, dict):
        preferred_keys = (
            "data",        # pintostudio~youtube-transcript-scraper returns [{"data": [...]}]
            "transcript",
            "captions",
            "subtitles",
            "segments",
            "items",
            "text",
            "content",
        )
        for key in preferred_keys:
            if key in value:
                _collect_transcript_candidates(value[key], candidates)


if __name__ == "__main__":
    raise SystemExit(main())
