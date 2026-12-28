import pytest

from app.evaluation.runner import load_cases, retrieval_metrics
from app.llm.factory import build_llm
from tests.conftest import make_settings


def test_retrieval_metrics():
    assert retrieval_metrics([1, 2, None, 4]) == {
        "hit_at_1": 0.25,
        "hit_at_4": 0.75,
        "mrr": pytest.approx(0.438, abs=0.001),
    }


def test_golden_set_points_to_existing_content(container):
    """A renamed document or section must not silently turn into a failed case."""
    chunks = container.store.all_chunks()
    for case in load_cases(container.settings.data_dir / "eval" / "golden.jsonl"):
        if case.document:
            text = " ".join(
                c.text.replace("\n", " ")
                for c in chunks
                if c.filename == case.document and case.section in c.section
            )
            assert all(term in text for term in case.must_contain), case.question


def test_evaluation_with_offline_models(container):
    report = container.evaluator.run()
    assert report.cases >= 30
    assert report.routing_accuracy >= 0.95
    assert report.retrieval["hybrid_rerank"]["hit_at_4"] >= 0.8


def test_bedrock_model_is_built_without_calling_aws(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    settings = make_settings(tmp_path, llm_provider="bedrock", bedrock_model_id="test.model-v1")
    model = build_llm(settings)
    assert model.model_id == "test.model-v1"
    assert model.temperature is None
