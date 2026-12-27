from __future__ import annotations

import hashlib
from bisect import bisect_left
from dataclasses import dataclass


@dataclass(frozen=True)
class CodeChunk:
    index: int
    content: str
    line_start: int
    line_end: int
    sha256: str


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _newline_positions(text: str) -> list[int]:
    return [index for index, char in enumerate(text) if char == "\n"]


def _line_at(newline_positions: list[int], position: int) -> int:
    return bisect_left(newline_positions, position) + 1


def chunk(source: str, max_chars: int, overlap_chars: int) -> list[CodeChunk]:
    """Port of the Spring CodeChunker: overlapping chunks with 1-based line ranges."""
    if max_chars < 1 or overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("chunk limits are invalid")
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return []
    newline_positions = _newline_positions(text)

    chunks: list[CodeChunk] = []
    start = 0
    while start < len(text):
        tentative_end = min(start + max_chars, len(text))
        end = tentative_end
        if tentative_end < len(text):
            newline = text.rfind("\n", start, tentative_end)
            if newline > start + max_chars // 2:
                end = newline + 1
        if end <= start:
            end = tentative_end

        content = text[start:end]
        line_start = _line_at(newline_positions, start)
        line_end = _line_at(newline_positions, max(start, end - 1))
        chunks.append(CodeChunk(len(chunks), content, line_start, line_end, _sha256(content)))
        if end == len(text):
            break
        start = max(start + 1, end - overlap_chars)
    return chunks
