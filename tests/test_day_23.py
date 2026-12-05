from aiac.rag.hybrid import fusion, lexical
from aiac.tasks.week_05.day_03 import relevant


def test_exact_lexical_and_fusion_deduplication():
    chunks = [
        {"chunk_id": "a", "text": "Фараон Леклер"},
        {"chunk_id": "b", "text": "Мерседес Фернан"},
    ]
    hits = lexical(chunks, "Леклер", 5)
    assert [c["chunk_id"] for c in hits] == ["a"]
    assert len(fusion(hits, hits, 5)) == 1
    assert lexical(chunks, "неизвестно", 5) == []


def test_reference_requires_complete_span():
    reference = {"file": "a", "evidence_start": 10, "evidence_end": 20}
    assert relevant({"file": "a", "start": 0, "end": 20}, reference)
    assert not relevant({"file": "a", "start": 11, "end": 30}, reference)
