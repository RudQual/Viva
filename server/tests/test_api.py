import io
import threading
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

from viva.api.app import create_app
from viva.interview.interviewer import Interviewer
from viva.interviews import Interviews
from viva.llm.client import ModelError
from viva.llm.pretend import PretendModel
from viva.projects import Library
from viva.settings import Settings

FILES = {
    "README.md": "# Shop\nA small shop. It has a cart and a login.",
    "cart.py": "def add_to_cart(cart, item):\n    if item.stock < 1:\n        raise SoldOut(item.name)\n"
    "    cart.items.append(item)\n    return cart.total_price()\n",
    "login.py": "def check_login(email, password):\n    user = find_user(email)\n"
    "    return user and same_hash(user.password_hash, slow_hash(password))\n",
    "tests/test_cart.py": "def test_cart():\n    add_to_cart(cart, item) and cart.items and total_price\n",
}


def zipped(files=FILES) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return data.getvalue()


def add_project(browser, files=FILES) -> str:
    answer = browser.post("/api/projects/zip", files={"file": ("shop.zip", zipped(files))})
    assert answer.status_code == 202, answer.text
    return answer.json()["id"]


def begin(browser, length=2) -> str:
    project = add_project(browser)
    answer = browser.post(f"/api/projects/{project}/interviews", json={"length": length})
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


def ask(browser, interview):
    return browser.post(f"/api/interviews/{interview}/next").json()


def reply(browser, interview, position, text):
    return browser.post(f"/api/interviews/{interview}/answer", json={"position": position, "text": text})


# ---- Accounts ----


def test_accounts(visitor):
    browser = visitor()
    account = {"email": " Asha@Example.com", "password": "a long password"}
    assert browser.get("/api/me").status_code == 401
    answer = browser.post("/api/register", json=account)
    assert "HttpOnly" in answer.headers["set-cookie"] and "SameSite=lax" in answer.headers["set-cookie"]
    assert browser.get("/api/me").json() == {"email": "asha@example.com"}
    assert browser.post("/api/register", json=account).status_code == 409

    stolen = browser.cookies["viva_login"]
    browser.post("/api/logout")
    assert browser.get("/api/me").status_code == 401
    other = visitor()
    other.cookies.set("viva_login", stolen)
    assert other.get("/api/me").status_code == 401  # logging out really ends it

    assert browser.post("/api/login", json=account | {"password": "wrong password"}).status_code == 401
    assert browser.post("/api/login", json=account).status_code == 200
    assert browser.get("/api/me").status_code == 200


def test_no_password_and_no_token_is_in_the_database(person, pool):
    browser = person()
    with pool.connection() as db:
        everything = str(db.execute("SELECT * FROM users").fetchall() + db.execute("SELECT * FROM logins").fetchall())
    assert "a long password" not in everything and browser.cookies["viva_login"] not in everything


def test_guessing_passwords_has_an_end(person, visitor):
    person()
    guesser = visitor()
    guess = {"email": "asha@example.com", "password": "guess guess"}
    assert [guesser.post("/api/login", json=guess).status_code for _ in range(11)] == [401] * 10 + [429]


@pytest.mark.parametrize("email", ["", "asha", "a@b", "a@b.c d", "a@b@c.de"])
def test_strange_emails(visitor, email):
    assert visitor().post("/api/register", json={"email": email, "password": "a long password"}).status_code == 422


def test_other_websites_cant_use_a_login(person):
    browser = person()
    assert browser.post("/api/logout", headers={"origin": "https://evil.example"}).status_code == 403
    assert browser.get("/api/me").status_code == 200


# ---- Projects ----


def test_reading_a_project(person):
    browser = person()
    add_project(browser)
    project = browser.get("/api/projects").json()[0]
    assert (project["name"], project["status"], project["files"]) == ("shop", "ready", 4)


def test_a_bad_project_says_why(person):
    browser = person()
    browser.post("/api/projects/zip", files={"file": ("a.zip", b"no zip")})
    project = browser.get("/api/projects").json()[0]
    assert (project["status"], project["problem"]) == ("failed", "That isn't a zip file.")
    browser.post("/api/projects/github", json={"link": "http://localhost:5432/a/b"})
    assert "github.com" in browser.get("/api/projects").json()[0]["problem"]


