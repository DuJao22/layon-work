#!/usr/bin/env python3
"""Ponto de entrada do Layon Work.

Local:  python3 app.py            (http://localhost:8000, SQLite local)
Render: PORT e as variáveis ADMIN_USUARIO, ADMIN_SENHA, TURSO_URL,
        TURSO_TOKEN vêm do ambiente — nunca do código.
"""
from layonwork.web import servir

if __name__ == "__main__":
    servir()
