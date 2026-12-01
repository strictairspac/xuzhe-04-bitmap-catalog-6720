from dataclasses import dataclass
from itertools import chain
from typing import Callable, Iterable


@dataclass(frozen=True)
class Runs:
    """Durations alternate zero, one, zero, starting with a possibly empty zero run."""

    lengths: tuple[int, ...]

    @classmethod
    def from_positions(cls, size: int, positions: Iterable[int]) -> "Runs":
        lengths = []
        cursor = 0
        group_start = group_end = None
        for position in positions:
            if group_start is None:
                group_start = group_end = position
            elif position == group_end + 1:
                group_end = position
            else:
                lengths.extend((group_start - cursor, group_end - group_start + 1))
                cursor = group_end + 1
                group_start = group_end = position
        if group_start is not None:
            lengths.extend((group_start - cursor, group_end - group_start + 1))
            cursor = group_end + 1
        if cursor < size or not lengths:
            lengths.append(size - cursor)
        return cls(tuple(lengths))

    def segments(self):
        return ((index % 2 == 1, count) for index, count in enumerate(self.lengths) if count)

    @property
    def count(self) -> int:
        return sum(self.lengths[1::2])

    @property
    def encoded_bytes(self) -> int:
        return sum(max(1, (length.bit_length() + 6) // 7) for length in self.lengths)

    def positions(self) -> Iterable[int]:
        start = 0
        for bit, count in self.segments():
            if bit:
                yield from range(start, start + count)
            start += count

    def combine(self, other: "Runs", operation: Callable[[bool, bool], bool]) -> "Runs":
        if sum(self.lengths) != sum(other.lengths):
            raise ValueError("不能组合不同长度的位图")
        left = chain(self.segments(), [(False, 0)])
        right = chain(other.segments(), [(False, 0)])
        left_bit, left_count = next(left)
        right_bit, right_count = next(right)
        output = [0]
        output_bit = False
        while left_count and right_count:
            count = min(left_count, right_count)
            bit = operation(left_bit, right_bit)
            if bit != output_bit:
                output.append(0)
                output_bit = bit
            output[-1] += count
            left_count -= count
            right_count -= count
            if left_count == 0:
                left_bit, left_count = next(left)
            if right_count == 0:
                right_bit, right_count = next(right)
        return Runs(tuple(output))
