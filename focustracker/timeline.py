"""Corrections to a finished timeline. Each function returns a new list whose
intervals never overlap. The edited interval wins and its neighbours give way."""
from __future__ import annotations

import copy

from .model import Interval, new_id


def place(intervals: list[Interval], new: Interval, elapsed: int) -> list[Interval]:
    """Add `new`, or replace the interval with the same id."""
    new = copy.deepcopy(new)
    new.start = max(0, new.start)
    new.end = elapsed if new.end is None else min(elapsed, new.end)
    if new.end <= new.start:
        raise ValueError("The end must be after the start, inside the session.")
    out = [new]
    for iv in intervals:
        if iv.id == new.id:
            continue
        end = elapsed if iv.end is None else iv.end
        left, right = (iv.start, min(end, new.start)), (max(iv.start, new.end), end)
        pieces = [p for p in (left, right) if p[1] > p[0]]
        if end <= new.start or iv.start >= new.end:
            pieces = [(iv.start, end)]
        for i, (a, b) in enumerate(pieces):
            piece = copy.deepcopy(iv)
            piece.start, piece.end = a, b
            if i:
                piece.id = new_id()
            out.append(piece)
    return sorted(out, key=lambda iv: iv.start)


def remove(intervals: list[Interval], interval_id: str) -> list[Interval]:
    return [copy.deepcopy(iv) for iv in intervals if iv.id != interval_id]


def trim(intervals: list[Interval], elapsed: int) -> list[Interval]:
    """Cut everything from `elapsed` onwards."""
    out = []
    for iv in intervals:
        if iv.start < elapsed:
            iv = copy.deepcopy(iv)
            iv.end = elapsed if iv.end is None else min(iv.end, elapsed)
            out.append(iv)
    return out
