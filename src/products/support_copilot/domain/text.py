"""Tokens, quotes and splitting of help documents into passages."""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_PASSAGE = 1200
STOP = set(
    """a about after again all also am an and any are as at be because been before being but by can cannot could did
do does doing don each else ever every for from get gets getting go going got had has have having he hello help her
here hi him his how i if in into is isn it its just know let like ll me might more most my need no not now of off on
one only or other our out over please re really s same say says she should so some still such t than thank thanks that
the their them then there these they thing this those through to too try trying under until up us use used using ve very
want was way we well were what when where which while who why will with within would yes you your yours""".split()
)
WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
# A longer line is text. The pattern has nothing to backtrack over, so a crafted document cannot stop the service.
HEADING = re.compile(r"^#{1,6}[ \t]+(\S.{0,299})$", re.M)


@dataclass(frozen=True)
class Section:
    heading: str
    text: str


def heading_text(mark: re.Match[str]) -> str:
    """Without closing marks: "## Refunds ##" is "Refunds", but "# C#" stays."""
    text = mark[1].rstrip()
    inner = text.rstrip("#")
    return inner.rstrip() if inner[-1:].isspace() else text


def stem(word: str) -> str:
    for suffix, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not word.endswith("ss"):
            word = word[: -len(suffix)] + keep
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def terms(text: str) -> list[str]:
    text = text.casefold().replace("\u2019", "'").replace("'", " ")
    return [stem(w) for w in WORD.findall(text) if len(w) > 1 and w not in STOP]


def plain(text: str) -> str:
    for curly, straight in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"')):
        text = text.replace(curly, straight)
    return " ".join(text.split()).casefold()


def split_document(body: str) -> list[Section]:
    """One passage per heading. Long sections are cut between paragraphs, then between sentences."""
    marks = list(HEADING.finditer(body))
    sections = [("", body[: marks[0].start()] if marks else body)]
    for mark, following in zip(marks, [*marks[1:], None], strict=False):
        sections.append((heading_text(mark), body[mark.end() : following.start() if following else len(body)]))
    passages = []
    for heading, text in sections:
        pieces = []
        for paragraph in filter(None, (p.strip() for p in re.split(r"\n\s*\n", text))):
            if len(paragraph) <= MAX_PASSAGE:
                pieces.append(paragraph)
                continue
            for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
                pieces += [sentence[i : i + MAX_PASSAGE] for i in range(0, len(sentence), MAX_PASSAGE)]
        current = ""
        for piece in pieces:
            if current and len(current) + len(piece) + 2 > MAX_PASSAGE:
                passages.append(Section(heading, current))
                current = ""
            current = f"{current}\n\n{piece}" if current else piece
        if current:
            passages.append(Section(heading, current))
    return passages
