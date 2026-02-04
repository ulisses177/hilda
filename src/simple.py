#!/usr/bin/env python3
"""
HILDA Simple — interface mínima com Rich (sem Textual).
Log em tempo real + prompt para dicas. Sem threads, sem filas.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent


def main() -> None:
    import argparse
    try:
        from rich.console import Console
        from rich.prompt import Prompt
    except ImportError:
        print("Instale: pip install rich")
        sys.exit(1)

    p = argparse.ArgumentParser(description="HILDA Simple — interface mínima")
    p.add_argument("-s", "--specs", nargs="+", required=True)
    p.add_argument("-n", "--budget", type=int, default=50)
    p.add_argument("-c", "--cwd", type=str, default=".")
    p.add_argument("-t", "--timeout", type=int, default=600)
    p.add_argument("-f", "--fresh", action="store_true")
    p.add_argument("--simple", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()

    cwd = Path(args.cwd).resolve()
    os.chdir(cwd)
    specs_abs = []
    for s in args.specs:
        p = (Path.cwd() / s).resolve()
        if not p.exists():
            p = cwd / Path(s).name
        specs_abs.append(p)
    (cwd / ".hilda").mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "src.loop",
        "-s", *[str(p) for p in specs_abs],
        "-n", str(args.budget),
        "-c", str(cwd),
        "-t", str(args.timeout),
    ]
    if args.fresh:
        cmd.append("-f")
    cmd.append("--tui")

    proc_env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "PYTHONPATH": os.pathsep.join([str(ROOT_DIR), os.environ.get("PYTHONPATH", "")]),
    }
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=proc_env,
    )

    console = Console()

    assert proc.stdout
    for line in proc.stdout:
        line = line.rstrip("\n")
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            console.print(line)
            continue
        t = obj.get("t")
        if t == "log":
            console.print(obj.get("m", ""))
        elif t == "budget":
            used = obj.get("used", 0)
            total = obj.get("total", args.budget)
            console.print(f"[dim]Orçamento: {used}/{total}[/dim]")
        elif t == "task_type":
            tt = obj.get("task_type", "")
            if tt:
                console.print(f"[dim]Tarefa: {tt}[/dim]")
        elif t == "qwen_result":
            rc = obj.get("retcode", -1)
            ok = "[green]✓[/green]" if rc == 0 else "[red]✗[/red]"
            out = (obj.get("output") or "")[:800]
            console.print(f"{ok} Qwen (exit {rc})")
            if out:
                console.print(out)
        elif t == "request_hint":
            hint = Prompt.ask("[yellow]Dica (Enter para pular)[/yellow]", default="")
            if proc.stdin:
                proc.stdin.write(hint + "\n")
                proc.stdin.flush()
            console.print(f"[dim]→ Dica enviada[/dim]")
        elif t == "agent_done":
            res = obj.get("result", {})
            if not res.get("success", True):
                console.print(f"[red]Falhou: {res.get('error', res.get('phase', '?'))}[/red]")
                if "spec_paths" in res:
                    console.print(f"[dim]Specs: {res['spec_paths']}[/dim]")
            break

    if proc.stdin:
        try:
            proc.stdin.close()
        except Exception:
            pass
    proc.wait(timeout=5)
    console.print("\n[green]Concluído.[/green]")


if __name__ == "__main__":
    main()
