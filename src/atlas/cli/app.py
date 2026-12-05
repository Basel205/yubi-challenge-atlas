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
) -> None:
    """Run, independently verify, and report in one fail-closed command."""
    run(config=config, out=out, workers=workers, sessions=sessions, resume=False)
    verify(out)
    report(out)


if __name__ == "__main__":
    app()
