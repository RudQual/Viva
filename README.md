# Viva

**You built it. Can you explain it?**

Viva reads your project and interviews you about it. Usual chatbots answer questions. This one asks them, finds out how much you understand, and marks every answer with the lines of code that prove it.

> **In progress.** Whole interviews work with a real language model on a laptop. The marks agree with the expected ones for 70% of the points, and "half right" is the weak spot. They haven't been compared with marks from people yet.

## How it stays honest

The language model suggests, ordinary code decides:

1. Every point that a good answer should have comes with a quote from the project. Code looks the quote up. A point that isn't proven is thrown away.
2. Every mark comes with the words of your answer that earned it. Code looks those up too. No words, no mark.
3. Code adds up the marks, estimates your level and picks how hard the next question is (item response theory, like in the GRE).

More about this in [docs/DESIGN.md](docs/DESIGN.md).

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node.js 22. PostgreSQL comes along by itself.

```sh
cd server
uv sync
uv run python dev.py
```

In a second terminal:

```sh
cd web
npm install
npm run dev
```

Open http://localhost:5180. To use a real language model, copy `server/.env.example` to `server/.env` and choose one: a free provider, a paid one, or a model on your own computer (`uv run python local_model.py`).

## What is measured

**Search.** 44 questions about a real project with 1,986 passages of code, each with one right passage. The questions use different words than the code on purpose.

| | First | Top 5 | Top 10 |
|---|---|---|---|
| Words (BM25), first version | 2% | 25% | 34% |
| Words, meaning (bge-small), equal weight | 20% | 43% | 55% |
| Words and meaning, with the comment at the top of the file as context | **23%** | **55%** | **66%** |

The weights were chosen with half of the questions. Cutting passages into smaller pieces and a compressed network were tried too, and didn't help. The questions were written by an AI that had read the code, and 44 are few: one question is 2 percentage points.

**Marks.** 40 answers with 108 points, marked by Qwen3-8B on a laptop's graphics card: the same verdict for 70% (kappa 0.56). Answers with hidden instructions or lists of keywords got nothing. The answers and the expected verdicts were written by an AI, so people still have to check them.

**Level.** 400 simulated people with a known level take 12 questions each. The estimate is less than half a level off on average. Real people are less regular than simulated ones.

Everything, including what didn't work: [docs/RESULTS.md](docs/RESULTS.md).

## Safety

- Passwords and keys in a project are hidden before anything is saved or sent to a model.
- Uploads are read in memory with limits, and never unpacked or run.
- What a good answer needs stays on the server until the question is over.
- Text from projects and answers can't give orders: even if the model falls for a trick, a mark still needs a quote.

## Tests

```sh
cd server && uv run pytest     # 112 tests, with a real PostgreSQL
cd web && npm test
```

## What comes next

- [ ] Measure the marks against marks from a person
- [ ] A small model of our own that checks the marks
- [ ] Docker files, monitoring of cost and quality
