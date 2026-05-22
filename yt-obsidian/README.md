# yt2obsidian

`yt2obsidian` creates a formatted Obsidian markdown note from a YouTube URL.
It uses YouTube oEmbed for public metadata and the Apify
`pintostudio/youtube-transcript-scraper` actor for transcripts.

## Quickstart

```sh
export APIFY_TOKEN='your-apify-token'
python yt2obsidian.py 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
```

By default, notes are written under:

```text
~/Obsidian/Playlists/Inbox
```

You can override the vault and folder:

```sh
python yt2obsidian.py 'https://youtu.be/dQw4w9WgXcQ' \
  --vault "$HOME/Obsidian/Playlists" \
  --folder Inbox
```

On success, stdout contains only the created note path, so the command is safe
to use from shell scripts.

## Example output

```text
/Users/you/Obsidian/Playlists/Inbox/example-video-title.md
```

The created note includes YAML frontmatter, a channel link, source URL, summary
placeholder, transcript section, key takeaways, and related channel link.

## Shell function

Add this to your shell profile:

```sh
yt2obsidian() {
  python /path/to/yt2obsidian.py "$@" --vault "$HOME/Obsidian/Playlists"
}
```

Then run:

```sh
yt2obsidian 'https://www.youtube.com/watch?v=dQw4w9WgXcQ' --folder Inbox
```

## Testing

```sh
pytest test_yt2obsidian.py
```
