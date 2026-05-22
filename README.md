# hermes-tools

Four CLI utilities for personal knowledge & media workflows, built end-to-end by Codex CLI in parallel.

## Tools

| Tool | Purpose |
|---|---|
| **[yt-obsidian](./yt-obsidian/)** | YouTube URL → Obsidian markdown note (frontmatter + Apify transcript + paragraphs) |
| **[vault-doctor](./vault-doctor/)** | Audit & fix Obsidian vault: broken wikilinks, orphans, missing tags, duplicate filenames, empty notes |
| **[telegram-obsidian](./telegram-obsidian/)** | Telegram chat-export JSON → dated daily notes in your vault |
| **[music-catalog](./music-catalog/)** | Scan a music folder → Markdown + JSON catalog (ID3, duration, optional BPM/key) |

All four ship with tests (15/15 passing), READMEs, and CLI `--help`.

## Quick start

```bash
# clone
git clone https://github.com/RAbuseedo/hermes-tools.git
cd hermes-tools

# pick a tool
cd yt-obsidian
python -m pip install -r requirements.txt  # if requirements.txt exists
python yt2obsidian.py --help
```

## Stack

- Python 3.11+
- Apify (yt-obsidian transcripts, via [`pintostudio/youtube-transcript-scraper`](https://apify.com/pintostudio/youtube-transcript-scraper))
- `mutagen` (music-catalog ID3/duration)
- Optional: `librosa` (music-catalog BPM/key analysis)

## Development

```bash
# run all tests
for d in yt-obsidian vault-doctor telegram-obsidian music-catalog; do
  (cd "$d" && python -m pytest -v)
done
```

## Provenance

Built by [Codex CLI](https://github.com/openai/codex) via [Hermes Agent](https://github.com/NousResearch/hermes-agent) orchestration on 2026-05-22. Four parallel agents, ~8 minutes wall time, 15/15 tests passing on first run. Two bugs found and patched during real-world testing (yt-obsidian Apify `data` key parsing + paragraphizer fallback for unpunctuated text).

## License

MIT
