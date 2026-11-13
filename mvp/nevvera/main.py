"""Punto de entrada: uvicorn nevvera.main:app"""
from .api import crear_app

app = crear_app()
