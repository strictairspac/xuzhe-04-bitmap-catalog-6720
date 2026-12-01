from sqlalchemy import Engine

from src.domain.inputs import Payload
from src.domain.predicates import FilmIndex
from src.domain.review import manifest, scan


def compute(payload: Payload, db: Engine) -> dict:
    index = FilmIndex(payload.films)
    selected, trace = index.select(payload.include, payload.exclude)
    delivery = manifest(payload.films, selected.positions())
    reference = scan(payload.films, payload.include, payload.exclude)
    if delivery["film_codes"] != reference:
        raise RuntimeError("压缩位图结果与逐底片核对不一致")
    return {
        "film_count": index.size,
        "query_trace": trace,
        "manifest": delivery,
        "scan_reconciled": True,
        "index_storage": {
            "posting_count": len(index.postings),
            "dense_bytes": len(index.postings) * ((index.size + 7) // 8),
            "rle_bytes": sum(posting.encoded_bytes for posting in index.postings.values()),
        },
    }
