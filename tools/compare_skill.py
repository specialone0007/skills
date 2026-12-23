"""Lists every sentence that a moved skill lost, changed, gained or put somewhere else.

    python tools/compare_skill.py skills/<name> [--against <commit>]

Compares the skill's Markdown files in the working folder with the ones in a commit (default:
HEAD), all files of the skill together, so a sentence may move from one file to another. Line
breaks do not count in prose; in a code block every line does. A kept sentence is listed too
when it follows another sentence than before, or stands in another list level after the same
one: an "Otherwise, stop." or a rule under "Never" means something else in another place.

The result is for a reader: a missing sentence must be a heading, a pointer or a rule that
gained its reason, an added one must be needed by the layout, and a moved one must still mean
the same. Exit 0 means the comparison ran, whatever it found.
"""
from __future__ import annotations

import argparse
import difflib
import re
import subprocess
import sys
import textwrap
from collections import Counter
from pathlib import Path
from typing import Optional, Tuple

FENCE = re.compile(r"\s*(`{3,}(?=[^`]*$)|~{3,})")
BLOCK = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s)|\n(?=\s*#)|(?<=\n)(?=#)")
SENTENCE = re.compile(r"(?<=[.?!)])\s+(?=[A-Z`$*\"\[])")


class Reader:
    """Splits a Markdown text into sentences, and the lines of its code blocks. Each comes with its
    step: None inside the same paragraph or list item, else how many list items ended before it."""

    def __init__(self) -> None:
        self.found: list[tuple[str, int | None]] = []
        self.items: list[int] = []  # Where the text of each open list item starts.

    def step(self, indent: int) -> int:
        ended = 0
        while self.items and indent < self.items[-1]:
            self.items.pop()
            ended += 1
        return ended

    def prose(self, text: str) -> None:
        for block in BLOCK.split(text):
            flat = " ".join(block.split())
            if not flat:
                continue
            first = next(line for line in block.expandtabs(4).split("\n") if line.strip())
            indent = len(first) - len(first.lstrip())
            if flat.startswith("#"):
                self.items, step = [], 0
            else:
                step = self.step(indent)
            marker = re.match(r"(?:[-*]|\d+\.)\s+", first.lstrip())
            if marker:
                self.items.append(indent + marker.end())
            flat = re.sub(r"^[-*]\s+", "", flat)
            # A number stays with its text: "at most 3." can wrap so that it looks like a list item.
            number = re.match(r"(?:#+ )?\d+\.\s+", flat)
            start = number.end() if number else 0
            parts = SENTENCE.split(flat[start:])
            parts[0] = flat[:start] + parts[0]
            self.found += [(part, step if n == 0 else None) for n, part in enumerate(parts) if part]

    def code(self, lines: list[str]) -> None:
        self.found += [(line.rstrip(), None) for line in textwrap.dedent("\n".join(lines)).split("\n") if line.strip()]


def sentences(text: str) -> list[tuple[str, int | None]]:
    reader = Reader()
    buffer: list[str] = []
    fence = ""
    for line in text.replace("\r\n", "\n").split("\n"):
        mark = FENCE.match(line)
        if fence and mark and mark[1].startswith(fence) and line.strip() == mark[1]:
            reader.code(buffer)
            reader.found.append((line.strip(), None))
            buffer, fence = [], ""
        elif not fence and mark:
            reader.prose("\n".join(buffer))
            opening = line.expandtabs(4)
            reader.found.append((line.strip(), reader.step(len(opening) - len(opening.lstrip()))))
            buffer, fence = [], mark[1]
        else:
            buffer.append(line)
    if fence:
        reader.code(buffer)
    else:
        reader.prose("\n".join(buffer))
    return reader.found


def git(folder: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True)
    if done.returncode:
        raise SystemExit(done.stderr.decode("utf-8", "replace").strip())
    return done.stdout


def old_files(folder: Path, commit: str) -> dict[str, bytes]:
    names = git(folder, "ls-tree", "-r", "-z", "--name-only", commit, "--", ".").decode("utf-8").split("\0")
    return {n: git(folder, "show", f"{commit}:./{n}") for n in names if n}


def new_files(folder: Path) -> dict[str, bytes]:
    names = git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ".")
    return {n: (folder / n).read_bytes() for n in names.decode("utf-8").split("\0") if n and (folder / n).is_file()}


