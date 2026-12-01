from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, ForeignKey, Index, Integer, MetaData, String, Table, Text,
    UniqueConstraint,
)


metadata = MetaData()
users = Table(
    "users", metadata,
    Column("email", String(160), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("password_hash", String(256), nullable=False),
)
inputs = Table(
    "input_batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("label", String(100), nullable=False),
    Column("owner", String(160), ForeignKey("users.email"), nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("is_demo", Boolean, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
runs = Table(
    "runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("finished_at_ms", BigInteger),
    Column("attempts", Integer, nullable=False),
    Column("claim", String(36)),
    Column("lease_at_ms", BigInteger),
    Column("error", Text),
    Index("runs_claim_order", "status", "created_at_ms"),
)
results = Table(
    "run_evidence", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("evidence", JSON, nullable=False),
)
audits = Table(
    "audit_events", metadata,
    Column("id", String(36), primary_key=True),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("action", String(24), nullable=False),
    Column("subject", String(36), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("audit_created", "created_at_ms"),
)
scan_manifests = Table(
    "scan_manifests", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("films", JSON, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
scan_racks = Table(
    "scan_racks", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("rack", String(40), primary_key=True),
    Column("expected", Integer, nullable=False),
)
scan_sessions = Table(
    "scan_sessions", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("finished_at_ms", BigInteger),
    Column("finished_by", String(160), ForeignKey("users.email")),
)
scan_packages = Table(
    "scan_packages", metadata,
    Column("id", String(36), primary_key=True),
    Column("run_id", String(36), ForeignKey("runs.id"), nullable=False),
    Column("client_ref", String(120), nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("rack", String(40), nullable=False),
    Column("reported", Integer, nullable=False),
    Column("recorded", Integer, nullable=False),
    Column("status", String(16), nullable=False),
    Column("reason", Text),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    UniqueConstraint("run_id", "client_ref", name="scan_package_once"),
    Index("scan_package_order", "run_id", "created_at_ms"),
)
scan_films = Table(
    "scan_films", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("code", String(40), primary_key=True),
    Column("rack", String(40), nullable=False),
    Column("outcome", String(16), nullable=False),
    Column("package_id", String(36), ForeignKey("scan_packages.id"), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
scan_seals = Table(
    "scan_seals", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("receipt", JSON, nullable=False),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("auto", Boolean, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
