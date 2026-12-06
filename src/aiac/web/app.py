import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt

from aiac.agents.storage import HistoryError, JsonHistory
from aiac.config import Settings
from aiac.llm.catalog import list_models
from aiac.llm.client import ModelError
from aiac.llm.embeddings import embed
from aiac.reports.markdown import render as render_report
from aiac.tasks.registry import TASKS, Task
from aiac.tasks.week_01 import day_02, day_03, day_04, day_05
from aiac.tasks.week_02 import day_01 as day_06
from aiac.tasks.week_02 import day_02 as day_07
from aiac.tasks.week_02 import day_03 as day_08
from aiac.tasks.week_02 import day_04 as day_09
from aiac.tasks.week_02 import day_05 as day_10
from aiac.tasks.week_03 import day_01 as day_11
from aiac.tasks.week_03 import day_02 as day_12
from aiac.tasks.week_03 import day_03 as day_13
from aiac.tasks.week_03 import day_04 as day_14
from aiac.tasks.week_03 import day_05 as day_15
from aiac.tasks.week_04 import day_01 as day_16
from aiac.tasks.week_04 import day_02 as day_17
from aiac.tasks.week_04 import day_03 as day_18
from aiac.tasks.week_04 import day_04 as day_19
from aiac.tasks.week_04 import day_05 as day_20
from aiac.tasks.week_05 import day_01 as day_21
from aiac.tasks.week_05 import day_02 as day_22
from aiac.tasks.week_05 import day_03 as day_23
from aiac.tasks.week_05 import day_04 as day_24
from aiac.tasks.week_05 import day_05 as day_25

WEB = Path(__file__).parent


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    scheduler = day_18.Scheduler()
    application.state.day_18_scheduler = scheduler
    stop = asyncio.Event()
    worker = asyncio.create_task(scheduler.run(stop))
    try:
        yield
    finally:
        stop.set()
        try:
            await worker
        finally:
            del application.state.day_18_scheduler


app = FastAPI(title="AIAC · 35 заданий", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


def asset_versions(request: Request) -> dict[str, int]:
    return {"style_version": (WEB / "static" / "style.css").stat().st_mtime_ns}


templates = Jinja2Templates(directory=WEB / "templates", context_processors=[asset_versions])
markdown = MarkdownIt("commonmark", {"html": False})


def get_task(week: int, day: int) -> Task:
    task = TASKS.get((week, day))
    if task is None:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    return task


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request, name="index.html", context={"tasks": list(TASKS.values())}
    )


