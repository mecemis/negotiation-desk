"""Ranks the notes of one supplier. Search by words needs nothing but SQLite."""

import re
import sqlite3
from collections import defaultdict
from contextlib import closing

from negotiation_desk.domain.models import Frozen
from negotiation_desk.knowledge.notes import Note

_FILLER = frozenset(
    re.findall(
        r"\w+",
        """a about after all an and any are at be by can could did do does for from get have here how i if in
        is it its little lot me much my need of on or our so than that the their them there they this to us
        was we were what when which who why will with would you your""",
    )
)
_RANK_OFFSET = 60  # the usual constant of reciprocal rank fusion: one first place does not decide alone


class Match(Frozen):
    note: Note
    score: float  # higher is better, and only comparable within one search


def rank_by_words(query: str, notes: list[Note]) -> list[Match]:
    """Best match first. Notes that share no word with the query are left out."""
    words = [w for w in re.findall(r"\w+", query.lower()) if w not in _FILLER]
    if not words or not notes:
        return []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE notes USING fts5(text, tokenize='porter unicode61')")
        db.executemany("INSERT INTO notes(rowid, text) VALUES (?, ?)", enumerate(n.text for n in notes))
        wanted = " OR ".join(f'"{w}"' for w in words)
        rows = db.execute(
            "SELECT rowid, -rank FROM notes WHERE notes MATCH ? ORDER BY rank, rowid", (wanted,)
        )
        return [Match(note=notes[row], score=score) for row, score in rows]


def fuse(rankings: list[list[Match]]) -> list[Match]:
    """Reciprocal rank fusion: a note scores in every ranking that found it."""
    scores: defaultdict[str, float] = defaultdict(float)
    found: dict[str, Note] = {}
    for ranking in rankings:
        for place, match in enumerate(ranking):
            scores[match.note.id] += 1 / (_RANK_OFFSET + place)
            found.setdefault(match.note.id, match.note)
    matches = [Match(note=note, score=scores[note.id]) for note in found.values()]
    return sorted(matches, key=lambda m: -m.score)
