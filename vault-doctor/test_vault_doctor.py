import json

from vault_doctor import main


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_vault(tmp_path):
    vault = tmp_path / "vault"
    write(
        vault / "Index.md",
        """---
tags: [home, project]
---
# Index

Links to [[Alpha]] and a typo [[Alphaa]].

`[[Inline Ghost]]`

```
[[Code Ghost]]
```

Enough body text to avoid being treated as an empty note.
""",
    )
    write(
        vault / "Alpha.md",
        """---
tags:
  - project
aliases:
  - First Note
---
# Alpha

This note has an alias and enough text to avoid the empty-note warning.
""",
    )
    write(
        vault / "Beta.md",
        """---
aliases: [Bee]
...
# Beta

This note uses a frontmatter variant and links to [[First Note]] by alias.
""",
    )
    write(
        vault / "folder" / "Beta.md",
        """---
tags: [reference]
---
# Duplicate Beta

This duplicate filename is intentional and has enough content for the scan.
""",
    )
    write(
        vault / "Orphan.md",
        """---
tags: [project, ideas]
---
# Orphan

No other note links here, but it has enough text for suggestion scoring.
""",
    )
    write(vault / "Tiny.md", "tiny")
    return vault


def run_cli(args, capsys):
    rc = main(args)
    captured = capsys.readouterr()
    assert rc == 0, captured.err
    return captured.out + captured.err


def test_scan_reports_expected_issues(tmp_path, capsys):
    vault = make_vault(tmp_path)

    output = run_cli(["scan", "--vault", str(vault)], capsys)

    assert "Notes: 6" in output
    assert "Broken wikilinks: 1" in output
    assert "Orphan notes:" in output
    assert "Missing tags: 2" in output
    assert "Missing frontmatter: 1" in output
    assert "Duplicate filenames: 1" in output
    assert "Empty notes: 1" in output
    assert "Index.md: [[Alphaa]]" in output
    assert "Code Ghost" not in output
    assert "Inline Ghost" not in output
    assert "Orphan Suggestions" in output


def test_fix_dry_run_then_real_fix_updates_safe_issues(tmp_path, capsys):
    vault = make_vault(tmp_path)
    index_path = vault / "Index.md"
    beta_path = vault / "Beta.md"
    tiny_path = vault / "Tiny.md"

    dry_run_output = run_cli(["fix", "--vault", str(vault), "--dry-run"], capsys)

    assert "Dry run only; no files written." in dry_run_output
    assert "rewrite [[Alphaa]] -> [[Alpha]]" in dry_run_output
    assert "[[Alphaa]]" in index_path.read_text(encoding="utf-8")

    fix_output = run_cli(["fix", "--vault", str(vault), "--yes"], capsys)

    assert "Wrote" in fix_output
    assert "[[Alphaa]]" not in index_path.read_text(encoding="utf-8")
    assert "[[Alpha]]" in index_path.read_text(encoding="utf-8")

    beta_text = beta_path.read_text(encoding="utf-8")
    assert beta_text.startswith("---\n")
    assert "\n...\n" not in beta_text
    assert "tags: []" in beta_text
    assert "created:" in beta_text
    assert "modified:" in beta_text

    tiny_text = tiny_path.read_text(encoding="utf-8")
    assert tiny_text.startswith("---\ntags: []\ncreated:")

    post_fix_output = run_cli(["scan", "--vault", str(vault)], capsys)
    assert "Broken wikilinks: 0" in post_fix_output
    assert "Missing tags: 0" in post_fix_output
    assert "Missing frontmatter: 0" in post_fix_output


def test_graph_exports_json_adjacency_list(tmp_path, capsys):
    vault = make_vault(tmp_path)
    out_path = vault / "graph.json"

    output = run_cli(["graph", "--vault", str(vault), "--out", str(out_path)], capsys)
    graph = json.loads(out_path.read_text(encoding="utf-8"))

    assert "Wrote graph:" in output
    assert len(graph["nodes"]) == 6
    assert {"id": "Alpha.md", "title": "Alpha", "tags": ["project"]} in graph["nodes"]
    assert {"from": "Index.md", "to": "Alpha.md", "type": "wikilink"} in graph["edges"]
    assert {"from": "Beta.md", "to": "Alpha.md", "type": "wikilink"} in graph["edges"]
    assert not any(edge["to"] == "Alphaa.md" for edge in graph["edges"])
