import pytest

from viva.search.combine import combine
from viva.search.measure import places, score
from viva.search.words import WordIndex, words
from viva.sources.passages import Passage


def passage(path: str, text: str, title: str = "") -> Passage:
    return Passage(path, 1, 1, title or path, text, True)


PROJECT = [
    passage("auth.js", "const refreshToken = sign(user); const a = 1;", "refreshToken"),
    passage("cart.js", "const total = items.reduce(add); const a = 1;", "total"),
    passage("lease.js", "const lease = acquire(name); const a = 1;", "acquire"),
    passage("readme.md", "const const const the cart, the cart and the user " + "filler " * 60, "Readme"),
]


def test_names_are_split_into_words():
    assert words("refreshToken") == ["refreshtoken", "refresh", "token"]
    assert words("parseHTTPResponse2")[1:] == ["pars", "http", "respons", "2"][:3]
    assert words("user_id") == ["user", "id"]
    assert words("How does it do that?") == []


def test_endings_dont_matter():
    assert len(set(words("retry retries retrying retried"))) == 1
    assert len(set(words("cache caches cached caching"))) == 1
    assert words("class pass") == ["class", "pass"]


def test_search():
    index = WordIndex(PROJECT)
    assert index.search("How are tokens refreshed?")[0][0] == 0
    assert index.search("acquiring a lease")[0][0] == 2
    assert index.search("cart")[0][0] == 1  # short and in the name, against long and only mentioned
    assert index.search("kubernetes") == []
    assert len(index.search("const", 2)) == 2


def test_rare_words_count_more():
    index = WordIndex(PROJECT)
    assert index.search("const lease")[0][0] == 2


def test_nothing_to_search():
    assert WordIndex([]).search("anything") == []


def test_scores_match_the_formula():
    """Worked out by hand: two passages, "cat" is in one of them, both are 5 words long."""
    index = WordIndex([passage("x", "cat dog", "y"), passage("x", "dog dog", "y")])
    assert index.search("cat") == [(0, pytest.approx(0.6931, abs=1e-4))]


def test_combine():
    assert combine([1, 2, 3], [4, 2, 5])[0] == 2  # second in both beats first in one
    assert combine([1, 2], []) == [1, 2]
    assert combine([1, 2, 3], count=2) == [1, 2]
    assert combine() == []
    assert combine([1, 2], [3, 4], weights=[0.2, 1]) == [3, 4, 1, 2]


def test_measuring():
    questions = [
        {"question": "a", "answers": [{"path": "cart.js", "contains": "total"}]},
        {"question": "b", "answers": [{"path": "lease.js", "contains": "lease"}]},
        {"question": "c", "answers": [{"path": "auth.js", "contains": "sign"}]},
    ]
    found = places(lambda q, n: {"a": [1], "b": [0, 2], "c": [3]}[q], questions, PROJECT)
    assert found == [1, 2, None]
    scores = score(found)
    assert (scores.found_1, scores.found_5) == (pytest.approx(1 / 3), pytest.approx(2 / 3))
    assert scores.mrr == pytest.approx(0.5)
    with pytest.raises(ValueError, match="No passage"):
        places(lambda q, n: [], [{"question": "d", "answers": [{"path": "x", "contains": "x"}]}], PROJECT)
