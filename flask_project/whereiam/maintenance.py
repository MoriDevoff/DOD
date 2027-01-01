"""Local updates run while the game server is stopped."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3

import click
from alembic.script import ScriptDirectory
from flask import current_app
from flask.cli import with_appcontext
from flask_migrate import upgrade

from . import ROOT


def backup():
    data = Path(current_app.instance_path)
    source = data / "whereiam.sqlite3"
    if not source.is_file():
        raise click.ClickException("Нет базы для копирования.")
    target = data.parent / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if target.is_relative_to(data):
        raise click.ClickException("Выберите отдельный каталог данных.")
    target.mkdir(parents=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target / source.name)) as dest:
            src.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise click.ClickException("Ошибка проверки копии SQLite.")
    if (data / "media").is_dir():
        shutil.copytree(data / "media", target / "media")
    shutil.copy2(data / "session.key", target)
    shutil.copy2(ROOT / "whereiam/modes.py", target)
    click.echo(f"Резервная копия — {target}")
    return target


@click.command("backup")
@with_appcontext
def backup_command():
    backup()


def update_database():
    path = Path(current_app.instance_path) / "whereiam.sqlite3"
    if path.is_file() and path.stat().st_size:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )}
            if tables and "alembic_version" not in tables:
                raise click.ClickException("В базе нет истории миграций. Проверьте каталог данных.")
            version = (conn.execute("SELECT version_num FROM alembic_version").fetchone()
                       if tables else None)
        if tables and version != (ScriptDirectory(str(ROOT / "migrations")).get_current_head(),):
            backup()
    upgrade()
