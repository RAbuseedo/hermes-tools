# vault-doctor

`vault-doctor` is a small stdlib-only Python CLI for scanning an Obsidian
vault, reporting common note-health problems, exporting a link graph, and
applying conservative auto-fixes.

## Install

Clone or copy this repository, then run the tool directly with Python 3:

```bash
python vault_doctor.py --help
```

No package install is required. The implementation uses only the Python
standard library.

## Quick Start

Scan the default vault at `~/Obsidian`:

```bash
python vault_doctor.py scan
```

Scan a specific vault:

```bash
python vault_doctor.py scan --vault /path/to/vault
```

Preview safe fixes:

```bash
python vault_doctor.py fix --vault /path/to/vault --dry-run
```

Apply safe fixes after an interactive confirmation:

```bash
python vault_doctor.py fix --vault /path/to/vault
```

Skip the confirmation prompt:

```bash
python vault_doctor.py fix --vault /path/to/vault --yes
```

Export a JSON graph:

```bash
python vault_doctor.py graph --vault /path/to/vault
python vault_doctor.py graph --vault /path/to/vault --out graph.json
```

The default graph path is `<vault>/.vault-graph.json`.

## What it checks

`scan` walks every Markdown file in the vault and reports:

- Broken wikilinks, including `[[Note]]`, `[[Note|alias]]`, `[[Note#heading]]`,
  and `[[folder/Note]]`
- Links resolved by case-insensitive filename or frontmatter `aliases`
- Orphan notes with no inbound links
- Notes missing a `tags:` frontmatter field
- Notes missing frontmatter entirely
- Duplicate filenames across folders
- Empty notes with fewer than 50 body characters after frontmatter is stripped
- Suggestions for orphan notes based on tag overlap and filename token similarity

Links inside fenced code blocks and inline backtick code are ignored.

## Safe vs unsafe fixes

`fix` only applies conservative changes:

- Add `tags: []` when the `tags` field is missing
- Add missing `created:` and `modified:` fields using the note filesystem mtime
- Rewrite frontmatter delimiters to `---`
- Rewrite a broken wikilink only when the best fuzzy filename match scores above
  `0.85`

`vault-doctor` never deletes files. It does not rename notes, move notes, remove
tags, merge duplicate files, or make uncertain broken-link rewrites.

Use `--dry-run` before writing changes if you want to inspect the exact actions.

## Tips for keeping your vault healthy

- Prefer unique filenames, even when notes live in different folders.
- Add aliases for alternate spellings and common abbreviations.
- Keep `tags:` present on every note, even if it starts as `tags: []`.
- Link new notes from an index, map of content, or related note soon after
  creating them.
- Run `scan` before large reorganizations and `graph` when you want to inspect
  link structure outside Obsidian.
