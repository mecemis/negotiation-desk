import pytest

from tests.note_fakes import note


@pytest.fixture
def notes():
    return [
        note("c-1", "Corvus adds about 14% to the price for one more year of warranty."),
        note("c-2", "Corvus asked us to pay early, because cash was short."),
        note("c-3", "Corvus has a new logo and a new letterhead."),
        note("c-4", "Corvus can deliver faster from its own warehouse at a small cost."),
    ]
