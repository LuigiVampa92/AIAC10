"""Day 21: two reproducible document partitions, comparison and local indexes."""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from aiac.config import ROOT

CORPUS = ROOT / "data/corpora/monte_cristo"
OUTPUT = ROOT / "data/week_05/day_01"
SIZE = 1600


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def partition(text: str, structured: bool) -> list[tuple[int, int]]:
    """Exact, non-overlapping source spans; structural mode preserves paragraphs."""
    if not structured:
        return [(start, min(start + SIZE, len(text))) for start in range(0, len(text), SIZE)]
    boundaries = [match.end() for match in re.finditer(r"\n\s*\n", text)] + [len(text)]
    spans = []
    start = 0
    for end in boundaries:
        if end - start >= SIZE:
            spans.append((start, end))
            start = end
    if start < len(text):
        if spans and len(text) - start < SIZE // 2:
            spans[-1] = (spans[-1][0], len(text))
        else:
            spans.append((start, len(text)))
    return spans


def prepare(corpus: Path = CORPUS) -> dict[str, Any]:
    documents = []
    for number in range(1, 8):
        path = corpus / f"chapter_{number:02}.txt"
        text = path.read_text(encoding="utf-8")
        if not text.startswith("## ") or len(text) > 100_000:
            raise ValueError("Некорректный корпус: проверьте подготовку глав.")
        documents.append((path.name, text))
    versions: dict[str, Any] = {}
    for strategy in ("fixed", "structure"):
        chunks: list[dict[str, Any]] = []
        for filename, text in documents:
            section = text.splitlines()[0].removeprefix("## ")
            for start, end in partition(text, strategy == "structure"):
                # A boundary inside an unclosed sentence is an explicitly heuristic metric.
                broken = []
                for position in (start, end):
                    if position in (0, len(text)):
                        continue
                    before = text[:position].rstrip()
                    after = text[position:]
                    broken.append(
                        not before.endswith((".", "!", "?", "…"))
                        and not (text[position - 1] == "\n" and after.startswith("\n"))
                    )
                chunks.append(
                    {
                        "chunk_id": f"{strategy}:{filename}:{start}:{end}",
                        "source": "https://www.lib.ru/INOOLD/DUMA/montekristo1.txt",
                        "file": filename,
                        "title": "Граф Монте-Кристо",
                        "section": section,
                        "source_sha256": digest(text),
                        "start": start,
                        "end": end,
                        "text": text[start:end],
                        "characters": end - start,
                        "sentence_break_heuristic": any(broken),
                        "heading_detached": start == 0 and end < text.find("\n\n") + 2,
                        "section_in_text": start == 0,
                    }
                )
        sizes = [c["characters"] for c in chunks]
        versions[strategy] = {
            "chunks": chunks,
            "metrics": {
                "count": len(chunks),
                "min": min(sizes),
                "max": max(sizes),
                "mean": round(sum(sizes) / len(sizes), 1),
                "sentence_break_heuristic": sum(c["sentence_break_heuristic"] for c in chunks),
                "heading_detached": sum(c["heading_detached"] for c in chunks),
                "without_inline_heading": sum(not c["section_in_text"] for c in chunks),
                "functions_tables_lists": "неприменимо к корпусу романа",
            },
        }
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "target_characters": SIZE,
        "characters": sum(len(t) for _, t in documents),
        "versions": versions,
    }


def save(report: dict[str, Any], output: Path = OUTPUT) -> Path:
    """New immutable run directory; partial runs never replace an older index."""
    destination = output / uuid4().hex
    destination.mkdir(parents=True)
    for strategy, version in report["versions"].items():
        (destination / f"{strategy}.json").write_text(
            json.dumps(version, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    (destination / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return destination


def latest(output: Path = OUTPUT) -> dict[str, Any] | None:
    """Read the most recent completed run without calling an embedding provider."""
    reports = sorted(output.glob("*/report.json"), key=lambda p: p.stat().st_mtime_ns)
    if not reports:
        return None
    path = reports[-1]
    if not path.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Каталог индексов должен находиться внутри проекта.")
    report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    report["saved_to"] = str(path.parent)
    return report
