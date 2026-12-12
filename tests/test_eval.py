"""Evaluation and delivery scripts (eval/, run.py): photo variants, launcher, Part A results file."""
import socket

from app import pipeline
from tests.fakes import CLEAN, Fixed, make_pdf


def test_phone_photo_variants_are_valid_images():
    from eval.make_variants import VARIANTS, page_image
    img = page_image(make_pdf(), edge=600)
    for name, fn in VARIANTS.items():
        out = fn(img)
        assert out.mode == "RGB" and min(out.size) > 300, name


def test_launcher_finds_free_port_and_missing_key():
    import run
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        port = busy.getsockname()[1]
        assert run.free_port(port, tries=5) != port
    assert run.missing_key({"EXTRACTOR_MODEL": "gemini-3.5-flash-lite"}) == "GEMINI_API_KEY"
    assert run.missing_key({"EXTRACTOR_MODEL": "claude-haiku-5-5", "ANTHROPIC_API_KEY": "x"}) is None


def test_final_results_entry_has_time_tokens_cost_and_calculation(monkeypatch):
    from eval import final_results
    monkeypatch.setattr(pipeline, "get_provider", lambda m, retries=None, **kw: Fixed("gemini-3.5-flash-lite", CLEAN))
    r = pipeline.run(make_pdf(), "gemini-3.5-flash-lite", 800)
    truth = {f: [r["form"][f]] for f in ("full_name", "street", "postal_code", "city", "supply_number")}
    e = final_results.bill_entry("x.pdf", r, truth)
    out = final_results.build([e], {"model": "gemini-3.5-flash-lite"})
    assert e["correct_vs_ground_truth"] == "5/5"
    assert e["response_time_ms"] >= 0 and e["model_time_ms"] == 5
    assert e["cost_eur"] > 0 and "€/$" in e["calculation"]
    assert out["totals"]["cost_eur"] == e["cost_eur"]
    assert "gemini-3.5-flash-lite" in out["prices_usd_per_1m_tokens"]


def test_simulation_reproduces_the_chosen_strategy_without_the_private_answers(monkeypatch, tmp_path):
    """A reviewer's clone has only the published results: the chosen strategy must still replay on all 25 tests."""
    import shutil
    from eval import simulate
    shutil.copytree(simulate.ROOT / "results" / "benchmark", tmp_path / "results" / "benchmark")
    monkeypatch.setattr(simulate, "ROOT", tmp_path)
    by_name = {r["name"]: r for r in simulate.rows()}
    chosen = by_name["3.5 Flash-Lite → 3.8 αν ⚠ σε κρίσιμο πεδίο"]
    assert chosen["bills"] == 25 and chosen["escalated"] == 8 and chosen["critical"] == 0
    assert by_name["3.5 + 3.1 μαζί → 3.8 αν ⚠ ή διαφωνούν"]["skipped"] > 0  # needs values: said in the table
