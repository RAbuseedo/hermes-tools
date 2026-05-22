from __future__ import annotations

from datetime import date
from pathlib import Path

import yt2obsidian


class FakeResponse:
    def __init__(self, payload: object, status_code: int = 200, text: str = "") -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = text

    def json(self) -> object:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise yt2obsidian.requests.HTTPError(f"HTTP {self.status_code}")


def test_parse_video_id_from_common_youtube_urls() -> None:
    urls = {
        "https://youtu.be/dQw4w9WgXcQ": "dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ": "dQw4w9WgXcQ",
        "https://youtube.com/embed/dQw4w9WgXcQ?start=30": "dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ": "dQw4w9WgXcQ",
        "https://www.youtube.com/playlist?list=PLabc123XYZ9": "PLabc123XYZ9",
    }

    for url, expected in urls.items():
        assert yt2obsidian.parse_video_id(url) == expected


def test_playlist_video_tracks_playlist_id() -> None:
    parsed = yt2obsidian.parse_youtube_url(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc123XYZ9"
    )

    assert parsed.video_id == "dQw4w9WgXcQ"
    assert parsed.playlist_id == "PLabc123XYZ9"
    assert parsed.is_playlist_only is False


def test_sanitize_filename_is_ascii_lowercase_hyphenated_and_limited() -> None:
    title = "Café Déjà Vu: Python & YouTube!? " + ("Long " * 30)
    filename = yt2obsidian.sanitize_filename(title)

    assert filename.startswith("cafe-deja-vu-python-youtube-long")
    assert filename == filename.lower()
    assert filename.isascii()
    assert " " not in filename
    assert len(filename) <= 80


def test_build_frontmatter() -> None:
    parsed = yt2obsidian.YouTubeURL(
        original_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        normalized_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        video_id="dQw4w9WgXcQ",
    )
    metadata = yt2obsidian.VideoMetadata(
        title="A Simple Video",
        channel="Example Channel",
    )

    frontmatter = yt2obsidian.build_frontmatter(
        parsed,
        metadata,
        added=date(2026, 5, 22),
    )

    assert frontmatter == "\n".join(
        [
            "---",
            "title: A Simple Video",
            "source: youtube",
            "video_id: dQw4w9WgXcQ",
            "video_url: https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "channel: Example Channel",
            "duration: unknown",
            "date_added: 2026-05-22",
            "tags: [youtube, video, example-channel]",
            "---",
        ]
    )


def test_main_writes_note_with_mocked_requests(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setenv("APIFY_TOKEN", "token")

    def fake_get(url: str, **kwargs) -> FakeResponse:
        assert url == yt2obsidian.OEMBED_ENDPOINT
        return FakeResponse(
            {
                "title": "Mocked Video",
                "author_name": "Mock Channel",
            }
        )

    def fake_post(url: str, **kwargs) -> FakeResponse:
        assert url.startswith(yt2obsidian.APIFY_ENDPOINT)
        assert kwargs["json"] == {
            "videoUrl": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        }
        return FakeResponse(
            [
                {
                    "transcript": [
                        {"text": "First sentence."},
                        {"text": "Second sentence."},
                    ]
                }
            ]
        )

    monkeypatch.setattr(yt2obsidian.requests, "get", fake_get)
    monkeypatch.setattr(yt2obsidian.requests, "post", fake_post)

    exit_code = yt2obsidian.main(
        [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "--vault",
            str(tmp_path),
            "--folder",
            "Inbox",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.err == ""
    created_path = Path(captured.out.strip())
    assert created_path == tmp_path / "Inbox" / "mocked-video.md"
    assert created_path.read_text(encoding="utf-8").startswith("---\ntitle: Mocked Video")
