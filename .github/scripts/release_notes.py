"""Print the GitHub release notes of one version, taken from CHANGELOG.md. release.yml runs it.

    python .github/scripts/release_notes.py 0.1.0 [CHANGELOG.md]

The notes are the version's section, from its `## [0.1.0]` heading to the next one, then its compare link from the
bottom of the changelog. The changelog wraps lines at 120 characters, but GitHub shows every newline in release notes
as a line break, so each paragraph and list item is joined back into one line. Exits with 1, printing nothing to
stdout, when the changelog has no section for the version or the section is empty.
"""

import re
import sys
from pathlib import Path

# a link reference definition: `[0.1.0]: https://github.com/.../compare/v0.0.1...v0.1.0`
LINK = re.compile(r"^\[(?P<name>[^\]]+)\]:\s*(?P<url>\S+)\s*$")
# a line that starts a new block rather than continuing the one above: a heading or a list item
BLOCK_START = re.compile(r"^(#{1,6} |[-*+] |\d+\. )")


def section(changelog: str, version: str) -> list[str]:
    """The lines under `## [version]`, up to the next `## [` heading or the link definitions at the bottom."""
    lines: list[str] = []
    inside = False
    for line in changelog.splitlines():
        if line.startswith("## ["):
            if inside:
                break
            inside = line.startswith(f"## [{version}]")
        elif inside:
            if LINK.match(line):
                break
            lines.append(line)
    return lines


def unwrap(lines: list[str]) -> list[str]:
    """Join the wrapped lines of each paragraph and list item; headings, blank lines and code blocks stay as they are."""
    out: list[str] = []
    joinable = False
    fenced = False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append(line)
            joinable = False
        elif fenced:
            out.append(line)
        elif not line.strip():
            out.append("")
            joinable = False
        elif joinable and not BLOCK_START.match(line.lstrip()):
            out[-1] += " " + line.strip()
        else:
            out.append(line.rstrip())
            joinable = not line.startswith("#")
    return out


def notes(changelog: str, version: str) -> str | None:
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(unwrap(section(changelog, version)))).strip()
    if not body:
        return None
    links = {m["name"]: m["url"] for line in changelog.splitlines() if (m := LINK.match(line))}
    # the first version links to its tag, not to a comparison: nothing to add then
    if "/compare/" in links.get(version, ""):
        body += f"\n\n**Full changelog:** {links[version]}"
    return body + "\n"


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    version = sys.argv[1]
    path = Path(sys.argv[2] if len(sys.argv) == 3 else "CHANGELOG.md")
    text = notes(path.read_text(encoding="utf-8"), version)
    if text is None:
        print(f"{path} has no notes for {version}: add a `## [{version}] - <date>` section first", file=sys.stderr)
        return 1
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
