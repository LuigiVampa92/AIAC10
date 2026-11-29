import re
import sqlite3
from contextlib import closing
from datetime import timedelta
from decimal import Decimal
from time import monotonic, sleep

from fastapi.testclient import TestClient

from aiac.config import Settings
from aiac.tasks.week_04.day_03 import Scheduler
from aiac.web import app as web

PAGE = "/weeks/4/days/3"


def wait_for_summary(client: TestClient, minimum: int) -> tuple[int, str]:
    deadline = monotonic() + 15
    page = ""
    while monotonic() < deadline:
        response = client.get(PAGE)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        page = response.text
        count = re.search(r"Снимков <strong>(\d+)</strong>", page)
        if count and int(count[1]) >= minimum:
            return int(count[1]), page
        sleep(0.1)
    raise AssertionError(f"Не появилась сводка из {minimum} снимков: {page}")


def test_day_18_schedule_accumulates_and_reports_through_mcp(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(web, "Settings", lambda: Settings(_env_file=None))
    database = tmp_path / "observations.sqlite3"
    scheduler = Scheduler(
        collect_every=0.75, report_every=2.25, window=timedelta(minutes=5), database=database
    )
    monkeypatch.setattr(web.day_18, "Scheduler", lambda: scheduler)
    with TestClient(web.app) as client:
        count, page = wait_for_summary(client, minimum=3)
        assert f"Записей о заказах <strong>{count * 2}</strong>" in page
        assert f"<td>USD</td><td>{Decimal('37.40') * count:.2f}</td>" in page
        assert f"<td>EUR</td><td>{Decimal('58.90') * count:.2f}</td>" in page

    assert not hasattr(web.app.state, "day_18_scheduler")
    with closing(sqlite3.connect(database)) as conn:
        saved, unique = conn.execute(
            "SELECT count(*), count(DISTINCT id) FROM observations"
        ).fetchone()
    assert saved == unique >= count

    restarted = Scheduler(
        collect_every=60, report_every=0.3, window=timedelta(minutes=5), database=database
    )
    monkeypatch.setattr(web.day_18, "Scheduler", lambda: restarted)
    with TestClient(web.app) as client:
        count, page = wait_for_summary(client, minimum=saved)
        assert count == saved
        assert "Снимков сохранено с запуска сервера <strong>0</strong>" in page


def test_day_18_demo_controls_preserve_history(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(web, "Settings", lambda: Settings(_env_file=None))
    database = tmp_path / "demo.sqlite3"
    scheduler = Scheduler(
        collect_every=0.75, report_every=2.25, window=timedelta(minutes=5), database=database
    )
    monkeypatch.setattr(web.day_18, "Scheduler", lambda: scheduler)
    with TestClient(web.app) as client:
        count, _ = wait_for_summary(client, minimum=1)
        changed = client.post(f"{PAGE}/demo", data={"demo_action": "change_amounts"})
        assert changed.status_code == 200
        assert "на 10 больше в валюте каждого заказа" in changed.text
        assert "Заказ № 1648 · 37.40 USD" in changed.text

        deadline = monotonic() + 10
        while monotonic() < deadline:
            if "Заказ № 1648 · 47.40 USD" in client.get(PAGE).text:
                break
            sleep(0.1)
        else:
            raise AssertionError("В следующем снимке не появились изменённые суммы.")

        reset = client.post(f"{PAGE}/demo", data={"demo_action": "reset"})
        assert reset.status_code == 200
        assert "с начала демонстрации <strong>0</strong>" in reset.text
        assert "Ожидается первая сводка." in reset.text
        assert "Суммы при следующем сборе: обычные." in reset.text
        assert "Последний снимок" not in reset.text

        new_count, page = wait_for_summary(client, minimum=1)
        assert f"<td>USD</td><td>{Decimal('37.40') * new_count:.2f}</td>" in page
        with closing(sqlite3.connect(database)) as conn:
            saved = conn.execute("SELECT count(*) FROM observations").fetchone()[0]
        assert saved >= count + 1 + new_count