def task_page(
    request: Request,
    task: Task,
    settings: Settings,
    *,
    prompt: str = "",
    result: dict[str, str] | None = None,
    error: str | None = None,
    request_json: str = "",
    mcp_report: day_16.Report | None = None,
    mcp_action: day_16.Action | None = None,
    order_report: day_17.Report | None = None,
    order_id: int = 1648,
    pipeline_report: day_19.Report | None = None,
    pipeline_scenario: day_19.Scenario = "success",
    pipeline_mode: day_19.Mode = "automatic",
    orchestration: day_20.Report | None = None,
    orchestration_scenario: day_20.Scenario = "normal",
    orchestration_mode: day_20.Mode = "automatic",
    rag_comparison: dict[str, Any] | None = None,
    indexing: dict[str, Any] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    memory = None
    personalization = None
    lifecycle = None
    lifecycle_auto = None
    invariants = None
    invariants_auto = None
    facts_memory = None
    facts_auto = None
    if (task.week, task.day) == (3, 1):
        try:
            memory = day_11.read()
        except HistoryError as exc:
            error = error or str(exc)
            status_code = 409
    if (task.week, task.day) == (3, 2):
        try:
            personalization = day_12.read()
        except HistoryError as exc:
            error = error or str(exc)
            status_code = 409
    if (task.week, task.day) == (3, 3):
        try:
            lifecycle = day_13.read()
            lifecycle_auto = day_13.read_auto()
        except HistoryError as exc:
            error = error or str(exc)
            status_code = 409
    if (task.week, task.day) == (3, 4):
        try:
            invariants = day_14.read()
            invariants_auto = day_14.read(day_14.store(auto=True))
        except HistoryError as exc:
            error = error or str(exc)
            status_code = 409
    if (task.week, task.day) == (3, 5):
        try:
            facts_memory = day_15.read()
            facts_auto = day_15.read_auto()
        except HistoryError as exc:
            error = error or str(exc)
            status_code = 409
    if (task.week, task.day) == (5, 1) and indexing is None:
        try:
            indexing = day_21.latest()
        except (OSError, ValueError):
            error = error or "Не удалось прочитать сохранённый результат индексации."
    rag_chat = None
    if (task.week, task.day) == (5, 5):
        try:
            rag_chat = day_25.read()
        except HistoryError as exc:
            error = error or str(exc)
    # Public pages show the original task; implementation reports stay in docs.

    document = task.document.read_text(encoding="utf-8")
    _, separator, original = document.partition("## Оригинальное условие\n")
    description = original.split("\n## ", 1)[0] if separator else "Описание пока не добавлено."
    display_settings = (
        day_02.experiment_settings(settings) if (task.week, task.day) == (1, 2) else settings
    )
    return templates.TemplateResponse(
        request=request,
        name=(
            f"day_{task.day:02}.html"
            if task.week == 1 and task.day in (2, 3, 4, 5)
            else "week_02_day_01.html"
            if (task.week, task.day) == (2, 1)
            else "week_02_day_02.html"
            if (task.week, task.day) == (2, 2)
            else "week_02_day_03.html"
            if (task.week, task.day) == (2, 3)
            else "week_02_day_04.html"
            if (task.week, task.day) == (2, 4)
            else "week_02_day_05.html"
            if (task.week, task.day) == (2, 5)
            else "week_03_day_01.html"
            if (task.week, task.day) == (3, 1)
            else "week_03_day_02.html"
            if (task.week, task.day) == (3, 2)
            else "week_03_day_03.html"
            if (task.week, task.day) == (3, 3)
            else "week_03_day_04.html"
            if (task.week, task.day) == (3, 4)
            else "week_03_day_05.html"
            if (task.week, task.day) == (3, 5)
            else "week_04_day_01.html"
            if (task.week, task.day) == (4, 1)
            else "week_04_day_02.html"
            if (task.week, task.day) == (4, 2)
            else "week_04_day_03.html"
            if (task.week, task.day) == (4, 3)
            else "week_04_day_04.html"
            if (task.week, task.day) == (4, 4)
            else "week_04_day_05.html"
            if (task.week, task.day) == (4, 5)
            else "week_05_day_01.html"
            if (task.week, task.day) == (5, 1)
            else "week_05_day_02.html"
            if (task.week, task.day) == (5, 2)
            else "week_05_day_03.html"
            if (task.week, task.day) == (5, 3)
            else "week_05_day_04.html"
            if (task.week, task.day) == (5, 4)
            else "week_05_day_05.html"
            if (task.week, task.day) == (5, 5)
            else "task.html"
        ),
        context={
            "day_22_questions": day_22.questions() if (task.week, task.day) == (5, 2) else [],
            "day_24_questions": day_24.examples() if (task.week, task.day) == (5, 4) else [],
            "day_25_scenarios": day_25.scenarios() if (task.week, task.day) == (5, 5) else [],
            "rag_chat": rag_chat,
            "rag_comparison": rag_comparison,
            "indexing": indexing,
            "task": task,
            "mcp_report": mcp_report,
            "mcp_action": mcp_action,
            "order_report": order_report,
            "order_id": order_id,
            "pipeline_report": pipeline_report,
            "pipeline_scenario": pipeline_scenario,
            "pipeline_mode": pipeline_mode,
            "orchestration": orchestration,
            "orchestration_scenario": orchestration_scenario,
            "orchestration_mode": orchestration_mode,
            "scheduler": getattr(request.app.state, "day_18_scheduler", None),
            "mcp_examples": day_16.EXAMPLES,
            "memory": memory,
            "personalization": personalization,
            "lifecycle": lifecycle,
            "invariants": invariants,
            "invariants_auto": invariants_auto,
            "facts_memory": facts_memory,
            "facts_auto": facts_auto,
            "fact_labels": day_15.LABELS,
            "fact_keys": day_15.FACTS,
            "facts_auto_total": day_15.AUTO_LENGTH,
            "facts_prompt_limit": day_15.MAX_PROMPT,
            "invariant_rules": day_14.RULES,
            "invariant_questions": day_14.AUTO_QUESTIONS,
            "invariant_limit": day_14.MAX_PROMPT,
            "lifecycle_auto": lifecycle_auto,
            "lifecycle_steps": day_13.AUTO_STEPS,
            "lifecycle_transitions": day_13.TRANSITIONS,
            "lifecycle_limit": day_13.MAX_TEXT,
            "profile_labels": day_12.LABELS,
            "auto_length": len(day_12.AUTO_QUESTIONS),
            "personalization_prompt_limit": day_12.MAX_QUESTION,
            "memory_layers": day_11.LABELS,
            "memory_prompt_limit": day_11.MAX_PROMPT_CHARS,
            "description": markdown.render(description),
            "mode": settings.aiac_llm_mode,
            "provider": settings.aiac_llm_provider,
            "model": display_settings.aiac_llm_model if settings.aiac_llm_mode == "live" else "",
            "prompt": prompt,
            "agent_examples": day_06.EXAMPLES,
            "strategies_script_version": (WEB / "static" / "week_02_day_05.js").stat().st_mtime_ns,
            "memory_script_version": (WEB / "static" / "week_02_day_04.js").stat().st_mtime_ns,
            "memory_scenario": day_09.scenario() if task.week == 2 and task.day in (4, 5) else None,
            "token_script_version": (WEB / "static" / "week_02_day_03.js").stat().st_mtime_ns,
            "chat_script_version": (WEB / "static" / "week_02_day_02.js").stat().st_mtime_ns,
            "agent_script_version": (WEB / "static" / "week_02_day_01.js").stat().st_mtime_ns,
            "result": result,
            "error": error,
            "request_json": request_json,
            "experiment_defaults": day_02.DEFAULTS,
            "variants": day_02.VARIANTS,
            "day_02_script_version": (WEB / "static" / "day_02.js").stat().st_mtime_ns,
            "day_03_model": day_03.MODEL,
            "day_03_tasks": day_03.TASKS,
            "day_03_methods": day_03.METHODS,
            "day_03_script_version": (WEB / "static" / "day_03.js").stat().st_mtime_ns,
            "day_04_model": day_04.MODEL,
            "day_04_tasks": day_04.TASKS,
            "day_04_script_version": (WEB / "static" / "day_04.js").stat().st_mtime_ns,
            "day_05_defaults": day_05.DEFAULTS,
            "day_05_roles": day_05.ROLES,
            "day_05_tasks": day_03.TASKS,
            "day_05_script_version": (WEB / "static" / "day_05.js").stat().st_mtime_ns,
            "day_01_report": (
                {
                    "day": 1,
                    "state": "finished",
                    "created_at": datetime.now(UTC).isoformat(),
                    "plan": {"calls": 1, "request": json.loads(result["request_json"] or "{}")},
                    "runs": [
                        {
                            **result,
                            "request": json.loads(result["request_json"] or "{}"),
                            "response": json.loads(result["response_json"] or "{}"),
                            "status": json.loads(result["response_json"] or "{}").get("status"),
                            "usage": json.loads(result["response_json"] or "{}").get("usage"),
                        }
                    ],
                }
                if result and (task.week, task.day) == (1, 1)
                else None
            ),
        },
        status_code=status_code,
        headers={"Cache-Control": "no-store"}
        if task.week == 3
        or (task.week, task.day) == (4, 3)
        or mcp_report
        or order_report
        or pipeline_report
        or orchestration
        else None,
    )


@app.get("/weeks/{week}/days/{day}", response_class=HTMLResponse)
async def task_detail(request: Request, week: int, day: int) -> HTMLResponse:
    return task_page(request, get_task(week, day), Settings())


@app.post("/weeks/4/days/3/demo", response_class=HTMLResponse)
async def day_18_demo(
    request: Request, demo_action: Annotated[day_18.DemoAction, Form()]
) -> HTMLResponse:
    scheduler: day_18.Scheduler | None = getattr(request.app.state, "day_18_scheduler", None)
    if scheduler is not None:
        await scheduler.demo_control(demo_action)
    return task_page(
        request, get_task(4, 3), Settings(), status_code=200 if scheduler is not None else 503
    )


@app.post("/weeks/{week}/days/{day}", response_class=HTMLResponse)
async def task_run(
    request: Request,
    week: int,
    day: int,
    prompt: Annotated[str, Form(min_length=1, max_length=4000)],
    mcp_action: Annotated[day_16.Action | None, Form()] = None,
) -> HTMLResponse:
    task = get_task(week, day)
    settings = Settings()
    if (week, day) == (4, 1):
        if mcp_action is None or not prompt.strip():
            return task_page(
                request,
                task,
                settings,
                prompt=prompt,
                error="Выберите режим и заполните запрос.",
                status_code=422,
            )
        action = mcp_action
        report = await day_16.execute(action, prompt, settings)
        return task_page(
            request,
            task,
            settings,
            prompt=prompt,
            mcp_report=report,
            mcp_action=action,
            status_code=503 if report.error else 200,
        )
    if (week == 1 and day in (2, 3, 4, 5)) or week == 2:
        return task_page(
            request,
            task,
            settings,
            error="Используйте форму эксперимента этого дня.",
            status_code=422,
        )
    if (week == 5 and day in (1, 2, 3, 4, 5)) or week == 3 or (week == 4 and day in (2, 3, 4, 5)):
        return task_page(
            request, task, settings, error="Используйте страницу задания.", status_code=422
        )
    if not prompt.strip():
        return task_page(request, task, settings, error="Введите непустой текст.", status_code=422)
    try:
        result = await task.run(prompt, settings)
    except ModelError as exc:
        return task_page(
            request,
            task,
            settings,
            prompt=prompt,
            error=str(exc),
            request_json=exc.request_json,
            status_code=503,
        )
    return task_page(request, task, settings, prompt=prompt, result=asdict(result))


@app.post("/weeks/4/days/5/orchestrate", response_class=HTMLResponse)
async def day_20_orchestrate(
    request: Request,
    scenario: Annotated[day_20.Scenario, Form()],
    orchestration_mode: Annotated[day_20.Mode, Form()] = "automatic",
) -> HTMLResponse:
    settings = Settings()
    report = await day_20.execute(
        scenario, settings=settings if orchestration_mode == "agent" else None
    )
    return task_page(
        request,
        get_task(4, 5),
        settings,
        orchestration=report,
        orchestration_scenario=scenario,
        orchestration_mode=orchestration_mode,
    )


@app.post("/weeks/4/days/4/pipeline", response_class=HTMLResponse)
async def day_19_pipeline(
    request: Request,
    scenario: Annotated[day_19.Scenario, Form()],
    pipeline_mode: Annotated[day_19.Mode, Form()] = "automatic",
) -> HTMLResponse:
    settings = Settings()
    report = await day_19.execute(scenario, settings=settings if pipeline_mode == "agent" else None)
    return task_page(
        request,
        get_task(4, 4),
        settings,
        pipeline_report=report,
        pipeline_scenario=scenario,
        pipeline_mode=pipeline_mode,
        status_code=422
        if report.steps and report.steps[-1].status == "error"
        else 503
        if report.reason and not report.steps
        else 200,
    )


@app.post("/weeks/4/days/2/lookup", response_class=HTMLResponse)
async def day_17_lookup(
    request: Request,
    order_id: Annotated[int, Form(ge=1, le=999999)],
    action: Annotated[day_17.Action, Form()],
) -> HTMLResponse:
    settings = Settings()
    report = await day_17.execute(action, order_id, settings)
    return task_page(
        request,
        get_task(4, 2),
        settings,
        order_report=report,
        order_id=order_id,
        status_code=503 if report.error else 200,
    )


@app.post("/weeks/3/days/1/memory")
async def day_11_memory(
    request: Request,
    action: Annotated[day_11.Action | None, Form()] = None,
    dialog_action: Annotated[day_11.Action | None, Query()] = None,
    prompt: Annotated[str, Form()] = "",
    key: Annotated[str, Form(max_length=64)] = "",
    value: Annotated[str, Form(max_length=1000)] = "",
) -> Response:
    task = get_task(3, 1)
    settings = Settings()
    prompt = prompt.replace("\r\n", "\n").replace("\r", "\n")
    selected_action = dialog_action or action
    if selected_action is None:
        return task_page(
            request, task, settings, prompt=prompt, error="Выберите действие.", status_code=422
        )
    try:
        await day_11.execute(selected_action, prompt, key, value, settings)
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return task_page(request, task, settings, prompt=prompt, error=str(exc), status_code=status)
    return RedirectResponse(task.url, status_code=303)


def personalization_error(
    request: Request, settings: Settings, exc: Exception, *, prompt: str = ""
) -> HTMLResponse:
    status = 409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
    return task_page(
        request, get_task(3, 2), settings, prompt=prompt, error=str(exc), status_code=status
    )


@app.post("/weeks/3/days/2/ask")
async def day_12_ask(
    request: Request,
    profile_id: Annotated[day_12.ProfileId, Form()],
    mode: Annotated[day_12.Mode, Form()],
    prompt: Annotated[str, Form()] = "",
) -> Response:
    settings = Settings()
    try:
        await day_12.ask(profile_id, mode, prompt, settings)
    except (HistoryError, ValueError, ModelError) as exc:
        return personalization_error(request, settings, exc, prompt=prompt)
    return RedirectResponse(get_task(3, 2).url, status_code=303)


@app.post("/weeks/3/days/2/auto/{profile_id}/step")
async def day_12_auto_step(
    request: Request,
    profile_id: day_12.ProfileId,
    expected: Annotated[int, Form(ge=0, le=10)],
    run_id: Annotated[str, Form()],
) -> Response:
    try:
        state = await day_12.auto_step(profile_id, expected, run_id, Settings())
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return JSONResponse({"error": str(exc)}, status_code=status)
    return templates.TemplateResponse(
        request=request,
        name="week_03_day_02_auto_table.html",
        context={
            "rows": state.profiles[profile_id].auto_series,
            "auto_run_id": state.id,
            "profile_id": profile_id,
            "grade_url": get_task(3, 2).url + "/grade",
            "auto_length": len(day_12.AUTO_QUESTIONS),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.post("/weeks/3/days/2/preferences")
def day_12_preferences(
    request: Request,
    profile_id: Annotated[day_12.ProfileId, Form()],
    length: Annotated[day_12.Length, Form()],
    code: Annotated[day_12.Code, Form()],
    tone: Annotated[day_12.Tone, Form()],
    constraints: Annotated[str, Form()] = "",
) -> Response:
    settings = Settings()
    try:
        if len(constraints) > 500:
            raise ValueError("Ограничения профиля должны занимать не более 500 символов.")
        day_12.update_profile(
            profile_id,
            day_12.Preferences(
                length=length, code=code, tone=tone, constraints=constraints.strip()
            ),
        )
    except (HistoryError, ValueError) as exc:
        return personalization_error(request, settings, exc)
    return RedirectResponse(get_task(3, 2).url, status_code=303)


@app.post("/weeks/3/days/2/grade")
def day_12_grade(
    request: Request,
    profile_id: Annotated[day_12.ProfileId, Form()],
    observation_id: Annotated[str, Form()],
    mark: Annotated[bool, Form()],
) -> Response:
    settings = Settings()
    try:
        day_12.grade(profile_id, observation_id, mark)
    except (HistoryError, ValueError) as exc:
        return personalization_error(request, settings, exc)
    return RedirectResponse(get_task(3, 2).url, status_code=303)


@app.post("/weeks/3/days/3/ask")
async def day_13_ask(
    request: Request,
    task_id: Annotated[str, Form()],
    revision: Annotated[int, Form(ge=0)],
    prompt: Annotated[str, Form()] = "",
) -> Response:
    settings = Settings()
    task = get_task(3, 3)
    try:
        event = await day_13.ask(prompt, settings, task_id=task_id, revision=revision)
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return task_page(request, task, settings, error=str(exc), prompt=prompt, status_code=status)
    if not event.accepted:
        return task_page(
            request, task, settings, error=event.message, prompt=prompt, status_code=422
        )
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/3/days/3/command")
def day_13_command(
    request: Request,
    action: Annotated[day_13.Command, Form()],
    task_id: Annotated[str, Form()],
    revision: Annotated[int, Form(ge=0)],
    goal: Annotated[str, Form()] = "",
) -> Response:
    settings = Settings()
    task = get_task(3, 3)
    try:
        event = day_13.command(action, goal, task_id=task_id, revision=revision)
    except (HistoryError, ValueError) as exc:
        status = 409 if isinstance(exc, HistoryError) else 422
        return task_page(request, task, settings, error=str(exc), status_code=status)
    if not event.accepted:
        return task_page(request, task, settings, error=event.message, status_code=422)
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/3/days/3/auto/step")
async def day_13_auto_step(
    request: Request,
    expected: Annotated[int, Form(ge=0, le=len(day_13.AUTO_STEPS))],
    run_id: Annotated[str, Form()],
) -> Response:
    try:
        state = await day_13.auto_step(expected, run_id, Settings())
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return JSONResponse({"error": str(exc)}, status_code=status)
    return templates.TemplateResponse(
        request=request,
        name="week_03_day_03_auto_table.html",
        context={"lifecycle_auto": state, "lifecycle_steps": day_13.AUTO_STEPS},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/weeks/3/days/4/ask")
async def day_14_ask(request: Request, prompt: Annotated[str, Form()] = "") -> Response:
    task = get_task(3, 4)
    settings = Settings()
    try:
        await day_14.ask(prompt, settings)
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return task_page(request, task, settings, error=str(exc), prompt=prompt, status_code=status)
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/3/days/4/change")
def day_14_change(
    request: Request,
    rule: Annotated[day_14.Rule, Form()],
    value: Annotated[str, Form()],
    snapshot_id: Annotated[str, Form()],
    version: Annotated[int, Form(ge=0)],
) -> Response:
    task = get_task(3, 4)
    try:
        day_14.change(rule, value, snapshot_id=snapshot_id, version=version)
    except (HistoryError, ValueError) as exc:
        status = 409 if isinstance(exc, HistoryError) else 422
        return task_page(request, task, Settings(), error=str(exc), status_code=status)
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/3/days/4/auto/step")
async def day_14_auto_step(
    request: Request,
    expected: Annotated[int, Form(ge=0, le=len(day_14.AUTO_QUESTIONS))],
    run_id: Annotated[str, Form()],
) -> Response:
    try:
        state = await day_14.auto_step(expected, run_id, Settings())
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return JSONResponse({"error": str(exc)}, status_code=status)
    return templates.TemplateResponse(
        request=request,
        name="week_03_day_04_auto_table.html",
        context={"invariants_auto": state, "invariant_questions": day_14.AUTO_QUESTIONS},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/weeks/3/days/5/dialogue")
async def day_15_dialogue(
    request: Request,
    action: Annotated[Literal["update", "ask"], Query()],
    prompt: Annotated[str, Form()] = "",
    key: Annotated[day_15.FactKey, Form()] = "deadline",
) -> Response:
    task = get_task(3, 5)
    settings = Settings()
    try:
        if action == "update":
            await day_15.update(prompt, settings)
        else:
            await day_15.ask(key, settings)
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return task_page(request, task, settings, error=str(exc), prompt=prompt, status_code=status)
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/3/days/5/finish")
def day_15_finish(request: Request) -> Response:
    task = get_task(3, 5)
    try:
        day_15.finish()
    except HistoryError as exc:
        return task_page(request, task, Settings(), error=str(exc), status_code=409)
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/3/days/5/auto/step")
async def day_15_auto_step(
    request: Request,
    expected: Annotated[int, Form(ge=0, le=day_15.AUTO_LENGTH)],
    run_id: Annotated[str, Form()],
) -> Response:
    try:
        state = await day_15.auto_step(expected, run_id, Settings())
    except (HistoryError, ValueError, ModelError) as exc:
        status = (
            409 if isinstance(exc, HistoryError) else 503 if isinstance(exc, ModelError) else 422
        )
        return JSONResponse({"error": str(exc)}, status_code=status)
    return templates.TemplateResponse(
        request=request,
        name="week_03_day_05_auto_table.html",
        context={"facts_auto": state, "facts_auto_total": day_15.AUTO_LENGTH},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/weeks/3/days/{day}/reset")
def reset_week_three(
    request: Request,
    day: int,
    scope: Annotated[str, Form()],
    snapshot_id: Annotated[str, Form()],
) -> Response:
    stores: dict[tuple[int, str], Callable[[], JsonHistory]] = {
        (2, "all"): day_12.store,
        (3, "manual"): day_13.store,
        (3, "auto"): day_13.auto_store,
        (4, "manual"): day_14.store,
        (4, "auto"): lambda: day_14.store(auto=True),
        (5, "manual"): day_15.store,
        (5, "auto"): lambda: day_15.store(auto=True),
    }
    factory = stores.get((day, scope))
    if factory is None:
        raise HTTPException(status_code=404, detail="Данные для сброса не найдены")
    task = get_task(3, day)
    try:
        factory().reset(snapshot_id)
    except HistoryError as exc:
        return task_page(request, task, Settings(), error=str(exc), status_code=409)
    return RedirectResponse(task.url, status_code=303)


@app.post("/weeks/1/days/2/plan")
async def day_02_plan(config: day_02.ExperimentInput) -> JSONResponse:
    try:
        return JSONResponse(day_02.plan(config, Settings()))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


@app.post("/weeks/1/days/2/runs")
async def day_02_run(config: day_02.RunInput) -> JSONResponse:
    try:
        return JSONResponse(await day_02.execute(config, Settings()))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.post("/weeks/1/days/3/plan")
async def day_03_plan(config: day_03.Selection) -> JSONResponse:
    try:
        return JSONResponse(day_03.plan(config))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


@app.post("/weeks/1/days/3/runs")
async def day_03_run(config: day_03.RunInput) -> JSONResponse:
    try:
        return JSONResponse(await day_03.execute(config, Settings()))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.post("/weeks/1/days/4/plan")
async def day_04_plan(config: day_04.Selection) -> JSONResponse:
    return JSONResponse(day_04.plan(config))


@app.post("/weeks/1/days/4/runs")
async def day_04_run(config: day_04.RunInput) -> JSONResponse:
    try:
        return JSONResponse(await day_04.execute(config, Settings()))
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/weeks/1/days/5/models")
async def day_05_models() -> JSONResponse:
    try:
        ids = await list_models(Settings())
        return JSONResponse(
            {"models": [{"id": model, "rates": day_05.default_rates(model)} for model in ids]},
            headers={"Cache-Control": "no-store"},
        )
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.post("/weeks/1/days/5/plan")
async def day_05_plan(config: day_05.Selection) -> JSONResponse:
    return JSONResponse(day_05.plan(config))


@app.post("/weeks/1/days/5/runs")
async def day_05_run(config: day_05.RunInput) -> JSONResponse:
    try:
        return JSONResponse(await day_05.execute(config, Settings()))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.post("/weeks/1/days/{day}/report")
async def download_report(day: int, request: Request) -> Response:
    if day not in range(1, 6):
        raise HTTPException(status_code=404, detail="Отчёт не найден")
    body = await request.body()
    if len(body) > 8_000_000:
        raise HTTPException(status_code=413, detail="Слишком большой отчёт")
    try:
        snapshot = json.loads(body)
        if (
            not isinstance(snapshot, dict)
            or not isinstance(snapshot.get("plan"), dict)
            or not isinstance(snapshot.get("runs"), list)
            or len(snapshot["runs"]) > 1500
        ):
            raise ValueError("Invalid snapshot")
        text = render_report(day, snapshot)
    except (ValueError, TypeError, KeyError, AttributeError):
        return JSONResponse({"error": "Некорректные данные отчёта."}, status_code=422)
    return Response(
        text,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="week-01-day-{day:02}.md"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/weeks/2/days/1/run")
async def day_06_run(config: day_06.AgentInput) -> JSONResponse:
    try:
        return JSONResponse(await day_06.execute(config, Settings()))
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/weeks/2/days/2/history")
async def day_07_history() -> JSONResponse:
    try:
        return JSONResponse(day_07.read(), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/2/new")
async def day_07_new() -> JSONResponse:
    try:
        return JSONResponse(day_07.new(), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/2/run")
async def day_07_run(config: day_06.AgentInput) -> JSONResponse:
    try:
        return JSONResponse(
            await day_07.execute(config, Settings()), headers={"Cache-Control": "no-store"}
        )
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/weeks/2/days/3/history")
async def day_08_history() -> JSONResponse:
    try:
        return JSONResponse(day_08.read(Settings()), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/3/new")
async def day_08_new() -> JSONResponse:
    try:
        return JSONResponse(day_08.new(Settings()), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/3/run")
async def day_08_run(config: day_08.ChatInput) -> JSONResponse:
    try:
        return JSONResponse(
            await day_08.execute(config, Settings()), headers={"Cache-Control": "no-store"}
        )
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/weeks/2/days/4/history")
async def day_09_history() -> JSONResponse:
    try:
        return JSONResponse(day_09.read(), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/4/new")
async def day_09_new(config: day_09.SettingsInput) -> JSONResponse:
    try:
        return JSONResponse(day_09.new(config), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/4/run")
async def day_09_run(config: day_09.MemorySettings) -> JSONResponse:
    try:
        return JSONResponse(
            await day_09.execute(config, Settings()), headers={"Cache-Control": "no-store"}
        )
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/weeks/2/days/4/comparison")
async def day_09_comparison() -> JSONResponse:
    try:
        return JSONResponse(day_09.experiment_read(), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/4/comparison/start")
async def day_09_comparison_start(config: day_09.SettingsInput) -> JSONResponse:
    try:
        return JSONResponse(day_09.start_experiment(config), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/weeks/2/days/4/comparison/step")
async def day_09_comparison_step() -> JSONResponse:
    try:
        return JSONResponse(
            await day_09.experiment_step(Settings()), headers={"Cache-Control": "no-store"}
        )
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


def strategy_response(action: Callable[[], dict[str, Any]]) -> JSONResponse:
    try:
        return JSONResponse(action(), headers={"Cache-Control": "no-store"})
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.get("/weeks/2/days/5/history")
async def day_10_history() -> JSONResponse:
    return strategy_response(day_10.read)


@app.post("/weeks/2/days/5/new")
async def day_10_new(config: day_10.Options) -> JSONResponse:
    return strategy_response(lambda: day_10.new(config))


@app.post("/weeks/2/days/5/strategy")
async def day_10_strategy(config: day_10.Options) -> JSONResponse:
    return strategy_response(lambda: day_10.change_strategy(config))


@app.post("/weeks/2/days/5/branch")
async def day_10_branch(config: day_10.BranchInput) -> JSONResponse:
    return strategy_response(lambda: day_10.switch(config))


@app.post("/weeks/2/days/5/checkpoint")
async def day_10_checkpoint(config: day_10.CheckpointInput) -> JSONResponse:
    return strategy_response(lambda: day_10.save_checkpoint(config))


@app.post("/weeks/2/days/5/fork")
async def day_10_fork(config: day_10.ForkInput) -> JSONResponse:
    return strategy_response(lambda: day_10.fork(config))


@app.post("/weeks/2/days/5/run")
async def day_10_run(config: day_08.ChatInput) -> JSONResponse:
    try:
        return JSONResponse(
            await day_10.execute(config, Settings()), headers={"Cache-Control": "no-store"}
        )
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)


@app.get("/weeks/2/days/5/comparison")
async def day_10_comparison() -> JSONResponse:
    return strategy_response(day_10.comparison_read)


@app.post("/weeks/2/days/5/comparison/start")
async def day_10_comparison_start(config: day_10.Options) -> JSONResponse:
    return strategy_response(lambda: day_10.comparison_start(config))


@app.post("/weeks/2/days/5/comparison/step")
async def day_10_comparison_step() -> JSONResponse:
    try:
        return JSONResponse(
            await day_10.comparison_step(Settings()), headers={"Cache-Control": "no-store"}
        )
    except HistoryError as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except ModelError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


_indexing_lock = asyncio.Lock()


@app.post("/weeks/5/days/1/index", response_class=HTMLResponse)
async def day_21_index(
    request: Request,
    action: Annotated[Literal["compare", "embed"], Form()],
    embedding_model: Annotated[str, Form()] = "text-embedding-3-small",
) -> HTMLResponse:
    settings = Settings()
    if _indexing_lock.locked():
        return task_page(
            request, get_task(5, 1), settings, error="Индексация уже выполняется.", status_code=409
        )
    async with _indexing_lock:
        try:
            report = await asyncio.to_thread(day_21.prepare)
            if action == "embed":
                await embed(report, settings, embedding_model)
            report["saved_to"] = str(await asyncio.to_thread(day_21.save, report))
        except (OSError, ValueError):
            return task_page(
                request,
                get_task(5, 1),
                settings,
                error="Не удалось прочитать корпус или сохранить индекс.",
                status_code=409,
            )
        except ModelError as exc:
            return task_page(request, get_task(5, 1), settings, error=str(exc), status_code=503)
    return task_page(request, get_task(5, 1), settings, indexing=report)


@app.post("/weeks/5/days/2/compare", response_class=HTMLResponse)
async def day_22_compare(
    request: Request, question: Annotated[str, Form(max_length=2000)]
) -> HTMLResponse:
    settings = Settings()
    try:
        comparison = await day_22.compare(question, settings)
    except (OSError, ValueError):
        return task_page(
            request,
            get_task(5, 2),
            settings,
            prompt=question,
            error="Не удалось прочитать индекс Дня 21.",
            status_code=409,
        )
    except ModelError as exc:
        return task_page(
            request, get_task(5, 2), settings, prompt=question, error=str(exc), status_code=503
        )
    return task_page(request, get_task(5, 2), settings, prompt=question, rag_comparison=comparison)


@app.post("/weeks/5/days/3/compare", response_class=HTMLResponse)
async def day_23_compare(
    request: Request,
    threshold: Annotated[float, Form(ge=-1, le=1)] = 0.3,
    before: Annotated[int, Form(ge=1, le=20)] = 10,
    after: Annotated[int, Form(ge=1, le=20)] = 5,
) -> HTMLResponse:
    settings = Settings()
    try:
        report = await day_23.experiment(settings, threshold, before, after)
    except (OSError, ValueError):
        return task_page(
            request,
            get_task(5, 3),
            settings,
            error="Не удалось прочитать индекс или сохранить результат.",
            status_code=409,
        )
    except ModelError as exc:
        return task_page(request, get_task(5, 3), settings, error=str(exc), status_code=503)
    return task_page(request, get_task(5, 3), settings, rag_comparison=report)


@app.post("/weeks/5/days/4/answer", response_class=HTMLResponse)
async def day_24_answer(
    request: Request,
    question: Annotated[str, Form(max_length=2000)],
    threshold: Annotated[float, Form(ge=-1, le=1)] = 0.3,
) -> HTMLResponse:
    settings = Settings()
    try:
        report = await day_24.answer(question, threshold, settings)
    except (OSError, ValueError):
        return task_page(
            request,
            get_task(5, 4),
            settings,
            prompt=question,
            error="Не удалось прочитать индекс или сохранить результат.",
            status_code=409,
        )
    except ModelError as exc:
        return task_page(
            request, get_task(5, 4), settings, prompt=question, error=str(exc), status_code=503
        )
    return task_page(request, get_task(5, 4), settings, prompt=question, rag_comparison=report)


@app.post("/weeks/5/days/5/chat", response_class=HTMLResponse)
async def day_25_chat(
    request: Request,
    question: Annotated[str, Form(max_length=2000)] = "",
    goal: Annotated[str, Form(max_length=1000)] = "Разобраться в событиях глав I–VII",
    action: Annotated[Literal["send", "reset"], Form()] = "send",
) -> HTMLResponse:
    settings = Settings()
    error = None
    try:
        if action == "reset":
            day_25.reset()
        else:
            await day_25.turn(question, goal, settings)
    except (ModelError, HistoryError) as exc:
        error = str(exc)
    except (OSError, ValueError):
        error = "Не удалось прочитать индекс или сохранить диалог. Повтора не было."
    return task_page(
        request,
        get_task(5, 5),
        settings,
        prompt=question,
        error=error,
        status_code=503 if error else 200,
    )
