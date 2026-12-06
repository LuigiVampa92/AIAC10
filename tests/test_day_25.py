from fastapi.testclient import TestClient

from aiac.tasks.week_05.day_05 import scenarios
from aiac.web.app import app


def test_prepared_scenarios_available_without_api():
    rows = scenarios()
    assert len(rows) == 2
    assert all(len(row["messages"]) == 15 for row in rows)
    response = TestClient(app).get("/weeks/5/days/5")
    assert response.status_code == 200
    assert response.text.count('data-example-question="') == 30
    assert 'id="question"' in response.text
    assert "week_05_day_02.js" in response.text
    for row in rows:
        assert row["title"] in response.text
        for question in row["messages"]:
            assert question in response.text
