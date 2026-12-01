from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class Status(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Action(StrEnum):
    NEW_INPUT = "input.created"
    QUEUE = "run.queued"
    COMPLETE = "run.finished"
    SCAN_PACKAGE = "scan.package"
    SCAN_FINISH = "scan.finished"
    SCAN_SEAL = "scan.sealed"


class ScanOutcome(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"


class PackageStatus(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


WRITERS = frozenset({Role.ADMIN, Role.OPERATOR})
LEASE_MS = 60_000
MAX_ATTEMPTS = 3
