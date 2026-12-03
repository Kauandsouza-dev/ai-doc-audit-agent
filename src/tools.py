"""Ferramentas (tools) tipadas e regras de negócio para o agente de auditoria."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Optional

from pydantic import BaseModel, Field

SUPPORTED_EXTENSIONS = {".json", ".txt"}


class ItemRegistro(BaseModel):
    """Item individual discriminado em um registro financeiro/operacional."""

    descricao: str = Field(..., description="Descrição do item ou serviço cobrado.")
    valor: float = Field(..., description="Valor numérico do item em reais.")


class AuditRecord(BaseModel):
    """Representação padronizada de um documento/registro lido para auditoria."""

    arquivo: Optional[str] = Field(default=None, description="Nome do arquivo de origem.")
    protocolo: Optional[str] = Field(default=None, description="Identificador único do protocolo.")
    fornecedor: Optional[str] = Field(default=None, description="Nome da empresa fornecedora.")
    data_emissao: Optional[str] = Field(
        default=None, description="Data de emissão no padrão DD/MM/AAAA ou AAAA-MM-DD."
    )
    categoria: Optional[str] = Field(default=None, description="Categoria operacional/contábil.")
    aprovador: Optional[str] = Field(default=None, description="Responsável pela aprovação.")
    valor_total: Optional[float] = Field(
        default=None, description="Valor total declarado no documento."
    )
    itens: list[ItemRegistro] = Field(
        default_factory=list, description="Lista de itens detalhados do documento."
    )


class BusinessRulesConfig(BaseModel):
    """Configuração das regras de negócio aplicadas durante a auditoria."""

    required_fields: tuple[str, ...] = (
        "protocolo",
        "fornecedor",
        "data_emissao",
        "categoria",
        "aprovador",
        "valor_total",
    )
    sum_tolerance: float = 0.01
    allow_zero_value: bool = False


def _parse_numeric_value(raw_value: Any) -> Optional[float]:
    """Converte número ou string monetária (BR/US) em float, retornando None se inválido."""
    if raw_value is None or isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, (int, float)):
        return float(raw_value)

    text = str(raw_value).strip()
    if not text:
        return None

    cleaned = re.sub(r"[^\d,.\-]", "", text)
    if not cleaned or cleaned in {"-", ".", ","}:
        return None

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")

    try:
        return float(cleaned)
    except ValueError:
        return None


def _normalize_key(raw_key: str) -> str:
    """Normaliza rótulos chave-valor de arquivos TXT para chaves do schema."""
    normalized = raw_key.strip().lower()
    replacements = {
        "á": "a",
        "à": "a",
        "ã": "a",
        "â": "a",
        "é": "e",
        "ê": "e",
        "í": "i",
        "ó": "o",
        "ô": "o",
        "õ": "o",
        "ú": "u",
        "ç": "c",
    }
    for src, dst in replacements.items():
        normalized = normalized.replace(src, dst)
    normalized = re.sub(r"[\s\-]+", "_", normalized)

    aliases = {
        "data": "data_emissao",
        "data_de_emissao": "data_emissao",
        "emissao": "data_emissao",
        "valor": "valor_total",
        "total": "valor_total",
        "responsavel": "aprovador",
    }
    return aliases.get(normalized, normalized)


def _parse_txt_record(raw_text: str, filename: str) -> dict[str, Any]:
    """Converte arquivo TXT chave-valor (com seção opcional 'Itens:') em dicionário estruturado."""
    record: dict[str, Any] = {
        "arquivo": filename,
        "protocolo": None,
        "fornecedor": None,
        "data_emissao": None,
        "categoria": None,
        "aprovador": None,
        "valor_total": None,
        "itens": [],
    }
    in_items_section = False

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if re.match(r"^itens\s*:?$", line, flags=re.IGNORECASE):
            in_items_section = True
            continue

        if in_items_section and line.startswith("-"):
            item_body = line.lstrip("-").strip()
            if ":" in item_body:
                desc_part, val_part = item_body.rsplit(":", 1)
            elif "|" in item_body:
                desc_part, val_part = item_body.rsplit("|", 1)
            else:
                continue
            parsed_val = _parse_numeric_value(val_part)
            record["itens"].append(
                {
                    "descricao": desc_part.strip(),
                    "valor": parsed_val if parsed_val is not None else val_part.strip(),
                }
            )
            continue

        in_items_section = False
        if ":" in line:
            key_raw, value_raw = line.split(":", 1)
            key = _normalize_key(key_raw)
            value = value_raw.strip()
            if key == "valor_total":
                parsed_total = _parse_numeric_value(value)
                record[key] = parsed_total if parsed_total is not None else (value or None)
            elif key in record:
                record[key] = value or None

    return record


def _normalize_json_record(payload: dict[str, Any], filename: str) -> dict[str, Any]:
    """Padroniza um objeto JSON lido garantindo presença do nome do arquivo e chaves coerentes."""
    normalized: dict[str, Any] = {
        "arquivo": filename,
        "protocolo": None,
        "fornecedor": None,
        "data_emissao": None,
        "categoria": None,
        "aprovador": None,
        "valor_total": None,
        "itens": [],
    }

    for key, value in payload.items():
        mapped_key = _normalize_key(str(key))
        if mapped_key == "valor_total":
            parsed = _parse_numeric_value(value)
            normalized["valor_total"] = parsed if parsed is not None else value
        elif mapped_key == "itens" and isinstance(value, list):
            parsed_items = []
            for item in value:
                if isinstance(item, dict):
                    item_val = _parse_numeric_value(item.get("valor"))
                    parsed_items.append(
                        {
                            "descricao": str(item.get("descricao", "")).strip(),
                            "valor": item_val if item_val is not None else item.get("valor"),
                        }
                    )
            normalized["itens"] = parsed_items
        elif mapped_key in normalized:
            normalized[mapped_key] = value
        else:
            normalized[key] = value

    return normalized


def _parse_valid_date(date_str: str) -> bool:
    """Valida datas nos formatos DD/MM/AAAA ou AAAA-MM-DD."""
    cleaned = date_str.strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            datetime.strptime(cleaned, fmt)
            return True
        except ValueError:
            continue
    return False


def _format_brl(value: Any) -> str:
    """Formata número em padrão monetário brasileiro para o relatório Markdown."""
    num = _parse_numeric_value(value)
    if num is None:
        return "N/D"
    formatted = f"{num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


class AuditToolbox:
    """Conjunto de ferramentas com sandbox de diretórios configurável para o agente."""

    def __init__(
        self,
        base_dir: Path | str = Path("data/mock_records"),
        output_path: Path | str = Path("output/relatorio_auditoria.md"),
        rules: Optional[BusinessRulesConfig] = None,
    ) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.output_path = Path(output_path)
        self.rules = rules or BusinessRulesConfig()

    def _resolve_target_dir(self, pasta: Optional[str]) -> Path:
        """Resolve a pasta alvo mantendo segurança dentro de base_dir quando relativa."""
        if not pasta or str(pasta).strip() in {".", "./", self.base_dir.name}:
            return self.base_dir
        candidate = Path(pasta)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            # Permite passar 'data/mock_records' ou '.' sem quebrar a resolução
            direct_resolved = candidate.resolve()
            if direct_resolved == self.base_dir or direct_resolved.is_relative_to(self.base_dir):
                resolved = direct_resolved
            else:
                resolved = (self.base_dir / candidate).resolve()
        return resolved

    def listar_documentos(self, pasta: str = ".") -> dict[str, Any]:
        """Lista os arquivos .json e .txt disponíveis para auditoria na pasta informada."""
        target_dir = self._resolve_target_dir(pasta)
        if not target_dir.is_relative_to(self.base_dir):
            return {"erro": "Acesso negado: diretório solicitado fora da área permitida."}
        if not target_dir.exists() or not target_dir.is_dir():
            return {"erro": f"Pasta não encontrada: '{pasta}'."}

        arquivos = sorted(
            f.name
            for f in target_dir.iterdir()
            if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS
        )
        return {
            "pasta": str(target_dir),
            "total": len(arquivos),
            "arquivos": arquivos,
        }

    def ler_registro(self, nome_arquivo: str) -> dict[str, Any]:
        """Lê e padroniza um documento (.json ou .txt) evitando acesso fora de base_dir."""
        if not nome_arquivo or not str(nome_arquivo).strip():
            return {"erro": "Nome de arquivo vazio."}

        raw_path = Path(nome_arquivo)
        if raw_path.is_absolute():
            candidate = raw_path.resolve()
        else:
            # Se o modelo enviar 'data/mock_records/arquivo.json' que resolve exatamente dentro de base_dir
            rel_cwd = raw_path.resolve()
            if rel_cwd.exists() and rel_cwd.is_relative_to(self.base_dir):
                candidate = rel_cwd
            else:
                candidate = (self.base_dir / raw_path).resolve()

        if not candidate.is_relative_to(self.base_dir):
            return {"erro": f"Acesso negado: caminho fora da pasta permitida ('{nome_arquivo}')."}

        if not candidate.exists() or not candidate.is_file():
            return {"erro": f"Arquivo não encontrado: '{nome_arquivo}'."}

        if candidate.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return {
                "erro": (
                    f"Formato não suportado para '{candidate.name}'. "
                    f"Use apenas {', '.join(sorted(SUPPORTED_EXTENSIONS))}."
                )
            }

        raw_text = candidate.read_text(encoding="utf-8")
        if candidate.suffix.lower() == ".json":
            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                return {"erro": f"JSON inválido em '{candidate.name}': {exc}"}
            if not isinstance(payload, dict):
                return {"erro": f"Conteúdo JSON de '{candidate.name}' deve ser um objeto."}
            return _normalize_json_record(payload, candidate.name)

        return _parse_txt_record(raw_text, candidate.name)

    def validar_regras_negocio(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Valida campos obrigatórios, formato de data, valor positivo e soma dos itens."""
        if not isinstance(dados, dict):
            return {
                "arquivo": None,
                "protocolo": None,
                "fornecedor": None,
                "valor_total": None,
                "soma_itens": None,
                "status": "REPROVADO",
                "divergencias": ["Estrutura de dados inválida para validação."],
            }

        divergencias: list[str] = []

        for field_name in self.rules.required_fields:
            value = dados.get(field_name)
            if value is None or (isinstance(value, str) and not value.strip()):
                divergencias.append(f"Campo obrigatório ausente: '{field_name}'.")

        data_emissao = dados.get("data_emissao")
        if isinstance(data_emissao, str) and data_emissao.strip():
            if not _parse_valid_date(data_emissao):
                divergencias.append(
                    f"Data de emissão fora do padrão (DD/MM/AAAA ou AAAA-MM-DD): '{data_emissao}'."
                )

        raw_total = dados.get("valor_total")
        valor_total = _parse_numeric_value(raw_total)
        if raw_total is not None and str(raw_total).strip() != "":
            if valor_total is None:
                divergencias.append(f"Valor total não numérico: '{raw_total}'.")
            elif valor_total < 0 or (valor_total == 0 and not self.rules.allow_zero_value):
                divergencias.append(
                    f"Valor total inválido ({valor_total:.2f}): deve ser maior que zero."
                )

        itens = dados.get("itens") or []
        soma_itens: Optional[float] = None
        if isinstance(itens, list) and len(itens) > 0:
            total_acc = 0.0
            valid_items = True
            for idx, item in enumerate(itens, start=1):
                if not isinstance(item, dict):
                    divergencias.append(f"Item #{idx} possui estrutura inválida.")
                    valid_items = False
                    continue
                item_val = _parse_numeric_value(item.get("valor"))
                if item_val is None or item_val <= 0:
                    desc = item.get("descricao") or f"#{idx}"
                    divergencias.append(
                        f"Item '{desc}' possui valor inválido ({item.get('valor')})."
                    )
                    valid_items = False
                else:
                    total_acc += item_val

            if valid_items:
                soma_itens = round(total_acc, 2)
                if valor_total is not None and abs(soma_itens - valor_total) > self.rules.sum_tolerance:
                    divergencias.append(
                        f"Divergência no somatório dos itens: soma dos itens ({_format_brl(soma_itens)}) "
                        f"difere do valor_total declarado ({_format_brl(valor_total)})."
                    )

        status = "APROVADO" if not divergencias else "REPROVADO"
        return {
            "arquivo": dados.get("arquivo"),
            "protocolo": dados.get("protocolo") or "N/D",
            "fornecedor": dados.get("fornecedor") or "N/D",
            "valor_total": valor_total,
            "soma_itens": soma_itens,
            "status": status,
            "divergencias": divergencias,
        }

    def gerar_relatorio_auditoria(
        self,
        resultados: list[dict[str, Any]],
        resumo_executivo: str = "",
    ) -> dict[str, Any]:
        """Gera e salva o relatório consolidado de auditoria em Markdown."""
        normalized_results = list(resultados or [])
        total = len(normalized_results)
        aprovados = sum(
            1 for r in normalized_results if str(r.get("status", "")).upper() == "APROVADO"
        )
        reprovados = total - aprovados
        valor_auditado = sum(
            _parse_numeric_value(r.get("valor_total")) or 0.0 for r in normalized_results
        )
        timestamp_utc = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M:%S UTC")

        resumo_texto = (resumo_executivo or "").strip()
        if not resumo_texto:
            resumo_texto = (
                f"Foram auditados **{total}** documentos, totalizando **{_format_brl(valor_auditado)}**. "
                f"**{aprovados}** registro(s) atendem integralmente às regras de negócio e "
                f"**{reprovados}** registro(s) apresentaram divergências."
            )

        lines: list[str] = [
            "# Relatório de Auditoria Documental",
            "",
            f"- **Gerado em:** {timestamp_utc}",
            f"- **Diretório analisado:** `{self.base_dir}`",
            "",
            "## Resumo Executivo",
            "",
            resumo_texto,
            "",
            "## Indicadores da Auditoria",
            "",
            f"- **Total de registros auditados:** {total}",
            f"- **Aprovados:** {aprovados}",
            f"- **Reprovados:** {reprovados}",
            f"- **Valor total declarado auditado:** {_format_brl(valor_auditado)}",
            "",
            "## Quadro Consolidado",
            "",
            "| Protocolo | Arquivo | Fornecedor | Valor Total | Status | Qtd. Divergências |",
            "| :--- | :--- | :--- | ---: | :---: | :---: |",
        ]

        for item in normalized_results:
            protocolo = str(item.get("protocolo") or "N/D")
            arquivo = str(item.get("arquivo") or "-")
            fornecedor = str(item.get("fornecedor") or "N/D")
            valor_fmt = _format_brl(item.get("valor_total"))
            status = str(item.get("status") or "REPROVADO").upper()
            divs = item.get("divergencias") or []
            status_badge = "✅ APROVADO" if status == "APROVADO" else "❌ REPROVADO"
            lines.append(
                f"| `{protocolo}` | `{arquivo}` | {fornecedor} | {valor_fmt} | {status_badge} | {len(divs)} |"
            )

        reprovados_lista = [
            r for r in normalized_results if str(r.get("status", "")).upper() != "APROVADO"
        ]
        lines.extend(["", "## Detalhamento das Inconsistências", ""])
        if not reprovados_lista:
            lines.append("Nenhuma inconsistência encontrada nos documentos auditados.")
        else:
            for item in reprovados_lista:
                protocolo = str(item.get("protocolo") or "N/D")
                arquivo = str(item.get("arquivo") or "arquivo desconhecido")
                lines.append(f"### Protocolo `{protocolo}` (`{arquivo}`)")
                divs = item.get("divergencias") or ["Status marcado como REPROVADO."]
                for div in divs:
                    lines.append(f"- {div}")
                lines.append("")

        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

        return {
            "salvo": True,
            "caminho": str(self.output_path),
            "total_registros": total,
            "aprovados": aprovados,
            "reprovados": reprovados,
        }

    def dispatch(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Despacha uma chamada de ferramenta do agente para o método correspondente."""
        handlers = {
            "listar_documentos": self.listar_documentos,
            "ler_registro": self.ler_registro,
            "validar_regras_negocio": self.validar_regras_negocio,
            "gerar_relatorio_auditoria": self.gerar_relatorio_auditoria,
        }
        handler = handlers.get(tool_name)
        if handler is None:
            return {"erro": f"Ferramenta desconhecida: '{tool_name}'."}
        try:
            return handler(**arguments)
        except TypeError as exc:
            return {"erro": f"Argumentos inválidos para '{tool_name}': {exc}"}
        except PermissionError:
            raise
        except Exception as exc:  # noqa: BLE001
            return {"erro": f"Falha ao executar '{tool_name}': {exc}"}


def listar_documentos(pasta: str = "data/mock_records") -> dict[str, Any]:
    """Atalho funcional para listar arquivos .json e .txt de uma pasta."""
    return AuditToolbox(base_dir=Path(pasta)).listar_documentos(".")


def ler_registro(nome_arquivo: str, base_dir: Path | str = "data/mock_records") -> dict[str, Any]:
    """Atalho funcional para leitura segura de um registro em base_dir."""
    return AuditToolbox(base_dir=Path(base_dir)).ler_registro(nome_arquivo)


def validar_regras_negocio(
    dados: dict[str, Any],
    rules: Optional[BusinessRulesConfig] = None,
) -> dict[str, Any]:
    """Atalho funcional para validação das regras de negócio de um registro."""
    return AuditToolbox(rules=rules).validar_regras_negocio(dados)


def gerar_relatorio_auditoria(
    resultados: list[dict[str, Any]],
    output_path: Path | str = "output/relatorio_auditoria.md",
    resumo_executivo: str = "",
) -> dict[str, Any]:
    """Atalho funcional para salvar o relatório de auditoria em Markdown."""
    return AuditToolbox(output_path=Path(output_path)).gerar_relatorio_auditoria(
        resultados=resultados,
        resumo_executivo=resumo_executivo,
    )


TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "name": "listar_documentos",
        "description": (
            "Lista todos os documentos (.json e .txt) disponíveis para auditoria na pasta informada."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "pasta": {
                    "type": "string",
                    "description": "Caminho da pasta de registros ou '.' para a pasta padrão configurada.",
                }
            },
            "required": ["pasta"],
        },
    },
    {
        "type": "function",
        "name": "ler_registro",
        "description": (
            "Lê o conteúdo estruturado de um documento (.json ou .txt) pelo nome do arquivo."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "nome_arquivo": {
                    "type": "string",
                    "description": "Nome exato do arquivo retornado por listar_documentos (ex.: registro_001.json).",
                }
            },
            "required": ["nome_arquivo"],
        },
    },
    {
        "type": "function",
        "name": "validar_regras_negocio",
        "description": (
            "Valida um registro contra as regras de negócio: campos obrigatórios, "
            "formato de data, valor positivo e soma dos itens igual ao valor_total."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "dados": {
                    "type": "object",
                    "description": "Dicionário completo do registro retornado por ler_registro.",
                    "properties": {
                        "arquivo": {"type": "string"},
                        "protocolo": {"type": "string"},
                        "fornecedor": {"type": "string"},
                        "data_emissao": {"type": "string"},
                        "categoria": {"type": "string"},
                        "aprovador": {"type": "string"},
                        "valor_total": {"type": "number"},
                        "itens": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "descricao": {"type": "string"},
                                    "valor": {"type": "number"},
                                },
                            },
                        },
                    },
                }
            },
            "required": ["dados"],
        },
    },
    {
        "type": "function",
        "name": "gerar_relatorio_auditoria",
        "description": (
            "Gera e salva o relatório consolidado de auditoria em Markdown com todos os resultados validados."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "resultados": {
                    "type": "array",
                    "description": "Lista com todos os resultados retornados por validar_regras_negocio.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "arquivo": {"type": "string"},
                            "protocolo": {"type": "string"},
                            "fornecedor": {"type": "string"},
                            "valor_total": {"type": "number"},
                            "soma_itens": {"type": "number"},
                            "status": {"type": "string"},
                            "divergencias": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["protocolo", "status", "divergencias"],
                    },
                },
                "resumo_executivo": {
                    "type": "string",
                    "description": "Parecer executivo em português resumindo os achados da auditoria.",
                },
            },
            "required": ["resultados"],
        },
    },
]
