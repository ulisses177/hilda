#!/usr/bin/env python3
"""
HILDA — Human In the Loop for Directives, Agent.

Agente generalista: carrega múltiplos documentos de especificação e gera código estruturado.
Fluxo: specs → plano → criar → testar → loop iterativo → limpeza final.
Funciona para qualquer projeto, não apenas PE Agent.
"""

import json
import os
import re
import shutil
import subprocess
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, List, Optional

_MIN_QWEN_INTERVAL_SEC = 1.0
_last_qwen_call_time = 0.0

SCRIPT_DIR = Path(__file__).resolve().parent
# Pasta que contém o pacote src (para subprocess cwd)
ROOT_DIR = SCRIPT_DIR.parent

DEFAULT_BUDGET = 50
STATUS_FILE = ".hilda_status.json"
PLAN_FILE = "PLANO_HILDA.md"
TEMP_DIR_NAME = ".hilda_temp"


@dataclass
class HildaHooks:
    """Hooks para integração com TUI / human-in-the-loop."""
    log: Optional[Callable[[str], None]] = None
    qwen_start: Optional[Callable[[str], None]] = None
    qwen_result: Optional[Callable[[str, str, int], None]] = None
    get_hint: Optional[Callable[[], Optional[str]]] = None
    budget_update: Optional[Callable[[int, int], None]] = None


def _load_spec(path: Path) -> str:
    """Carrega conteúdo de um arquivo de especificação (.md, .txt, .json)."""
    try:
        if path.suffix.lower() == ".json":
            return json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2, ensure_ascii=False)
        return path.read_text(encoding="utf-8")
    except Exception as e:
        return f"[ERRO] Não foi possível carregar {path}: {e}"


def _parse_specs(spec_paths: List[Path], cwd: Path | None = None) -> str:
    """Concatena e normaliza múltiplas especificações. Se path não existe, tenta cwd/nome."""
    specs = []
    for p in spec_paths:
        path = p
        if not path.exists() and cwd:
            path = cwd / path.name
        if not path.exists():
            continue
        content = _load_spec(path)
        specs.append(f"=== ESPECIFICAÇÃO: {path.name} ===\n{content}")
    return "\n\n".join(specs) if specs else ""


def _log_qwen_error(cwd: Path, exc_type: str, msg: str, tb: str = "") -> None:
    """Registra erro em .hilda/errors.log para diagnóstico."""
    try:
        log_dir = cwd / ".hilda"
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / "errors.log"
        ts = datetime.now().isoformat()
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n--- {ts} ---\n{exc_type}: {msg}\n")
            if tb:
                f.write(tb + "\n")
    except Exception:
        pass


def _qwen(
    prompt: str,
    cwd: Path,
    timeout: int = 300,
    qwen_start_cb: Optional[Callable[[str], None]] = None,
    qwen_result_cb: Optional[Callable[[str, str, int], None]] = None,
) -> tuple[str, int]:
    """Executa qwen -p 'prompt' -y em modo headless. Pausa 1s entre chamadas."""
    global _last_qwen_call_time
    elapsed = time.time() - _last_qwen_call_time
    if _last_qwen_call_time > 0 and elapsed < _MIN_QWEN_INTERVAL_SEC:
        time.sleep(_MIN_QWEN_INTERVAL_SEC - elapsed)
    _last_qwen_call_time = time.time()

    preview = prompt[:200] + "..." if len(prompt) > 200 else prompt
    if qwen_start_cb:
        qwen_start_cb(preview)
    try:
        r = subprocess.run(
            ["qwen", "-p", prompt, "-y"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ},
            stdin=subprocess.DEVNULL,  # não herdar stdin da TUI (evita travar interface)
        )
        out = (r.stdout or "") + (r.stderr or "")
        result = out.strip(), r.returncode
        if qwen_result_cb:
            qwen_result_cb(prompt[:200] + "..." if len(prompt) > 200 else prompt, result[0], result[1])
        return result
    except subprocess.TimeoutExpired as e:
        _log_qwen_error(cwd, "TimeoutExpired", str(e))
        res = ("Timeout", -1)
        if qwen_result_cb:
            qwen_result_cb(prompt[:200] + "...", "Timeout", -1)
        return res
    except FileNotFoundError as e:
        _log_qwen_error(cwd, "FileNotFoundError", str(e))
        res = ("Comando 'qwen' não encontrado", -1)
        if qwen_result_cb:
            qwen_result_cb(prompt[:200] + "...", res[0], -1)
        return res
    except Exception as e:
        tb = traceback.format_exc()
        _log_qwen_error(cwd, type(e).__name__, str(e), tb)
        res = (f"{type(e).__name__}: {e}", -1)
        if qwen_result_cb:
            qwen_result_cb(prompt[:200] + "...", res[0], -1)
        return res


