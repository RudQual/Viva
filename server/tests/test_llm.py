import json

import httpx
import pytest
from pydantic import BaseModel

from viva.llm.client import HttpModel, ModelError


class Animal(BaseModel):
    name: str
    legs: int


def answer(content: str, status: int = 200, **headers) -> httpx.Response:
    body = {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }
    return httpx.Response(status, json=body, headers=headers)


def model(*answers, **options):
    """A model that gives these answers, one after the other, and remembers what it was asked."""
    left, seen, calls, slept = list(answers), [], [], []

    def respond(request):
        seen.append(request)
        got = left.pop(0)
        if isinstance(got, Exception):
            raise got
        return got

    client = httpx.Client(transport=httpx.MockTransport(respond))
    made = HttpModel(
        "http://model/v1/", "tiny", "key-1", client=client, record=calls.append, sleep=slept.append, **options
    )
    return made, seen, calls, slept


CAT = '{"name": "cat", "legs": 4}'


def test_a_good_answer():
    m, seen, calls, _ = model(answer(CAT))
    assert m.ask("test", "You know animals", "Name one", Animal) == Animal(name="cat", legs=4)
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "http://model/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer key-1"
    assert body["response_format"]["json_schema"]["schema"]["required"] == ["name", "legs"]
    assert (calls[0].purpose, calls[0].tokens_in, calls[0].tokens_out, calls[0].ok) == ("test", 7, 3, True)


@pytest.mark.parametrize("text", [f"```json\n{CAT}\n```", f"<think>hm, {{}}</think>\n{CAT}", f"  {CAT}  "])
def test_wrapped_answers(text):
    assert model(answer(text))[0].ask("t", "", "", Animal).name == "cat"


def test_a_wrong_shape_gets_a_second_chance():
    m, seen, _, _ = model(answer('{"name": "cat"}'), answer(CAT))
    assert m.ask("t", "", "", Animal).legs == 4
    assert "legs: Field required" in json.loads(seen[1].content)["messages"][-1]["content"]


def test_but_not_a_third():
    m, seen, _, _ = model(answer("no"), answer("no"))
    with pytest.raises(ModelError, match="no usable answer"):
        m.ask("t", "", "", Animal)
    assert len(seen) == 2


def test_busy_providers_are_asked_again():
    m, _, calls, slept = model(answer("", 429, **{"retry-after": "7"}), httpx.ReadTimeout("slow"), answer(CAT))
    assert m.ask("t", "", "", Animal).name == "cat"
    assert slept[0] == 7 and 1 <= slept[1] <= 3
    assert [c.ok for c in calls] == [False, False, True]


def test_waiting_has_an_end():
    m, _, _, slept = model(*[answer("", 503, **{"retry-after": "9999"})] * 3)
    with pytest.raises(ModelError, match="status 503"):
        m.ask("t", "", "", Animal)
    assert slept == [20, 20]


def test_a_wrong_key_is_not_tried_again_and_not_repeated():
    m, seen, _, _ = model(httpx.Response(401, text="bad key key-1"))
    with pytest.raises(ModelError) as error:
        m.ask("t", "", "", Animal)
    assert len(seen) == 1 and "key-1" not in str(error.value)


def test_strange_answers_dont_crash():
    m, _, _, _ = model(httpx.Response(200, text="<html>"), httpx.Response(200, json={"choices": []}), answer(CAT))
    assert m.ask("t", "", "", Animal).name == "cat"
