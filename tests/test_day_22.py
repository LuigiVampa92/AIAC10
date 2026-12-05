import pytest

from aiac.rag.search import search


def test_cosine_ranking_and_dimensions():
    chunks = [
        {"chunk_id": "a", "embedding": [1.0, 0.0]},
        {"chunk_id": "b", "embedding": [0.0, 1.0]},
    ]
    assert search(chunks, [0.0, 2.0], 1)[0]["chunk_id"] == "b"
    with pytest.raises(ValueError):
        search(chunks, [1.0])


def test_control_questions_are_available_on_page():
    from fastapi.testclient import TestClient

    from aiac.tasks.week_05.day_02 import questions
    from aiac.web.app import app

    rows = questions()
    assert len(rows) == 10
    page = TestClient(app).get("/weeks/5/days/2")
    assert page.status_code == 200
    assert page.text.count('data-example-question="') == 10
    assert 'type="button" data-example-question=' in page.text
    assert "week_05_day_02.js" in page.text
    for row in rows:
        assert row["question"] in page.text
