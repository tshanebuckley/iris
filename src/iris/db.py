"""The workspace database: SQLModel tables, and opening a database at the right version.

Every time IRIS opens a workspace (any command that uses one, and the app), open_database()
compares the IRIS version that last wrote the database with this program's version:

- same version (and schema up to date): nothing to do;
- older: copy the database to iris-data/backups/iris_v<old version>_<date>_<time>.db, then
  bring the schema up to date with the Alembic migrations in iris/migrations, and record the
  new version;
- newer: refuse, with a message to update IRIS (an older IRIS must not write a newer database).

Changing a table: edit the classes below, then `pixi run db-revision "what changed"` writes a
migration into src/iris/migrations/versions/; review it, and tests/test_db.py checks that the
migrations and these classes agree. SQLite cannot alter most columns in place, so migrations
run in Alembic's batch mode (copy the table, change it, swap it in).
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.version import Version
from sqlalchemy import JSON, Column, Index, UniqueConstraint, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Field, Session, SQLModel, create_engine, select

from iris.errors import IrisError

log = logging.getLogger(__name__)

MIGRATIONS = Path(__file__).with_name("migrations")
BASELINE = "0001"  # the schema IRIS 4.0.0 created without Alembic
VERSION_BEFORE_ALEMBIC = "4.0.0"


# ---- tables (as in IRIS 4.0.0) ----------------------------------------------------------------
class Meta(SQLModel, table=True):
    __tablename__ = "meta"
    key: str = Field(primary_key=True)
    value: str | None = None


class ImageRow(SQLModel, table=True):
    __tablename__ = "images"
    __table_args__ = (Index("images_path", "path"),)
    sha256: str = Field(primary_key=True)
    path: str | None = None  # relative to the workspace folder when inside it
    name: str | None = None
    width: int | None = None
    height: int | None = None
    channels: int | None = None
    dtype: str | None = None
    pixel_size: float | None = None
    size_bytes: int | None = None
    mtime: float | None = None
    seen_at: str | None = None


class RunRow(SQLModel, table=True):
    __tablename__ = "runs"
    run_id: str = Field(primary_key=True)
    out_dir: str | None = None
    stamp: str | None = None
    status: str | None = None
    config_path: str | None = None
    method: str | None = None
    model: str | None = None
    iris_version: str | None = None
    log_path: str | None = None
    module: str | None = None  # the module that counted (None: before 5.6, IRIS's own = hsv1-nuclei)
    # what made it, pinned (iris.modules.pins): {"iris", "module" (the counting module's name),
    # "modules": {name: {version, hash, commit, source}}}; None for runs from before 5.7.4
    pins: dict | None = Field(default=None, sa_column=Column(JSON))


class ResultRow(SQLModel, table=True):
    __tablename__ = "results"
    run_id: str = Field(primary_key=True)
    sha256: str = Field(primary_key=True)
    image: str | None = None
    n_nuclei: int | None = None
    n_icp8_pos: int | None = None
    n_nuclei_low: int | None = None
    n_nuclei_high: int | None = None
    n_icp8_pos_low: int | None = None
    n_icp8_pos_high: int | None = None
    qc_flags: str | None = None
    labels_path: str | None = None
    excluded_path: str | None = None
    table_path: str | None = None
    settings_hash: str | None = None  # levels.settings_hash of the settings used (out-of-date check)


class CountRow(SQLModel, table=True):
    __tablename__ = "counts"
    __table_args__ = (UniqueConstraint("sha256", "counted_by", "counted_at", name="uq_counts_identity"),)
    id: int | None = Field(default=None, primary_key=True)
    sha256: str | None = None
    image: str | None = None
    image_name: str | None = None
    counted_by: str | None = None  # "" when unknown, so the unique constraint applies
    tool: str | None = None
    source: str | None = None
    counted_at: str | None = None
    nuclei: int | None = None
    icp8_pos: int | None = None
    origin: str | None = None
    points: list | None = Field(default=None, sa_column=Column(JSON))  # [[x, y, counter], ...]


class MaskRow(SQLModel, table=True):
    __tablename__ = "masks"
    id: int | None = Field(default=None, primary_key=True)
    sha256: str | None = None
    path: str | None = None
    from_run: str | None = None
    edited_by: str | None = None
    edited_at: str | None = None
    n_nuclei: int | None = None
    note: str | None = None
    vrc: dict | None = Field(
        default=None, sa_column=Column(JSON)
    )  # a person's marks {label: ICP8+?}; others: IRIS's call
    vrc_path: str | None = None  # the VRC mask saved with it (a person's VRCs decide outright); None: IRIS's
    approved_by: str | None = None  # None: a draft (kept, shown in the editor, not used by analyses)
    approved_at: str | None = None
    # what it says once approved: {"nuclei", "icp8_pos", "vrc"} (None: not worked out yet)
    counts: dict | None = Field(default=None, sa_column=Column(JSON))


class ReviewRow(SQLModel, table=True):
    """A person's approval of a counting method's automatic masks for an image, as one run made them."""

    __tablename__ = "reviews"
    sha256: str = Field(primary_key=True)
    method: str = Field(primary_key=True)
    run_id: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None


class ModelRow(SQLModel, table=True):
    __tablename__ = "models"
    __table_args__ = (UniqueConstraint("family", "version", name="uq_models_version"),)
    id: int | None = Field(default=None, primary_key=True)
    family: str | None = None
    version: int | None = None
    path: str | None = None
    parent: str | None = None
    created_at: str | None = None
    settings: dict | None = Field(default=None, sa_column=Column(JSON))
    train_images: list | None = Field(default=None, sa_column=Column(JSON))
    val_images: list | None = Field(default=None, sa_column=Column(JSON))
    metrics: dict | None = Field(default=None, sa_column=Column(JSON))
    note: str | None = None


class TuningRow(SQLModel, table=True):
    __tablename__ = "tuning"
    id: int | None = Field(default=None, primary_key=True)
    session: str | None = None
    created_at: str | None = None
    config_path: str | None = None
    params: dict | None = Field(default=None, sa_column=Column(JSON))
    scores: dict | None = Field(default=None, sa_column=Column(JSON))
    f1: float | None = None


class BatchRow(SQLModel, table=True):
    """A staining batch: images stained together, sharing settings."""

    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("name", name="uq_batches_name"),)
    id: int | None = Field(default=None, primary_key=True)
    name: str  # its settings and note: iris.yaml, batches: (IRIS 5.0)
    created_at: str | None = None


class ImageBatchRow(SQLModel, table=True):
    """Which batch an image belongs to (at most one)."""

    __tablename__ = "image_batches"
    sha256: str = Field(primary_key=True)
    batch_id: int = Field(foreign_key="batches.id")


class FileRow(SQLModel, table=True):
    """Where a file of the workspace is (IRIS 7.0.0): an image's own file, its outputs, corrected
    masks and pictures, and the workspace's own files. Kept so that a person, a script or an AI
    assistant can ask where something is instead of searching the folders (iris.fileindex,
    `iris files`). The file system stays the truth: rows are made again from it when it changed."""

    __tablename__ = "files"
    __table_args__ = (Index("ix_files_sha256", "sha256"), Index("ix_files_kind", "kind"))
    path: str = Field(primary_key=True)  # relative to the workspace's folder, with / (absolute if outside it)
    sha256: str | None = None  # the image it belongs to; None: the workspace's own
    kind: str = "other"  # iris.fileindex.KINDS
    method: str | None = None  # the counting method whose output it is, where that applies
    size: int | None = None  # bytes
    modified: str | None = None  # the file's own time
    indexed_at: str | None = None  # when this row was made


# ---- versions and migrations -------------------------------------------------------------------
def alembic_config(connection=None):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.attributes["connection"] = connection
    return cfg


def head_revision() -> str:
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_state(engine: Engine) -> tuple[str | None, str | None]:
    """(IRIS version that last wrote the database, Alembic revision); (None, None) for a new one.
    A database made by IRIS 4.0.0 (before Alembic) reports ("4.0.0", None)."""
    tables = set(inspect(engine).get_table_names())
    if "images" not in tables:
        return None, None
    with Session(engine) as s:
        row = s.get(Meta, "iris_version")
    revision = None
    if "alembic_version" in tables:
        with engine.connect() as c:
            revision = c.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
    return (row.value if row else VERSION_BEFORE_ALEMBIC), revision


def backup(db_path: Path, version: str) -> Path:
    """Copy the database (consistently, even if open elsewhere) to backups/iris_v<version>_<date>_<time>.db."""
    out_dir = db_path.parent / "backups"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"iris_v{version}_{dt.datetime.now():%Y-%m-%d_%H%M%S}.db"
    src, dst = sqlite3.connect(db_path), sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return out


@dataclass
class Upgrade:
    """What open_database did to an older database."""

    from_version: str
    to_version: str
    backup: Path

    def message(self) -> str:
        if self.from_version == self.to_version:  # (the same version with a newer layout: a development build)
            return (f"Workspace database brought up to date for IRIS {self.to_version}; "
                    f"the old one is saved as {self.backup}")  # fmt: skip
        return (f"Workspace database upgraded from IRIS {self.from_version} to {self.to_version}; "
                f"the old one is saved as {self.backup}")  # fmt: skip


UPGRADE_WAIT_S = 120.0  # how long another process's upgrade is waited for
UPGRADE_STALE_S = 300.0  # a marker older than this was left by a process that died


def _upgrading(db_path: Path):
    """This process upgrades the database: a marker file beside it, made in one step (only one
    process can make it). Another process waits until it is gone, then looks at the database again."""
    from iris import safewrite

    return safewrite.one_at_a_time(db_path.with_name(db_path.name + ".upgrading"), UPGRADE_WAIT_S, UPGRADE_STALE_S)


def open_database(db_path: Path, app_version: str) -> tuple[Engine, Upgrade | None]:
    """Open (or create) a workspace database, backing it up and upgrading it if it is older."""
    from alembic import command

    engine = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 30})
    try:
        db_version, revision = current_state(engine)
    except OperationalError:
        # (another process is making the database this instant: some of its tables are not there
        # yet. Looked at again below, once that process is done; a real fault is raised there)
        db_version = revision = None
    head = head_revision()
    if db_version is not None and Version(db_version) > Version(app_version):
        raise IrisError(
            f"{db_path} was last used by IRIS {db_version}, newer than this IRIS ({app_version}). "
            "Update IRIS to open this workspace."
        )
    if db_version == app_version and revision == head:
        return engine, None
    # One process upgrades (or creates) the database at a time. After an update the app and the
    # assistant's connection often start on the same workspace in the same moment: both found the
    # old database, and the second failed on a table the first had just made.
    with _upgrading(db_path):
        db_version, revision = current_state(engine)  # (looked at again: another process may have done it)
        if db_version == app_version and revision == head:
            return engine, None
        saved = None
        if db_version is not None:
            saved = backup(db_path, db_version)
            log.info("workspace database from IRIS %s backed up to %s", db_version, saved)
        with engine.begin() as conn:
            cfg = alembic_config(conn)
            if db_version is not None and revision is None:
                command.stamp(cfg, BASELINE)  # IRIS 4.0.0 made these tables itself
            command.upgrade(cfg, "head")
        with Session(engine) as s:
            s.merge(Meta(key="iris_version", value=app_version))
            s.merge(Meta(key="updated_at", value=dt.datetime.now().isoformat(timespec="seconds")))
            s.commit()
    if saved is None:
        return engine, None
    log.info("workspace database upgraded from IRIS %s to %s", db_version, app_version)
    return engine, Upgrade(db_version, app_version, saved)


def meta(engine: Engine) -> dict[str, Any]:
    with Session(engine) as s:
        return {m.key: m.value for m in s.exec(select(Meta))}
