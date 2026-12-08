"""Banco Mundial, World Development Indicators (API v2, sem chave, CC BY 4.0).

API em ``https://api.worldbank.org/v2``. Verificado ao vivo em 2026-12-07:
``country/BRA;CPV/indicator/SP.POP.TOTL?format=json&per_page=1000&date=2000:2025``
devolve ``[meta, linhas]``; ``meta.pages`` diz quantas páginas há. Erro de parâmetro
volta com status 200 e uma lista de um só elemento com ``message``, que aqui vira falha
da consulta. Cada linha traz indicador, país, ``countryiso3code``, ``date``, ``value``,
``unit``, ``obs_status`` e ``decimal``.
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

__all__ = ["BancoMundialWdiDataSource", "DEFAULT_INDICATORS"]

DEFAULT_BASE_URL = "https://api.worldbank.org/v2"

DEFAULT_INDICATORS = (
    ("SP.POP.TOTL", "População total"),
    ("SP.DYN.LE00.IN", "Expectativa de vida ao nascer"),
    ("SP.DYN.IMRT.IN", "Mortalidade infantil"),
    ("SH.DYN.MORT", "Mortalidade de menores de 5 anos"),
    ("SH.STA.MMRT", "Razão de mortalidade materna"),
    ("SH.IMM.IDPT", "Imunização contra DTP, crianças de 12 a 23 meses"),
    ("SH.TBS.INCD", "Incidência de tuberculose"),
    ("SH.XPD.CHEX.GD.ZS", "Gasto corrente em saúde, % do PIB"),
    ("NY.GDP.PCAP.CD", "PIB per capita, US$ correntes"),
)
DEFAULT_INDICATOR_CODES = tuple(code for code, _ in DEFAULT_INDICATORS)

PER_PAGE = 1000


def _flatten(row: Dict[str, object]) -> Dict[str, object]:
    indicator = row.get("indicator") or {}
    country = row.get("country") or {}
    return {
        "indicator_id": indicator.get("id") if isinstance(indicator, dict) else None,
        "indicator": indicator.get("value") if isinstance(indicator, dict) else None,
        "country_id": country.get("id") if isinstance(country, dict) else None,
        "country": country.get("value") if isinstance(country, dict) else None,
        "countryiso3code": row.get("countryiso3code"),
        "date": row.get("date"),
        "value": row.get("value"),
        "unit": row.get("unit"),
        "obs_status": row.get("obs_status"),
        "decimal": row.get("decimal"),
    }


class BancoMundialWdiDataSource(InternacionalBase):
    DATASET = "banco_mundial_wdi"
    BASE_URL = DEFAULT_BASE_URL
    LABEL = "Banco Mundial"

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
        params: Dict[str, object] = {"format": "json", "per_page": PER_PAGE}
        if first is not None or last is not None:
            params["date"] = f"{first if first is not None else 1960}:{last if last is not None else 2100}"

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
        path_countries = ";".join(places)
        try:
            for done, code in enumerate(codes, start=1):
                count = 0
                try:
                    page, pages = 1, 1
                    while page <= pages:
                        body = client.get_json(
                            f"country/{path_countries}/indicator/{code}", {**params, "page": page}
                        )
                        meta, rows = self._split(body, code)
                        pages = int(str(meta.get("pages") or 1))
                        for item in rows:
                            spool.add(_flatten(item))
                        count += len(rows)
                        page += 1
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
            warnings.append(f"Indicador(es) sem observações no recorte: {', '.join(empty)}.")
        return self._finish(
            spool, base_dir=base_dir, output_format=output_format, documents=len(codes),
            failures=failures, warnings=warnings, source_url=client.base_url,
            extra={"rows_by_indicator": rows_by_indicator, "countries": places},
        )

    @staticmethod
    def _split(body: object, code: str):
        """Separa ``[meta, linhas]``; a lista de um só elemento com ``message`` é erro da API."""
        if isinstance(body, list) and len(body) == 1 and isinstance(body[0], dict) and "message" in body[0]:
            raise ApiClientError(
                f"Banco Mundial recusou '{code}': {body[0]['message']}", category="api_error",
                retryable=False,
            )
        if isinstance(body, list) and len(body) == 2 and isinstance(body[0], dict):
            rows = body[1] if isinstance(body[1], list) else []
            return body[0], rows
        return {}, []
