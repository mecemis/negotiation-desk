import asyncio

from negotiation_desk.web.eventlog import EventLog


async def test_events_are_numbered_dated_and_survive_a_restart(tmp_path):
    log = EventLog(tmp_path / "events" / "run-1.jsonl")
    log.append([{"type": "round", "round": 1}, {"type": "round", "round": 2}])
    again = EventLog(tmp_path / "events" / "run-1.jsonl")
    again.append([{"type": "round", "round": 3}])
    assert [(e["seq"], e["round"]) for e in again.events] == [(1, 1), (2, 2), (3, 3)]
    assert again.events[0]["at"] == 0
    assert again.events[2]["at"] >= again.events[1]["at"]


async def test_a_line_torn_by_a_crash_is_dropped(tmp_path):
    path = tmp_path / "run-1.jsonl"
    log = EventLog(path)
    log.append([{"type": "round", "round": 1}])
    with path.open("a") as file:
        file.write('{"seq": 2, "type": "ro')
    again = EventLog(path)
    again.append([{"type": "round", "round": 2}])
    assert [e["round"] for e in EventLog(path).events] == [1, 2]


async def test_a_follower_gets_the_past_then_the_present(tmp_path):
    log = EventLog(tmp_path / "run-1.jsonl")
    log.append([{"type": "a"}, {"type": "b"}])
    seen = []

    async def follow():
        async for event in log.follow(after=1):
            seen.append(event["type"])
            if event["type"] == "d":
                return

    follower = asyncio.create_task(follow())
    await asyncio.sleep(0)
    log.append([{"type": "c"}])
    await asyncio.sleep(0)
    log.append([{"type": "d"}])
    await asyncio.wait_for(follower, 1)
    assert seen == ["b", "c", "d"]


async def test_line_separators_inside_a_text_do_not_split_an_event(tmp_path):
    text = "one\u2028two\u2029three\u0085four\x0bfive"
    EventLog(tmp_path / "run-1.jsonl").append([{"type": "a", "text": text}, {"type": "b"}])
    again = EventLog(tmp_path / "run-1.jsonl")
    assert [e["type"] for e in again.events] == ["a", "b"]
    assert again.events[0]["text"] == text


async def test_followers_end_when_the_desk_closes(tmp_path):
    log = EventLog(tmp_path / "run-1.jsonl")
    log.append([{"type": "a"}])

    async def follow():
        return [event["type"] async for event in log.follow()]

    follower = asyncio.create_task(follow())
    await asyncio.sleep(0)
    log.append([{"type": "b"}])
    log.end()
    assert await asyncio.wait_for(follower, 1) == ["a", "b"]
