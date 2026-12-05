import json

import pytest

from aiac.tasks.week_05 import day_01 as day


def test_partitions_preserve_source_and_structural_paragraphs():
    text = "## I. Глава\n\n" + ("Предложение. " * 100 + "\n\n") * 7
    for structured in (False, True):
        spans = day.partition(text, structured)
        assert "".join(text[a:b] for a, b in spans) == text
        assert all(a < b for a, b in spans)
        if structured:
            assert all(text[:b].endswith("\n\n") for _, b in spans)
        else:
            assert all(b - a <= day.SIZE for a, b in spans)


def test_prepare_save_metadata_and_immutable_runs(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    text = "## I. Глава\n\n" + "Текст. " * 600
    for n in range(1, 8):
        (corpus / f"chapter_{n:02}.txt").write_text(text)
    report = day.prepare(corpus)
    for version in report["versions"].values():
        for chunk in version["chunks"]:
            assert chunk["text"] == text[chunk["start"] : chunk["end"]]
            assert chunk["section"] == "I. Глава"
            assert chunk["source_sha256"] == day.digest(text)
    first = day.save(report, tmp_path / "runs")
    second = day.save(report, tmp_path / "runs")
    assert first != second
    assert json.loads((first / "fixed.json").read_text())["chunks"]


def test_missing_corpus_is_error(tmp_path):
    with pytest.raises(OSError):
        day.prepare(tmp_path)
