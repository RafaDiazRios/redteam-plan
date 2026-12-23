from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import declarative_base, relationship, sessionmaker
from datetime import datetime
import sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
from app.config import settings

Base = declarative_base()

engine = create_async_engine(f"sqlite+aiosqlite:///{settings.DB_PATH}", echo=False)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Plan(Base):
    __tablename__ = "plans"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(300), nullable=False)
    target = Column(String(300), nullable=False)
    scope = Column(Text)
    methodology = Column(String(100), default="PTES")
    depth = Column(String(50), default="standard")  # quick | standard | full
    profile = Column(String(50), default="normal")  # normal | stealth
    status = Column(String(50), default="draft")    # draft | running | completed
    objective = Column(Text)                        # objetivo de testeo (perfil "objective")
    roe = Column(JSON)                              # reglas de enfrentamiento del perfil "objective"
    summary = Column(Text)
    phases = Column(JSON)  # [{order, name}]
    notes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    tests = relationship("TestItem", back_populates="plan", cascade="all, delete-orphan", order_by="TestItem.order")
    artifacts = relationship("Artifact", back_populates="plan", cascade="all, delete-orphan")


class TestItem(Base):
    __tablename__ = "tests"
    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False)
    phase = Column(Integer, default=1)              # número de fase
    order = Column(Integer, default=0)              # orden global de ejecución
    title = Column(String(300), nullable=False)
    description = Column(Text)
    tool = Column(String(100))
    command = Column(Text)                          # comando de shell (usa {target})
    artifact_type = Column(String(100))             # tipo de artefacto generado
    artifact_id = Column(Integer, ForeignKey("artifacts.id"), nullable=True)
    status = Column(String(50), default="pending")  # pending | running | pass | fail
    output = Column(Text)
    error = Column(Text)
    returncode = Column(Integer)
    duration_ms = Column(Integer)
    results_json = Column(JSON)
    diagnosis = Column(Text)  # diagnóstico humano del fallo (Mythos-Heal: causa+acciones+siguiente paso)
    healing = Column(JSON)    # memoria de auto-reparación (decisiones OODA, auditable)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    plan = relationship("Plan", back_populates="tests")


class Artifact(Base):
    __tablename__ = "artifacts"
    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False)
    test_id = Column(Integer)  # referencia lógica a tests.id (sin FK, para evitar dependencia circular)
    name = Column(String(300), nullable=False)
    artifact_type = Column(String(100))
    language = Column(String(50), default="python")
    source_code = Column(Text)
    file_path = Column(String(500))
    generator = Column(String(50), default="template")  # template | claude
    created_at = Column(DateTime, default=datetime.utcnow)
    plan = relationship("Plan", back_populates="artifacts")


class CompanionMsg(Base):
    __tablename__ = "companion_messages"
    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False)
    role = Column(String(20), nullable=False)  # user | assistant
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


def _migrate_sqlite(sync_conn):
    """Migración ligera: añade columnas nuevas a BDs creadas con versiones anteriores."""
    from sqlalchemy import text
    cols = [row[1] for row in sync_conn.execute(text("PRAGMA table_info(plans)")).fetchall()]
    if not cols:
        return
    to_add = []
    if "profile" not in cols:
        to_add.append("ALTER TABLE plans ADD COLUMN profile VARCHAR(50) DEFAULT 'normal'")
    if "objective" not in cols:
        to_add.append("ALTER TABLE plans ADD COLUMN objective TEXT")
    if "roe" not in cols:
        to_add.append("ALTER TABLE plans ADD COLUMN roe JSON")
    tests_cols = [row[1] for row in sync_conn.execute(text("PRAGMA table_info(tests)")).fetchall()]
    if tests_cols:
        if "diagnosis" not in tests_cols:
            to_add.append("ALTER TABLE tests ADD COLUMN diagnosis TEXT")
        if "healing" not in tests_cols:
            to_add.append("ALTER TABLE tests ADD COLUMN healing JSON")
    for stmt in to_add:
        sync_conn.execute(text(stmt))


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_migrate_sqlite)


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