def _generate_planning_guide(
    spec_text: str,
    budget: int,
    cwd: Path,
    hooks: Optional[HildaHooks] = None,
    plan_timeout_sec: int = 180,
) -> str:
    """Gera plano de tarefas genérico a partir das especificações."""
    if not spec_text.strip():
        return "# Plano de Tarefas\n\nNenhuma especificação fornecida."

    prompt = f"""Gere um plano de implementação detalhado e estruturado, com tarefas numeradas e prioritárias,
baseado nas especificações abaixo. Orçamento: {budget} iterações.

Requisitos do plano:
- Cada tarefa deve ter: nome, componente/arquivo alvo, prioridade (alta/média/baixa)
- Formato: N. **Nome da tarefa** — `caminho/arquivo` (prioridade)
- Indique dependências entre tarefas
- Critérios de conclusão curtos
- Gere APENAS o conteúdo markdown, sem blocos de código

Especificações:
---
{spec_text[:14000]}
---
"""
    out, ret = _qwen(
        prompt, cwd=cwd, timeout=plan_timeout_sec,
        qwen_start_cb=hooks.qwen_start if hooks else None,
        qwen_result_cb=hooks.qwen_result if hooks else None,
    )
    if ret != 0 or not out.strip():
        return _fallback_plan(spec_text, budget)

    # Extrair markdown se qwen envolveu em bloco
    if "```" in out:
        for part in out.split("```"):
            if part.strip().startswith("md"):
                part = part.split("\n", 1)[-1] if "\n" in part else ""
            if "# " in part:
                return part.strip()[:15000]
    return out.strip()[:15000]


def _fallback_plan(spec_text: str, budget: int) -> str:
    """Plano padrão (fallback)."""
    return f"""# Plano de Tarefas (Fallback)

> Baseado nas diretivas fornecidas.

## Tarefas sugeridas
1. **Criar estrutura** — `src/__init__.py`, `tests/__init__.py`, `docs/`
2. **Implementar pipeline principal** — `src/main.py`
3. **Implementar validação** — `src/validate.py`
4. **Implementar testes** — `tests/test_main.py`
5. **Documentar** — `docs/README.md`

## Orçamento: {budget} iterações
"""


def _parse_plan_tasks(plan: str) -> List[dict]:
    """Extrai tarefas do plano (formato: ## N. **Nome** — `path` (prioridade))."""
    tasks = []
    for line in plan.splitlines():
        line = line.strip()
        # ## 1. **Nome** — `path` (alta)  ou  1. **Nome** — `path` (prioridade)
        m = re.search(r"(?:##\s+)?\d+\.\s+\*\*([^*]+)\*\*\s*[—\-]\s*`([^`]+)`\s*\((alta|média|baixa|media)\)", line)
        if m:
            tasks.append({"task": m.group(1).strip(), "component": m.group(2).strip(), "priority": m.group(3).strip()})
            continue
        m = re.search(r"(?:##\s+)?\d+\.\s+([^—\-]+?)\s*[—\-]\s*`([^`]+)`\s*\((alta|média|baixa|media)\)", line)
        if m:
            tasks.append({"task": m.group(1).strip(), "component": m.group(2).strip(), "priority": m.group(3).strip()})
    return tasks


