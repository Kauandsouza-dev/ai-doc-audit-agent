"""Testes unitários e de fluxo ponta a ponta para as ferramentas e agente offline."""

from __future__ import annotations

import json
from pathlib import Path

from src.agent import _build_audit_prompt, run_mock_agent
from src.main import main as cli_main
from src.tools import AuditToolbox


def test_listar_documentos_valida_e_inexistente(tmp_path: Path) -> None:
    (tmp_path / "b.txt").write_text("Protocolo: AUD-2\n", encoding="utf-8")
    (tmp_path / "a.json").write_text('{"protocolo": "AUD-1"}', encoding="utf-8")
    (tmp_path / "ignorado.csv").write_text("col1,col2\n1,2\n", encoding="utf-8")

    toolbox = AuditToolbox(base_dir=tmp_path)
    ok_res = toolbox.listar_documentos(".")
    assert ok_res["total"] == 2
    assert ok_res["arquivos"] == ["a.json", "b.txt"]

    err_res = toolbox.listar_documentos("subpasta_que_nao_existe")
    assert "erro" in err_res


def test_ler_registro_json_txt_e_path_traversal(tmp_path: Path) -> None:
    outside_file = tmp_path.parent / "segredo.json"
    outside_file.write_text('{"protocolo": "EXTERNO"}', encoding="utf-8")

    records_dir = tmp_path / "records"
    records_dir.mkdir()
    (records_dir / "reg.json").write_text(
        json.dumps(
            {
                "protocolo": "AUD-10",
                "fornecedor": "Fornecedor Teste",
                "data_emissao": "10/03/2026",
                "categoria": "TI",
                "aprovador": "Ana",
                "valor_total": 500.0,
                "itens": [{"descricao": "Licença", "valor": 500.0}],
            }
        ),
        encoding="utf-8",
    )
    (records_dir / "reg.txt").write_text(
        (
            "Protocolo: AUD-11\n"
            "Fornecedor: Escola Beta\n"
            "Data de Emissao: 11/03/2026\n"
            "Categoria: Treinamento\n"
            "Aprovador: Bruno\n"
            "Valor Total: 300.00\n"
            "Itens:\n"
            "- Modulo 1: 150.00\n"
            "- Modulo 2: 150.00\n"
        ),
        encoding="utf-8",
    )

    toolbox = AuditToolbox(base_dir=records_dir)

    json_data = toolbox.ler_registro("reg.json")
    assert json_data["arquivo"] == "reg.json"
    assert json_data["protocolo"] == "AUD-10"
    assert json_data["valor_total"] == 500.0

    txt_data = toolbox.ler_registro("reg.txt")
    assert txt_data["arquivo"] == "reg.txt"
    assert txt_data["protocolo"] == "AUD-11"
    assert txt_data["valor_total"] == 300.0
    assert len(txt_data["itens"]) == 2
    assert txt_data["itens"][0]["valor"] == 150.0

    traversal = toolbox.ler_registro("../segredo.json")
    assert "erro" in traversal
    assert "negado" in traversal["erro"].lower()


def test_validar_regras_negocio_cenarios() -> None:
    toolbox = AuditToolbox()

    valido = {
        "arquivo": "ok.json",
        "protocolo": "AUD-1",
        "fornecedor": "Fornecedor A",
        "data_emissao": "10/03/2026",
        "categoria": "Cloud",
        "aprovador": "Marina",
        "valor_total": 100.0,
        "itens": [{"descricao": "Item 1", "valor": 40.0}, {"descricao": "Item 2", "valor": 60.0}],
    }
    res_ok = toolbox.validar_regras_negocio(valido)
    assert res_ok["status"] == "APROVADO"
    assert res_ok["divergencias"] == []

    sem_aprovador = {**valido, "aprovador": "  "}
    res_missing = toolbox.validar_regras_negocio(sem_aprovador)
    assert res_missing["status"] == "REPROVADO"
    assert any("aprovador" in d for d in res_missing["divergencias"])

    data_invalida = {**valido, "data_emissao": "2026/99/99"}
    res_date = toolbox.validar_regras_negocio(data_invalida)
    assert res_date["status"] == "REPROVADO"
    assert any("Data de emissão" in d for d in res_date["divergencias"])

    valor_negativo = {**valido, "valor_total": -50.0}
    res_val = toolbox.validar_regras_negocio(valor_negativo)
    assert res_val["status"] == "REPROVADO"
    assert any("Valor total inválido" in d for d in res_val["divergencias"])

    soma_errada = {**valido, "valor_total": 150.0}
    res_sum = toolbox.validar_regras_negocio(soma_errada)
    assert res_sum["status"] == "REPROVADO"
    assert any("somatório" in d.lower() for d in res_sum["divergencias"])


