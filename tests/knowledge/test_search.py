import pytest

from negotiation_desk.knowledge.search import Match, fuse, rank_by_words


def ids(found):
    return [m.note.id for m in found]


def test_the_note_about_the_subject_comes_first(notes):
    assert ids(rank_by_words("How much is one more year of warranty?", notes))[0] == "c-1"


def test_word_forms_match(notes):
    assert ids(rank_by_words("delivering from warehouses", notes))[0] == "c-4"


def test_notes_without_a_common_word_are_left_out(notes):
    assert rank_by_words("guarantee", notes) == []


@pytest.mark.parametrize("query", ["", "  ?! ", '"', "AND OR NOT", "price*", "text:price", "a-b (c"])
def test_any_text_is_a_valid_query(query, notes):
    rank_by_words(query, notes)


def test_no_notes(notes):
    assert rank_by_words("warranty", []) == []


def test_fused_ranking_prefers_what_both_searches_found(notes):
    a, b, c, d = notes
    assert ids(fuse([[Match(note=n, score=1) for n in ranking] for ranking in ([a, b, c], [d, b])])) == [
        "c-2",
        "c-1",
        "c-4",
        "c-3",
    ]


def test_filler_words_do_not_count(notes):
    assert rank_by_words("what is the", notes) == []
