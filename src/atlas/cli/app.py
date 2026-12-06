"""Typer CLI for running, verifying, and reporting ATLAS evidence packages."""

import json
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import typer

from atlas.evaluation.ablation import run_ablation, write_ablation
from atlas.evaluation.benchmark import run_benchmark, write_results
from atlas.orchestration.config import load_run_config
from atlas.orchestration.runner import run_simulation
from atlas.reporting import write_report
from atlas.verifier import verify_package

app = typer.Typer(help="ATLAS: autonomous portfolio management and compliance simulation")

STAGE_HELP = (
    "Write the evidence package to a new directory under this local path, then copy it to "
    "--out at the end. A Docker Desktop bind mount is several times slower for the run's many "
    "small appends than one bulk copy. The image sets it to a directory on the container disk."
)


@contextmanager
def _staged(out: Path, stage_root: Path | None) -> Iterator[Path]:
    """Yield the directory to write the evidence package to.

    Without a stage root that is ``out`` itself. With one, it is a new directory under the
    stage root; its contents are copied to ``out`` when the block exits, also when a step
    fails, so the evidence of a failed run is still delivered. The copy is byte-for-byte, so
    every hash in the package is unchanged.
    """
    if stage_root is None:
        yield out
        return
    stage_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="atlas-", dir=stage_root))
    try:
        yield work
    finally:
        _copy_contents(work, out)
        shutil.rmtree(work, ignore_errors=True)


def _copy_contents(src: Path, dst: Path) -> None:
    """Copy file contents only: no mode, owner or timestamps.

    ``shutil.copytree`` also copies the source directory's metadata onto ``dst``. A bind
    mount's root (Docker Desktop) refuses that with EPERM even when its files are writable.
    """
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.rglob("*")):
        target = dst / path.relative_to(src)
        if path.is_dir():
            target.mkdir(exist_ok=True)
        else:
            shutil.copyfile(path, target)


@app.command()
def run(
    config: Path = typer.Option(Path("configs/sample.yaml"), exists=True),
    out: Path = typer.Option(Path("results")),
    workers: int | None = typer.Option(None, min=1),
    sessions: int | None = typer.Option(None, min=1),
    resume: bool = typer.Option(False),
    stage: Path | None = typer.Option(None, envvar="ATLAS_STAGE_DIR", help=STAGE_HELP),
) -> None:
    """Run the deterministic simulation and write its evidence package."""
    # --resume continues the package already in --out, so it is never staged.
    with _staged(out, None if resume else stage) as work:
        _run(config=config, out=work, workers=workers, sessions=sessions, resume=resume)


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
    except PermissionError as exc:
        typer.echo(f"permission error: {exc} (is {out} writable by this user?)", err=True)
        raise typer.Exit(3) from exc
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


@app.command()
def benchmark(
    config: Path = typer.Option(Path("configs/sample.yaml"), exists=True),
    seeds: int = typer.Option(3, min=1, help="Seeds seed_base .. seed_base+N-1."),
    seed_base: int = typer.Option(1000),
    strategies: str = typer.Option("reject_all,static_policy,atlas_cvar"),
    sessions: int | None = typer.Option(None, min=1),
    workers: int | None = typer.Option(None, min=1),
    runs_dir: Path = typer.Option(Path("results/benchmark_runs")),
    out: Path = typer.Option(Path("benchmarks/results")),
) -> None:
    """Quick strategy benchmark: run, verify and measure each strategy on the same seeds."""
    seed_list = list(range(seed_base, seed_base + seeds))
    names = [s.strip() for s in strategies.split(",") if s.strip()]
    command = (
        f"atlas benchmark --config {config.as_posix()} --seeds {seeds} --seed-base {seed_base} "
        f"--strategies {','.join(names)}" + (f" --sessions {sessions}" if sessions else "")
    )
    try:
        runs = run_benchmark(
            config=config,
            seeds=seed_list,
            strategies=names,
            runs_dir=runs_dir,
            sessions=sessions,
            workers=workers,
        )
    except (OSError, ValueError) as exc:
        typer.echo(f"input error: {exc}", err=True)
        raise typer.Exit(3) from exc
    header: dict[str, object] = {
        "command": command,
        "config": config.as_posix(),
        "seeds": seed_list,
        "strategies": names,
        "sessions": runs[0].metrics.sessions,
        "accounts": runs[0].metrics.accounts,
    }
    json_path, md_path = write_results(runs, out_dir=out, header=header)
    typer.echo(f"{json_path}\n{md_path}")
    if any(r.metrics.verify_status != "PASS" for r in runs):
        typer.echo("benchmark: a run failed independent verification", err=True)
        raise typer.Exit(1)


