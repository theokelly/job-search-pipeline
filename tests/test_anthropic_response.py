"""Regression tests for Anthropic response text extraction."""
from types import SimpleNamespace

import pytest
from anthropic.types import TextBlock, ThinkingBlock

from job_agent.anthropic_response import extract_response_text


def test_ignores_non_text_and_joins_all_text_blocks():
    message = SimpleNamespace(content=[
        ThinkingBlock(type="thinking", thinking="private", signature="sig"),
        TextBlock(type="text", text="APPROVE - "),
        SimpleNamespace(type="tool_use", text="not answer text"),
        TextBlock(type="text", text="strong fit"),
    ])

    assert extract_response_text(message) == "APPROVE - strong fit"


def test_missing_text_is_an_error_by_default():
    message = SimpleNamespace(content=[
        ThinkingBlock(type="thinking", thinking="private", signature="sig"),
    ])

    with pytest.raises(ValueError, match="contained no text"):
        extract_response_text(message)


def test_missing_text_can_be_empty_for_batch_collectors():
    assert extract_response_text(SimpleNamespace(content=[]), required=False) == ""
