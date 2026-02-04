# Prompts HILDA — i18n

Esta pasta contém os prompts do HILDA em formato JSON, preparados para internacionalização.

## Estrutura

- `prompts_pt_BR.json` — Português (Brasil), idioma padrão atual

## Adicionar novo idioma

1. Copie `prompts_pt_BR.json` para `prompts_<locale>.json` (ex.: `prompts_en.json`, `prompts_es.json`).
2. Traduza os valores das chaves (mantenha as chaves em inglês).
3. **Mantenha os placeholders** `{spec_text}`, `{context}`, `{cwd}`, etc. — não traduza os nomes das variáveis.
4. Configure o locale desejado em `prompts.py` (por exemplo via variável de ambiente ou argumento).

## Chaves obrigatórias

- `task_types` — lista de tipos de tarefa
- `task_descriptions` — dicionário tipo → descrição curta
- `qwen_initial_prompt` — prompt da primeira chamada (gera QWEN.md)
- `qwen_fallback_template` — template fallback do QWEN.md
- `task_choice_prompt` — prompt para escolha do tipo de tarefa
- `task_execution_prompt` — prompt de execução com feedback
- `fallback_plan` — plano padrão (fallback)
- `creation_prompt` — prompt de criação de componente
- `hint_prefix` — prefixo para dica do humano
- `hint_strategy_prefix` — prefixo da estratégia derivada da dica
