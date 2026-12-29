# How Viva works

Viva reads a project, asks about it like an interviewer, and marks the answers. Usual chatbots answer
questions. This one asks them, and it has to prove every mark.

## The rule everything follows

**The language model suggests. Ordinary code decides.**

A language model is good at writing questions and at understanding answers. It is bad at being exact, and
it can be talked into things. So it never gives a mark:

1. For every question the model writes *key points* a good answer has, each with a quote from the project.
   Code looks the quote up. If it isn't there, the key point is thrown away.
2. For every key point the model says whether the answer covers it, with the words from the answer that show
   it. Code looks those up too. No words, no mark.
3. Code adds up the marks and picks how hard the next question is.

## The parts

```
your project ──> sources ──> passages ──> search index (PostgreSQL)
                 (secrets removed)              │
                                                ▼
        interviewer: topic ──> passages ──> question + key points ──> quotes checked
                                                │
        your answer ──> judge ──> quotes checked ──> mark ──> level for the next question
```

| Part | Job |
|---|---|
| `viva/sources` | Reads folders, zip files and documents. Removes secrets. Cuts text into passages with line numbers |
| `viva/search` | Finds passages: by words (BM25), by meaning (vectors), and both together |
| `viva/llm` | Talks to any provider with an OpenAI-style API. Retries, checks the shape of answers, counts cost |
| `viva/interview` | Plans topics, writes questions, marks answers, chooses the level |
| `viva/api` | HTTP, logins, limits |

## Decisions

| Decision | Why | What it costs |
|---|---|---|
| PostgreSQL for data and vectors | One database to run, back up and explain | A special vector database is faster with many millions of passages |
| No agent framework | The steps are known. Plain functions are easier to test and to debug | We write retries ourselves |
| Any OpenAI-style provider | Free ones, paid ones and models on your own computer work the same | Special features of one provider aren't used |
| The mark is worked out by code | The same judgement always gives the same mark | The model still has to judge each key point |
