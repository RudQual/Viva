"""Hides passwords and keys before a project is stored or sent to a language model."""

import re

HIDDEN = "[hidden]"

_WHOLE = re.compile(
    r"""
      \bAKIA[0-9A-Z]{16}\b                                   # Amazon
    | \bAIza[\w-]{35}                                        # Google
    | \bgh[pousr]_[A-Za-z0-9]{36,}\b | \bgithub_pat_\w{40,}  # GitHub
    | \b(?:sk|pk|rk)[-_](?:[A-Za-z]+[-_])*[A-Za-z0-9_-]{20,} # OpenAI, Anthropic, Stripe
    | \bgsk_[A-Za-z0-9]{30,}                                 # Groq
    | \bxox[abprs]-[\w-]{10,}                                # Slack
    | \bhf_[A-Za-z0-9]{30,}                                  # Hugging Face
    | \beyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,}             # a signed login token
    """,
    re.X,
)

# scheme://user:password@host. The user and the host may stay
_URL = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]*:)([^\s@/'\"]+)(@)", re.I)

# password = "...", JWT_SECRET: '...'. Only text in quotes: `password = req.body.password` is normal code
_NAMED = re.compile(
    r"""((?:pass(?:word|wd|phrase)|secret|token|api[-_]?key|private[-_]?key|access[-_]?key|credentials?)[\w-]*
        ["']?\s*(?:=|:|=>|\|\|)\s*)(["'`])((?:(?!\2)[^\n\\]|\\.){6,})\2""",
    re.X | re.I,
)
_PLACEHOLDER = re.compile(r"^(your|change|example|test|dummy|placeholder|xxx|<|\$\{|\{\{|process\.env)|\s", re.I)


def _harmless(name: str, value: str) -> bool:
    """`token: 'comment'` is a colour and `password: 'Password'` is a label. No secret looks like that."""
    if _PLACEHOLDER.search(value) or HIDDEN in value or "${" in value:
        return True
    name = re.match(r"\w+", name)[0].lower()
    return value.lower() == name or (name == "token" and bool(re.fullmatch(r"[a-z.]{1,20}", value)))


_KEY_BLOCK = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)


def hide_secrets(text: str) -> tuple[str, int]:
    """The text without its secrets, and how many there were. The number of lines stays the same."""
    found = 0

    def hide(replacement):
        def replace(match: re.Match) -> str:
            nonlocal found
            new = replacement(match)
            found += new != match[0]
            return new

        return replace

    text = _KEY_BLOCK.sub(hide(lambda m: m[1] + HIDDEN + "\n" * m[2].count("\n") + m[3]), text)
    text = _WHOLE.sub(hide(lambda m: HIDDEN), text)
    text = _URL.sub(hide(lambda m: m[0] if _PLACEHOLDER.search(m[2]) else m[1] + HIDDEN + m[3]), text)
    text = _NAMED.sub(
        hide(lambda m: m[0] if _harmless(m[1], m[3]) else m[1] + m[2] + HIDDEN + m[2]),
        text,
    )
    return text, found
