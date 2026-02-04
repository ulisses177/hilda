# HILDA — Human In the Loop for Directives, Agent

Agente generalista de código que trabalha a partir de especificações de projeto. Carrega múltiplos documentos de especificação (`.md`, `.txt`, `.json`), gera um plano de tarefas e executa um loop iterativo de implementação, testes e correções, com suporte a **human-in-the-loop** (dicas em tempo real).

## Requisitos

- **Python 3.10+**
- **Qwen CLI** — o agente usa o comando `qwen` para interação com o modelo. Instale/configure o [Qwen CLI](https://github.com/QwenLM/Qwen) e deixe `qwen` disponível no PATH.
- **Textual** (para a TUI) e **Rich** (para modo simple): `pip install -r requirements.txt`

## Instalação

**Opção 1 — pip install (recomendado)**  
Na pasta do projeto (onde está o `pyproject.toml`):

```bash
pip install -e .
```

Isso instala o comando **`hilda-cli`** no terminal. Você pode executar de qualquer pasta.

**Opção 2 — sem instalar**  
Requer `pip install -r requirements.txt` e execução com `python -m src` a partir da pasta do repositório ou com `PYTHONPATH` apontando para ela.

## Uso

Com **hilda-cli** (após `pip install -e .`), execute na pasta do **projeto alvo** (onde estão as specs e o código):

```bash
cd /caminho/do/seu/projeto
hilda-cli -s ESPECIFICACAO.md -c . -n 50
```

Ou de qualquer pasta, indicando specs e diretório de trabalho:

```bash
hilda-cli -s /caminho/para/ESPECIFICACAO.md -c /caminho/do/projeto -n 50
```

Sem pip install (modo desenvolvimento):

```bash
cd HILDA_standalone
python -m src -s ESPECIFICACAO.md -c . -n 50
```

### Opções principais

| Opção | Descrição | Padrão |
|-------|-----------|--------|
| `-s`, `--specs` | Arquivos de especificação (múltiplos) | Obrigatório |
| `-c`, `--cwd` | Diretório de trabalho (projeto alvo) | `.` |
| `-n`, `--budget` | Orçamento de iterações | 50 |
| `-t`, `--timeout` | Timeout (s) por chamada Qwen | 600 |
| `-f`, `--fresh` | Ignorar sessão existente e recomeçar do zero | - |
| `--simple` | Interface Rich simples (sem Textual) | - |

### Exemplos

```bash
# TUI completa
python -m src -s docs/SPEC.md -c . -n 30

# Múltiplas especificações
python -m src -s spec1.md spec2.txt -c ./meu_projeto -n 100

# Sessão limpa (apaga .hilda_status.json e regenera plano)
python -m src -s ESPECIFICACAO.md -c . -f

# Interface simples (Rich, sem Textual)
python -m src -s ESPECIFICACAO.md -c . --simple
```

## Fluxo do agente (modelo HEAD/TIMELINE)

1. **Carrega especificações** — Concatena e normaliza os arquivos passados em `-s`.
2. **Primeira chamada Qwen** — Gera **QWEN.md** (orientações para o agente) e **PLANO_HILDA.md** (tarefas numeradas).
3. **HEAD em planejamento** — Tipo de tarefa inicial.
4. **HEAD em criação** — Cria componentes base conforme o plano.
5. **Loop iterativo** — O Qwen escolhe o próximo tipo de tarefa (planejamento, criação, edição, testes, deleção, refatoração) e executa com **feedback** dos passos anteriores.
6. **Human-in-the-loop** — Na TUI, você pode enviar dicas em tempo real; o agente as incorpora nos próximos prompts.

A TUI exibe o **tipo de tarefa atual** (HEAD) na barra de status.

## Estrutura de pastas

```
HILDA_standalone/
├── src/
│   ├── __init__.py
│   ├── __main__.py      # python -m src
│   ├── loop.py          # Lógica principal do agente
│   ├── prompts.py       # Carrega prompts do JSON (i18n)
│   ├── prompts_data/    # Prompts em JSON (PT-BR por padrão)
│   │   ├── prompts_pt_BR.json
│   │   └── README.md    # Como adicionar novos idiomas
│   ├── simple.py        # Interface Rich
│   └── tui.py           # Interface Textual (TUI)
├── requirements.txt
├── ATUALIZACAO.md       # Especificação do modelo HEAD/TIMELINE
└── README.md
```

O projeto alvo (`-c`) recebe: pasta `.hilda` (sessão, logs, status), **QWEN.md** (orientações do agente) e **PLANO_HILDA.md** (plano de tarefas).

## Licença

Projeto experimental. Use por sua conta e risco.
