"""ONU, base global dos Indicadores dos ODS (Divisão de Estatística, sem chave).

API em ``https://unstats.un.org/sdgapi/v1/sdg``. Verificado ao vivo em 2026-12-07:
``Series/Data?seriesCode=<série>&areaCode=<M49>`` aceita ``areaCode`` repetido e
paginação por ``pageSize`` e ``page``; o corpo traz ``totalPages`` e ``data``, com uma
linha por área, ano e combinação de dimensões. Cabo Verde é 132 no M49 e o Brasil, 76.
``timePeriodStart`` vem como ``2000.0`` e vira o inteiro na coluna ``ano``; as listas
``goal``/``target``/``indicator`` viram texto separado por vírgula e os dicionários
``attributes`` e ``dimensions`` viram colunas ``attr_*`` e ``dim_*``.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence
from urllib.parse import urlencode

from guaraci.core.http import ApiClientError
from guaraci.gestao_publica.rest import RowSpool, as_list, normalize_format, pause
from guaraci.internacional.comum import (
    CODE_PATTERN,
    InternacionalBase,
    ProgressCallback,
    year_window,
)
from guaraci.internacional.paises import to_m49

__all__ = ["OnuOdsDataSource", "DEFAULT_SERIES"]

DEFAULT_BASE_URL = "https://unstats.un.org/sdgapi/v1/sdg"

DEFAULT_SERIES = (
    ("SH_STA_MORT", "Razão de mortalidade materna"),
    ("SH_DYN_MORT", "Mortalidade de menores de 5 anos"),
    ("SH_DYN_NMRT", "Mortalidade neonatal"),
    ("SH_STA_BRTC", "Partos assistidos por profissional de saúde"),
    ("SH_TBS_INCD", "Incidência de tuberculose"),
    ("SH_HIV_INCD", "Novas infecções por HIV"),
    ("SH_ACS_DTP3", "Cobertura da DTP3"),
)
DEFAULT_SERIES_CODES = tuple(code for code, _ in DEFAULT_SERIES)

PAGE_SIZE = 500


def _text(value: object) -> str:
    if isinstance(value, list):
        return ",".join(str(item) for item in value if str(item).strip())
    return "" if value is None else str(value)


def _year(value: object) -> str:
    try:
        return str(int(float(str(value))))
    except (TypeError, ValueError):
        return ""


def _flatten(row: Dict[str, object]) -> Dict[str, object]:
    flat: Dict[str, object] = {
        "goal": _text(row.get("goal")),
        "target": _text(row.get("target")),
        "indicator": _text(row.get("indicator")),
        "series": row.get("series"),
        "seriesDescription": row.get("seriesDescription"),
        "geoAreaCode": row.get("geoAreaCode"),
        "geoAreaName": row.get("geoAreaName"),
        "ano": _year(row.get("timePeriodStart")),
        "time_detail": row.get("time_detail"),
        "timeCoverage": row.get("timeCoverage"),
        "value": row.get("value"),
        "valueType": row.get("valueType"),
        "lowerBound": row.get("lowerBound"),
        "upperBound": row.get("upperBound"),
        "basePeriod": row.get("basePeriod"),
        "source": row.get("source"),
        "footnotes": " | ".join(str(n) for n in (row.get("footnotes") or []) if str(n).strip()),
    }
    for key, value in (row.get("attributes") or {}).items():
        flat[f"attr_{key}"] = value
    for key, value in (row.get("dimensions") or {}).items():
        flat[f"dim_{key}"] = value
    return flat


class OnuOdsDataSource(InternacionalBase):
    DATASET = "onu_ods"
    BASE_URL = DEFAULT_BASE_URL
    LABEL = "ONU ODS"

    def download(
        self,
        *,
        series: Optional[Sequence[str]] = None,
        areas: Optional[Sequence[str]] = None,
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
        codes = list(dict.fromkeys(as_list(series))) or list(DEFAULT_SERIES_CODES)
        invalid = [code for code in codes if not CODE_PATTERN.match(code)]
        if invalid:
            raise ValueError(f"Código(s) de série inválido(s): {', '.join(invalid)}.")
        places = to_m49(areas)

        base_dir = self._prepare_dir(output_dir)
        client = self._make_client(timeout, api_base_url)
        if progress_callback is not None:
            progress_callback(
                {"event": "download_start", "source": self.name, "documents_total": len(codes)}
            )
        spool = RowSpool(base_dir, self.name)
        failures: List[str] = []
        empty: List[str] = []
        rows_by_series: Dict[str, int] = {}
        try:
            for done, code in enumerate(codes, start=1):
                count = 0
                try:
                    page, pages = 1, 1
                    while page <= pages:
                        query = urlencode(
                            [("seriesCode", code)] + [("areaCode", a) for a in places]
                            + [("pageSize", PAGE_SIZE), ("page", page)]
                        )
                        body = client.get_json(f"Series/Data?{query}")
                        if not isinstance(body, dict):
                            break
                        pages = int(str(body.get("totalPages") or 1))
                        for item in body.get("data") or []:
                            year = _year(item.get("timePeriodStart"))
                            if year and (
                                (first is not None and int(year) < first)
                                or (last is not None and int(year) > last)
                            ):
                                continue
                            spool.add(_flatten(item))
                            count += 1
                        page += 1
                except ApiClientError as exc:
                    failures.append(f"{code}: {exc.message}")
                    continue
                rows_by_series[code] = count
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
            warnings.append(f"Série(s) sem dados no recorte (código inexistente?): {', '.join(empty)}.")
        return self._finish(
            spool, base_dir=base_dir, output_format=output_format, documents=len(codes),
            failures=failures, warnings=warnings, source_url=client.base_url,
            extra={"rows_by_series": rows_by_series, "areas": places},
        )
