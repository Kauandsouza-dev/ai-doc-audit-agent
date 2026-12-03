"""Interface de linha de comando (CLI) do agente de auditoria documental."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import sys

from dotenv import load_dotenv

from src.agent import run_audit_agent, run_mock_agent
from src.tools import SUPPORTED_EXTENSIONS

PLACEHOLDER_KEYS = {"", "your_gemini_api_key_here", "sua_chave_aqui"}


def _configure_logging(verbose: bool) -> None:
    """Configura logging estruturado apenas no nível apropriado."""
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def build_parser() -> argparse.ArgumentParser:
    """Constrói o parser de argumentos da CLI."""
    parser = argparse.ArgumentParser(
        prog="python -m src.main",
        description=(
            "Agente de Auditoria Documental com Tool Calling (ReAct): "
            "lê registros JSON/TXT, valida regras de negócio e gera relatório Markdown."
        ),
    )
    parser.add_argument(
        "--input",
        default="data/mock_records",
        help="Pasta contendo arquivos .json ou .txt para auditar (padrão: data/mock_records).",
    )
    parser.add_argument(
        "--output",
        default="output/relatorio_auditoria.md",
        help="Caminho do relatório Markdown gerado (padrão: output/relatorio_auditoria.md).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Modelo Gemini a utilizar (padrão: GEMINI_MODEL do .env ou gemini-3.5-flash-lite).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=15,
        help="Número máximo de iterações no loop ReAct do agente (padrão: 15).",
    )
    parser.add_argument(
        "--task",
        default=None,
        help=(
            "Instrução ou pergunta customizada para o agente responder sobre os documentos "
            "(se omitido, executa a auditoria completa padrão com relatório Markdown)."
        ),
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Executa o fluxo completo offline sem chamar a API do Gemini.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Exibe logs técnicos detalhados (nível DEBUG).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada principal da CLI."""
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)

    input_dir = Path(args.input)
    output_path = Path(args.output)

    if not input_dir.exists() or not input_dir.is_dir():
        print(
            f"[ERRO] Pasta de entrada não encontrada: '{input_dir}'. "
            "Informe um diretório válido via --input.",
            file=sys.stderr,
        )
        return 1

    supported_files = [
        f for f in input_dir.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    if not supported_files:
        exts = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        print(
            f"[ERRO] Nenhum arquivo compatível ({exts}) encontrado em '{input_dir}'.",
            file=sys.stderr,
        )
        return 1

    if not args.mock:
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if api_key in PLACEHOLDER_KEYS:
            print(
                "[ERRO] Chave GEMINI_API_KEY não configurada.\n"
                "Para rodar com IA real:\n"
                "  1. Copie .env.example para .env\n"
                "  2. Preencha GEMINI_API_KEY com sua chave do Google AI Studio\n"
                "Ou execute em modo demonstrativo offline com: python -m src.main --mock",
                file=sys.stderr,
            )
            return 1

    try:
        if args.mock:
            result = run_mock_agent(
                input_dir=input_dir,
                output_path=output_path,
                task=args.task,
            )
        else:
            result = run_audit_agent(
                input_dir=input_dir,
                output_path=output_path,
                model=args.model,
                max_steps=args.max_steps,
                task=args.task,
            )
    except PermissionError:
        print(
            f"[ERRO] Sem permissão para gravar em '{output_path}'. "
            "Feche o arquivo caso esteja aberto em outro programa e tente novamente.",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[ERRO] Falha durante a execução do agente: {exc}", file=sys.stderr)
        return 1

    if not result.get("custom_task") and not result.get("report_saved"):
        print(
            "[AVISO] O agente finalizou sem gravar o relatório Markdown esperado.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
