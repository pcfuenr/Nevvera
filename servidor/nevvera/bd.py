"""Esquema de la base: aplica las migraciones de Alembic pendientes al arrancar la aplicación."""
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig

MIGRACIONES = Path(__file__).parent / "migraciones"


def config_alembic():
    cfg = AlembicConfig()
    cfg.set_main_option("script_location", str(MIGRACIONES))
    return cfg


def migrar(engine, revision="head"):
    """Lleva la base a `revision`. Sirve para una base vacía, una ya migrada y una creada antes de Alembic
    (la migración 0001 completa lo que le falte sin borrar datos, ver docs/migraciones.md)."""
    cfg = config_alembic()
    with engine.begin() as conexion:
        cfg.attributes["connection"] = conexion
        command.upgrade(cfg, revision)