def test_a_limit_on_projects(person):
    browser = person()
    ids = [add_project(browser) for _ in range(3)]
    assert browser.post("/api/projects/zip", files={"file": ("a.zip", zipped())}).status_code == 409
    browser.delete(f"/api/projects/{ids[0]}")
    add_project(browser)


def test_uploads_without_a_size_are_refused(person):
    assert person().post("/api/projects/zip", content=iter([b"x"])).status_code == 413


def test_the_library(person, pool):
    project = add_project(person())
    library = Library(pool)
    assert library.search(project, "add to cart")[0].path == "cart.py"  # and not its test
    overview = library.overview(project)
    assert "A small shop" in overview and "login.py: check_login" in overview and "test_cart" not in overview


# ---- Interviews ----


def test_a_whole_interview(person):
    browser = person()
    interview = begin(browser)

    state = ask(browser, interview)
    question = state["questions"][0]
    assert (question["state"], question["points"], question["mark"]) == ("asked", [], None)
    assert ask(browser, interview) == state  # asking twice doesn't give a second question

    # The first answer has one of the points
    state = reply(browser, interview, 1, "It says: if item.stock < 1").json()
    question = state["questions"][0]
    assert question["state"] == "follow_up" and question["follow_up"]
    shown = [p for p in question["points"] if "text" in p]
    assert all(p["verdict"] == "full" for p in shown)

    state = reply(browser, interview, 1, "\n".join(FILES.values())).json()
    question = state["questions"][0]
    assert question["state"] == "done" and 0.5 <= question["mark"] < 1  # the rest came with help
    assert len(question["answers"]) == 2
    proof = question["points"][0]["proof"]
    line = FILES[proof["path"]].split("\n")[proof["start"] - 1]
    assert proof["text"] == line

    ask(browser, interview)
    state = reply(browser, interview, 2, "\n".join(FILES.values())).json()
    assert state["finished"] and state["questions"][1]["mark"] == 1
    assert state["level"] and state["unsure"] < 1.5
    assert {q["topic"] for q in state["questions"]} == {0, 1}
    assert len(ask(browser, interview)["questions"]) == 2
    assert browser.get("/api/interviews").json()[0]["finished"]


def test_the_browser_never_gets_what_is_missing(person):
    browser = person()
    interview = begin(browser)
    before = ask(browser, interview)
    assert "It has:" not in str(before)
    after = reply(browser, interview, 1, "I am not sure about this one").json()
    assert after["questions"][0]["state"] == "follow_up"
    assert "It has:" not in str(after)
    assert "It has:" in str(reply(browser, interview, 1, "").json())


def test_somebody_elses_things(person):
    asha, ravi = person(), person("ravi@example.com")
    interview = begin(asha)
    project = asha.get("/api/projects").json()[0]["id"]
    ask(asha, interview)
    assert ravi.get("/api/projects").json() == ravi.get("/api/interviews").json() == []
    assert ravi.get(f"/api/interviews/{interview}").status_code == 404
    assert ravi.post(f"/api/interviews/{interview}/next").status_code == 404
    assert reply(ravi, interview, 1, "hello to you all").status_code == 404
    assert ravi.post(f"/api/projects/{project}/interviews", json={}).status_code == 404
    ravi.delete(f"/api/projects/{project}")
    assert len(asha.get("/api/projects").json()) == 1


def test_everything_needs_a_login(visitor):
    browser = visitor()
    nobody = "00000000-0000-0000-0000-000000000000"
    for method, path in [
        ("GET", "/api/projects"),
        ("POST", "/api/projects/github"),
        ("POST", "/api/projects/zip"),
        ("DELETE", f"/api/projects/{nobody}"),
        ("POST", f"/api/projects/{nobody}/interviews"),
        ("GET", "/api/interviews"),
        ("GET", f"/api/interviews/{nobody}"),
        ("POST", f"/api/interviews/{nobody}/next"),
        ("POST", f"/api/interviews/{nobody}/answer"),
    ]:
        assert browser.request(method, path, json={"link": "x", "position": 1, "text": ""}).status_code == 401, path


