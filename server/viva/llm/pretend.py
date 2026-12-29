"""Stands in for a language model, for tests and for trying the website without one.

It understands nothing. Its questions copy lines from the project, and an answer is right when it has the
same words. That's enough to check everything around the model.
"""

import re

from viva.search.words import words


class PretendModel:
    def ask(self, purpose: str, system: str, user: str, shape: type):
        return shape.model_validate(getattr(self, purpose)(user))

    def plan(self, prompt: str) -> dict:
        files = re.findall(r"^([\w./-]+\.\w+): (.+)$", prompt, re.M)
        return {
            "topics": [{"name": f"{path.rsplit('/', 1)[-1]}", "search": f"{path} {t}"[:200]} for path, t in files][:12]
        }

    def question(self, prompt: str) -> dict:
        for name, body in re.findall(r'<passage file="[^"]*" about="([^"]*)">\n(.*?)\n</passage>', prompt, re.S):
            lines = [line.strip() for line in body.split("\n") if len(re.sub(r"\W", "", line)) >= 12]
            title = name
            if len(lines) >= 3:
                break
        asked = prompt.count("\n- ")
        chosen = (lines[asked:] + lines)[:3]
        return {
            "question": f"What does the part about {title[:100]} do, and how? ({asked + 1})",
            "points": [{"point": f"It has: {line[:200]}", "quote": line[:400]} for line in chosen],
        }

    def mark(self, prompt: str) -> dict:
        answer = re.search(r"<answer>\n(.*)\n</answer>", prompt, re.S)[1]
        known, rows = set(words(answer)), []
        for number, text in re.findall(r"^(\d+)\. (.+)$", prompt, re.M):
            wanted = set(words(text.removeprefix("It has: ")))
            share = len(wanted & known) / max(1, len(wanted))
            verdict = "full" if share > 0.6 else "partly" if share > 0.25 else "missing"
            quote = "" if verdict == "missing" else answer[:200]
            rows.append(
                {"point": int(number), "verdict": verdict, "words": quote, "note": f"You had {share:.0%} of it."}
            )
        return {"points": rows, "follow_up": "Can you say more about how it works?"}
