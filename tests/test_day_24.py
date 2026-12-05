import json

from aiac.tasks.week_05.day_04 import validate


def test_quotes_must_match_exact_retrieved_chunk():
    chunks = [{"chunk_id": "a", "text": "Корабль Фараон", "source": "source", "section": "I"}]
    payload = {
        "answer": "Фараон",
        "unknown": False,
        "citations": [{"chunk_id": "a", "quote": "Фараон"}],
    }
    valid = validate(json.dumps(payload), chunks)
    assert valid["answer"] == "Фараон"
    assert valid["citations"][0]["verified"]
    payload["citations"][0]["quote"] = "фараон"
    invalid = validate(json.dumps(payload), chunks)
    assert "проверку цитат" in invalid["answer"]
    assert invalid["invalid_citations"] == 1
    payload["citations"][0] = {"chunk_id": "invented", "quote": "Фараон"}
    assert validate(json.dumps(payload), chunks)["unknown"]


def test_invalid_format_and_missing_quotes_are_not_answers():
    assert validate("not json", [])["validation_error"]
    result = validate(json.dumps({"answer": "fact", "unknown": False, "citations": []}), [])
    assert result["unknown"]