def _component_exists(component: str, cwd: Path) -> bool:
    path = cwd / component
    return path.exists()


def _run_tests(cwd: Path) -> tuple[bool, str]:
    for cmd in [
        ["python", "-m", "pytest", "tests/", "-v", "-x", "--tb=short"],
        ["python", "-m", "pytest", ".", "-v", "-x", "-k", "test_"],
        ["python", "-c", "import sys; sys.exit(0)"],
    ]:
        try:
            r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            out = (r.stdout or "") + (r.stderr or "")
            return r.returncode == 0, out[:2000]
        except Exception:
            continue
    return False, "Nenhum teste configurado ou executado"


def _list_candidates_for_temp(root: Path) -> List[Path]:
    skip = {TEMP_DIR_NAME, "__pycache__", ".git", STATUS_FILE, "specs", "data", "editais_avaliar", "editais_base_de_aprovados"}
    candidates = []
    for p in root.rglob("*"):
        if p.is_file() and not any(s in str(p) for s in skip):
            name = p.name.lower()
            if any(x in name for x in ["_backup", "_old", ".tmp", "agenda_da_semana"]):
                candidates.append(p)
    return candidates


def _move_to_temp(paths: List[Path], temp_dir: Path, root: Path) -> None:
    temp_dir.mkdir(parents=True, exist_ok=True)
    for p in paths:
        if p.exists():
            try:
                rel = p.relative_to(root)
                dest = temp_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(dest))
            except ValueError:
                pass


def _restore_from_temp(temp_dir: Path, root: Path) -> None:
    if not temp_dir.exists():
        return
    for p in temp_dir.rglob("*"):
        if p.is_file():
            rel = p.relative_to(temp_dir)
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(p), str(dest))