def test_gerar_relatorio_auditoria(tmp_path: Path) -> None:
    report_path = tmp_path / "out" / "audit.md"
    toolbox = AuditToolbox(base_dir=tmp_path, output_path=report_path)
    resultados = [
        {
            "arquivo": "reg1.json",
            "protocolo": "AUD-1",
            "fornecedor": "Empresa Alpha",
            "valor_total": 100.0,
            "status": "APROVADO",
            "divergencias": [],
        },
        {
            "arquivo": "reg2.json",
            "protocolo": "AUD-2",
            "fornecedor": "Empresa Beta",
            "valor_total": 200.0,
            "status": "REPROVADO",
            "divergencias": ["Campo obrigatório ausente: 'aprovador'."],
        },
    ]

    info = toolbox.gerar_relatorio_auditoria(resultados, "Resumo de teste.")
    assert info["salvo"] is True
    assert info["aprovados"] == 1
    assert info["reprovados"] == 1
    assert report_path.exists()

    content = report_path.read_text(encoding="utf-8")
    assert "# Relatório de Auditoria Documental" in content
    assert "Resumo de teste." in content
    assert "| `AUD-1` | `reg1.json`" in content
    assert "❌ REPROVADO" in content
    assert "Campo obrigatório ausente: 'aprovador'." in content


def test_run_mock_agent_ponta_a_ponta(tmp_path: Path) -> None:
    project_root = Path(__file__).resolve().parent.parent
    mock_dir = project_root / "data" / "mock_records"
    output_md = tmp_path / "relatorio_mock.md"

    result = run_mock_agent(input_dir=mock_dir, output_path=output_md)
    assert result["report_saved"] is True
    assert output_md.exists()

    text = output_md.read_text(encoding="utf-8")
    assert "AUD-2026-0001" in text
    assert "AUD-2026-0002" in text
    assert "AUD-2026-0003" in text
    assert "AUD-2026-0004" in text
    assert "Total de registros auditados:** 4" in text
    assert "Aprovados:** 3" in text
    assert "Reprovados:** 1" in text
    assert "Divergência no somatório dos itens" in text


def test_cli_erros_entrada_e_mock(tmp_path: Path) -> None:
    missing_code = cli_main(["--mock", "--input", str(tmp_path / "nao_existe")])
    assert missing_code == 1

    empty_dir = tmp_path / "vazio"
    empty_dir.mkdir()
    empty_code = cli_main(["--mock", "--input", str(empty_dir)])
    assert empty_code == 1

    valid_dir = Path(__file__).resolve().parent.parent / "data" / "mock_records"
    out_file = tmp_path / "cli_out.md"
    ok_code = cli_main(["--mock", "--input", str(valid_dir), "--output", str(out_file)])
    assert ok_code == 0
    assert out_file.exists()


def test_custom_task_prompt_e_cli(tmp_path: Path) -> None:
    default_prompt = _build_audit_prompt(Path("data/mock_records"), Path("output/rel.md"))
    assert "auditar TODOS os documentos" in default_prompt
    assert "SOLICITAÇÃO DO USUÁRIO" not in default_prompt

    custom_prompt = _build_audit_prompt(
        Path("data/mock_records"),
        Path("output/rel.md"),
        task="Qual fornecedor teve o maior valor?",
    )
    assert "SOLICITAÇÃO DO USUÁRIO:" in custom_prompt
    assert "Qual fornecedor teve o maior valor?" in custom_prompt
    assert "apenas se a solicitação pedir" in custom_prompt

    valid_dir = Path(__file__).resolve().parent.parent / "data" / "mock_records"
    out_file = tmp_path / "cli_task.md"
    code = cli_main(
        [
            "--mock",
            "--input",
            str(valid_dir),
            "--output",
            str(out_file),
            "--task",
            "Liste divergências",
        ]
    )
    assert code == 0
    assert out_file.exists()
