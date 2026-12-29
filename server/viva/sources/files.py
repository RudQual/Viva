"""Reads the text files of a project from a folder, a zip file or GitHub.

Uploads come from strangers, so nothing is ever unpacked to the disk or run. Files are read in memory, with
a limit on how many and how big.
"""

import io
import os
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import httpx
from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_FILES = 600
MAX_FILE_BYTES = 300_000
MAX_PDF_BYTES = 8_000_000
MAX_PDF_PAGES = 200
MAX_TOTAL_BYTES = 12_000_000
MAX_ZIP_BYTES = 40_000_000
MAX_LINE = 1_000  # longer lines mean generated code, like a minified script

CODE = set(
    ".py .js .jsx .ts .tsx .mjs .cjs .java .kt .go .rs .c .h .cpp .hpp .cs .rb .php .swift .scala .sql .sh "
    ".html .css .scss .vue .svelte .yml .yaml .toml .tf".split()
)
DOCS = {".md", ".txt", ".rst", ".pdf"}
NAMES = {"Dockerfile", "Makefile", "Jenkinsfile", "Procfile"}

SKIP_FOLDERS = set(
    "node_modules .git .venv venv env dist build out target vendor __pycache__ .next coverage .idea .vscode "
    "site-packages bower_components __MACOSX".split()
)
SKIP_FILES = re.compile(r"(^\.env|[-.]lock$|lock\.(json|yaml)$|\.min\.(js|css)$|\.map$|^id_rsa|\.pem$|\.key$)", re.I)


class SourceError(Exception):
    """Something about the upload that the person should know and can fix."""


@dataclass(frozen=True)
class SourceFile:
    path: str
    text: str

    @property
    def is_code(self) -> bool:
        return PurePosixPath(self.path.split("#")[0]).suffix not in DOCS


def wanted(path: str) -> bool:
    parts = PurePosixPath(path)
    if any(part in SKIP_FOLDERS for part in parts.parts[:-1]) or SKIP_FILES.search(parts.name):
        return False
    return parts.suffix.lower() in CODE | DOCS or parts.name in NAMES


def _limit(path: str) -> int:
    return MAX_PDF_BYTES if path.lower().endswith(".pdf") else MAX_FILE_BYTES


def _pdf_pages(path: str, data: bytes) -> Iterator[SourceFile]:
    try:
        for number, page in enumerate(PdfReader(io.BytesIO(data)).pages[:MAX_PDF_PAGES], start=1):
            text = page.extract_text() or ""
            if text.strip():
                yield SourceFile(f"{path}#page={number}", text)
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as error:
        raise SourceError(f"{path} can't be read. Is it a normal PDF?") from error


def decode(path: str, data: bytes) -> list[SourceFile]:
    """The text of one file, or nothing if it isn't text a person wrote."""
    if path.lower().endswith(".pdf"):
        return list(_pdf_pages(path, data))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\0" in text or not text.strip() or max(map(len, text.split("\n"))) > MAX_LINE:
        return []
    return [SourceFile(path, text)]


def _collect(entries: Iterator[tuple[str, bytes]]) -> list[SourceFile]:
    files: list[SourceFile] = []
    total = 0
    for count, (path, data) in enumerate(entries, start=1):
        total += len(data)
        if count > MAX_FILES or total > MAX_TOTAL_BYTES:
            raise SourceError(
                f"That's too much to read: at most {MAX_FILES} files and {MAX_TOTAL_BYTES // 1_000_000} MB. "
                "Upload only the part you want to talk about."
            )
        files += decode(path, data)
    if not files:
        raise SourceError("There is no code or text in there that I can read.")
    return files


def read_folder(folder: Path) -> list[SourceFile]:
    root = folder.resolve()

    def entries() -> Iterator[tuple[str, bytes]]:
        for folder, folders, names in os.walk(root):  # doesn't follow links to other folders
            folders[:] = sorted(set(folders) - SKIP_FOLDERS)  # don't even look inside node_modules
            for path in (Path(folder, name) for name in sorted(names)):
                name = path.relative_to(root).as_posix()
                # A link could point to a file outside of the folder
                if wanted(name) and path.is_file() and not path.is_symlink():
                    if path.stat().st_size <= _limit(name):
                        yield name, path.read_bytes()

    return _collect(entries())


def read_zip(data: bytes) -> list[SourceFile]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise SourceError("That isn't a zip file.") from error

    names = [info for info in archive.infolist() if not info.is_dir()]
    # GitHub and most tools put everything into one folder. Its name says nothing, so it's left out
    first = {info.filename.split("/")[0] for info in names}
    strip = f"{first.pop()}/" if len(first) == 1 and all("/" in info.filename for info in names) else ""

    def entries() -> Iterator[tuple[str, bytes]]:
        for info in names:
            name = info.filename.removeprefix(strip)
            if not wanted(name):
                continue
            limit = _limit(name)
            try:
                # The size written in a zip can be a lie, so reading stops at the limit whatever it says
                with archive.open(info) as file:
                    content = file.read(limit + 1)
            except (RuntimeError, zipfile.BadZipFile, NotImplementedError, OSError, EOFError) as error:
                raise SourceError(f"{name} can't be unpacked. Zip files with a password don't work.") from error
            if len(content) <= limit:
                yield name, content

    return _collect(entries())


GITHUB = re.compile(r"(?:https?://)?(?:www\.)?github\.com/([\w.-]{1,39})/([\w.-]{1,100}?)(?:\.git)?/?", re.ASCII)


def read_github(link: str, client: httpx.Client | None = None) -> list[SourceFile]:
    """Reads a public repository. Only github.com, so the server can't be sent to other addresses."""
    match = GITHUB.fullmatch(link.strip())
    if not match or set(match[1]) <= {"."} or set(match[2]) <= {"."}:
        raise SourceError("Write the link like this: https://github.com/name/project")
    url = f"https://codeload.github.com/{match[1]}/{match[2]}/zip/HEAD"
    client = client or httpx.Client(timeout=30, follow_redirects=False)
    data = bytearray()
    try:
        with client, client.stream("GET", url) as response:
            if response.status_code != 200:
                raise SourceError("I can't find that project. Is it public?")
            for part in response.iter_bytes():
                data += part
                if len(data) > MAX_ZIP_BYTES:
                    raise SourceError(f"That project is bigger than {MAX_ZIP_BYTES // 1_000_000} MB.")
    except httpx.HTTPError as error:
        raise SourceError("GitHub didn't answer. Try again in a minute.") from error
    return read_zip(bytes(data))
