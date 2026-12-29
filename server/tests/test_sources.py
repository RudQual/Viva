import io
import zipfile

import httpx
import pytest

from viva.sources import files
from viva.sources.files import SourceError, SourceFile, read_folder, read_github, read_zip
from viva.sources.passages import MAX_CHARS, MAX_LINES, make_passages, split
from viva.sources.secrets import HIDDEN, hide_secrets


def zipped(entries: dict[str, str | bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return data.getvalue()


# ---- Files ----


def test_only_what_a_person_wrote_is_read():
    got = read_zip(
        zipped(
            {
                "app-main/src/app.py": "print(1)",
                "app-main/README.md": "# Hi",
                "app-main/Dockerfile": "FROM x",
                "app-main/node_modules/a/index.js": "x",
                "app-main/package-lock.json": "{}",
                "app-main/.env": "KEY=1",
                "app-main/logo.png": b"\x89PNG",
                "app-main/bundle.js": "a" * 5000,
                "app-main/broken.py": b"\xff\xfe\x00",
            }
        )
    )
    assert [f.path for f in got] == ["src/app.py", "README.md", "Dockerfile"]
    assert [f.is_code for f in got] == [True, False, True]


def test_windows_line_endings_dont_change_line_numbers():
    assert read_zip(zipped({"a.py": b"\xef\xbb\xbfa\r\nb"}))[0].text == "a\nb"


def test_a_zip_bomb_stops_at_the_limit(monkeypatch):
    big = zipped({f"{i}.txt": ("0" * 99 + "\n") * 2_900 for i in range(60)})
    assert len(big) < 100_000
    with pytest.raises(SourceError, match="too much"):
        read_zip(big)
    monkeypatch.setattr(files, "MAX_FILES", 3)
    with pytest.raises(SourceError, match="too much"):
        read_zip(zipped({f"{i}.py": "x" for i in range(4)}))


def test_things_that_arent_projects():
    with pytest.raises(SourceError, match="isn't a zip"):
        read_zip(b"hello")
    with pytest.raises(SourceError, match="no code"):
        read_zip(zipped({"a.png": "x"}))
    with pytest.raises(SourceError, match="can't be read"):
        read_zip(zipped({"a.pdf": "not a pdf"}))


def test_a_folder(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config.py").write_text("x = 1")
    assert [f.path for f in read_folder(tmp_path)] == ["src/a.py"]


def test_github_links():
    asked = []

    def answer(request):
        asked.append(str(request.url))
        return httpx.Response(200, content=zipped({"p-HEAD/a.py": "x = 1"}))

    def client():
        return httpx.Client(transport=httpx.MockTransport(answer))

    assert read_github("https://github.com/some-one/my.project.git", client())[0].path == "a.py"
    assert asked == ["https://codeload.github.com/some-one/my.project/zip/HEAD"]
    for link in [
        "http://localhost:8000/a/b",
        "https://github.com.evil.com/a/b",
        "https://evil.com/github.com/a/b",
        "https://github.com/../b",
        "https://github.com/a/b/../../c",
        "https://github.com/a",
        "https://x@github.com/a/b",
    ]:
        with pytest.raises(SourceError, match="like this"):
            read_github(link, client())
    assert len(asked) == 1


def test_a_private_project_is_explained():
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(404)))
    with pytest.raises(SourceError, match="public"):
        read_github("github.com/a/b", client)


# ---- Secrets ----


@pytest.mark.parametrize(
    "text",
    [
        "key = 'AKIA" + "ABCDEFGHIJKLMNOP'",
        "GEMINI=AIza" + "x" * 35,
        "x = 'ghp_" + "a1" * 20 + "'",
        "OPENAI: sk-proj-" + "a1B2" * 8,
        "GROQ=gsk_" + "a1" * 20,
        'mongoose.connect("mongodb+srv://rudra:hunter22@cluster0.mongodb.net/db")',
        "const JWT_SECRET = 'mysupersecret'",
        '{"password": "hunter22x"}',
        "const secret = process.env.JWT_SECRET || 'fallback-secret'".replace("process.env.JWT_SECRET", "token"),
    ],
)
def test_secrets_are_hidden(text):
    hidden, count = hide_secrets(text)
    assert count == 1
    assert HIDDEN in hidden
    assert "hunter22" not in hidden and "mysupersecret" not in hidden


def test_a_fallback_secret_is_hidden():
    hidden, count = hide_secrets("jwt.sign(data, process.env.JWT_SECRET || 'my-fallback')")
    assert (count, "my-fallback" in hidden) == (1, False)


@pytest.mark.parametrize(
    "text",
    [
        "password = req.body.password",
        "const token = jwt.sign({ id }, process.env.JWT_SECRET)",
        "password: 'your-password'",
        "if (!password) return res.json({ message: 'Password is required' })",
        "postgresql://app:${DB_PASSWORD}@db/app",
        "def token_count(text): return len(text.split())",
        "https://example.com:8080/a@b",
        "{ token: 'string.escape', foreground: red }",
        "{ password: 'Password', name: 'Name' }",
        "const token = `${prefix}-${id}`",
        "{ pass: 'passed', fail: 'failed' }",
    ],
)
def test_normal_code_stays(text):
    assert hide_secrets(text) == (text, 0)


def test_hiding_a_key_keeps_the_line_numbers():
    text = "a\n-----BEGIN RSA PRIVATE KEY-----\nMIIabc\nMIIdef\n-----END RSA PRIVATE KEY-----\nb"
    hidden, count = hide_secrets(text)
    assert count == 1 and "MII" not in hidden
    assert hidden.split("\n")[5] == "b"


# ---- Passages ----

PYTHON = """import os

LIMIT = 3


@cache
def first():
{body}


class Big:
{body}

    def one(self):
{body}

    def two(self):
{body}
""".replace("{body}", "\n".join(f"        value_{i} = {i} * 2" for i in range(25)))


def check(file: SourceFile):
    """What has to be true for every file: nothing lost, nothing twice, and the right line numbers."""
    passages = split(file)
    lines = file.text.split("\n")
    seen = []
    for p in passages:
        assert p.text == "\n".join(lines[p.start - 1 : p.end])
        assert len(p.text) <= MAX_CHARS + 1 or p.start == p.end
        assert p.end - p.start < MAX_LINES
        seen += range(p.start, p.end + 1)
    assert len(seen) == len(set(seen))
    assert {i for i, line in enumerate(lines, 1) if line.strip()} <= set(seen)
    return passages


def test_python_is_cut_between_functions():
    passages = check(SourceFile("a.py", PYTHON))
    assert [p.title for p in passages][-2:] == [
        "Big",
        "two",
    ]  # the short start of a class stays with its first method
    assert any(p.text.startswith("@cache") or "@cache\ndef first" in p.text for p in passages)


def test_broken_python_still_works():
    assert check(SourceFile("a.py", "def x(:\n  1\n\nprint 5"))


def test_javascript():
    parts = [f"function f{i}(a) {{\n" + "  call(a);\n" * 30 + "}" for i in range(4)]
    text = "\n\n".join([*parts, "router.post('/login', (req, res) => {\n" + "  ok();\n" * 40 + "});"])
    assert [p.title for p in check(SourceFile("a.js", text))] == ["f0", "f1", "f2", "f3", "POST /login"]


def test_markdown_is_cut_at_headings_but_not_inside_code():
    text = "# One\n" + "word " * 200 + "\n```sh\n# not a heading\n```\n## Two\n" + "word " * 200
    assert [p.title for p in check(SourceFile("a.md", text))] == ["One", "Two"]


def test_long_and_strange_files():
    check(SourceFile("a.txt", "\n".join("x" * 900 for _ in range(20))))
    check(SourceFile("a.js", "\n\n\n".join(["a", "", "  b", "c\n" * 200])))
    assert check(SourceFile("a.md", "\n\n")) == []


def test_secrets_never_reach_a_passage():
    passages, secrets = make_passages([SourceFile("a.js", "const password = 'hunter22x';\nstart();")])
    assert secrets == 1
    assert passages[0].text == f"const password = '{HIDDEN}';\nstart();"


def test_real_code():
    """Viva reads itself."""
    from pathlib import Path

    project = read_folder(Path(__file__).parents[2])
    for file in project:
        if len(max(file.text.split("\n"), key=len)) < MAX_CHARS:
            check(file)
    assert any(f.path == "server/viva/sources/passages.py" for f in project)


def test_what_a_file_says_about_itself():
    def about(path, text):
        return split(SourceFile(path, text))[-1].about

    assert about("a.js", "// lease.js: one server only\n//\n// The rest.\nconst a = 1;\n// not this") == (
        "lease.js: one server only The rest."
    )
    assert about("a.py", '"""Reads files.\n\nSafely.\n"""\n\nx = 1') == "Reads files. Safely."
    assert about("a.py", '"""One line."""\n# no\nx = 1') == "One line."
    assert about("a.css", "/* Look\n * of it */\na { }") == "Look of it"
    assert about("a.js", "const a = 1;") == ""
    assert about("a.md", "# Title") == ""
