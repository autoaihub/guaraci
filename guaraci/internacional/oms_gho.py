"""OMS, Global Health Observatory (OData, sem chave).

API em ``https://ghoapi.azureedge.net/api``. Verificado ao vivo em 2026-12-07:
``Indicator`` lista 3.095 indicadores; ``<CodigoIndicador>`` devolve as observações com
``SpatialDim`` (país, ISO alfa-3), ``TimeDim`` (ano), ``Dim1``..``Dim3`` (sexo, faixa
etária etc.), ``Value`` (texto com intervalo, como a OMS publica), ``NumericValue``,
``Low`` e ``High``. O filtro ``$filter=SpatialDim in ('BRA','CPV') and TimeDim ge X``
é aceito pelo servidor. Os valores ficam como texto, exatamente como a API os entrega.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from guaraci.core.http import ApiClientError
from guaraci.gestao_publica.rest import RowSpool, as_list, normalize_format, pause
from guaraci.internacional.comum import (
    CODE_PATTERN,
    InternacionalBase,
    ProgressCallback,
    year_window,
)
from guaraci.internacional.paises import normalize_alpha3

__all__ = ["OmsGhoDataSource", "DEFAULT_INDICATORS"]

DEFAULT_BASE_URL = "https://ghoapi.azureedge.net/api"

#: Conjunto padrão de saúde (código GHO, rótulo), conferido na lista ``Indicator``.
DEFAULT_INDICATORS = (
    ("WHOSIS_000001", "Expectativa de vida ao nascer"),
    ("MDG_0000000001", "Mortalidade infantil"),
    ("WHOSIS_000003", "Mortalidade neonatal"),
    ("MDG_0000000007", "Mortalidade de menores de 5 anos"),
    ("MDG_0000000026", "Razão de mortalidade materna"),
    ("WHS4_100", "Cobertura da DTP3"),
    ("WHS8_110", "Cobertura da primeira dose da tríplice viral (MCV1)"),
    ("MDG_0000000020", "Incidência de tuberculose"),
    ("MALARIA_EST_INCIDENCE", "Incidência estimada de malária"),
)
DEFAULT_INDICATOR_CODES = tuple(code for code, _ in DEFAULT_INDICATORS)

#: O servidor recusa $top acima de 1000 (erro 400).
PAGE = 1000


class OmsGhoDataSource(InternacionalBase):
    DATASET = "oms_gho"
    BASE_URL = DEFAULT_BASE_URL
    LABEL = "OMS GHO"

    def download(
        self,
        *,
        indicators: Optional[Sequence[str]] = None,
        countries: Optional[Sequence[str]] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
        output_format: Optional[str] = None,
        output_dir: Optional[str] = None,
        timeout: int = InternacionalBase.DEFAULT_TIMEOUT,
        api_base_url: Optional[str] = None,
        pause_ms: int = 0,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> Dict[str, object]:
        normalize_format(output_format)
        first, last = year_window(start_year, end_year)
        codes = list(dict.fromkeys(as_list(indicators))) or list(DEFAULT_INDICATOR_CODES)
        invalid = [code for code in codes if not CODE_PATTERN.match(code)]
        if invalid:
            raise ValueError(f"Código(s) de indicador inválido(s): {', '.join(invalid)}.")
        places = normalize_alpha3(countries)
        clauses = ["SpatialDim in (" + ",".join(f"'{p}'" for p in places) + ")"]
        if first is not None:
            clauses.append(f"TimeDim ge {first}")
        if last is not None:
            clauses.append(f"TimeDim le {last}")
        flt = " and ".join(clauses)

        base_dir = self._prepare_dir(output_dir)
        client = self._make_client(timeout, api_base_url)
        if progress_callback is not None:
            progress_callback(
                {"event": "download_start", "source": self.name, "documents_total": len(codes)}
            )
        spool = RowSpool(base_dir, self.name)
        failures: List[str] = []
        empty: List[str] = []
        rows_by_indicator: Dict[str, int] = {}
        try:
            for done, code in enumerate(codes, start=1):
                count = 0
                try:
                    skip = 0
                    while True:
                        body = client.get_json(
                            code,
                            {"$filter": flt, "$orderby": "Id", "$top": PAGE, "$skip": skip},
                        )
                        values = body.get("value") if isinstance(body, dict) else None
                        values = values if isinstance(values, list) else []
                        for item in values:
                            spool.add(item)
                        count += len(values)
                        if len(values) < PAGE:
                            break
                        skip += PAGE
                except ApiClientError as exc:
                    failures.append(f"{code}: {exc.message}")
                    continue
                rows_by_indicator[code] = count
                if count == 0:
                    empty.append(code)
                if progress_callback is not None:
                    progress_callback({
                        "event": "file_progress", "source": self.name,
                        "documents_total": len(codes), "files_completed": done,
                        "file_path": code,
                    })
                pause(self._sleep, pause_ms)
        except BaseException:
            spool.discard()
            raise
        warnings = []
        if empty:
            warnings.append(
                f"Indicador(es) sem observações para o recorte (código inexistente?): {', '.join(empty)}."
            )
        return self._finish(
            spool, base_dir=base_dir, output_format=output_format, documents=len(codes),
            failures=failures, warnings=warnings, source_url=client.base_url,
            extra={"rows_by_indicator": rows_by_indicator, "countries": places},
        )
