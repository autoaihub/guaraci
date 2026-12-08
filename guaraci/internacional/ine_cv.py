"""INE de Cabo Verde: indicadores nacionais da API do site, em tabela longa.

API em ``https://bdmi.ine.cv/site_deploy_api/api`` (achada no JavaScript do ine.cv; sem
cadastro). Verificado ao vivo em 2026-12-07: ``Indicator/indicator`` devolve 59
indicadores, cada um com a lista de valores em ``site_t_indicador_dados`` (2.292
valores no total), a categoria em ``site_t_indicador_categoria`` e a periodicidade em
``site_t_indicador_periodicidade``.

``codigo_periodo_referencia`` não tem tabela de nomes na API; o significado foi
confirmado cruzando os valores com ``Indicator/indicator-data``, que traz o nome do
período: nos indicadores mensais, 12 a 23 são janeiro a dezembro; nos trimestrais, 8 a
11 são o 1º ao 4º trimestre; nos anuais o código só identifica o ano e a coluna
``ano_referencia`` é o que vale. Fora dessas faixas o período fica vazio e o código
publicado segue na coluna ``periodo_codigo``.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from guaraci.gestao_publica.rest import RowSpool, as_list, normalize_format
from guaraci.internacional.comum import (
    InternacionalBase,
    ProgressCallback,
    year_window,
)

__all__ = ["IneCvIndicadoresDataSource", "decode_period"]

DEFAULT_BASE_URL = "https://bdmi.ine.cv/site_deploy_api/api"

COLUMNS = (
    "indicador_codigo", "indicador", "categoria", "periodicidade", "ano", "periodo",
    "periodo_codigo", "valor", "unidade", "descricao", "data_producao", "estado_codigo",
)


def decode_period(periodicidade: str, code: object) -> str:
    """``M01``..``M12`` (mensal), ``T1``..``T4`` (trimestral) e ``A`` (anual); vazio se não decifra."""
    kind = (periodicidade or "").strip().lower()
    try:
        number = int(str(code))
    except (TypeError, ValueError):
        return ""
    if kind.startswith("anual"):
        return "A"
    if kind.startswith("mensal") and 12 <= number <= 23:
        return f"M{number - 11:02d}"
    if kind.startswith("trimestral") and 8 <= number <= 11:
        return f"T{number - 7}"
    return ""


class IneCvIndicadoresDataSource(InternacionalBase):
    """Todos os valores dos indicadores nacionais do INE Cabo Verde (ou os pedidos)."""

    DATASET = "ine_cv_indicadores"
    BASE_URL = DEFAULT_BASE_URL
    LABEL = "INE Cabo Verde"

    def download(
        self,
        *,
        indicadores: Optional[Sequence[str]] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
        output_format: Optional[str] = None,
        output_dir: Optional[str] = None,
        timeout: int = InternacionalBase.DEFAULT_TIMEOUT,
        api_base_url: Optional[str] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, object]:
        normalize_format(output_format)
        first, last = year_window(start_year, end_year)
        wanted = set(as_list(indicadores))
        base_dir = self._prepare_dir(output_dir)
        client = self._make_client(timeout, api_base_url)
        if progress_callback is not None:
            progress_callback({"event": "download_start", "source": self.name, "documents_total": 1})

        body = client.get_json("Indicator/indicator")
        items = body if isinstance(body, list) else []
        spool = RowSpool(base_dir, self.name)
        warnings: List[str] = []
        unmapped = 0
        found: Dict[str, int] = {}
        try:
            for item in items:
                code = str(item.get("codigo", ""))
                if wanted and code not in wanted:
                    continue
                periodicity = (item.get("site_t_indicador_periodicidade") or {}).get("nome") or ""
                category = (item.get("site_t_indicador_categoria") or {}).get("nome") or ""
                for value in item.get("site_t_indicador_dados") or []:
                    year = value.get("ano_referencia")
                    try:
                        year_number = int(str(year))
                    except (TypeError, ValueError):
                        year_number = None
                    if year_number is not None and (
                        (first is not None and year_number < first)
                        or (last is not None and year_number > last)
                    ):
                        continue
                    period = decode_period(periodicity, value.get("codigo_periodo_referencia"))
                    if not period:
                        unmapped += 1
                    spool.add({
                        "indicador_codigo": code,
                        "indicador": item.get("nome"),
                        "categoria": category,
                        "periodicidade": periodicity,
                        "ano": year,
                        "periodo": period,
                        "periodo_codigo": value.get("codigo_periodo_referencia"),
                        "valor": value.get("valor"),
                        "unidade": value.get("unidade_medida"),
                        "descricao": value.get("descricao"),
                        "data_producao": value.get("data_producao"),
                        "estado_codigo": value.get("codigo_estado_geral"),
                    })
                    found[code] = found.get(code, 0) + 1
        except BaseException:
            spool.discard()
            raise
        missing = sorted(wanted - set(found))
        if missing:
            warnings.append(f"Indicador(es) sem valores no recorte: {', '.join(missing)}.")
        if unmapped:
            warnings.append(f"{unmapped} valor(es) com código de período fora das faixas conhecidas.")
        if progress_callback is not None:
            progress_callback({
                "event": "file_progress", "source": self.name, "documents_total": 1,
                "files_completed": 1, "file_path": "Indicator/indicator",
            })
        return self._finish(
            spool, base_dir=base_dir, output_format=output_format, documents=1,
            failures=[], warnings=warnings, source_url=f"{client.base_url}/Indicator/indicator",
            extra={"rows_by_indicator": found},
        )
