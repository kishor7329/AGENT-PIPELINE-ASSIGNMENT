import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pipeline_after import (
    build_request_after,
    extract_relevant_section,
    fake_retrieve_raw_document,
    summarize_history,
)
from pipeline_before import build_request_before
from token_utils import count_tokens


def test_extract_relevant_section_keeps_only_matching_sections():
    raw = fake_retrieve_raw_document()
    trimmed = extract_relevant_section(raw, ["refund", "return"])
    assert "RETURNS" in trimmed
    assert "UNRELATED LEGAL BOILERPLATE" not in trimmed


def test_extract_relevant_section_is_much_smaller_than_raw():
    raw = fake_retrieve_raw_document()
    trimmed = extract_relevant_section(raw, ["shipping"])
    assert count_tokens(trimmed) < count_tokens(raw) * 0.5


def test_summarize_history_collapses_old_steps():
    history = ["step1 result full text", "step2 result full text", "step3 result full text"]
    summary = summarize_history(history, keep_last_n=1)
    assert "Summary of 2 earlier step" in summary
    assert "step3 result full text" in summary
    assert "step1 result full text" not in summary


def test_summarize_history_noop_when_short():
    history = ["only step"]
    summary = summarize_history(history, keep_last_n=1)
    assert summary == "only step"


def test_after_pipeline_uses_fewer_tokens_than_before():
    query = "What's the refund policy for a damaged order, and has my order #4471 shipped yet?"

    history_before = []
    total_before = 0
    for step in range(1, 4):
        req = build_request_before(query, step, history_before)
        total_before += count_tokens(req)
        history_before.append(f"[step {step} tool result]: " + fake_retrieve_raw_document()[:2000])

    history_after = []
    total_after = 0
    cached = False
    for step in range(1, 4):
        req = build_request_after(query, step, history_after, system_prompt_cached=cached)
        total_after += count_tokens(req)
        cached = True
        history_after.append(f"[step {step} result]: (trimmed excerpt)")

    assert total_after < total_before * 0.5, (
        f"Expected at least 50% reduction, got before={total_before} after={total_after}"
    )


def test_step3_after_needs_almost_no_tokens_since_no_new_tools_or_docs():
    req = build_request_after("final answer please", 3, ["prior context"], system_prompt_cached=True)
    assert count_tokens(req) < 100
