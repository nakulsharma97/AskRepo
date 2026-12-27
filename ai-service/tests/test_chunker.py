from app.chunker import chunk


def test_chunks_overlap_and_keep_one_based_source_line_ranges():
    chunks = chunk("abcde\nfghij\nklmno", 8, 2)

    assert len(chunks) == 3
    assert chunks[0].line_start == 1
    assert chunks[0].line_end == 1
    assert chunks[1].line_start == 1
    assert chunks[1].line_end == 2
    assert chunks[2].line_start == 2
    assert chunks[2].line_end == 3
    assert chunks[0].content[-2:] == chunks[1].content[:2]


def test_normalizes_crlf_without_changing_line_references():
    chunks = chunk("one\r\ntwo\r\nthree", 5, 1)
    assert all(item.line_start >= 1 for item in chunks)
    assert chunks[-1].line_end == 3


def test_empty_source_returns_no_chunks():
    assert chunk("", 100, 10) == []
