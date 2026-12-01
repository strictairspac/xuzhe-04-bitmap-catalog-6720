from collections import defaultdict
from operator import and_, or_

from src.domain.bitmap import Runs
from src.domain.inputs import Film, Rule

DIMENSIONS = ("rack", "fiber", "grade", "access")


class FilmIndex:
    def __init__(self, films: list[Film]):
        self.size = len(films)
        positions = defaultdict(list)
        for index, film in enumerate(films):
            for dimension in DIMENSIONS:
                positions[dimension, getattr(film, dimension)].append(index)
        self.postings = {
            key: Runs.from_positions(self.size, rows) for key, rows in positions.items()
        }
        self.empty = Runs((self.size,))

    def matches(self, rule: Rule) -> Runs:
        result = self.empty
        for value in set(rule.values):
            result = result.combine(self.postings.get((rule.dimension, value), self.empty), or_)
        return result

    def select(self, include: list[Rule], exclude: list[Rule]) -> tuple[Runs, list[dict]]:
        selected = Runs((0, self.size))
        trace = []
        phases = (("include", include, and_), ("exclude", exclude, _difference))
        for phase, rules, operation in phases:
            for rule in rules:
                matched = self.matches(rule)
                before = selected.count
                selected = selected.combine(matched, operation)
                trace.append({
                    "phase": phase,
                    "dimension": rule.dimension,
                    "values": rule.values,
                    "posting_matches": matched.count,
                    "before": before,
                    "after": selected.count,
                })
        return selected, trace


def _difference(left: bool, right: bool) -> bool:
    return left and not right
