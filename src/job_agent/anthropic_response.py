"""Shared parsing for Anthropic Messages API responses.

A response is a list of content blocks, not a promise that the first block
is text. Models may return thinking or tool blocks before the answer, and
the answer itself may span several text blocks.
"""
from typing import Any


def extract_response_text(message: Any, *, required: bool = True) -> str:
    """Return all text blocks in response order, ignoring every other block.

    Text blocks are joined without an inserted separator because they are
    contiguous segments of one answer. By default, a response with no text
    is an error rather than an empty document. Batch collectors can pass
    ``required=False`` when their existing contract is to turn an unusable
    entry into a rejection instead of aborting the whole collection.
    """
    parts = []
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) != "text":
            continue
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)

    text = "".join(parts)
    if required and not text:
        raise ValueError("Anthropic response contained no text")
    return text
