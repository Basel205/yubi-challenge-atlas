"""Typer CLI for running, verifying, and reporting ATLAS evidence packages."""

from pathlib import Path

import typer

from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.reporting import write_report
from atlas.verifier import verify_package

app = typer.Typer(help="ATLAS — autonomous portfolio management and compliance simulation")


@app.command()
def run(
    config: Path = typer.Option(Path("configs/sample.yaml"), exists=True),
    out: Path = typer.Option(Path("results")),
    workers: int | None = typer.Option(None, min=1),
    sessions: int | None = typer.Option(None, min=1),
    resume: bool = typer.Option(False),
) -> None:
    """Run the deterministic simulation and write its evidence package."""
    _run(config=config, out=out, workers=workers, sessions=sessions, resume=resume)


def _run(
    *, config: Path, out: Path, workers: int | None, sessions: int | None, resume: bool
) -> str:
    overrides: dict[str, object] = {}
    if workers is not None:
        overrides["workers"] = workers
    if sessions is not None:
        overrides["num_sessions"] = sessions
    try:
        result = run_simulation(
            load_run_config(config, overrides=overrides), output_dir=out, resume=resume
        )
    except (OSError, ValueError) as exc:
        typer.echo(f"input error: {exc}", err=True)
        raise typer.Exit(3) from exc
    typer.echo(f"ATLAS run: {result.manifest.status} {result.logical_ledger_hash}")
    if result.manifest.status != "OK":
        raise typer.Exit(2)
    return result.logical_ledger_hash


def _read_golden(path: Path) -> str:
    """Read a golden logical ledger hash file: one 64-hex-digit line, comments with '#'."""
    lines = [
        ln.strip()
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.lstrip().startswith("#")
    ]
    if len(lines) != 1 or len(lines[0]) != 64 or any(c not in "0123456789abcdef" for c in lines[0]):
        raise ValueError(f"{path}: expected exactly one lowercase 64-hex-digit hash line")
    return lines[0]


@app.command()
def verify(results_dir: Path = typer.Argument(..., exists=True)) -> None:
    """Independently verify the structural integrity of an evidence package."""
    report = verify_package(results_dir)
    for check in report.checks:
        typer.echo(f"{check.name}: {check.status} — {check.detail}")
    if report.status != "PASS":
        raise typer.Exit(1)


@app.command()
def report(results_dir: Path = typer.Argument(..., exists=True)) -> None:
    """Generate a self-contained local HTML evidence report."""
    typer.echo(write_report(results_dir))


@app.command("run-all")
def run_all(
    config: Path = typer.Option(Path("configs/sample.yaml"), exists=True),
    out: Path = typer.Option(Path("results")),
    workers: int | None = typer.Option(None, min=1),
    sessions: int | None = typer.Option(None, min=1),
    golden: Path | None = typer.Option(
        None,
        help="File with the expected logical ledger hash; exit 4 if the run differs.",
    ),
) -> None:
    """Run, independently verify, and report in one fail-closed command."""
    expected: str | None = None
    if golden is not None:
        if sessions is not None:
            typer.echo("input error: --golden applies to the full configured run", err=True)
            raise typer.Exit(3)
        try:
            expected = _read_golden(golden)
        except (OSError, ValueError) as exc:
            typer.echo(f"input error: {exc}", err=True)
            raise typer.Exit(3) from exc
    actual = _run(config=config, out=out, workers=workers, sessions=sessions, resume=False)
    verify(out)
    report(out)
    if expected is not None:
        if actual != expected:
            typer.echo(f"golden hash: MISMATCH expected {expected} got {actual}", err=True)
            raise typer.Exit(4)
        typer.echo(f"golden hash: MATCH {actual}")


if __name__ == "__main__":
    app()
