# HILDA — Documento de Atualização

## Visão geral

Este documento descreve a mudança de estratégia do HILDA: de chamadas cegas e sequenciais ao Qwen no modo headless para um **modelo inspirado no Git**, com uma **HEAD** navegando uma **TIMELINE** de tarefas. O Qwen passa a atuar como **codificador** e como **controlador da HEAD**, gerando instruções em `QWEN.md` e escolhendo o tipo de tarefa a executar.

---

## 1. Nova estratégia: modelo Git parcial

### 1.1 Conceito

- **HEAD**: ponteiro que indica a posição atual na timeline de trabalho
- **TIMELINE**: sequência de tarefas/commits lógicos (não commits Git reais)
- O Qwen decide o **tipo de tarefa** e o **próximo passo** da HEAD
- Primeiras etapas fixas (planejamento + criação), depois escolha livre entre todos os tipos

### 1.2 Tipos de tarefa

| Tipo | Descrição |
|------|-----------|
| `planejamento` | Definir/refinar plano, dependências, prioridades |
| `criacao` | Criar novos arquivos ou componentes |
| `edicao` | Modificar arquivos existentes |
| `testes` | Executar ou criar testes |
| `delecao` | Remover arquivos ou código obsoleto |
| `refatoracao` | Reestruturar código sem alterar comportamento |

### 1.3 Fluxo

1. **Início (forçado)**  
   - Planejamento → geração de plano estruturado  
   - Criação inicial → componentes base conforme plano  

2. **Após o início (escolha do Qwen)**  
   - O Qwen escolhe entre: planejamento, criação, edição, testes, deleção, refatoração  
   - A HEAD avança na timeline conforme a tarefa executada  

---

## 2. QWEN.md — arquivo de orientações

### 2.1 Propósito

- **QWEN.md**: arquivo gerado na **primeira chamada** ao Qwen no modo headless
- Contém instruções para o **agente** (que executa no workspace)
- Orienta como interpretar e executar as tarefas definidas pelo Qwen

### 2.2 Geração

- Criado logo na primeira chamada do Qwen
- Prompt estático inicial ensina ao Qwen:  
  - Atuar como **codificador**  
  - Atuar como **controlador da HEAD** do HILDA  
  - Gerar `QWEN.md` com instruções claras e estruturadas  

---

## 3. Prompt estático e comportamento do Qwen

### 3.1 Objetivo

Um único prompt estático, no modo headless, é suficiente para:

- Ensinar o comportamento esperado
- Fazer o Qwen funcionar como codificador e controlador da HEAD
- Definir o formato e o conteúdo de `QWEN.md`

### 3.2 Pontos do prompt

- O Qwen é o **controlador da HEAD** na timeline
- O Qwen é responsável pela **codificação** (planos, criação, edição, testes, etc.)
- O Qwen deve gerar `QWEN.md` na primeira chamada
- O Qwen escolhe o tipo de tarefa após planejamento e criação iniciais

---

## 4. TUI — exibição do status da tarefa

### 4.1 Alteração no `src/tui.py`

- A barra de status (`#status-bar`) deve exibir o **tipo de tarefa atual** em execução
- Exemplos: `planejamento`, `criacao`, `edicao`, `testes`, `delecao`, `refatoracao`

### 4.2 Formato sugerido

```
Orçamento: X/Y | Tarefa: [tipo] | [mensagem]
```

---

## 5. Subagentes

### 5.1 Incentivo ao uso

O agente deve ser **incentivado** a criar subagentes para realizar tarefas, em especial quando:

- O escopo é grande ou paralelizável
- Há subtarefas independentes
- A tarefa exige isolamento de contexto ou ferramentas

### 5.2 Referências conhecidas

- **Qwen Code**: suporta **SubAgents** e ferramenta **Task** para delegar tarefas
- **Padrão Sub-Agent Spawning**: agente principal cria subagentes com contexto isolado
- Documentação: [Qwen Code - SubAgents](https://qwenlm.github.io/qwen-code-docs/en/users/features/sub-agents/), [Task Tool](https://qwenlm.github.io/qwen-code-docs/en/developers/tools/task/)

---

## 6. Resumo das mudanças

| Componente | Alteração |
|------------|-----------|
| `loop.py` | Substituir chamadas cegas por fluxo baseado em HEAD/TIMELINE; primeira chamada gera QWEN.md; Qwen escolhe tipo de tarefa |
| `tui.py` | Exibir tipo de tarefa atual na barra de status |
| `QWEN.md` | Novo arquivo gerado pelo Qwen com orientações ao agente |
| Prompt | Prompt estático para ensinar comportamento (codificador + controlador da HEAD) |
| Subagentes | Incentivar criação de subagentes conforme documentação do Qwen Code |

---

## 7. Fluxo proposto (alta level)

```
[Specs] → [1ª chamada Qwen]
              ↓
         QWEN.md gerado + plano
              ↓
         HEAD em planejamento → HEAD em criação
              ↓
         [Loop] Qwen escolhe tipo: planejamento | criacao | edicao | testes | delecao | refatoracao
              ↓
         Agente executa conforme QWEN.md
              ↓
         TUI mostra: "Tarefa: [tipo]"
```

---

*Documento criado a partir das especificações do projeto HILDA e da documentação do Qwen Code (headless mode, SubAgents, Task tool).*
