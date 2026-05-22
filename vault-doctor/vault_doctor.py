#!/usr/bin/env python3
"""Scan and repair common health issues in an Obsidian vault."""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import sys
from typing import Any


DEFAULT_VAULT = Path("~/Obsidian")
FRONTMATTER_DELIMITERS = {"---", "..."}
WIKILINK_RE = re.compile(r"\[\[([^\[\]\n]+?)\]\]")
TOKEN_RE = re.compile(r"[a-z0-9]+")
FUZZY_THRESHOLD = 0.85


@dataclass
class FrontMatter:
    exists: bool
    opener: str
    closer: str
    raw: str
    data: dict[str, Any]
    body_start: int


@dataclass
class WikiLink:
    source_path: str
    raw_content: str
    target: str
    heading: str
    alias: str | None
    start: int
    end: int


@dataclass
class Note:
    path: Path
    rel_path: str
    title: str
    text: str
    frontmatter: FrontMatter
    body: str
    links: list[WikiLink]
    tags: list[str]
    aliases: list[str]


@dataclass
class VaultIndex:
    vault: Path
    notes: list[Note]
    notes_by_rel: dict[str, Note]
    by_stem: dict[str, list[Note]]
    by_filename: dict[str, list[Note]]
    by_rel_no_ext: dict[str, Note]
    by_alias: dict[str, list[Note]]


@dataclass
class BrokenLink:
    source: Note
    link: WikiLink


@dataclass
class HealthReport:
    broken_links: list[BrokenLink]
    orphan_notes: list[Note]
    missing_tags: list[Note]
    missing_frontmatter: list[Note]
    duplicate_filenames: dict[str, list[Note]]
    empty_notes: list[Note]
    suggestions: dict[str, list[tuple[Note, float]]]
    edges: list[dict[str, str]]
    inbound: dict[str, set[str]]


@dataclass
class FileChange:
    path: Path
    rel_path: str
    actions: list[str]
    new_text: str


@dataclass
class FuzzyMatch:
    note: Note
    replacement_target: str
    score: float


def color(text: str, code: str) -> str:
    if sys.stdout.isatty():
        return f"\033[{code}m{text}\033[0m"
    return text


def normalize_key(value: str) -> str:
    value = value.strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    value = re.sub(r"/+", "/", value)
    if value.lower().endswith(".md"):
        value = value[:-3]
    return value.lower()


def fuzzy_key(value: str) -> str:
    return " ".join(TOKEN_RE.findall(normalize_key(value)))


def title_tokens(value: str) -> set[str]:
    return set(TOKEN_RE.findall(value.lower()))


def strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def split_inline_list(value: str) -> list[str]:
    inner = value.strip()[1:-1].strip()
    if not inner:
        return []

    items: list[str] = []
    current: list[str] = []
    quote: str | None = None
    for char in inner:
        if quote:
            current.append(char)
            if char == quote:
                quote = None
        elif char in {"'", '"'}:
            quote = char
            current.append(char)
        elif char == ",":
            item = "".join(current).strip()
            if item:
                items.append(strip_quotes(item))
            current = []
        else:
            current.append(char)

    item = "".join(current).strip()
    if item:
        items.append(strip_quotes(item))
    return items


def parse_scalar(value: str) -> Any:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        return split_inline_list(value)
    return strip_quotes(value)


