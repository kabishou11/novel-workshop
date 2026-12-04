"""机械校验。只看文本，不读账本；读账本的核对在 ``audit`` 模块。"""

from .banned import Hit, find_banned
from .numbers import (
    DEFAULT_STOP_PHRASES,
    DEFAULT_UNITS,
    extract_number_expressions,
    int_to_cn,
    normalize_number,
    unregistered_numbers,
)
from .opening import check_opening, long_paragraphs, paragraph_metrics, split_paragraphs
from .repetition import find_duplicate_paragraphs, find_repeated_ngrams
from .words import count_chars, count_cjk, count_visible

__all__ = [
    "Hit",
    "find_banned",
    "DEFAULT_STOP_PHRASES",
    "DEFAULT_UNITS",
    "extract_number_expressions",
    "int_to_cn",
    "normalize_number",
    "unregistered_numbers",
    "check_opening",
    "long_paragraphs",
    "paragraph_metrics",
    "split_paragraphs",
    "find_duplicate_paragraphs",
    "find_repeated_ngrams",
    "count_chars",
    "count_cjk",
    "count_visible",
]