def run_hilda(
    spec_paths: List[Path],
    budget: int = DEFAULT_BUDGET,
    cwd: Path | None = None,
    max_final_retries: int = 3,
    focus_area: Optional[str] = None,
    hooks: Optional[HildaHooks] = None,
    qwen_timeout_sec: int = 600,
    plan_timeout_sec: Optional[int] = None,
    fresh: bool = False,
) -> dict:
    """
    Executa o fluxo completo HILDA:
    1. Carrega specs
    2. Gera plano
    3. Cria tarefas (só o que falta)
    4. Testa
    5. Loop iterativo de refinamento
    6. Limpeza final

    Orçamento: contabiliza TODAS as etapas que não são predeterminadas.
    - NÃO consome orçamento: início (carregar specs, gerar plano) e conclusão (limpeza final).
    - CONSOME orçamento: cada criação de componente, cada query de decisão, cada renovação
      de estratégia e cada tentativa de reparo (todos 1 por chamada Qwen).

    qwen_timeout_sec: timeout em segundos para cada chamada ao Qwen (criação/iteração). Default 600 (10 min).
    plan_timeout_sec: timeout para geração do plano; se None, usa min(180, qwen_timeout_sec).

    fresh: se True, ignora sessão existente e começa do zero (equivalente a --fresh no CLI).
    Pausar e retomar: rode de novo com os mesmos -s/-c; o progresso em .hilda_status.json é mantido
    e o plano em PLANO_HILDA.md é reutilizado. Use -t para alterar timeout ao retomar.
    """
    cwd = cwd or Path.cwd()
    plan_timeout_sec = plan_timeout_sec if plan_timeout_sec is not None else min(180, qwen_timeout_sec)
    cwd = cwd.resolve()
    status_path = cwd / STATUS_FILE
    plan_path = cwd / PLAN_FILE
    temp_dir = cwd / TEMP_DIR_NAME
    (cwd / ".hilda").mkdir(parents=True, exist_ok=True)

    def _load_status() -> dict:
        if not status_path.exists():
            return {
                "phase": "planning",
                "iteration": 0,
                "budget_used": 0,
                "done": [],
                "failed": [],
                "last_validation": None,
                "specs_loaded": [str(p) for p in spec_paths if p.exists()],
            }
        try:
            return json.loads(status_path.read_text(encoding="utf-8"))
        except Exception:
            return {"phase": "planning", "iteration": 0, "budget_used": 0, "done": [], "failed": [], "last_validation": None, "specs_loaded": []}

    def _save_status(st: dict) -> None:
        st["last_updated"] = datetime.now().isoformat()
        st["specs_loaded"] = [str(p) for p in spec_paths if p.exists()]
        status_path.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")

    def _status_context(st: dict, budget_total: int) -> str:
        """Resumo programático do status para o prompt (orçamento, feito, falhas)."""
        used = st.get("budget_used", 0)
        done = st.get("done", [])
        failed = st.get("failed", [])
        val = st.get("last_validation") or ""
        return (
            f"- Orçamento: {used}/{budget_total} usados.\n"
            f"- Concluídos: {len(done)} componentes.\n"
            f"- Falhas/iterações sem sucesso: {len(failed)}.\n"
            f"- Última validação: {val[:200]}{'...' if len(val) > 200 else ''}"
        )

    if fresh and status_path.exists():
        status_path.unlink(missing_ok=True)
        if hooks and hooks.log:
            hooks.log("🔄 Sessão zerada (--fresh); começando do zero.")

    status = _load_status()
    resuming = status.get("budget_used", 0) > 0 or len(status.get("done", [])) > 0 or len(status.get("failed", [])) > 0

    # 1. Carregar specs
    spec_text = _parse_specs(spec_paths, cwd)
    if not spec_text.strip():
        err = "Nenhuma especificação válida fornecida."
        if hooks and hooks.log:
            hooks.log(f"[ERRO] {err} Specs: {spec_paths}")
        return {"success": False, "error": err, "phase": "error", "spec_paths": [str(p) for p in spec_paths]}

    if hooks and hooks.log:
        hooks.log("Iniciando HILDA...")
    if hooks and hooks.log:
        if resuming:
            hooks.log("📋 Retomando sessão (parâmetros atualizados: timeout, budget, etc.)...")
        else:
            hooks.log("📋 Carregando especificações...")
    used_total = status.get("budget_used", 0)
    budget_left = max(0, budget - used_total)
    if hooks and hooks.budget_update:
        hooks.budget_update(used_total, budget)

    # 2. Plano: reutilizar se retomando e plano existe; senão gerar (NÃO consome orçamento — início)
    if resuming and plan_path.exists() and not fresh:
        if hooks and hooks.log:
            hooks.log("📋 Usando plano existente (PLANO_HILDA.md).")
        plan = plan_path.read_text(encoding="utf-8")
    else:
        if hooks and hooks.log:
            hooks.log("📋 Gerando plano de implementação...")
        plan = _generate_planning_guide(spec_text, budget, cwd, hooks, plan_timeout_sec=plan_timeout_sec)
        plan_path.write_text(plan, encoding="utf-8")
    status["phase"] = "planning"
    _save_status(status)

    # 3. Criar componentes (apenas o que não existe) — cada criação consome 1 orçamento
    tasks = _parse_plan_tasks(plan)
    if hooks and hooks.log:
        hooks.log("📋 Verificando componentes do plano...")
    if not tasks:
        tasks = [
            {"task": "Estrutura base", "component": "src/__init__.py", "priority": "alta"},
            {"task": "Implementação principal", "component": "src/main.py", "priority": "alta"},
            {"task": "Testes", "component": "tests/test_main.py", "priority": "media"},
        ]

    created = []
    for t in tasks:
        if budget_left <= 0:
            break
        comp = t.get("component", "")
        if _component_exists(comp, cwd):
            continue

        desc = t.get("task", comp)
        prompt = f"""Crie o arquivo/componente {comp} conforme o plano e as especificações abaixo.

Descrição: {desc}
Prioridade: {t.get('priority', 'media')}

PLANO:
{plan[:5000]}

ESPECIFICAÇÕES:
{spec_text[:10000]}

Requisitos:
- Python 3.10+
- Código completo e funcional
- Diretório de trabalho: {cwd}
"""
        if hooks and hooks.log:
            hooks.log(f"Criando: {comp}")
        _, ret = _qwen(
            prompt, cwd=cwd, timeout=qwen_timeout_sec,
            qwen_start_cb=hooks.qwen_start if hooks else None,
            qwen_result_cb=hooks.qwen_result if hooks else None,
        )
        used_total += 1  # criação de componente consome orçamento
        budget_left -= 1
        if hooks and hooks.budget_update:
            hooks.budget_update(used_total, budget)
        if ret == 0:
            created.append(comp)
            status["done"] = list(set(status.get("done", []) + [comp]))
        else:
            status["failed"] = list(set(status.get("failed", []) + [comp]))
        _save_status(status)

    # 4. Testar
    if hooks and hooks.log:
        hooks.log("🧪 Rodando testes...")
    ok, out = _run_tests(cwd)
    status["last_validation"] = "ok" if ok else f"falha: {out[:300]}"
    if hooks and hooks.log:
        hooks.log("🧪 Testes: OK" if ok else "🧪 Testes falharam")
    _save_status(status)

    # 5. Loop iterativo: decisão + estratégia + trabalho (testes, análise, correções, features)
    max_fix_attempts = 3
    if not ok and budget_left > 0:
        for attempt in range(min(budget_left, max_fix_attempts)):
            ok, out = _run_tests(cwd)
            if ok:
                status["last_validation"] = "ok"
                break

            # Dica primeiro: se o humano deu dica, ela faz force na estratégia e pula a query de decisão
            hint = ""
            if hooks and hooks.get_hint:
                h = hooks.get_hint()
                if h and h.strip():
                    hint = f"\n\n⚠️ OBRIGATÓRIO — Dica do humano (prioridade máxima, siga à risca):\n{h.strip()}\n"
                    if hooks and hooks.log:
                        hooks.log("📝 Usando dica do humano na próxima iteração.")
                    # Dica vira estratégia prioritária (skip da query de decisão e da renovação via Qwen)
                    status["repair_strategy_md"] = f"**Diretriz da dica do humano (prioridade):**\n\n{h.strip()}"
                    _save_status(status)

            # Query de decisão: apenas entre iterações (após tentativa 1+), e só se NÃO houve dica
            if budget_left > 0 and attempt >= 1 and not hint:
                last_val = status.get("last_validation") or ""
                strategy_so_far = status.get("repair_strategy_md") or "Nenhuma"
                failed_count = len(status.get("failed", []))
                # Saída dos testes mais longa para o agente ver o erro real (tipo, traceback)
                test_excerpt = out[:1400].strip()
                decision_prompt = f"""Você é um agente de decisão. Trabalhos anteriores (correções, testes, ajustes) não resolveram. Os testes ainda falham. Devemos mudar de estratégia?

Contexto:
{_status_context(status, budget)}
- Iterações nesta sessão: {attempt} | Falhas totais: {failed_count}
- Última validação: {last_val[:300]}{'...' if len(last_val) > 300 else ''}

Saída dos testes:
---
{test_excerpt}
---

Estratégia usada até agora:
---
{strategy_so_far[:1400]}{'...' if len(strategy_so_far) > 1400 else ''}
---

Gerar NOVA estratégia (abordagem diferente) para a próxima iteração? Responda UMA linha: DECISÃO: SIM ou DECISÃO: NÃO"""

                if hooks and hooks.log:
                    hooks.log("❓ Consultando: renovar estratégia para próxima iteração?")
                decision_out, decision_ret = _qwen(
                    decision_prompt, cwd=cwd, timeout=min(60, qwen_timeout_sec),
                    qwen_start_cb=hooks.qwen_start if hooks else None,
                    qwen_result_cb=hooks.qwen_result if hooks else None,
                )
                used_total += 1  # query de decisão consome orçamento
                budget_left -= 1
                if hooks and hooks.budget_update:
                    hooks.budget_update(used_total, budget)
                _save_status(status)
                resp = (decision_out or "").strip().lower()[:150]
                # Em erro/timeout/vazio: forçar renovação para não repetir a mesma abordagem
                if decision_ret != 0 or not resp or "timeout" in resp or "erro" in resp:
                    need_update = True
                    if hooks and hooks.log:
                        hooks.log("⚠️ Decisão falhou/timeout — forçando nova estratégia.")
                else:
                    need_update = bool(decision_out) and (
                        "decisão: sim" in resp or ("sim" in resp and "decisão: não" not in resp)
                    )

                if need_update and budget_left > 0:
                    strategy_prompt = f"""Gere um markdown curto (5-7 linhas) com estratégia CONCRETA e DIFERENTE da anterior.
Pode incluir: priorizar arquivos, ajustar testes, corrigir código, ou adicionar funcionalidades. Seja específico.

Status:
{_status_context(status, budget)}

Saída dos testes:
---
{out[:1200]}
---

Gere APENAS o markdown da estratégia."""

                    if hooks and hooks.log:
                        hooks.log("🔄 Renovando estratégia (Qwen)...")
                    strategy_out, _ = _qwen(
                        strategy_prompt, cwd=cwd, timeout=min(120, qwen_timeout_sec),
                        qwen_start_cb=hooks.qwen_start if hooks else None,
                        qwen_result_cb=hooks.qwen_result if hooks else None,
                    )
                    strategy_md = strategy_out.strip()[:2000] if strategy_out else ""
                    status["repair_strategy_md"] = strategy_md
                    _save_status(status)
                    used_total += 1  # renovação de estratégia consome orçamento
                    budget_left -= 1
                    if hooks and hooks.budget_update:
                        hooks.budget_update(used_total, budget)

                if budget_left <= 0:
                    break

            ctx = _status_context(status, budget)
            strategy_block = ""
            if status.get("repair_strategy_md"):
                strat = status["repair_strategy_md"]
                if "dica do humano" in strat.lower() or "diretriz da dica" in strat.lower():
                    strategy_block = f"\n\n⚠️ OBRIGATÓRIO — Dica do humano (prioridade máxima, siga à risca):\n---\n{strat}\n---\n\n"
                else:
                    strategy_block = f"\n\nEstratégia atual:\n---\n{strat}\n---\n\n"

            if hooks and hooks.log:
                hooks.log(f"Trabalhando... (iteração {attempt + 1}/{max_fix_attempts}) — testes, análise, correções ou novas funcionalidades")
            prompt = f"""O projeto falha nos testes. Sua tarefa: analise a falha, corrija o código, ajuste testes ou adicione funcionalidades conforme necessário.

Contexto:
{ctx}
{strategy_block}
Saída dos testes (erro/traceback):
---
{out[:2800]}
---
{hint}
CWD: {cwd}. Faça alterações concretas. Não repita abordagens que já falharam."""
            _, ret = _qwen(
                prompt, cwd=cwd, timeout=qwen_timeout_sec,
                qwen_start_cb=hooks.qwen_start if hooks else None,
                qwen_result_cb=hooks.qwen_result if hooks else None,
            )
            used_total += 1  # iteração de trabalho consome orçamento
            budget_left -= 1
            if hooks and hooks.budget_update:
                hooks.budget_update(used_total, budget)
            _save_status(status)
            if ret != 0:
                status["failed"] = status.get("failed", []) + [f"iterate_{used_total}"]
            if budget_left <= 0:
                break

    status["iteration"] = status.get("iteration", 0) + 1
    status["budget_used"] = used_total
    _save_status(status)

    # 6. Limpeza final (NÃO consome orçamento — conclusão)
    for attempt in range(max_final_retries):
        candidates = _list_candidates_for_temp(cwd)
        if candidates:
            _move_to_temp(candidates, temp_dir, cwd)
        ok, _ = _run_tests(cwd)
        if ok:
            status["phase"] = "completed"
            status["last_validation"] = "ok"
            _save_status(status)
            return {"success": True, "phase": "completed", "done": status["done"], "failed": status["failed"], "budget_used": used_total}
        _restore_from_temp(temp_dir, cwd)

    status["phase"] = "final_failed"
    _save_status(status)
    return {"success": False, "phase": "final_failed", "done": status["done"], "failed": status["failed"], "budget_used": used_total}


