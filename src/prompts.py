#!/usr/bin/env python3
"""
HILDA — Prompts centralizados para o Qwen.

Carrega todos os prompts de um arquivo JSON para facilitar i18n.
Por enquanto, apenas PT-BR implementado. Estrutura preparada para
prompts_en.json, prompts_es.json, etc.

Uso:
    from src.prompts import get_prompts, TASK_TYPES

    prompts = get_prompts()  # ou get_prompts("pt_BR")
"""

import json
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROMPTS_DIR = _SCRIPT_DIR / "prompts_data"
# Locale padrão. Futuro: HILDA_LOCALE para en, es, etc.
_DEFAULT_LOCALE = "pt_BR"

_cache: dict[str, dict[str, Any]] = {}


def _load_prompts(locale: str = _DEFAULT_LOCALE) -> dict[str, Any]:
    """Carrega prompts do JSON para o locale especificado."""
    if locale in _cache:
        return _cache[locale]
    path = _PROMPTS_DIR / f"prompts_{locale}.json"
    if not path.exists():
        raise FileNotFoundError(
            f"Arquivo de prompts não encontrado: {path}. "
            f"Crie prompts_{locale}.json em {_PROMPTS_DIR}"
        )
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _cache[locale] = data
    return data


def get_prompts(locale: str | None = None) -> dict[str, Any]:
    """
    Retorna o dicionário completo de prompts para o locale.
    Chaves: task_types, task_descriptions, qwen_initial_prompt, etc.
    locale: se None, usa HILDA_LOCALE ou pt_BR.
    """
    loc = locale or __import__("os").environ.get("HILDA_LOCALE", _DEFAULT_LOCALE)
    return _load_prompts(loc).copy()


def get(key: str, locale: str = _DEFAULT_LOCALE, default: Any = None) -> Any:
    """Retorna um prompt ou valor por chave."""
    data = _load_prompts(locale)
    return data.get(key, default)


# Atalhos para compatibilidade com código existente

def _prompts() -> dict[str, Any]:
    return _load_prompts(_DEFAULT_LOCALE)


# Expostos como constantes para import direto
TASK_TYPES: list[str] = []
QWEN_INITIAL_PROMPT: str = ""
QWEN_FALLBACK_TEMPLATE: str = ""
TASK_CHOICE_PROMPT: str = ""
TASK_EXECUTION_PROMPT: str = ""
FALLBACK_PLAN: str = ""
CREATION_PROMPT: str = ""
TASK_DESCRIPTIONS: dict[str, str] = {}
HINT_PREFIX: str = ""
HINT_STRATEGY_PREFIX: str = ""


def _init_constants() -> None:
    """Inicializa constantes a partir do JSON (chamado ao importar)."""
    global TASK_TYPES, QWEN_INITIAL_PROMPT, QWEN_FALLBACK_TEMPLATE
    global TASK_CHOICE_PROMPT, TASK_EXECUTION_PROMPT, FALLBACK_PLAN, CREATION_PROMPT
    global TASK_DESCRIPTIONS, HINT_PREFIX, HINT_STRATEGY_PREFIX
    try:
        p = _load_prompts(_DEFAULT_LOCALE)
        TASK_TYPES = p.get("task_types", [])
        QWEN_INITIAL_PROMPT = p.get("qwen_initial_prompt", "")
        QWEN_FALLBACK_TEMPLATE = p.get("qwen_fallback_template", "")
        TASK_CHOICE_PROMPT = p.get("task_choice_prompt", "")
        TASK_EXECUTION_PROMPT = p.get("task_execution_prompt", "")
        FALLBACK_PLAN = p.get("fallback_plan", "")
        CREATION_PROMPT = p.get("creation_prompt", "")
        TASK_DESCRIPTIONS = p.get("task_descriptions", {})
        HINT_PREFIX = p.get("hint_prefix", "")
        HINT_STRATEGY_PREFIX = p.get("hint_strategy_prefix", "")
    except FileNotFoundError:
        # Fallback mínimo se JSON não existir (desenvolvimento)
        TASK_TYPES = ["planejamento", "criacao", "edicao", "testes", "delecao", "refatoracao"]
        QWEN_INITIAL_PROMPT = "{spec_text}"
        QWEN_FALLBACK_TEMPLATE = "# QWEN.md — Fallback\n\nAjuste conforme o projeto."
        TASK_CHOICE_PROMPT = "{context}\n{recent_tasks}\n{last_feedback}"
        TASK_EXECUTION_PROMPT = "{task_type}\n{task_description}\n{context}\n{qwen_content}\n{feedback}\n{cwd}"
        FALLBACK_PLAN = "Orçamento: {budget} iterações"
        CREATION_PROMPT = "Crie {comp}\n{desc}\n{priority}\n{qwen_ref}\n{plan}\n{spec_text}\n{cwd}"
        TASK_DESCRIPTIONS = {}
        HINT_PREFIX = "\n\nDica do humano: {text}\n"
        HINT_STRATEGY_PREFIX = "Dica: {text}"


_init_constants()
