"""Shared Rich presentation for the gaxis CLI.

The CLI deliberately mirrors the house style of gmlst / gspec / bacmap:
click-style ``-h`` / ``--help`` and ``-V`` / ``--version``, Rich tables for
human output, and byte-clean JSON when ``--json`` is passed.  This module is
presentation only: it never imports a host SDK and never touches service state.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text


def _width() -> int | None:
    """Keep non-TTY logs wide enough for tables; respect a real terminal."""
    if sys.stdout.isatty():
        return None
    return max(120, shutil.get_terminal_size((120, 40)).columns)


console = Console(highlight=False, width=_width())
err_console = Console(stderr=True, highlight=False, width=_width())
status_console = Console(stderr=True, highlight=False)

TABLE_BOX = box.SQUARE
HEADER_STYLE = "bold cyan"
DIM = "dim"


def text(value: Any) -> Text:
    """Untrusted text as a literal, so file names cannot inject Rich markup."""
    return Text("" if value is None else str(value))


def _cell(value: Any) -> Text:
    return value if isinstance(value, Text) else text(value)


def table(
    title: str | None,
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    styles: Sequence[str | None] | None = None,
    ratios: Sequence[int] | None = None,
    caption: str | None = None,
) -> Table:
    """Build the shared table shape: full thin border, cyan labels, full width."""
    grid = Table(
        title=title,
        box=TABLE_BOX,
        header_style=HEADER_STYLE,
        padding=(0, 1),
        show_lines=False,
        expand=True,
        caption=caption,
    )
    for index, header in enumerate(columns):
        style = styles[index] if styles and index < len(styles) else None
        ratio = ratios[index] if ratios and index < len(ratios) else None
        grid.add_column(header, style=style, overflow="fold", ratio=ratio)
    for row in rows:
        grid.add_row(*(_cell(value) for value in row))
    return grid


def kv(title: str | None, pairs: Sequence[tuple[str, Any]], *, caption: str | None = None) -> Table:
    grid = Table(
        title=title,
        box=TABLE_BOX,
        header_style=HEADER_STYLE,
        padding=(0, 1),
        show_header=False,
        expand=False,
        caption=caption,
    )
    grid.add_column("field", style="cyan", no_wrap=True)
    grid.add_column("value", overflow="fold")
    for key, value in pairs:
        grid.add_row(text(key), _cell(value))
    return grid


def swatches(colors: Sequence[str], limit: int = 5) -> Text:
    """Inline colour blocks; in a pipe the blocks still separate the hex values."""
    block = Text()
    for index, color in enumerate(colors[:limit]):
        if index:
            block.append(" ")
        block.append("████", style=color)
        block.append(" ")
        block.append(color, style=DIM)
    return block


def show(grid: Table) -> None:
    console.print(grid)


def section(title: str) -> None:
    console.print(f"\n[bold cyan]{title}[/]")


def success(message: str) -> None:
    console.print(f"[green]✓[/] {text(message)}")


def warning(message: str) -> None:
    err_console.print(f"[yellow]![/] {text(message)}")


def error(message: str) -> None:
    err_console.print(f"[red]✗[/] {text(message)}")


def note(message: str) -> None:
    console.print(f"[dim]{text(message)}[/]")


@contextmanager
def status(message: str) -> Iterator[None]:
    """A stderr spinner; stdout stays machine-readable for pipes."""
    with status_console.status(f"[cyan]{message}[/]", spinner="dots"):
        yield


def lint_table(report: Any, title: str = "Lint") -> Table:
    """LintReport -> table; a clean report is one green line, not an empty grid."""
    if not report.issues:
        return table(title, ["status"], [["clean"]], styles=["green"])
    rows: list[list[Any]] = []
    styles = {"error": "red", "warning": "yellow", "info": "cyan"}
    for issue in report.issues:
        severity = str(issue.severity)
        rows.append(
            [
                Text(severity, style=styles.get(severity, "")),
                issue.code,
                issue.message,
                issue.subject or "-",
            ]
        )
    return table(
        title,
        ["severity", "code", "message", "subject"],
        rows,
        ratios=[1, 1, 8, 3],
    )


def print_lint(report: Any, title: str = "Lint") -> None:
    console.print(lint_table(report, title=title))
