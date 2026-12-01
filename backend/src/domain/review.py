from collections import Counter

from src.domain.inputs import Film, Rule


def _matches(film: Film, rule: Rule) -> bool:
    return getattr(film, rule.dimension) in rule.values


def scan(films: list[Film], include: list[Rule], exclude: list[Rule]) -> list[str]:
    return [
        film.code for film in films
        if all(_matches(film, rule) for rule in include)
        and not any(_matches(film, rule) for rule in exclude)
    ]


def manifest(films: list[Film], positions) -> dict:
    selected = [films[index] for index in positions]
    by_rack = Counter(film.rack for film in selected)
    return {
        "film_codes": [film.code for film in selected],
        "counts_by_rack": dict(sorted(by_rack.items())),
        "total": len(selected),
    }
