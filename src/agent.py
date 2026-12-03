"""Motor do agente de auditoria com padrão ReAct (Tool Calling via Gemini API)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

from google import genai
from google.genai import types

from src.tools import AuditToolbox, BusinessRulesConfig, TOOL_DECLARATIONS

logger = logging.getLogger("ai_doc_audit_agent")


def _build_audit_prompt(
    input_dir: Path,
    output_path: Path,
    task: Optional[str] = None,
) -> str:
    """Monta as instruções do sistema e do objetivo (auditoria padrão ou tarefa customizada)."""
    if task and task.strip():
        clean_task = task.strip()
        return (
            "Você é um Agente de Análise e Auditoria Documental autônomo seguindo o padrão ReAct.\n"
            f"Pasta de documentos disponível: '{input_dir}'.\n"
            f"Caminho padrão de relatório (caso precise salvar): '{output_path}'.\n\n"
            f"SOLICITAÇÃO DO USUÁRIO:\n{clean_task}\n\n"
            "Diretrizes de execução:\n"
            "1. Primeiro, chame `listar_documentos` usando pasta='.' para descobrir os arquivos disponíveis.\n"
            "2. Use `ler_registro` para inspecionar os documentos necessários para responder com precisão.\n"
            "3. Sempre que a solicitação envolver conformidade, regras, valores ou erros, chame "
            "`validar_regras_negocio` passando o registro completo retornado por `ler_registro`.\n"
            "4. Chame `gerar_relatorio_auditoria` apenas se a solicitação pedir para gerar ou salvar "
            "um relatório em arquivo.\n"
            "5. Ao concluir as consultas, responda em português de forma clara, objetiva e fundamentada "
            "nos dados lidos."
        )

    return (
        "Você é um Agente de Auditoria Documental autônomo seguindo o padrão ReAct.\n"
        f"Sua missão é auditar TODOS os documentos disponíveis na pasta '{input_dir}' "
        f"e gerar o relatório final em '{output_path}'.\n\n"
        "Regras obrigatórias de execução:\n"
        "1. Primeiro, chame `listar_documentos` usando pasta='.' para descobrir os arquivos disponíveis.\n"
        "2. Leia TODOS os arquivos listados chamando `ler_registro` para cada nome de arquivo.\n"
        "3. Para cada registro lido, chame `validar_regras_negocio` passando o objeto completo retornado por `ler_registro`.\n"
        "   - Nunca valide mentalmente por conta própria: use sempre a ferramenta `validar_regras_negocio`.\n"
        "4. Após validar TODOS os documentos, chame `gerar_relatorio_auditoria` passando a lista completa "
        "de resultados obtidos e um `resumo_executivo` claro em português.\n"
        "5. Só após receber a confirmação de `salvo: true` em `gerar_relatorio_auditoria`, responda ao usuário "
        "com um resumo final objetivo dos achados e do caminho do relatório."
    )


def _summarize_args(arguments: dict[str, Any], max_len: int = 120) -> str:
    """Formata argumentos de tool call de forma legível para o trace no terminal."""
    if not arguments:
        return ""
    if "dados" in arguments and isinstance(arguments["dados"], dict):
        dados = arguments["dados"]
        proto = dados.get("protocolo") or "N/D"
        arq = dados.get("arquivo") or "?"
        return f"dados={{'arquivo': '{arq}', 'protocolo': '{proto}', ...}}"
    if "resultados" in arguments and isinstance(arguments["resultados"], list):
        return f"resultados=[{len(arguments['resultados'])} itens], resumo_executivo=..."

    parts = [f"{k}={repr(v)}" for k, v in arguments.items()]
    joined = ", ".join(parts)
    if len(joined) > max_len:
        return joined[: max_len - 3] + "..."
    return joined


def _summarize_observation(result: dict[str, Any], max_len: int = 160) -> str:
    """Resume a observação retornada por uma ferramenta para exibição limpa."""
    serialized = json.dumps(result, ensure_ascii=False)
    if len(serialized) > max_len:
        return serialized[: max_len - 3] + "..."
    return serialized


def run_audit_agent(
    input_dir: Path | str,
    output_path: Path | str,
    model: Optional[str] = None,
    max_steps: int = 15,
    rules: Optional[BusinessRulesConfig] = None,
    task: Optional[str] = None,
) -> dict[str, Any]:
    """Executa o loop ReAct com Function Calling nativo da Gemini Interactions API."""
    resolved_input = Path(input_dir)
    resolved_output = Path(output_path)
    toolbox = AuditToolbox(base_dir=resolved_input, output_path=resolved_output, rules=rules)

    model_name = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(http_options=types.HttpOptions(timeout=30000))

    history: list[dict[str, Any]] = [
        {
            "type": "user_input",
            "content": [
                {
                    "type": "text",
                    "text": _build_audit_prompt(resolved_input, resolved_output, task=task),
                }
            ],
        }
    ]

    trace_events: list[dict[str, Any]] = []
    tool_calls_count = 0
    report_saved = False
    is_custom_task = bool(task and task.strip())

    print(f"Iniciando Agente de Auditoria (modelo: {model_name})")
    print(f"Pasta alvo : {toolbox.base_dir}")
    print(f"Saida      : {toolbox.output_path}")
    if is_custom_task:
        print(f"Tarefa     : {task.strip()}")
    print("-" * 70)

    for step_idx in range(1, max_steps + 1):
        logger.debug("Iteracao ReAct %d/%d | historico=%d itens", step_idx, max_steps, len(history))

        interaction = client.interactions.create(
            model=model_name,
            store=False,
            input=history,
            tools=TOOL_DECLARATIONS,
        )

        steps = list(interaction.steps or [])
        for model_step in steps:
            history.append(model_step.model_dump())
            if getattr(model_step, "type", None) == "thought":
                thought_text = getattr(model_step, "content", None) or getattr(model_step, "text", None)
                if thought_text:
                    logger.debug("[THOUGHT] %s", thought_text)

        function_calls = [s for s in steps if getattr(s, "type", None) == "function_call"]

        if not function_calls:
            final_answer = (interaction.output_text or "").strip()
            print(f"\n[STEP {step_idx}] Resposta final do agente:")
            print(f"[FINAL ANSWER]\n{final_answer}")
            return {
                "mode": "gemini",
                "model": model_name,
                "steps": step_idx,
                "tool_calls_count": tool_calls_count,
                "report_saved": report_saved if is_custom_task else (report_saved or resolved_output.exists()),
                "custom_task": is_custom_task,
                "output_path": str(resolved_output),
                "final_answer": final_answer,
                "trace": trace_events,
            }

        print(f"[STEP {step_idx}]")
        for fc in function_calls:
            tool_name = fc.name
            arguments = dict(fc.arguments or {})
            tool_calls_count += 1

            args_preview = _summarize_args(arguments)
            print(f"  [TOOL CALL] {tool_name}({args_preview})")
            logger.info("TOOL_CALL name=%s args=%s", tool_name, json.dumps(arguments, ensure_ascii=False))

            result = toolbox.dispatch(tool_name, arguments)
            if tool_name == "gerar_relatorio_auditoria" and result.get("salvo"):
                report_saved = True

            obs_preview = _summarize_observation(result)
            print(f"  [OBSERVATION] {obs_preview}")
            logger.info("OBSERVATION name=%s result=%s", tool_name, json.dumps(result, ensure_ascii=False))

            trace_events.append(
                {
                    "step": step_idx,
                    "tool": tool_name,
                    "arguments": arguments,
                    "observation": result,
                }
            )

            history.append(
                {
                    "type": "function_result",
                    "name": tool_name,
                    "call_id": fc.id,
                    "result": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                }
            )

    raise RuntimeError(
        f"O agente atingiu o limite máximo de {max_steps} passos sem finalizar a auditoria."
    )


def run_mock_agent(
    input_dir: Path | str,
    output_path: Path | str,
    rules: Optional[BusinessRulesConfig] = None,
    task: Optional[str] = None,
) -> dict[str, Any]:
    """Executa o mesmo fluxo sequencial de ferramentas em modo offline determinístico (--mock)."""
    resolved_input = Path(input_dir)
    resolved_output = Path(output_path)
    toolbox = AuditToolbox(base_dir=resolved_input, output_path=resolved_output, rules=rules)

    trace_events: list[dict[str, Any]] = []
    tool_calls_count = 0
    is_custom_task = bool(task and task.strip())

    print("Iniciando Agente de Auditoria (modo: --mock offline)")
    print(f"Pasta alvo : {toolbox.base_dir}")
    print(f"Saida      : {toolbox.output_path}")
    if is_custom_task:
        print(f"Tarefa     : {task.strip()} (aviso: --mock executa o fluxo offline padrão)")
    print("-" * 70)

    def _call(step_idx: int, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal tool_calls_count
        tool_calls_count += 1
        print(f"  [TOOL CALL] {tool_name}({_summarize_args(arguments)})")
        result = toolbox.dispatch(tool_name, arguments)
        print(f"  [OBSERVATION] {_summarize_observation(result)}")
        trace_events.append(
            {
                "step": step_idx,
                "tool": tool_name,
                "arguments": arguments,
                "observation": result,
            }
        )
        return result

    print("[STEP 1]")
    listing = _call(1, "listar_documentos", {"pasta": "."})
    arquivos = listing.get("arquivos", [])

    resultados: list[dict[str, Any]] = []
    step_cursor = 2

    if arquivos:
        print(f"[STEP {step_cursor}]")
        for nome_arquivo in arquivos:
            registro = _call(step_cursor, "ler_registro", {"nome_arquivo": nome_arquivo})
            validacao = _call(step_cursor, "validar_regras_negocio", {"dados": registro})
            resultados.append(validacao)
        step_cursor += 1

    print(f"[STEP {step_cursor}]")
    report_obs = _call(
        step_cursor,
        "gerar_relatorio_auditoria",
        {
            "resultados": resultados,
            "resumo_executivo": (
                f"Auditoria offline concluída sobre {len(resultados)} registro(s): "
                f"{sum(1 for r in resultados if r.get('status') == 'APROVADO')} aprovado(s) e "
                f"{sum(1 for r in resultados if r.get('status') != 'APROVADO')} reprovado(s)."
            ),
        },
    )

    aprovados = report_obs.get("aprovados", 0)
    reprovados = report_obs.get("reprovados", 0)
    final_answer = (
        f"Auditoria concluída com sucesso em modo offline (--mock). "
        f"Total analisado: {len(resultados)} | Aprovados: {aprovados} | Reprovados: {reprovados}. "
        f"Relatório salvo em: {resolved_output}"
    )
    print(f"\n[STEP {step_cursor + 1}] Resposta final do agente:")
    print(f"[FINAL ANSWER]\n{final_answer}")

    return {
        "mode": "mock",
        "model": "offline-mock",
        "steps": step_cursor + 1,
        "tool_calls_count": tool_calls_count,
        "report_saved": bool(report_obs.get("salvo")),
        "custom_task": is_custom_task,
        "output_path": str(resolved_output),
        "final_answer": final_answer,
        "trace": trace_events,
    }
