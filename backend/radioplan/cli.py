"""CLI administrativa do RadioPlan Local (Fase 3 / Marco 9).

Uso:
  python -m radioplan.cli create-admin --username admin --password ... [--display-name ...] [--email ...] [--db-path ...]
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from .auth import BootstrapAlreadyDoneError, hash_password, normalize_username, validate_password
from .db import Database, resolve_data_dir


def _cmd_create_admin(args: argparse.Namespace) -> int:
    try:
        username = normalize_username(args.username)
    except ValueError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    password = args.password
    if password is None:
        if sys.stdin.isatty():
            password = getpass.getpass("Senha do administrador (8-128 caracteres): ")
        else:
            print("Erro: informe --password em ambiente não interativo.", file=sys.stderr)
            return 2

    try:
        validate_password(password)
    except ValueError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    db_path = Path(args.db_path) if args.db_path else (resolve_data_dir() / "radioplan.db")
    db = Database(db_path=db_path)
    db.init_db(auth_mode="multiuser")
    try:
        admin = db.bootstrap_admin(
            username=username,
            password_hash=hash_password(password),
            display_name=(args.display_name or "").strip(),
            email=(args.email or "").strip(),
        )
    except BootstrapAlreadyDoneError:
        print("Erro: já existe administrador cadastrado no banco (bootstrap já concluído).", file=sys.stderr)
        return 1

    print(f"Administrador criado: id={admin['id']} username={admin['username']} db={db_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m radioplan.cli", description="CLI administrativa RadioPlan Local")
    sub = parser.add_subparsers(dest="command", required=True)

    p_admin = sub.add_parser("create-admin", help="Cria o 1º administrador (bootstrap único)")
    p_admin.add_argument("--username", required=True, help="Nome de usuário (3-32 chars: a-z0-9._-)")
    p_admin.add_argument("--password", default=None, help="Senha (8-128 chars; se omitida, solicita no terminal)")
    p_admin.add_argument("--display-name", default="", help="Nome de exibição")
    p_admin.add_argument("--email", default="", help="E-mail opcional")
    p_admin.add_argument("--db-path", default=None, help="Caminho explícito do radioplan.db")
    p_admin.set_defaults(func=_cmd_create_admin)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
