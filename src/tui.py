#!/usr/bin/env python3
"""
HILDA TUI — Human In the Loop for Directives, Agent.

Interface textual com human-in-the-loop para múltiplas especificações.
Agente generalista: funciona para qualquer projeto com documentos de spec.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

try:
    from textual.app import App, ComposeResult
    from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
    from textual.widgets import (
        Footer,
        Header,
        Static,
        Button,
        TextArea,
        Label,
        RichLog,
    )
    from textual.binding import Binding
    HAS_TEXTUAL = True
except ImportError:
    HAS_TEXTUAL = False

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent  # pasta que contém o pacote src

def _dlog(msg: str, log_dir: Path | None = None) -> None:
    """Debug log (só quando HILDA_DEBUG=1). log_dir: pasta .hilda no cwd da sessão."""
    if not os.environ.get("HILDA_DEBUG"):
        return
    try:
        if log_dir is None:
            log_dir = Path.cwd() / ".hilda"
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / "debug.log"
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        tn = threading.current_thread().name
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{tn}] {msg}\n")
    except Exception:
        pass


def _elog(msg: str, exc: BaseException | None = None, log_dir: Path | None = None) -> None:
    """Log de erros/eventos TUI — sempre gravado em .hilda/tui_errors.log."""
    try:
        if log_dir is None:
            log_dir = Path.cwd() / ".hilda"
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / "tui_errors.log"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        tn = threading.current_thread().name
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{tn}] {msg}\n")
            if exc is not None:
                f.write(traceback.format_exc())
                f.write("\n")
            f.flush()
    except Exception:
        pass

if HAS_TEXTUAL:

    class HildaTUI(App):
        """HILDA TUI — multi-spec, human-in-the-loop."""

        CSS = """
        Screen { layout: vertical; }
    #header { height: 3; background: $primary; color: $primary-background; }
    #body { height: 1fr; layout: vertical; }
    #content { height: 1fr; }
    #main { layout: horizontal; height: 1fr; }
    #left { width: 1fr; layout: vertical; height: 1fr; min-width: 20; }
    #log-container { height: 1fr; border: solid $primary; padding: 1; scrollbar-size: 1 2; }
    #log { height: 1fr; scrollbar-size: 1 2; padding: 1; }
    #right { width: 40; min-width: 30; layout: vertical; height: 1fr; border-left: solid $primary; padding: 1; }
    #hint-label { text-style: bold; color: $warning; height: 1; }
    #hint-area { height: 1fr; min-height: 4; border: solid $secondary; padding: 1; }
    #hint-buttons { layout: horizontal; height: auto; margin-top: 1; }
    #status-bar { height: 1; background: $surface; padding: 0 1; }
    #specs-info { height: 1; padding: 0 1; color: $text-muted; }
        """

        BINDINGS = [
            Binding("ctrl+enter", "submit_hint", "Enviar dica", show=True),
            Binding("ctrl+p", "proceed", "Prosseguir", show=True),
            Binding("ctrl+q", "quit", "Sair", show=True),
        ]

        def __init__(self, specs: list[str | Path], budget: int = 50, cwd: Path | str | None = None, qwen_timeout_sec: int = 600, fresh: bool = False, **kwargs):
            super().__init__(**kwargs)
            self.specs = [Path(s) for s in specs]
            self.budget = budget
            self.cwd = Path(cwd).resolve() if cwd else Path.cwd().resolve()
            self._qwen_timeout_sec = qwen_timeout_sec
            self._fresh = fresh
            self._budget_used = 0
            self._status_message = ""
            self._task_type = ""  # HEAD: tipo de tarefa atual (planejamento, criacao, edicao, etc.)
            self._hint_queue: queue.Queue[str | None] = queue.Queue()
            self._waiting_for_hint = threading.Event()
            self._accumulated_hints: list[str] = []
            self._agent_thread: threading.Thread | None = None
            self._agent_process: subprocess.Popen | None = None  # modo subprocesso
            self._hint_timer = None  # timer 15s para enviar \n ao subprocess quando pedir dica
            self._result: dict | None = None
            self._running = True
            self._agent_started = False
            self._hint_timeout_sec = 15
            self._hilda_dir = self.cwd / ".hilda"
            self._session_log_file = None  # aberto ao iniciar agente
            self._subprocess_stderr_file = None
            self._ui_queue: queue.Queue = queue.Queue()  # reader thread coloca; main thread drena

        def compose(self) -> ComposeResult:
            specs_str = ", ".join(p.name for p in self.specs[:3])
            if len(self.specs) > 3:
                specs_str += f" (+{len(self.specs)-3})"
            yield Header(show_clock=True)
            yield Container(
                Vertical(
                    Label("HILDA — Human In the Loop for Directives", id="header"),
                    Static(f"Specs: {specs_str} | CWD: {self.cwd} | Timeout Qwen: {self._qwen_timeout_sec}s", id="specs-info"),
                    Container(
                        Horizontal(
                            Vertical(
                                Label("Log e resultados headless", id="log-label"),
                                ScrollableContainer(
                                    RichLog(id="log", highlight=True, markup=True),
                                    id="log-container",
                                ),
                                id="left",
                            ),
                            Vertical(
                                Label("Dica para a próxima iteração (human-in-the-loop)", id="hint-label"),
                                TextArea(
                                    placeholder="Prosseguir = Iniciar fluxo ou pular etapa (sem custo no início/fim).\nDigite dicas e Enviar; depois Prosseguir ou aguarde (15s).",
                                    id="hint-area",
                                ),
                                Horizontal(
                                    Button("Enviar dica", variant="primary", id="btn-submit"),
                                    Button("Prosseguir", variant="default", id="btn-proceed"),
                                    id="hint-buttons",
                                ),
                                id="right",
                            ),
                            id="main",
                        ),
                        id="content",
                    ),
                    Static(f"Orçamento: 0/{self.budget} | Clique em Prosseguir para iniciar", id="status-bar"),
                    id="body",
                ),
            )
            yield Footer()

        # Máximo de mensagens processadas por tick para não bloquear o event loop
        _DRAIN_BATCH = 8

        def on_mount(self) -> None:
            _elog("on_mount: TUI montada", log_dir=self._hilda_dir)
            # Drena fila da worker na main thread; worker nunca chama call_from_thread
            self.set_interval(0.2, self._drain_ui_queue)

        def _drain_ui_queue(self) -> None:
            # Prioridade: request_hint/hint_timeout/agent_done primeiro (desbloqueiam o agente)
            pending: list[tuple] = []
            pulled = 0
            try:
                while pulled < 200:
                    msg = self._ui_queue.get_nowait()
                    pulled += 1
                    if msg[0] in ("request_hint", "hint_timeout", "agent_done"):
                        if msg[0] == "request_hint":
                            self._request_hint()
                        elif msg[0] == "hint_timeout":
                            self._on_hint_timeout()
                        else:
                            self._on_agent_done()
                    else:
                        pending.append(msg)
            except queue.Empty:
                pass
            processed = 0
            for msg in pending:
                if processed >= self._DRAIN_BATCH:
                    for m in pending[processed:]:
                        self._ui_queue.put(m)
                    break
                processed += 1
                if msg[0] == "log":
                    self._append_log(msg[1])
                elif msg[0] == "task_type":
                    self._update_task_type(msg[1])
                elif msg[0] == "qwen_result":
                    self._append_qwen_result(msg[1], msg[2], msg[3], msg[4])
                elif msg[0] == "budget":
                    self._update_budget(msg[1], msg[2])

        def _start_agent(self) -> None:
            _elog("_start_agent chamado", log_dir=self._hilda_dir)
            if self._agent_started:
                return
            self._agent_started = True
            self._status_message = "Iniciando..."
            # Iniciar agente no próximo tick para o handler do botão retornar logo (evita travar)
            self.call_later(self._start_agent_next_tick)
            _elog("call_later(_start_agent_next_tick) retornou", log_dir=self._hilda_dir)

        def _start_agent_next_tick(self) -> None:
            _elog("_start_agent_next_tick chamado", log_dir=self._hilda_dir)
            try:
                self.run_agent()
                _elog("run_agent retornou", log_dir=self._hilda_dir)
            except Exception as e:
                _elog(f"run_agent EXCEÇÃO: {e}", exc=e, log_dir=self._hilda_dir)
                self._ui_queue.put(("log", f"Erro ao iniciar agente: {e}"))
                self._ui_queue.put(("agent_done",))

        def run_agent(self) -> None:
            # Agente roda em SUBPROCESSO; thread só lê stdout e enfileira (evita travar TUI)
            self._hilda_dir.mkdir(parents=True, exist_ok=True)
            try:
                self._session_log_file = open(self._hilda_dir / "session.log", "a", encoding="utf-8")
            except Exception:
                self._session_log_file = None

            cmd = [
                sys.executable, "-m", "src.loop",
                "-s", *[str(p) for p in self.specs],
                "-n", str(self.budget),
                "-c", str(self.cwd),
                "-t", str(self._qwen_timeout_sec),
            ]
            if self._fresh:
                cmd.append("-f")
            cmd.append("--tui")
            # Rodar subprocess no diretório do projeto do usuário; PYTHONPATH garante
            # que "src" seja encontrado (instalado ou desenvolvimento).
            proc_cwd = str(self.cwd)
            proc_env = {
                **os.environ,
                "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": os.pathsep.join([str(ROOT_DIR), os.environ.get("PYTHONPATH", "")]),
            }
            _elog(f"Popen cmd={cmd} cwd={proc_cwd}", log_dir=self._hilda_dir)

            try:
                stderr_path = self._hilda_dir / "subprocess_stderr.log"
                self._subprocess_stderr_file = open(stderr_path, "w", encoding="utf-8")
                self._agent_process = subprocess.Popen(
                    cmd,
                    cwd=proc_cwd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=self._subprocess_stderr_file,
                    text=True,
                    bufsize=1,
                    env=proc_env,
                )
            except Exception as e:
                _elog(f"Popen falhou: {e}", exc=e, log_dir=self._hilda_dir)
                self._ui_queue.put(("log", f"Erro ao iniciar agente: {e}"))
                self._ui_queue.put(("agent_done",))
                return

            def reader() -> None:
                assert self._agent_process and self._agent_process.stdout
                first_msg = True
                try:
                    for line in self._agent_process.stdout:
                        line = line.rstrip("\n")
                        if not line:
                            continue
                        if first_msg:
                            _elog("reader: primeira linha do subprocesso recebida", log_dir=self._hilda_dir)
                            first_msg = False
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            self._ui_queue.put(("log", line))
                            continue
                        t = obj.get("t")
                        if t == "log":
                            self._ui_queue.put(("log", obj.get("m", "")))
                        elif t == "budget":
                            self._ui_queue.put(("budget", obj.get("used", 0), obj.get("total", 0)))
                        elif t == "task_type":
                            self._ui_queue.put(("task_type", obj.get("task_type", "")))
                        elif t == "qwen_result":
                            st = "✅" if obj.get("retcode") == 0 else "❌"
                            self._ui_queue.put(("qwen_result", obj.get("preview", ""), obj.get("output", ""), obj.get("retcode", -1), st))
                        elif t == "request_hint":
                            self._ui_queue.put(("request_hint",))
                        elif t == "agent_done":
                            self._result = obj.get("result")
                            self._ui_queue.put(("agent_done",))
                except Exception as e:
                    _elog(f"reader EXCEÇÃO: {e}", exc=e, log_dir=self._hilda_dir)
                    self._ui_queue.put(("log", f"Erro no leitor: {e}"))
                    self._ui_queue.put(("agent_done",))
                finally:
                    if self._agent_process:
                        try:
                            self._agent_process.wait(timeout=0.5)
                        except Exception:
                            pass
                    if self._subprocess_stderr_file:
                        try:
                            self._subprocess_stderr_file.close()
                        except Exception:
                            pass
                        self._subprocess_stderr_file = None

            self._agent_thread = threading.Thread(target=reader, daemon=True)
            self._agent_thread.start()

        def _ts(self) -> str:
            return datetime.now().strftime("%H:%M:%S")

        def _append_log(self, s: str) -> None:
            _dlog(f"_append_log: {s[:60]}...", self._hilda_dir)
            try:
                line = f"[dim][{self._ts()}][/dim] {s}"
                if self._session_log_file:
                    plain = s.replace("[bold]", "").replace("[/bold]", "").replace("[red]", "").replace("[/red]", "").replace("[green]", "").replace("[/green]", "").replace("[dim]", "").replace("[/dim]", "")
                    self._session_log_file.write(f"[{self._ts()}] {plain}\n")
                    self._session_log_file.flush()
                log_w = self.query_one("#log", RichLog)
                log_w.write(line)
            except Exception as e:
                _dlog(f"_append_log ERRO: {e}", self._hilda_dir)

        def _append_qwen_result(
            self, prompt_preview: str, output: str, retcode: int, status: str
        ) -> None:
            _dlog(f"_append_qwen_result retcode={retcode} len={len(output or '')}", self._hilda_dir)
            try:
                out = output or "(vazio)"
                lines = out[:1200].splitlines()[:15]
                bloc = "\n".join(lines).replace("[", "[[").replace("]", "]]")
                trunc = "\n[dim]...(truncado)[/dim]" if len(out) > 1200 else ""
                txt = (
                    f"\n[bold cyan]--- Qwen {status} (exit {retcode}) [{self._ts()}] ---[/bold cyan]\n"
                    f"[dim]Prompt:[/dim] {prompt_preview[:100]}{'...' if len(prompt_preview) > 100 else ''}\n"
                    f"[bold]Saída:[/bold]\n{bloc}{trunc}\n"
                )
                if self._session_log_file:
                    self._session_log_file.write(f"--- Qwen {status} (exit {retcode}) ---\n{prompt_preview[:100]}\nSaída:\n{(out or '(vazio)')[:1500]}\n")
                    self._session_log_file.flush()
                self.query_one("#log", RichLog).write(txt)
                _dlog("_append_qwen_result OK", self._hilda_dir)
            except Exception as e:
                _dlog(f"_append_qwen_result ERRO: {e}", self._hilda_dir)
                try:
                    self.query_one("#log", RichLog).write(f"\n[red]Erro ao exibir: {e}[/red]\n")
                except Exception:
                    pass

        def _update_budget(self, used: int, total: int) -> None:
            self._budget_used = used
            self._refresh_status_bar()

        def _update_task_type(self, task_type: str) -> None:
            self._task_type = task_type or ""
            self._refresh_status_bar()

        def _refresh_status_bar(self) -> None:
            try:
                sb = self.query_one("#status-bar", Static)
                total = self.budget
                msg = f"Orçamento: {self._budget_used}/{total}"
                if self._task_type:
                    msg += f" | Tarefa: {self._task_type}"
                if self._status_message:
                    msg += f" | {self._status_message}"
                sb.update(msg)
            except Exception:
                pass

        def _send_hint_timeout(self) -> None:
            """Timer: envia \\n ao subprocess (timeout de dica) em thread."""
            self._hint_timer = None
            proc_stdin = self._agent_process.stdin if self._agent_process else None
            if proc_stdin:
                def _send():
                    try:
                        proc_stdin.write("\n")
                        proc_stdin.flush()
                    except Exception:
                        pass
                threading.Thread(target=_send, daemon=True).start()
            self._ui_queue.put(("hint_timeout",))

        def _request_hint(self) -> None:
            if self._hint_timer:
                try:
                    self._hint_timer.stop()
                except Exception:
                    pass
                self._hint_timer = None
            while not self._hint_queue.empty():
                try:
                    self._hint_queue.get_nowait()
                except queue.Empty:
                    break
            self._accumulated_hints = []
            self._waiting_for_hint.set()
            self._status_message = f"⏳ Dicas opcionais ({self._hint_timeout_sec}s) — Envie e/ou Prosseguir, ou aguarde."
            self._refresh_status_bar()
            # Modo subprocesso: em 15s enviar \\n para desbloquear get_hint()
            if self._agent_process and self._agent_process.stdin:
                self._hint_timer = self.set_timer(self._hint_timeout_sec, self._send_hint_timeout)

        def _on_hint_timeout(self) -> None:
            self._waiting_for_hint.clear()
            self._status_message = "Processando..."
            self._refresh_status_bar()

        def _on_agent_done(self) -> None:
            _dlog("_on_agent_done", self._hilda_dir)
            self._running = False
            self._waiting_for_hint.set()
            self._hint_queue.put(None)
            if self._result:
                r = self._result
                self._budget_used = r.get("budget_used", 0)
                self._status_message = f"Concluído: success={r.get('success')} | phase={r.get('phase')}"
            else:
                self._status_message = "Execução finalizada."
            self._refresh_status_bar()
            self._append_log("\n[bold green]--- Execução finalizada ---[/bold green]")

        def _add_hint(self, text: str) -> None:
            if text.strip():
                self._accumulated_hints.append(text.strip())
            hint_area = self.query_one("#hint-area", TextArea)
            hint_area.load_text("")
            n = len(self._accumulated_hints)
            self._status_message = f"✓ {n} dica(s). Digite mais ou Prosseguir."
            self._refresh_status_bar()

        def _proceed_with_hints(self) -> None:
            combined = "\n\n".join(self._accumulated_hints).strip() if self._accumulated_hints else ""
            if self._hint_timer:
                try:
                    self._hint_timer.stop()
                except Exception:
                    pass
                self._hint_timer = None
            # Subprocesso: enviar dica em thread para nunca bloquear a UI
            proc_stdin = self._agent_process.stdin if self._agent_process else None
            if proc_stdin:
                data = combined + "\n"
                def _send():
                    try:
                        proc_stdin.write(data)
                        proc_stdin.flush()
                    except Exception:
                        pass
                threading.Thread(target=_send, daemon=True).start()
            else:
                self._hint_queue.put(combined or None)
            self._waiting_for_hint.clear()
            self._accumulated_hints = []
            self._status_message = "Processando..."
            self._refresh_status_bar()
            hint_area = self.query_one("#hint-area", TextArea)
            hint_area.load_text("")

        def action_submit_hint(self) -> None:
            if not self._waiting_for_hint.is_set():
                return
            hint_area = self.query_one("#hint-area", TextArea)
            self._add_hint(hint_area.text)

        def action_proceed(self) -> None:
            _elog("action_proceed chamado", log_dir=self._hilda_dir)
            if not self._agent_started:
                self._start_agent()
                return
            if self._waiting_for_hint.is_set():
                self._proceed_with_hints()

        def on_button_pressed(self, event: "Button.Pressed") -> None:
            if event.button.id == "btn-proceed":
                _elog("btn-proceed pressionado", log_dir=self._hilda_dir)
            if event.button.id == "btn-submit" and self._waiting_for_hint.is_set():
                hint_area = self.query_one("#hint-area", TextArea)
                self._add_hint(hint_area.text)
            elif event.button.id == "btn-proceed":
                if not self._agent_started:
                    self._start_agent()
                elif self._waiting_for_hint.is_set():
                    self._proceed_with_hints()

        def on_unmount(self) -> None:
            self._running = False
            if self._hint_timer:
                try:
                    self._hint_timer.stop()
                except Exception:
                    pass
                self._hint_timer = None
            if self._agent_process:
                try:
                    if self._agent_process.stdin:
                        try:
                            self._agent_process.stdin.close()
                        except (BrokenPipeError, OSError):
                            pass
                    self._agent_process.terminate()
                    self._agent_process.wait(timeout=2)
                except Exception:
                    pass
                self._agent_process = None
            if self._subprocess_stderr_file:
                try:
                    self._subprocess_stderr_file.close()
                except Exception:
                    pass
                self._subprocess_stderr_file = None
            if self._session_log_file:
                try:
                    self._session_log_file.close()
                except Exception:
                    pass
                self._session_log_file = None


def main() -> None:
    import argparse
    if not HAS_TEXTUAL:
        print("Instale o Textual: pip install textual")
        print("  ou: pip install -r requirements.txt")
        sys.exit(1)

    p = argparse.ArgumentParser(description="HILDA TUI — múltiplas especificações + human-in-the-loop")
    p.add_argument("-s", "--specs", nargs="+", required=True, help="Arquivos de especificação (.md, .txt, .json)")
    p.add_argument("-n", "--budget", type=int, default=50)
    p.add_argument("-c", "--cwd", type=str, default=".", help="Diretório de trabalho")
    p.add_argument("-t", "--timeout", type=int, default=600, metavar="SEC", help="Timeout em segundos para cada chamada Qwen (default: 600 = 10 min).")
    p.add_argument("-f", "--fresh", action="store_true", help="Ignorar sessão existente e começar do zero (apaga .hilda_status.json e regenera plano).")
    p.add_argument("--simple", action="store_true", help="Usar interface Rich simples (sem Textual).")
    args = p.parse_args()

    if args.simple:
        from src.simple import main as simple_main
        simple_main()
        return

    # Resolver specs e cwd para caminhos absolutos (antes de chdir)
    cwd = Path(args.cwd).resolve()
    os.chdir(cwd)
    specs_abs = []
    for s in args.specs:
        p = (Path.cwd() / s).resolve()
        if not p.exists():
            p = cwd / Path(s).name
        specs_abs.append(p)
    log_dir = cwd / ".hilda"
    log_dir.mkdir(parents=True, exist_ok=True)
    _elog("main: criando HildaTUI", log_dir=log_dir)
    app = HildaTUI(specs=specs_abs, budget=args.budget, cwd=cwd, qwen_timeout_sec=args.timeout, fresh=args.fresh)
    _elog("main: chamando app.run()", log_dir=log_dir)
    app.run()


if __name__ == "__main__":
    main()