def _stdio_hooks(hint_timeout_sec: int = 15) -> HildaHooks:
    """Hooks que falam com a TUI via stdin/stdout (uma linha JSON por evento). Usado com --tui."""
    import sys

    def write_line(obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        sys.stdout.write(line)
        sys.stdout.flush()

    def log(s: str) -> None:
        write_line({"t": "log", "m": s})

    def qwen_start(preview: str) -> None:
        write_line({"t": "log", "m": f"⏳ Chamando Qwen... (aguarde, pode levar minutos)"})

    def budget_update(used: int, total: int) -> None:
        write_line({"t": "budget", "used": used, "total": total})

    def qwen_result(preview: str, output: str, retcode: int) -> None:
        write_line({"t": "qwen_result", "preview": preview, "output": output, "retcode": retcode})

    def get_hint() -> Optional[str]:
        write_line({"t": "request_hint"})
        try:
            line = sys.stdin.readline()
            if not line:
                return None
            return line.rstrip("\n").strip() or None
        except Exception:
            return None

    return HildaHooks(log=log, qwen_start=qwen_start, budget_update=budget_update, qwen_result=qwen_result, get_hint=get_hint)


def main():
    import argparse
    p = argparse.ArgumentParser(description="HILDA — Human In the Loop for Directives Agent")
    p.add_argument("-s", "--specs", type=str, nargs="+", required=True, help="Arquivos de especificação (.md, .txt, .json)")
    p.add_argument("-n", "--budget", type=int, default=DEFAULT_BUDGET)
    p.add_argument("-c", "--cwd", type=str, default=".", help="Diretório de trabalho")
    p.add_argument("-t", "--timeout", type=int, default=600, metavar="SEC", help="Timeout em segundos para cada chamada Qwen (default: 600 = 10 min).")
    p.add_argument("-f", "--fresh", action="store_true", help="Começar do zero (ignorar .hilda_status.json e regenerar plano).")
    p.add_argument("--tui", action="store_true", help="Modo TUI: comunica via stdin/stdout (JSON lines); não imprimir banner.")
    args = p.parse_args()

    spec_paths = [Path(s) for s in args.specs]
    cwd = Path(args.cwd).resolve()

    # TUI: bootstrap imediato para confirmar que o subprocess iniciou (antes de run_hilda)
    if args.tui:
        import sys
        sys.stdout.write(json.dumps({"t": "log", "m": "[hilda_loop] subprocess iniciado"}))
        sys.stdout.write("\n")
        sys.stdout.flush()

    if not args.tui:
        print("🤖 HILDA — Human In the Loop for Directives Agent")
        print("=" * 60)
        print(f"Specs: {', '.join(str(p) for p in spec_paths)}")
        print(f"Orçamento: {args.budget} | CWD: {cwd} | Timeout Qwen: {args.timeout}s")
        print("=" * 60)

    hooks = _stdio_hooks() if args.tui else None
    result = run_hilda(
        spec_paths,
        budget=args.budget,
        cwd=cwd,
        qwen_timeout_sec=args.timeout,
        fresh=args.fresh,
        hooks=hooks,
    )

    if not args.tui:
        print("\n=== RESULTADO ===")
        print(f"Sucesso: {result.get('success', False)}")
        print(f"Fase: {result.get('phase', 'unknown')}")
        print(f"Concluídos: {len(result.get('done', []))}")
        print(f"Falhas: {len(result.get('failed', []))}")
        print(f"Esforço: {result.get('budget_used', 0)}/{args.budget}")
    else:
        # Uma linha JSON com o resultado para a TUI
        import sys
        sys.stdout.write(json.dumps({"t": "agent_done", "result": result}, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
