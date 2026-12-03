# ai-doc-audit-agent

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Gemini API](https://img.shields.io/badge/Gemini%20API-Function%20Calling-4285F4?logo=google&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)
[![CI](https://github.com/Kauandsouza-dev/ai-doc-audit-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Kauandsouza-dev/ai-doc-audit-agent/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

> Agente de IA baseado em **Tool Calling (padrão ReAct)** em Python que inspeciona lotes de registros JSON/TXT, valida regras de negócio de forma determinística e gera um relatório consolidado de auditoria em Markdown.

## 🎯 Problema & Solução

Prompts isolados de LLM falham quando é necessário cruzar informações entre múltiplos arquivos e executar cálculos matemáticos exatos — o modelo pode esquecer registros ou alucinar somas.

Este projeto resolve esse gargalo separando **orquestração cognitiva** (LLM decidindo o que fazer a cada passo) de **execução determinística** (funções Python tipadas para ler arquivos e validar contas):
1. O agente descobre os arquivos disponíveis na pasta alvo com `listar_documentos`.
2. Lê cada registro `.json` ou `.txt` com `ler_registro` (com proteção contra *path traversal*).
3. Aplica regras matemáticas e de obrigatoriedade com `validar_regras_negocio`.
4. Consolida o parecer final em disco com `gerar_relatorio_auditoria` e exibe o *trace* completo `[TOOL CALL] -> [OBSERVATION] -> [FINAL ANSWER]` no terminal.

> **Nota de Confidencialidade:** Os arquivos em `data/mock_records/` são **100% sintéticos** (*Empresa Exemplo Ltda* / fornecedores fictícios), com inconsistências propositais para validar a auditoria.

---

## 🧠 Chamada Simples de LLM vs. Agente com Tool Calling (ReAct)

| Critério | Chamada Simples de LLM (*Single Prompt*) | Agente com *Tool Calling* (ReAct) |
| :--- | :--- | :--- |
| **Acesso a arquivos locais** | Precisa colar tudo manualmente no prompt | Descobre e lê arquivos sob demanda via ferramentas (`listar_documentos`, `ler_registro`) |
| **Precisão matemática e regras** | Propensa a erros de cálculo e alucinação | Delegada a funções Python determinísticas (`validar_regras_negocio`) |
| **Escalabilidade de lote** | Limitada pelo tamanho único do prompt | Processa por etapas iterativas com controle de histórico e estado |
| **Rastreabilidade / Auditoria** | Caixa-preta: apenas texto final | *Trace* auditável passo a passo (`[TOOL CALL]` → `[OBSERVATION]`) + arquivo `.md` gerado |
| **Ação no mundo real** | Apenas sugere texto | Executa ações verificáveis no sistema (grava relatório via `gerar_relatorio_auditoria`) |

---

## 🏗️ Arquitetura

```mermaid
flowchart TD
    U["Usuário / CLI (--input, --output)"] --> A["Agente LLM (Loop ReAct / Gemini API)"]
    A -->|"1. Descobre arquivos"| T1["Tool: listar_documentos(pasta)"]
    A -->|"2. Lê cada registro"| T2["Tool: ler_registro(nome_arquivo)"]
    A -->|"3. Valida regras e somas"| T3["Tool: validar_regras_negocio(dados)"]
    A -->|"4. Salva relatório final"| T4["Tool: gerar_relatorio_auditoria(resultados)"]
    T1 & T2 & T3 & T4 -->|"Retorna [OBSERVATION]"| A
    T4 --> R["Relatório Consolidado (.md)"]
```

### Ferramentas (*Tools*) Disponíveis ao Agente

| Ferramenta | Responsabilidade |
| :--- | :--- |
| `listar_documentos(pasta)` | Lista arquivos `.json` e `.txt` ordenados dentro da pasta permitida. |
| `ler_registro(nome_arquivo)` | Lê e normaliza JSON ou TXT chave-valor, bloqueando acesso fora da pasta configurada. |
| `validar_regras_negocio(dados)` | Confere campos obrigatórios, padrão de data (`DD/MM/AAAA` ou `AAAA-MM-DD`), valor > 0 e soma dos itens vs. `valor_total`. |
| `gerar_relatorio_auditoria(resultados, resumo_executivo)` | Cria o relatório Markdown com KPIs, tabela consolidada e detalhamento das divergências. |

---

## 🛠️ Tecnologias Utilizadas

- **Python 3.11+**
- **Orquestração ReAct / Function Calling:** `google-genai` (Gemini Interactions API — `gemini-3.5-flash-lite`)
- **Modelagem & Validação:** `pydantic` v2
- **Observabilidade & CLI:** `logging` estruturado, `argparse`, `python-dotenv`
- **Testes Automatizados:** `pytest`

## 📂 Estrutura do Projeto

```text
ai-doc-audit-agent/
├── assets/
│   └── demo-terminal.png     # Screenshot da execução real no terminal
├── data/
│   └── mock_records/         # 4 registros fictícios (.json e .txt, com divergências propositais)
├── src/
│   ├── __init__.py
│   ├── tools.py              # Schemas Pydantic, sandbox de pastas e 4 ferramentas do agente
│   ├── agent.py              # Loop ReAct (Gemini API) + modo offline determinístico (--mock)
│   └── main.py               # Interface CLI (python -m src.main)
├── tests/
│   └── test_tools.py         # 7 testes unitários e de fluxo ponta a ponta
├── .env.example
├── .gitignore
├── LICENSE
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## 🚀 Como Usar

### 1. Instalação

```bash
git clone https://github.com/Kauandsouza-dev/ai-doc-audit-agent.git
cd ai-doc-audit-agent
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure sua chave da Gemini API

Crie uma chave gratuita no [Google AI Studio](https://aistudio.google.com/apikey) e configure o arquivo `.env`:

```bash
copy .env.example .env
# Abra .env e informe sua GEMINI_API_KEY
```

### 3. Audite seus próprios documentos (`.json` ou `.txt`)

Aponte `--input` para qualquer pasta com seus registros e escolha o destino em `--output`:

```bash
python -m src.main --input caminho/para/seus_registros --output output/minha_auditoria.md
```

**Formatos aceitos por arquivo:**

<details>
<summary>Exemplo de JSON aceito</summary>

```json
{
  "protocolo": "AUD-2026-0100",
  "fornecedor": "Fornecedor Exemplo Ltda",
  "data_emissao": "10/03/2026",
  "categoria": "Infraestrutura Cloud",
  "aprovador": "Marina Costa",
  "valor_total": 1450.00,
  "itens": [
    {"descricao": "Hospedagem", "valor": 850.00},
    {"descricao": "Backup", "valor": 600.00}
  ]
}
```

</details>

<details>
<summary>Exemplo de TXT chave-valor aceito</summary>

```text
Protocolo: AUD-2026-0101
Fornecedor: Escola Exemplo Ltda
Data de Emissao: 22/03/2026
Categoria: Treinamento Corporativo
Aprovador: Marina Costa
Valor Total: 1200.00
Itens:
- Workshop Python Aplicado: 700.00
- Material Didatico Digital: 500.00
```

</details>

### 4. Quer testar rápido sem preparar arquivos?

O repositório inclui 4 registros fictícios em `data/mock_records/`:

```bash
# Testar com o agente Gemini API real
python -m src.main --input data/mock_records --output output/relatorio_auditoria.md

# Ou testar 100% offline (sem chave de API)
python -m src.main --input data/mock_records --output output/relatorio_mock.md --mock
```

Outras opções disponíveis via CLI:
- `--task "<pergunta ou ordem>"` — permite fazer perguntas livres ou tarefas específicas sobre a pasta (sem precisar gerar o relatório completo), usando o mesmo motor ReAct:
  ```bash
  python -m src.main --input data/mock_records --task "Qual fornecedor teve o maior valor total e quais erros existem no registro AUD-2026-0003?"
  ```
- `--model <nome>`, `--max-steps 15` e `--verbose` (exibe logs `DEBUG`).

### 5. Executar os testes automatizados

```bash
pytest -v
```

---

## 📸 Demonstração

### Trace ReAct no terminal (execução real com Gemini API)

![Demonstração do trace ReAct no terminal](assets/demo-terminal.png)

### Trecho do relatório gerado (`output/relatorio_auditoria.md`)

```markdown
## Indicadores da Auditoria

- **Total de registros auditados:** 4
- **Aprovados:** 3
- **Reprovados:** 1
- **Valor total declarado auditado:** R$ 4.490,50

## Quadro Consolidado

| Protocolo | Arquivo | Fornecedor | Valor Total | Status | Qtd. Divergências |
| :--- | :--- | :--- | ---: | :---: | :---: |
| `AUD-2026-0001` | `registro_001.json` | Nuvem Segura Serviços Digitais Ltda | R$ 1.450,00 | ✅ APROVADO | 0 |
| `AUD-2026-0002` | `registro_002.json` | Consultoria Alfa Dados Ltda | R$ 890,50 | ✅ APROVADO | 0 |
| `AUD-2026-0003` | `registro_003.json` | Logística Horizonte S/A | R$ 950,00 | ❌ REPROVADO | 2 |
| `AUD-2026-0004` | `registro_004.txt` | Estúdio Prisma Treinamentos Ltda | R$ 1.200,00 | ✅ APROVADO | 0 |

## Detalhamento das Inconsistências

### Protocolo `AUD-2026-0003` (`registro_003.json`)
- Campo obrigatório ausente: 'aprovador'.
- Divergência no somatório dos itens: soma dos itens (R$ 750,00) difere do valor_total declarado (R$ 950,00).
```
