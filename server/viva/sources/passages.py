"""Cuts files into passages: pieces that make sense on their own and know their line numbers.

Cutting every 500 letters would split functions in half. So code is cut between functions, and documents
between headings. Small neighbours are put together, and only what is still too long is cut by length.
"""

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass

from .files import SourceFile
from .secrets import hide_secrets

MAX_LINES = 60
MAX_CHARS = 2_600


@dataclass(frozen=True)
class Passage:
    path: str
    start: int  # the first line, counted from 1
    end: int  # the last line, included
    title: str  # the function or heading it's about
    text: str
    is_code: bool
    about: str = ""  # the comment at the top of the file. It says what all of this is for

    @property
    def place(self) -> str:
        return f"{self.path}:{self.start}-{self.end}"


_HEADING = re.compile(r"#{1,4}\s+(.+)")
_FENCE = re.compile(r"\s*(```|~~~)")
_NAME = re.compile(
    r"""^\s*(?:(?:export|default|public|private|protected|static|async|final|abstract|pub|unsafe)\s+)*
        (?:def|class|function\*?|func|fn|interface|enum|struct|trait|impl|type|const|let|var|CREATE\s+TABLE)\s+
        (?:\([^)]*\)\s*)?([A-Za-z_$][\w$]*)""",
    re.X | re.I,
)
_ROUTE = re.compile(r"""^\s*(?:\w+)\.(get|post|put|patch|delete)\(\s*['"`]([^'"`]+)""")


def _python_cuts(text: str) -> set[int] | None:
    """The lines (from 0) where something new begins, or None if this isn't valid Python."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    cuts = set()

    def add(node) -> None:
        first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
        cuts.add(first - 1)

    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            add(node)
            if isinstance(node, ast.ClassDef) and (node.end_lineno or 0) - node.lineno > MAX_LINES:
                for inner in node.body:
                    if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef):
                        add(inner)
    return cuts


def _markdown_cuts(lines: list[str]) -> set[int]:
    cuts, in_code = set(), False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            in_code = not in_code
        elif not in_code and _HEADING.match(line):
            cuts.add(i)
    return cuts


def _blank_line_cuts(lines: list[str]) -> set[int]:
    """Works for most languages: something new begins at the left edge after an empty line."""
    return {
        i
        for i, line in enumerate(lines)
        if i and line[:1].strip() and line[0] not in ")}]" and not lines[i - 1].strip()
    }


def _title(lines: list[str], path: str) -> str:
    for line in lines:
        if match := _HEADING.match(line) if path.endswith(".md") else _ROUTE.match(line):
            return match[1] if path.endswith(".md") else f"{match[1].upper()} {match[2]}"
        if match := _NAME.match(line):
            return match[1]
    return path.rsplit("/", 1)[-1]


def _size(lines: list[str]) -> int:
    return sum(len(line) + 1 for line in lines)


def _fits(lines: list[str]) -> bool:
    return len(lines) <= MAX_LINES and _size(lines) <= MAX_CHARS


def _split_long(lines: list[str], start: int) -> Iterable[tuple[int, int]]:
    """Cuts a piece that is too long, at the last empty line that fits if there is one."""
    begin = start
    while begin < start + len(lines):
        rest = lines[begin - start :]
        size = count = 0
        while count < len(rest) and count < MAX_LINES and size + len(rest[count]) + 1 <= MAX_CHARS:
            size += len(rest[count]) + 1
            count += 1
        count = max(count, 1)
        if count < len(rest):
            empty = [i for i in range(count // 2, count) if not rest[i].strip()]
            count = empty[-1] + 1 if empty else count
        yield begin, begin + count
        begin += count


_COMMENT = re.compile(r"""\s*(//|\#|/?\*|\"{3}|'{3}|--|<!--)""", re.X)


def _about(lines: list[str]) -> str:
    """The comment at the top of a file, up to 300 letters."""
    found: list[str] = []
    inside = False  # a Python docstring goes on without a sign on every line
    for line in lines[:20]:
        if inside or _COMMENT.match(line):
            if line.count('"""') == 1 or line.count("'''") == 1:
                inside = not inside
            found.append(re.sub(r"^[\s/*#\"'<!-]+|[\s*/\"'>-]+$", "", line))
            if not inside and line.rstrip().endswith(("*/", '"""', "'''")):
                break
        elif found:
            break
    return " ".join(filter(None, found))[:300]


def split(file: SourceFile) -> list[Passage]:
    lines = file.text.split("\n")
    about = _about(lines) if file.is_code else ""
    path = file.path
    cuts = None
    if path.endswith(".py"):
        cuts = _python_cuts(file.text)
    elif path.endswith(".md"):
        cuts = _markdown_cuts(lines)
    if cuts is None:
        cuts = _blank_line_cuts(lines)
    edges = sorted({0, *cuts, len(lines)})

    # Neighbours go together while they are small, so that three one-line functions become one passage
    ranges: list[tuple[int, int]] = []
    for begin, end in zip(edges, edges[1:], strict=False):
        small = ranges and _size(lines[ranges[-1][0] : ranges[-1][1]]) < MAX_CHARS // 4
        if small and _fits(lines[ranges[-1][0] : end]):
            ranges[-1] = (ranges[-1][0], end)
        elif _fits(lines[begin:end]):
            ranges.append((begin, end))
        else:
            ranges += _split_long(lines[begin:end], begin)

    passages = []
    for begin, end in ranges:
        while begin < end and not lines[begin].strip():
            begin += 1
        while end > begin and not lines[end - 1].strip():
            end -= 1
        if begin < end:
            body = lines[begin:end]
            passages.append(Passage(path, begin + 1, end, _title(body, path), "\n".join(body), file.is_code, about))
    return passages


def make_passages(files: Iterable[SourceFile]) -> tuple[list[Passage], int]:
    """All passages of a project, and how many secrets were hidden in it."""
    passages, secrets = [], 0
    for file in files:
        text, found = hide_secrets(file.text)
        secrets += found
        passages += split(SourceFile(file.path, text))
    return passages, secrets
