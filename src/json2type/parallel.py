"""Spreading passes over records across processes, for records that split."""

from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import Executor
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@runtime_checkable
class Partitionable(Protocol):
    def partitions(self, count: int) -> Sequence[Iterable[object]]:
        """Picklable, re-iterable parts that, in order, hold every record."""
        ...


@dataclass(frozen=True)
class Workers:
    executor: Executor
    count: int

    def map[R](
        self, function: Callable[[Iterable[object]], R], records: Iterable[object]
    ) -> list[R] | None:
        """`function` of each part of `records`, in order; None if they don't
        split, and `function` should run on them whole instead."""
        if not isinstance(records, Partitionable):
            return None
        parts = records.partitions(self.count)
        if len(parts) < 2:
            return None
        return list(self.executor.map(function, parts))
