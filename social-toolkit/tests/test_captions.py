from toolkit import captions

ROLLING_VTT = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:02.000 align:start position:0%
so<00:00:00.500><c> today</c><00:00:01.000><c> we're</c>

00:00:02.000 --> 00:00:02.010 align:start position:0%
so today we're

00:00:02.010 --> 00:00:04.000 align:start position:0%
so today we're
talking<00:00:02.500><c> about</c><00:00:03.000><c> bees</c>

00:00:04.000 --> 00:00:06.000 align:start position:0%
talking about bees
[Music]
"""


def test_parse_vtt_collapses_rolling_youtube_captions():
    segs = captions.parse_vtt(ROLLING_VTT)
    texts = [s["text"] for s in segs]
    assert texts == ["so today we're", "talking about bees", "[Music]"]
    assert segs[0]["start"] == 0.0 and segs[1]["start"] == 2.01


def test_parse_srt_and_html_entities():
    srt = "1\r\n00:00:01,500 --> 00:00:03,000\r\n<i>Hello</i> &amp; welcome\r\n\r\n2\r\n00:01:02,000 --> 00:01:04,250\r\nsecond line\r\nmore\r\n"
    segs = captions.parse_srt(srt)
    assert segs == [
        {"start": 1.5, "end": 3.0, "text": "Hello & welcome"},
        {"start": 62.0, "end": 64.25, "text": "second line more"},
    ]


def test_parse_json3_and_tiktok_json():
    j3 = {"events": [{"tStartMs": 0, "dDurationMs": 1500, "segs": [{"utf8": "hi "}, {"utf8": "there"}]},
                     {"tStartMs": 1500, "dDurationMs": 10},
                     {"tStartMs": 2000, "dDurationMs": 1000, "segs": [{"utf8": "\n"}]}]}
    assert captions.parse_json3(j3) == [{"start": 0.0, "end": 1.5, "text": "hi there"}]
    tt = {"utterances": [{"start_time": 500, "end_time": 1500, "text": "yo"}, {"text": ""}]}
    assert captions.parse_tiktok_json(tt) == [{"start": 0.5, "end": 1.5, "text": "yo"}]


def test_parse_any_detects_format():
    assert captions.parse_any(ROLLING_VTT)[0]["text"] == "so today we're"
    assert captions.parse_any('{"events": [{"tStartMs": 0, "segs": [{"utf8": "x"}]}]}')[0]["text"] == "x"
    assert captions.parse_any('{"utterances": [{"start_time": 0, "end_time": 1, "text": "y"}]}')[0]["text"] == "y"
    assert captions.parse_any("not json {", "json") == []
    assert captions.parse_any("1\n00:00:00,000 --> 00:00:01,000\nhey\n")[0]["text"] == "hey"


def test_clean_segments_removes_sound_tags_duplicates_and_overlaps():
    raw = [
        {"start": 0, "end": 3, "text": "[Music]"},
        {"start": 1, "end": 4, "text": "Hello ♪ there"},
        {"start": 3.5, "end": 5, "text": "Hello there"},  # repeated within a second: merged
        {"start": 4.5, "end": 7, "text": "next"},
        {"start": 7, "end": 8, "text": "..."},
    ]
    out = captions.clean_segments(raw)
    assert [s["text"] for s in out] == ["Hello there", "next"]
    assert out[0]["end"] == 4.5  # trimmed so it doesn't overlap the next line
    assert captions.clean_segments(raw, remove_sound_tags=False)[0]["text"] == "[Music]"


def test_to_plain_text_paragraphs_and_punctuation():
    segs = [
        {"start": 0, "end": 1, "text": "First sentence ."},
        {"start": 1, "end": 2, "text": "Still first paragraph."},
        {"start": 5, "end": 6, "text": "New paragraph after a pause ,"},
        {"start": 6, "end": 7, "text": "continues"},
    ]
    assert captions.to_plain_text(segs) == (
        "First sentence. Still first paragraph.\n\nNew paragraph after a pause, continues")


def test_word_count_and_stats():
    assert captions.count_words("It's a well-known fact, isn't it? 3 cats.") == 8
    stats = captions.text_stats("one two three four five six", 3.0)
    assert stats["words"] == 6 and stats["wpm"] is None  # too short to give a speaking speed
    stats = captions.text_stats(" ".join(["word"] * 300), 120)
    assert stats["wpm"] == 150 and stats["read_minutes"] == 2.0 and stats["duration"] == 120.0
    assert captions.text_stats("", None) == {"words": 0, "characters": 0, "duration": None, "wpm": None,
                                            "read_minutes": 0}


def test_lang_matches():
    assert captions.lang_matches("en-US", "en")
    assert captions.lang_matches("eng-US", "en")
    assert captions.lang_matches("en-orig", "en")
    assert captions.lang_matches("pt_BR", "pt")
    assert not captions.lang_matches("es", "en")
    assert not captions.lang_matches("", "en")