def plain(sentence: str) -> str:
    """A heading without its level, number and capitals, so that a restyled one still counts as the same."""
    return re.sub(r"^#+ (?:step )?(?:\d+[.:]\s*)?", "# ", sentence.lower()) if sentence.startswith("#") else sentence


# The sentence before, and the step from it.
Place = Tuple[str, Optional[int]]


class Result:
    def __init__(self, old: dict[str, bytes], new: dict[str, bytes]) -> None:
        before, old_places = self.read(old)
        after, new_places = self.read(new)
        self.total = sum(before.values())
        # `elements` keeps repeats: a sentence that stood twice and stands once now is missing once.
        self.missing = list((before - after).elements())
        self.added = list((after - before).elements())
        self.moved = self.find_moved(old_places, new_places)
        self.changed = sorted(n for n in {*old, *new} if not n.endswith(".md") and self.differs(old, new, n))

    @staticmethod
    def read(files: dict[str, bytes]) -> tuple[Counter[str], dict[str, list[Place]]]:
        """How often every sentence is there, and the places where it stands."""
        count: Counter[str] = Counter()
        places: dict[str, list[Place]] = {}
        for name in sorted(files):
            if name.endswith(".md"):
                previous = f"(start of {name})"
                for sentence, step in sentences(files[name].decode("utf-8-sig")):
                    count[sentence] += 1
                    places.setdefault(sentence, []).append((previous, step))
                    previous = sentence
        return count, places

    @staticmethod
    def find_moved(old: dict[str, list[Place]], new: dict[str, list[Place]]) -> list[tuple[str, str, str]]:
        """(sentence, what it followed, what it follows now); the last two are the same when only its
        list level changed. Not listed: a sentence whose old neighbour was reworded, since `missing`
        shows that one, unless it now follows another old sentence."""
        old_text = {plain(s) for s in old} | {place[0] for places in old.values() for place in places}
        new_text = {plain(s) for s in new} | {place[0] for places in new.values() for place in places}
        moved = []
        for sentence, places in old.items():
            left = list(new.get(sentence, []))
            lost = []
            for previous, step in places:
                same = next((p for p in left if plain(p[0]) == plain(previous) and p[1] == step), None)
                if same:
                    left.remove(same)
                else:
                    lost.append(previous)
            # The same neighbour at another list level goes first, then the rest in order.
            lost.sort(key=lambda previous: all(plain(p[0]) != plain(previous) for p in left))
            for previous in lost[:len(left)]:
                now = next((p for p in left if plain(p[0]) == plain(previous)), left[0])
                left.remove(now)
                if plain(previous) in new_text or plain(now[0]) in old_text:
                    moved.append((sentence, previous, now[0]))
        return moved

    @staticmethod
    def differs(old: dict[str, bytes], new: dict[str, bytes], name: str) -> bool:
        if name not in old or name not in new:
            return True
        return old[name].replace(b"\r\n", b"\n") != new[name].replace(b"\r\n", b"\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--against", default="HEAD", metavar="COMMIT", help="the commit that holds the old text")
    options = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    old = old_files(options.folder, options.against)
    if not old:
        raise SystemExit(f"{options.against} has no files in {options.folder}")
    result = Result(old, new_files(options.folder))
    print(f"{result.total} old sentences, {result.total - len(result.missing)} kept word for word")
    print(f"\nmissing or changed: {len(result.missing)}")
    left = list(result.added)
    for sentence in result.missing:
        print(f"  - {sentence}")
        near = difflib.get_close_matches(sentence, left, 1, 0.6)
        if near:
            left.remove(near[0])
            print(f"    now: {near[0]}")
    print(f"\nadded: {len(left)}")
    for sentence in left:
        print(f"  + {sentence}")
    print(f"\nkept, but in another place: {len(result.moved)}")
    for sentence, previous, now in result.moved:
        print(f"  > {sentence}")
        print(f"    was after: {previous}")
        print("    still after it, at another list level" if plain(previous) == plain(now) else f"    now after: {now}")
    print(f"\nother files that differ: {', '.join(result.changed) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