def parse_frontmatter_data(raw: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in line:
            i += 1
            continue

        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            i += 1
            continue

        if value:
            data[key] = parse_scalar(value)
            i += 1
            continue

        items: list[str] = []
        j = i + 1
        while j < len(lines):
            candidate = lines[j].strip()
            if not candidate or candidate.startswith("#"):
                j += 1
                continue
            if candidate.startswith("- "):
                items.append(strip_quotes(candidate[2:].strip()))
                j += 1
                continue
            break

        data[key] = items if items else ""
        i = j if items else i + 1

    return data


def split_frontmatter(text: str) -> FrontMatter:
    lines = text.splitlines(keepends=True)
    if not lines:
        return FrontMatter(False, "", "", "", {}, 0)

    opener = lines[0].strip()
    if opener not in FRONTMATTER_DELIMITERS:
        return FrontMatter(False, "", "", "", {}, 0)

    offset = len(lines[0])
    for index, line in enumerate(lines[1:], start=1):
        closer = line.strip()
        if closer in FRONTMATTER_DELIMITERS:
            body_start = offset + len(line)
            raw = "".join(lines[1:index])
            return FrontMatter(
                True,
                opener,
                closer,
                raw,
                parse_frontmatter_data(raw),
                body_start,
            )
        offset += len(line)

    return FrontMatter(False, "", "", "", {}, 0)


def get_field(data: dict[str, Any], field_name: str) -> Any:
    field_name = field_name.lower()
    for key, value in data.items():
        if key.lower() == field_name:
            return value
    return None


def has_field(data: dict[str, Any], field_name: str) -> bool:
    field_name = field_name.lower()
    return any(key.lower() == field_name for key in data)


def normalize_tags(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else split_loose_list(str(value))
    tags: list[str] = []
    for item in values:
        tag = strip_quotes(str(item)).strip().lstrip("#")
        if tag:
            tags.append(tag)
    return tags


def normalize_aliases(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [str(value)]
    aliases: list[str] = []
    for item in values:
        alias = strip_quotes(str(item)).strip()
        if alias:
            aliases.append(alias)
    return aliases


def split_loose_list(value: str) -> list[str]:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        return split_inline_list(value)
    if "," in value:
        return [item.strip() for item in value.split(",")]
    return [value]


def inline_code_spans(line: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start: int | None = None
    index = 0
    while index < len(line):
        if line[index] != "`":
            index += 1
            continue

        run_start = index
        while index < len(line) and line[index] == "`":
            index += 1

        if start is None:
            start = run_start
        else:
            spans.append((start, index))
            start = None

    if start is not None:
        spans.append((start, len(line)))
    return spans


def overlaps_any(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end in spans)


def parse_wikilink_content(content: str) -> tuple[str, str, str | None]:
    target_part, separator, alias = content.partition("|")
    target_part = target_part.strip()
    heading = ""

    if "#" in target_part:
        target, heading_part = target_part.split("#", 1)
        target_part = target.strip()
        heading = f"#{heading_part.strip()}"

    return target_part, heading, alias.strip() if separator else None


def extract_wikilinks(body: str, body_offset: int, source_rel: str) -> list[WikiLink]:
    links: list[WikiLink] = []
    in_code_block = False
    line_start = body_offset

    for line in body.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            line_start += len(line)
            continue

        if not in_code_block:
            code_spans = inline_code_spans(line)
            for match in WIKILINK_RE.finditer(line):
                if overlaps_any(match.start(), match.end(), code_spans):
                    continue
                raw_content = match.group(1)
                target, heading, alias = parse_wikilink_content(raw_content)
                links.append(
                    WikiLink(
                        source_rel,
                        raw_content,
                        target,
                        heading,
                        alias,
                        line_start + match.start(),
                        line_start + match.end(),
                    )
                )

        line_start += len(line)

    return links


def load_note(path: Path, vault: Path) -> Note:
    text = path.read_text(encoding="utf-8", errors="replace")
    frontmatter = split_frontmatter(text)
    body = text[frontmatter.body_start :] if frontmatter.exists else text
    rel_path = path.relative_to(vault).as_posix()
    title = path.stem
    links = extract_wikilinks(body, frontmatter.body_start if frontmatter.exists else 0, rel_path)
    tags = normalize_tags(get_field(frontmatter.data, "tags"))
    aliases = normalize_aliases(get_field(frontmatter.data, "aliases"))
    return Note(path, rel_path, title, text, frontmatter, body, links, tags, aliases)


def build_vault_index(vault: Path) -> VaultIndex:
    vault = vault.expanduser().resolve()
    note_paths = sorted(vault.rglob("*.md"), key=lambda path: path.relative_to(vault).as_posix().lower())
    notes = [load_note(path, vault) for path in note_paths]

    notes_by_rel: dict[str, Note] = {}
    by_stem: dict[str, list[Note]] = defaultdict(list)
    by_filename: dict[str, list[Note]] = defaultdict(list)
    by_rel_no_ext: dict[str, Note] = {}
    by_alias: dict[str, list[Note]] = defaultdict(list)

    for note in notes:
        notes_by_rel[note.rel_path] = note
        by_stem[normalize_key(note.title)].append(note)
        by_filename[note.path.name.lower()].append(note)
        by_rel_no_ext[normalize_key(note.rel_path[:-3])] = note
        for alias in note.aliases:
            by_alias[normalize_key(alias)].append(note)

    return VaultIndex(
        vault,
        notes,
        notes_by_rel,
        dict(by_stem),
        dict(by_filename),
        by_rel_no_ext,
        dict(by_alias),
    )


def dedupe_notes(notes: list[Note]) -> list[Note]:
    seen: set[str] = set()
    result: list[Note] = []
    for note in notes:
        if note.rel_path in seen:
            continue
        seen.add(note.rel_path)
        result.append(note)
    return result


def resolve_link(link: WikiLink, index: VaultIndex) -> list[Note]:
    if not link.target and link.heading:
        source = index.notes_by_rel.get(link.source_path)
        return [source] if source else []

    key = normalize_key(link.target)
    if not key:
        return []

    matches: list[Note] = []
    if "/" in key:
        exact = index.by_rel_no_ext.get(key)
        if exact:
            matches.append(exact)
    else:
        matches.extend(index.by_stem.get(key, []))
        matches.extend(index.by_alias.get(key, []))
        exact = index.by_rel_no_ext.get(key)
        if exact:
            matches.append(exact)

    return dedupe_notes(matches)


def jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 0.0
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def note_similarity(left: Note, right: Note) -> float:
    left_tags = {tag.lower() for tag in left.tags}
    right_tags = {tag.lower() for tag in right.tags}
    tag_score = jaccard(left_tags, right_tags)
    token_score = jaccard(title_tokens(left.title), title_tokens(right.title))
    return (0.65 * tag_score) + (0.35 * token_score)


def build_suggestions(orphans: list[Note], notes: list[Note]) -> dict[str, list[tuple[Note, float]]]:
    suggestions: dict[str, list[tuple[Note, float]]] = {}
    for orphan in orphans:
        candidates = [
            (candidate, note_similarity(orphan, candidate))
            for candidate in notes
            if candidate.rel_path != orphan.rel_path
        ]
        candidates.sort(key=lambda item: (-item[1], item[0].rel_path.lower()))
        suggestions[orphan.rel_path] = candidates[:3]
    return suggestions


def analyze_vault(index: VaultIndex) -> HealthReport:
    broken_links: list[BrokenLink] = []
    inbound: dict[str, set[str]] = defaultdict(set)
    edges: list[dict[str, str]] = []

    for note in index.notes:
        for link in note.links:
            matches = resolve_link(link, index)
            if not matches:
                broken_links.append(BrokenLink(note, link))
                continue
            for target in matches:
                edges.append({"from": note.rel_path, "to": target.rel_path, "type": "wikilink"})
                if target.rel_path != note.rel_path:
                    inbound[target.rel_path].add(note.rel_path)

    missing_tags = [note for note in index.notes if not has_field(note.frontmatter.data, "tags")]
    missing_frontmatter = [note for note in index.notes if not note.frontmatter.exists]
    duplicate_filenames = {
        filename: notes
        for filename, notes in index.by_filename.items()
        if len(notes) > 1
    }
    empty_notes = [note for note in index.notes if len(note.body.strip()) < 50]
    orphan_notes = [note for note in index.notes if not inbound.get(note.rel_path)]
    suggestions = build_suggestions(orphan_notes, index.notes)

    return HealthReport(
        broken_links,
        orphan_notes,
        missing_tags,
        missing_frontmatter,
        duplicate_filenames,
        empty_notes,
        suggestions,
        edges,
        dict(inbound),
    )


def format_note_list(notes: list[Note]) -> list[str]:
    if not notes:
        return ["  OK"]
    return [f"  - {note.rel_path}" for note in notes]


def format_report(index: VaultIndex, report: HealthReport) -> str:
    duplicate_file_count = len(report.duplicate_filenames)
    lines = [
        color("Vault Doctor Report", "1"),
        f"Vault: {index.vault}",
        f"Notes: {len(index.notes)}",
        "",
        color("Counts", "1"),
        f"  Broken wikilinks: {len(report.broken_links)}",
        f"  Orphan notes: {len(report.orphan_notes)}",
        f"  Missing tags: {len(report.missing_tags)}",
        f"  Missing frontmatter: {len(report.missing_frontmatter)}",
        f"  Duplicate filenames: {duplicate_file_count}",
        f"  Empty notes: {len(report.empty_notes)}",
    ]

    lines.extend(["", color("Broken Wikilinks", "1")])
    if report.broken_links:
        for broken in report.broken_links:
            lines.append(f"  - {broken.source.rel_path}: [[{broken.link.raw_content}]]")
    else:
        lines.append("  OK")

    lines.extend(["", color("Orphan Notes", "1")])
    lines.extend(format_note_list(report.orphan_notes))

    lines.extend(["", color("Missing Tags", "1")])
    lines.extend(format_note_list(report.missing_tags))

    lines.extend(["", color("Missing Frontmatter", "1")])
    lines.extend(format_note_list(report.missing_frontmatter))

    lines.extend(["", color("Duplicate Filenames", "1")])
    if report.duplicate_filenames:
        for filename, notes in sorted(report.duplicate_filenames.items()):
            lines.append(f"  - {filename}")
            for note in sorted(notes, key=lambda item: item.rel_path.lower()):
                lines.append(f"    - {note.rel_path}")
    else:
        lines.append("  OK")

    lines.extend(["", color("Empty Notes", "1")])
    lines.extend(format_note_list(report.empty_notes))

    lines.extend(["", color("Orphan Suggestions", "1")])
    if report.orphan_notes:
        for orphan in report.orphan_notes:
            suggestions = report.suggestions.get(orphan.rel_path, [])
            if not suggestions:
                lines.append(f"  - {orphan.rel_path}: no suggestions")
                continue
            formatted = ", ".join(
                f"{candidate.rel_path} ({score:.2f})"
                for candidate, score in suggestions
            )
            lines.append(f"  - {orphan.rel_path}: {formatted}")
    else:
        lines.append("  OK")

    return "\n".join(lines)


def format_mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")


def format_frontmatter_value(value: str) -> str:
    escaped = value.replace('"', '\\"')
    return f'"{escaped}"'


def frontmatter_additions(note: Note) -> list[tuple[str, str]]:
    mtime = format_mtime(note.path)
    additions: list[tuple[str, str]] = []
    if not has_field(note.frontmatter.data, "tags"):
        additions.append(("tags", "[]"))
    if not has_field(note.frontmatter.data, "created"):
        additions.append(("created", format_frontmatter_value(mtime)))
    if not has_field(note.frontmatter.data, "modified"):
        additions.append(("modified", format_frontmatter_value(mtime)))
    return additions


def render_with_frontmatter(note: Note, body: str, additions: list[tuple[str, str]]) -> str:
    if note.frontmatter.exists:
        raw = note.frontmatter.raw
        if raw and not raw.endswith(("\n", "\r")):
            raw += "\n"
        for key, value in additions:
            raw += f"{key}: {value}\n"
        return f"---\n{raw}---\n{body}"

    if not additions:
        return body

    raw = "".join(f"{key}: {value}\n" for key, value in additions)
    return f"---\n{raw}---\n{body}"


def best_fuzzy_match(target: str, index: VaultIndex) -> FuzzyMatch | None:
    target_key = fuzzy_key(target)
    if not target_key:
        return None

    best: FuzzyMatch | None = None
    target_has_folder = "/" in normalize_key(target)

    for note in index.notes:
        rel_without_ext = note.rel_path[:-3]
        candidate_values = [note.title, rel_without_ext, *note.aliases]
        for candidate in candidate_values:
            candidate_key = fuzzy_key(candidate)
            if not candidate_key:
                continue
            score = SequenceMatcher(None, target_key, candidate_key).ratio()
            if best is None or score > best.score:
                replacement = rel_without_ext if target_has_folder else note.title
                best = FuzzyMatch(note, replacement, score)

    if best and best.score > FUZZY_THRESHOLD:
        return best
    return None


def replacement_content(link: WikiLink, replacement_target: str) -> str:
    alias = f"|{link.alias}" if link.alias is not None else ""
    return f"{replacement_target}{link.heading}{alias}"


def apply_body_replacements(
    body: str,
    body_start: int,
    replacements: list[tuple[int, int, str]],
) -> str:
    for start, end, replacement in sorted(replacements, key=lambda item: item[0], reverse=True):
        rel_start = start - body_start
        rel_end = end - body_start
        body = body[:rel_start] + replacement + body[rel_end:]
    return body


def collect_file_changes(index: VaultIndex, report: HealthReport) -> list[FileChange]:
    replacements_by_file: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)

    for broken in report.broken_links:
        match = best_fuzzy_match(broken.link.target, index)
        if not match:
            continue
        new_content = replacement_content(broken.link, match.replacement_target)
        old_link = f"[[{broken.link.raw_content}]]"
        new_link = f"[[{new_content}]]"
        replacements_by_file[broken.source.rel_path].append(
            (
                broken.link.start,
                broken.link.end,
                new_link,
                f"rewrite {old_link} -> {new_link} ({match.score:.2f})",
            )
        )

    changes: list[FileChange] = []
    for note in index.notes:
        additions = frontmatter_additions(note)
        body_start = note.frontmatter.body_start if note.frontmatter.exists else 0
        replacements = replacements_by_file.get(note.rel_path, [])
        body = apply_body_replacements(
            note.body,
            body_start,
            [(start, end, new_text) for start, end, new_text, _action in replacements],
        )

        actions: list[str] = []
        if note.frontmatter.exists and (note.frontmatter.opener != "---" or note.frontmatter.closer != "---"):
            actions.append("standardize frontmatter delimiters")
        for key, value in additions:
            actions.append(f"add {key}: {value}")
        actions.extend(action for _start, _end, _new_text, action in replacements)

        new_text = render_with_frontmatter(note, body, additions)
        if actions and new_text != note.text:
            changes.append(FileChange(note.path, note.rel_path, actions, new_text))

    return changes


def print_changes(changes: list[FileChange], dry_run: bool) -> None:
    action_count = sum(len(change.actions) for change in changes)
    mode = "would change" if dry_run else "safe changes"
    print(f"{len(changes)} file(s), {action_count} {mode}.")
    for change in changes:
        print(f"  - {change.rel_path}")
        for action in change.actions:
            print(f"    - {action}")


def write_changes(changes: list[FileChange]) -> None:
    for change in changes:
        change.path.write_text(change.new_text, encoding="utf-8")


def graph_payload(index: VaultIndex, report: HealthReport) -> dict[str, list[dict[str, Any]]]:
    nodes = [
        {"id": note.rel_path, "title": note.title, "tags": note.tags}
        for note in sorted(index.notes, key=lambda item: item.rel_path.lower())
    ]
    edges = sorted(report.edges, key=lambda item: (item["from"].lower(), item["to"].lower()))
    return {"nodes": nodes, "edges": edges}


def validate_vault(path: str) -> Path | None:
    vault = Path(path).expanduser()
    if not vault.exists():
        print(f"Vault does not exist: {vault}", file=sys.stderr)
        return None
    if not vault.is_dir():
        print(f"Vault is not a directory: {vault}", file=sys.stderr)
        return None
    return vault.resolve()


def cmd_scan(args: argparse.Namespace) -> int:
    vault = validate_vault(args.vault)
    if vault is None:
        return 2
    index = build_vault_index(vault)
    report = analyze_vault(index)
    print(format_report(index, report))
    return 0


def cmd_fix(args: argparse.Namespace) -> int:
    vault = validate_vault(args.vault)
    if vault is None:
        return 2
    index = build_vault_index(vault)
    report = analyze_vault(index)
    changes = collect_file_changes(index, report)

    print_changes(changes, args.dry_run)
    if not changes:
        return 0
    if args.dry_run:
        print("Dry run only; no files written.")
        return 0

    if not args.yes:
        try:
            answer = input("Apply these changes? [y/N] ")
        except EOFError:
            print("No confirmation received; aborting.", file=sys.stderr)
            return 1
        if answer.strip().lower() not in {"y", "yes"}:
            print("Aborted; no files written.")
            return 1

    write_changes(changes)
    print(f"Wrote {len(changes)} file(s).")
    return 0


def cmd_graph(args: argparse.Namespace) -> int:
    vault = validate_vault(args.vault)
    if vault is None:
        return 2
    index = build_vault_index(vault)
    report = analyze_vault(index)
    out_path = Path(args.out).expanduser() if args.out else vault / ".vault-graph.json"
    if not out_path.is_absolute():
        out_path = Path.cwd() / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = graph_payload(index, report)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote graph: {out_path} ({len(payload['nodes'])} nodes, {len(payload['edges'])} edges)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan and safely repair an Obsidian vault.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan = subparsers.add_parser("scan", help="report vault health without writing changes")
    scan.add_argument("--vault", default=str(DEFAULT_VAULT), help="path to the vault (default: ~/Obsidian)")
    scan.set_defaults(func=cmd_scan)

    fix = subparsers.add_parser("fix", help="apply safe automatic fixes")
    fix.add_argument("--vault", default=str(DEFAULT_VAULT), help="path to the vault (default: ~/Obsidian)")
    fix.add_argument("--dry-run", action="store_true", help="show changes without writing")
    fix.add_argument("--yes", action="store_true", help="apply without interactive confirmation")
    fix.set_defaults(func=cmd_fix)

    graph = subparsers.add_parser("graph", help="export the vault link graph as JSON")
    graph.add_argument("--vault", default=str(DEFAULT_VAULT), help="path to the vault (default: ~/Obsidian)")
    graph.add_argument("--out", help="output file (default: <vault>/.vault-graph.json)")
    graph.set_defaults(func=cmd_graph)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