def test_two_answers_at_the_same_moment(person, visitor, monkeypatch):
    browser = person()
    interview = begin(browser)
    ask(browser, interview)
    both, real, looked, marked = threading.Barrier(2, timeout=5), Interviews._load, [], []

    def load(self, *args):
        result = real(self, *args)
        looked.append(1)
        if len(looked) <= 2:
            both.wait()  # now both have seen a question without an answer
        return result

    monkeypatch.setattr(Interviews, "_load", load)
    real_mark = Interviewer.mark
    monkeypatch.setattr(Interviewer, "mark", lambda *args: marked.append(1) or real_mark(*args))
    codes = []

    def send():
        other = visitor()
        other.cookies = browser.cookies
        codes.append(reply(other, interview, 1, "It says: if item.stock < 1").status_code)

    threads = [threading.Thread(target=send) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(codes) == [200, 409] and len(marked) == 1


def test_when_the_model_fails_the_answer_can_be_sent_again(person, model, monkeypatch):
    browser = person()
    interview = begin(browser)
    ask(browser, interview)

    def broken(prompt):
        raise ModelError("secret details")

    with monkeypatch.context() as patch:
        patch.setattr(model, "mark", broken, raising=False)
        answer = reply(browser, interview, 1, "It says: if item.stock < 1")
        assert answer.status_code == 503 and "secret" not in answer.text
    assert browser.get(f"/api/interviews/{interview}").json()["questions"][0]["state"] == "asked"
    assert reply(browser, interview, 1, "It says: if item.stock < 1").status_code == 200


def test_a_topic_without_a_provable_question_is_skipped(person, model, monkeypatch):
    browser = person()
    interview = begin(browser)
    first = browser.get(f"/api/interviews/{interview}").json()["topics"][0]["name"]
    real = model.question

    def only_the_second_topic(prompt):
        idea = real(prompt)
        if f"Topic: {first}\n" in prompt:
            idea["points"] = [{"point": "It uses magic", "quote": "import magic_that_isnt_there"}]
        return idea

    monkeypatch.setattr(model, "question", only_the_second_topic, raising=False)
    assert ask(browser, interview)["questions"][0]["topic"] == 1
    monkeypatch.setattr(model, "question", lambda prompt: only_the_second_topic(f"Topic: {first}\n{prompt}"))
    other = begin(browser)
    assert browser.post(f"/api/interviews/{other}/next").status_code == 503


def test_the_daily_limit(person, pool):
    browser = person()
    project = add_project(browser)
    with pool.connection() as db:
        db.execute(
            "INSERT INTO model_calls (user_id, purpose, model, tokens_in, tokens_out, seconds, ok) "
            "SELECT id, 'x', 'x', 1, 1, 1, true FROM users, generate_series(1, 300)"
        )
    answer = browser.post(f"/api/projects/{project}/interviews", json={"length": 2})
    assert answer.status_code == 429 and "tomorrow" in answer.text


def test_answers_that_are_too_long(person):
    browser = person()
    interview = begin(browser)
    ask(browser, interview)
    assert reply(browser, interview, 1, "x" * 4001).status_code == 422


def test_health(visitor):
    assert visitor().get("/healthz").status_code == visitor().get("/readyz").status_code == 200


class Synonyms:
    """Knows that some words mean the same. Every meaning has its own place in the numbers."""

    MEANINGS = [("basket", "cart"), ("sign", "login"), ("shop",)]

    def _numbers(self, text):
        numbers = np.full(384, 0.01, dtype=np.float32)
        for i, group in enumerate(self.MEANINGS):
            numbers[i] += sum(word in text.lower() for word in group)
        return numbers / np.linalg.norm(numbers)

    question = _numbers

    def passages(self, passages):
        return np.array([self._numbers(f"{p.path} {p.text}") for p in passages])


def test_search_by_meaning(pool, app, visitor):
    config = Settings(_env_file=None, website="http://testserver", secure_cookies=False)
    browser = TestClient(create_app(config, pool, PretendModel(), Synonyms()))
    browser.post("/api/register", json={"email": "a@b.de", "password": "a long password"})
    project, other = add_project(browser), add_project(browser, {"basket.py": "basket = basket_of_somebody_else()"})
    assert Library(pool).search(project, "signing") == []
    found = Library(pool, Synonyms()).search(project, "signing")
    assert found[0].path == "login.py"
    assert "basket.py" not in [p.path for p in found]
    assert [p.path for p in Library(pool, Synonyms()).search(other, "cart")] == ["basket.py"]
