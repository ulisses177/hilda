# HILDA — Human In the Loop for Directives, Agent

Agente generalista de código que trabalha a partir de especificações de projeto. Carrega múltiplos documentos de especificação (`.md`, `.txt`, `.json`), gera um plano de tarefas e executa um loop iterativo de implementação, testes e correções, com suporte a **human-in-the-loop** (dicas em tempo real).

## Requisitos

- **Python 3.10+**
- **Qwen CLI** — o agente usa o comando `qwen` para interação com o modelo. Instale/configure o [Qwen CLI](https://github.com/QwenLM/Qwen) e deixe `qwen` disponível no PATH.
- **Textual** (para a TUI) e **Rich** (para modo simple): `pip install -r requirements.txt`

## Instalação

```bash
cd HILDA_standalone
pip install -r requirements.txt
```

## Uso

Execute a partir da pasta **raiz do projeto** em que você quer trabalhar (onde está o código e as specs):

```bash
python -m src -s ESPECIFICACAO.md -c . -n 50
```

Ou, se o pacote `src` estiver em outro lugar, adicione ao `PYTHONPATH`:

```bash
PYTHONPATH=/caminho/para/HILDA_standalone python -m src -s ESPECIFICACAO.md -c /projeto/alvo -n 50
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

## Fluxo do agente

1. **Carrega especificações** — Concatena e normaliza os arquivos passados em `-s`.
2. **Gera plano** — Usa Qwen para criar um plano de tarefas estruturado.
3. **Loop iterativo** — Implementa, testa e corrige seguindo o plano, com orçamento limitado.
4. **Human-in-the-loop** — Na TUI, você pode enviar dicas em tempo real; o agente as incorpora nos próximos prompts.

## Estrutura de pastas

```
HILDA_standalone/
├── src/
│   ├── __init__.py
│   ├── __main__.py   # python -m src
│   ├── loop.py       # Lógica principal do agente
│   ├── simple.py     # Interface Rich
│   └── tui.py        # Interface Textual (TUI)
├── requirements.txt
└── README.md
```

O projeto alvo (`-c`) recebe uma pasta `.hilda` com arquivos de sessão, logs e status.

## Licença

Projeto experimental. Use por sua conta e risco.