@app.command()
def ablation(
    config: Path = typer.Option(Path("configs/ablation_rogue.yaml"), exists=True),
    sessions: int | None = typer.Option(None, min=1),
    workers: int | None = typer.Option(None, min=1),
    run_dir: Path = typer.Option(Path("results/ablation_rogue")),
    out: Path = typer.Option(Path("benchmarks/results")),
) -> None:
    """Rogue-agent ablation (9.4): gate on versus the gate-off sandbox counterfactual."""
    command = f"atlas ablation --config {config.as_posix()}" + (
        f" --sessions {sessions}" if sessions else ""
    )
    try:
        report = run_ablation(config=config, run_dir=run_dir, sessions=sessions, workers=workers)
    except (OSError, ValueError) as exc:
        typer.echo(f"input error: {exc}", err=True)
        raise typer.Exit(3) from exc
    json_path, md_path = write_ablation(
        report, out_dir=out, header={"command": command, "config": config.as_posix()}
    )
    typer.echo(f"{json_path}\n{md_path}")
    counters = report["gate_on_verifier_counters"]
    totals = report["totals"]
    assert isinstance(counters, dict) and isinstance(totals, dict)
    if (
        report["verify_status"] != "PASS"
        or any(counters.values())
        or totals["gate_on_executed_with_new_breach"]
    ):
        typer.echo("ablation: the gate-on run executed a violation", err=True)
        raise typer.Exit(1)


@app.command()
def prove(out: Path = typer.Option(Path("benchmarks/results"))) -> None:
    """Z3 proofs F1 and F9 with negative controls (9.1); writes formal_report.json."""
    from atlas.formal.proofs import run_all as run_proofs

    report = run_proofs()
    out.mkdir(parents=True, exist_ok=True)
    path = out / "formal_report.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    checks = report["checks"]
    assert isinstance(checks, list)
    for row in checks:
        typer.echo(
            f"{row['id']}: {row['result']} (expected {row['expected']}) "
            f"{'PASS' if row['passed'] else 'FAIL'} {row['solver_seconds']} s"
        )
    typer.echo(str(path))
    if not report["all_passed"]:
        raise typer.Exit(1)


@app.command("tamper-demo")
def tamper_demo(
    sessions: int = typer.Option(10, min=5, help="Length of the demonstration run."),
    keep: Path | None = typer.Option(None, help="Keep the clean and tampered copies here."),
) -> None:
    """Forge a fresh package thirteen ways and show which verifier check catches each forgery."""
    from atlas.adversarial.tamper_demo import main as run_tamper_demo

    code = run_tamper_demo(sessions=sessions, keep=keep, echo=typer.echo)
    if code:
        raise typer.Exit(code)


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
    stage: Path | None = typer.Option(None, envvar="ATLAS_STAGE_DIR", help=STAGE_HELP),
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
    with _staged(out, stage) as work:
        actual = _run(config=config, out=work, workers=workers, sessions=sessions, resume=False)
        verify(work)
        report_name = write_report(work).name
    typer.echo(out / report_name)
    if expected is not None:
        if actual != expected:
            typer.echo(f"golden hash: MISMATCH expected {expected} got {actual}", err=True)
            raise typer.Exit(4)
        typer.echo(f"golden hash: MATCH {actual}")


if __name__ == "__main__":
    app()
