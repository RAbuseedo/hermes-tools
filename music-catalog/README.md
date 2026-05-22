# music-catalog

`music-catalog` scans a folder of audio files and writes a stable Markdown catalog for an Obsidian vault, plus a machine-readable JSON copy beside the music folder.

## Why This Exists

Suno and other AI-music workflows can produce a lot of drafts, alternates, and finished exports very quickly. This tool gives that growing folder a searchable catalog with tags, technical details, paths, durations, and optional BPM/key data so you can review, organize, and link tracks from Obsidian without manually opening every file.

## Install

```bash
pip install mutagen
```

Optional BPM and key analysis uses `librosa`, which is slower and heavier:

```bash
pip install librosa
```

The project `requirements.txt` intentionally contains only:

```text
mutagen
```

## Usage

```bash
python music_catalog.py scan <music-folder> [--out PATH] [--include-bpm-key] [--vault PATH]
```

If `<music-folder>` is omitted, the scanner uses `~/Music/Suno` when it exists, otherwise `~/Music`.

By default, Markdown is written to:

```text
~/Obsidian/Music/Catalog.md
```

The JSON catalog is always written to:

```text
<music-folder>/.music-catalog.json
```

## Examples

Scan the default music folder into the default Obsidian vault:

```bash
python music_catalog.py scan
```

Scan a Suno exports folder into a specific vault:

```bash
python music_catalog.py scan ~/Music/Suno --vault ~/Obsidian
```

Write the Markdown catalog to a specific file:

```bash
python music_catalog.py scan ~/Music/Suno --out ~/Desktop/Catalog.md
```

Include BPM and key analysis:

```bash
python music_catalog.py scan ~/Music/Suno --include-bpm-key
```

If `librosa` is not installed, the command prints an install hint and still writes the catalog without BPM/key values.

## Obsidian Integration

The default output path is designed for an Obsidian vault: `Music/Catalog.md` inside the vault directory. After scanning, open that note in Obsidian to browse tracks by artist, album, genre, BPM when enabled, and unknown artist tags. The catalog uses relative paths from the music folder so files remain easy to locate.

## Development

Run the test suite with:

```bash
pytest test_music_catalog.py
```
