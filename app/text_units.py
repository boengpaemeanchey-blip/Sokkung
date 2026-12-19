"""Khmer-safe text units: syllables, spoken syllables, words and emphasis picks.

Shared by the caption renderer (highlighted words), the animator (word and
karaoke effects) and the AI caption splitter. Khmer is written without spaces
between words, so when a caption has no spaces or zero-width spaces (U+200B)
the "words" are groups of syllables. Final consonants stay on their syllable,
so a split never cuts ជើង, លាញ់ or ម្ដង in half.
"""

from __future__ import annotations

import re

_KHMER_SYLLABLE = re.compile(
    r"[\u1780-\u17B3](?:\u17D2[\u1780-\u17B3]|[\u17B4-\u17D1\u17D3\u17DD\u200C\u200D])*"
    r"|[^\s\u200b]"
)
_TOKEN = re.compile(r"[^\s\u200b]+")


def split_syllables(text: str) -> list[tuple[int, int]]:
    """Character ranges of Khmer syllables (other scripts: one char each), skipping spaces."""
    return [(m.start(), m.end()) for m in _KHMER_SYLLABLE.finditer(text)]


_KHMER_VOWEL = re.compile(r"[\u17B6-\u17C5]")
_KHMER_FINAL_SIGN = re.compile(r"[\u17CB\u17CD]")  # bantoc / toandakhiat mark a final consonant
_KHMER_BARE = re.compile(r"^[\u1780-\u17A2]$")


def split_spoken_syllables(text: str) -> list[tuple[int, int]]:
    """Khmer syllables with final consonants kept on their syllable.

    Written clusters split ជើង into ជើ + ង. A consonant marked with ់ / ៍, or a
    bare consonant after a syllable with a vowel or a subscript (ម្ដ + ង), is the
    final sound of that syllable, so it is joined back (ជើង, លាញ់, ម្ដង). Each
    syllable takes at most one final. This is a heuristic, not a dictionary.
    """
    merged: list[list] = []  # [start, end, has_final]
    for a, b in split_syllables(text):
        piece = text[a:b]
        if merged and merged[-1][1] == a and not merged[-1][2]:
            prev = text[merged[-1][0]:merged[-1][1]]
            bare = _KHMER_BARE.match(piece) is not None
            if _KHMER_FINAL_SIGN.search(piece) or (bare and (_KHMER_VOWEL.search(prev) or "\u17D2" in prev)):
                merged[-1][1] = b
                merged[-1][2] = True
                continue
        merged.append([a, b, False])
    return [(a, b) for a, b, _f in merged]


def split_units(text: str, syllables_per_group: int = 3) -> list[tuple[int, int]]:
    """Character ranges of the 'words' used by word-level effects."""
    tokens = [(m.start(), m.end()) for m in _TOKEN.finditer(text)]
    if len(tokens) == 1:
        sylls = split_spoken_syllables(text)
        if len(sylls) > syllables_per_group + 1:
            return [
                (sylls[i][0], sylls[min(i + syllables_per_group, len(sylls)) - 1][1])
                for i in range(0, len(sylls), syllables_per_group)
            ]
    return tokens


EMPHASIS_MODES: dict[str, tuple[str, str]] = {
    "none": ("គ្មាន", "None"),
    "color": ("ប្ដូរពណ៌ពាក្យ (Color)", "Color the word"),
    "box": ("ប្រអប់ពាក្យ (Block)", "Word box"),
}
EMPHASIS_TARGETS: dict[str, tuple[str, str]] = {
    "last": ("ពាក្យចុងក្រោយ", "Last word"),
    "first": ("ពាក្យដំបូង", "First word"),
    "alternate": ("ឆ្លាស់ពាក្យ", "Every other word"),
}
_KHMER_CHAR = re.compile(r"[\u1780-\u17FF]")


def emphasis_ranges(text: str, target: str = "last", syllables_per_word: int = 2) -> list[tuple[int, int]]:
    """Character ranges of the word(s) to highlight in a caption.

    With spaces the words are the space-separated tokens. A Khmer caption with
    no spaces uses groups of spoken syllables instead, counted from the end for
    "last" so the highlight lands on the final word of the phrase. A caption of
    a single short word (or a single non-Khmer word) is highlighted whole.
    """
    tokens = [(m.start(), m.end()) for m in _TOKEN.finditer(text)]
    if not tokens:
        return []
    if len(tokens) == 1:
        a, b = tokens[0]
        sylls = split_spoken_syllables(text) if _KHMER_CHAR.search(text[a:b]) else []
        n = max(1, syllables_per_word)
        if len(sylls) <= n:
            return [tokens[0]]
        if target == "first":
            return [(sylls[0][0], sylls[n - 1][1])]
        if target == "alternate":
            groups = [(sylls[i][0], sylls[min(i + n, len(sylls)) - 1][1]) for i in range(0, len(sylls), n)]
            return groups[1::2]
        return [(sylls[-n][0], sylls[-1][1])]
    if target == "first":
        return [tokens[0]]
    if target == "alternate":
        return tokens[1::2]
    return [tokens[-1]]
