"""Entorno de Alembic. La aplicación entrega su propia conexión (nevvera/bd.py); desde la terminal se usa DATABASE_URL."""
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine

from nevvera.modelos import Base

config = context.config


def correr(conexion):
    # render_as_batch: SQLite no puede borrar ni cambiar columnas, Alembic recrea la tabla
    context.configure(connection=conexion, target_metadata=Base.metadata, render_as_batch=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


conexion = config.attributes.get("connection")
if conexion is not None:
    correr(conexion)
else:
    if config.config_file_name:
        fileConfig(config.config_file_name)
    engine = create_engine(os.getenv("DATABASE_URL", config.get_main_option("sqlalchemy.url")))
    with engine.begin() as c:
        correr(c)
    engine.dispose()
