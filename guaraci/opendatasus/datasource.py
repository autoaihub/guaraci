"""OpenDataSUS datasource for MVP dataset ingestion and export."""

from __future__ import annotations

import json
import re
import unicodedata
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import quote

import polars as pl
from loguru import logger

from guaraci.core.contracts import DownloadManifest
from guaraci.core.datasource import DataSource
from guaraci.opendatasus import demas_quirks
from guaraci.opendatasus.buffer import PagedRecordBuffer
from guaraci.opendatasus.client import OpenDataSUSClient, OpenDataSUSClientError
from guaraci.opendatasus.utils.swagger_catalog import (
    DemasPniEndpoint,
    load_local_get_params_catalog,
    load_local_pni_catalog,
)
from guaraci.utils.mapping import STATE_NAMES, UF_DICT


@dataclass(frozen=True)
class OpenDataSUSDatasetSpec:
    """Dataset-level metadata used for query generation."""

    package_id: str
    preferred_resource_terms: tuple[str, ...]
    date_column: str
    uf_column: str
    demas_strategy: str = "pni_yearly"
    demas_static_path: Optional[str] = None
    ckan_supported: bool = True


def _fold(text: str) -> str:
    """Maiúsculas sem acento, para casar nome de estado escrito de vários jeitos."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).upper().strip()


_UF_BY_NAME = {_fold(name): sigla for sigla, name in STATE_NAMES.items()}


@dataclass(frozen=True)
class DemasEndpointPlan:
    """Resolved DEMAS endpoint details for one download run."""

    path: str
    label: str
    uf_params: tuple[str, ...]
    query_params: Dict[str, object] = field(default_factory=dict)


_DOUBLE_ENCODED = re.compile("[ÃÂ][-¿]")


def repair_double_encoded(value: str) -> str:
    """Desfaz UTF-8 que a origem decodificou como latin-1 e recodificou.

    A API do DEMAS devolve, por exemplo, "ALTO RIO JURU\u00c3\u0081" para
    "ALTO RIO JURUÁ" (verificado com curl em 2026-09-24, saúde indígena).
    Só troca quando a volta é exata: o texto inteiro precisa voltar a bytes
    latin-1 e esses bytes precisam ser UTF-8 válido. Texto legítimo com "Ã"
    seguido de letra (NÃO, SÃO) não casa com o padrão, que exige um
    caractere de controle ou símbolo latin-1 logo depois.
    """
    if not _DOUBLE_ENCODED.search(value):
        return value
    try:
        repaired = value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value
    return repaired


def repair_double_encoded_rows(rows: List[Dict[str, object]]) -> Tuple[List[Dict[str, object]], int]:
    count = 0
    for row in rows:
        for key, value in row.items():
            if isinstance(value, str):
                fixed = repair_double_encoded(value)
                if fixed != value:
                    row[key] = fixed
                    count += 1
    return rows, count


class OpenDataSUSDataSource(DataSource):
    """OpenDataSUS datasource supporting CKAN and DEMAS vaccination APIs."""

    DEFAULT_DATASET = "doses_aplicadas_pni"
    # 1000 páginas de 1000 linhas: 1 milhão, que é por volta de onde a DEMAS
    # quebra em offset profundo (502, medido em 2026-10-15). Com 250, 13 das 17
    # APIs grandes sem caminho por arquivo vinham cortadas no padrão; com 1000
    # vêm inteiras, ao custo de coletas mais longas (cerca de 200 linhas por
    # segundo, então até uns 80 minutos por ano numa fonte grande).
    DEFAULT_MAX_PAGES = 1000
    LOCAL_SWAGGER_PATH = Path(__file__).resolve().parent / "utils" / "swagger.json"
    DATASET_SPECS: Dict[str, OpenDataSUSDatasetSpec] = {
        "doses_aplicadas_pni": OpenDataSUSDatasetSpec(
            package_id="covid-19-vacinacao",
            preferred_resource_terms=("vacinacao", "vacina", "covid"),
            date_column="data_vacina",
            uf_column="uf_estabelecimento",
        ),
        "zikavirus": OpenDataSUSDatasetSpec(
            package_id="arboviroses-zikavirus",
            preferred_resource_terms=("zikavirus", "zika", "arboviroses"),
            date_column="dt_notific",
            uf_column="sg_uf_not",
            demas_strategy="static",
            demas_static_path="/arboviroses/zikavirus",
            ckan_supported=False,
        ),
        "dengue": OpenDataSUSDatasetSpec(
            package_id="arboviroses-dengue",
            preferred_resource_terms=("dengue", "arboviroses"),
            date_column="dt_notific",
            uf_column="sg_uf_not",
            demas_strategy="static",
            demas_static_path="/arboviroses/dengue",
            ckan_supported=False,
        ),
        "chikungunya": OpenDataSUSDatasetSpec(
            package_id="arboviroses-chikungunya",
            preferred_resource_terms=("chikungunya", "arboviroses"),
            date_column="dt_notific",
            uf_column="sg_uf_not",
            demas_strategy="static",
            demas_static_path="/arboviroses/chikungunya",
            ckan_supported=False,
        ),
        "sindrome_gripal_leve": OpenDataSUSDatasetSpec(
            package_id="notificacoes-de-sindrome-gripal-leve",
            preferred_resource_terms=("gripe", "sindrome gripal", "leve"),
            date_column="dt_notific", # Padrão para vigilância
            uf_column="uf",
            demas_strategy="yearly_suffix",
            demas_static_path="/vigilancia-e-meio-ambiente/notificacoes-de-sindrome-gripal-leve",
            ckan_supported=False,
        ),
        "srag_demas": OpenDataSUSDatasetSpec(
            package_id="srag-demas",
            preferred_resource_terms=("srag", "hospitalizacao", "respiratoria"),
            date_column="dt_notific",
            uf_column="sg_uf",
            demas_strategy="block_ranges",
            demas_static_path="/vigilancia-e-meio-ambiente/srag",
            ckan_supported=False,
        ),
        "febre_amarela": OpenDataSUSDatasetSpec(
            package_id="arboviroses-febre-amarela",
            preferred_resource_terms=("febre", "amarela", "arboviroses", "humanos"),
            date_column="dt_is",
            uf_column="uf_lpi",
            demas_strategy="static",
            demas_static_path="/arboviroses/febre-amarela-humanos-primatas-nao-humanos",
            ckan_supported=False,
        ),
        "mpox": OpenDataSUSDatasetSpec(
            package_id="mpox",
            preferred_resource_terms=("mpox", "variola"),
            date_column="dt_notific",
            uf_column="sg_uf_not",
            demas_strategy="static",
            demas_static_path="/vigilancia-e-meio-ambiente/mpox",
            ckan_supported=False,
        ),
        "esavi": OpenDataSUSDatasetSpec(
            package_id="esavi",
            preferred_resource_terms=("esavi", "eventos adversos"),
            date_column="data_notificacao",
            uf_column="nome_estado",
            demas_strategy="static",
            demas_static_path="/vacinacao/esavi",
            ckan_supported=False,
        ),
    }

    def __init__(
        self,
        output_path: Optional[str] = None,
        *,
        client: Optional[OpenDataSUSClient] = None,
    ) -> None:
        super().__init__(name="opendatasus", output_path=output_path)
        self._client = client
        self._data_by_dataset: Dict[str, List[Dict[str, object]]] = {}
        self._buffers_by_dataset: Dict[str, PagedRecordBuffer] = {}
        self._latest_dataset: Optional[str] = None
        self._demas_catalog = load_local_pni_catalog(self.LOCAL_SWAGGER_PATH)
        self._demas_get_params_by_path = load_local_get_params_catalog(self.LOCAL_SWAGGER_PATH)

    def download(
        self,
        dataset: str,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        uf: Optional[str] = None,
        batch_size: int = 1000,
        output_format: Optional[str] = None,
        resource_id: Optional[str] = None,
        api_base_url: Optional[str] = None,
        max_pages: int = DEFAULT_MAX_PAGES,
        keep_raw: bool = False,
        progress_callback: Optional[Callable[[Dict[str, object]], None]] = None,
        **api_params: object,
    ) -> Dict[str, object]:
        """Download records from one configured OpenDataSUS dataset."""

        dataset_key = dataset.strip().lower()
        spec = self.DATASET_SPECS.get(dataset_key)
        demas_api_params = self._normalize_demas_api_params(api_params)

        # ------------------------------------------------------------------
        # Generic fallback: if the dataset is not in DATASET_SPECS, try to
        # resolve it as a DEMAS static-path endpoint from the Swagger catalog.
        # This enables the ~75 auto-registered sources to work without manual
        # OpenDataSUSDatasetSpec declarations.
        # ------------------------------------------------------------------
        if spec is None:
            generic_spec = self._try_build_generic_spec(dataset_key)
            if generic_spec is None:
                supported = ", ".join(sorted(self.DATASET_SPECS))
                raise ValueError(
                    f"Unsupported OpenDataSUS dataset '{dataset}'. "
                    f"No matching Swagger path found. Known specs: {supported}"
                )
            spec = generic_spec

        start_year_value, end_year_value = self._normalize_year_window(
            start_year=start_year,
            end_year=end_year,
        )
        range_start = date(start_year_value, 1, 1)
        range_end = date(end_year_value, 12, 31)
        start = self._parse_optional_iso_date(start_date, field_name="start_date")
        end = self._parse_optional_iso_date(end_date, field_name="end_date")
        if start is not None and end is not None and start > end:
            raise ValueError("Parameter 'start_date' cannot be after 'end_date'.")
        if start is not None and (start < range_start or start > range_end):
            raise ValueError(
                "Parameter 'start_date' must be within the selected start_year/end_year range."
            )
        if end is not None and (end < range_start or end > range_end):
            raise ValueError(
                "Parameter 'end_date' must be within the selected start_year/end_year range."
            )

        uf_clean = self._normalize_uf(uf) or self._uf_from_api_params(demas_api_params)
        fetch_batch_size = max(1, int(batch_size))
        max_pages_value = max(1, int(max_pages))
        requested_format = self._normalize_output_format(output_format)
        keep_raw_value = bool(keep_raw)
        effective_start = start or range_start
        effective_end = end or range_end
        client = self._resolve_client(api_base_url=api_base_url)

        if client.mode == "demas":
            return self._download_from_demas(
                spec=spec,
                dataset=dataset_key,
                start_year=start_year_value,
                end_year=end_year_value,
                effective_start=effective_start,
                effective_end=effective_end,
                start=start,
                end=end,
                uf=uf_clean,
                batch_size=fetch_batch_size,
                max_pages=max_pages_value,
                requested_format=requested_format,
                resource_id=resource_id,
                keep_raw=keep_raw_value,
                api_params=demas_api_params,
                client=client,
                progress_callback=progress_callback,
            )

        if not spec.ckan_supported:
            raise OpenDataSUSClientError(
                "This dataset is currently available only through DEMAS API mode. "
                "Use api_base_url='https://apidadosabertos.saude.gov.br'."
            )

        selected_resource_id = self._resolve_resource_id(
            client=client,
            spec=spec,
            resource_id=resource_id,
        )

        where_clauses = self._build_where_clauses(
            spec=spec,
            start=effective_start,
            end=effective_end,
            uf=uf_clean,
        )

        total_records = self._count_records(
            client=client,
            resource_id=selected_resource_id,
            where_clauses=where_clauses,
        )
        if progress_callback is not None:
            progress_callback(
                {
                    "event": "download_start",
                    "source": dataset_key,
                    "documents_total": total_records,
                }
            )

        records: List[Dict[str, object]] = []
        if total_records > 0:
            for offset in range(0, total_records, fetch_batch_size):
                chunk = self._fetch_records(
                    client=client,
                    resource_id=selected_resource_id,
                    date_column=spec.date_column,
                    where_clauses=where_clauses,
                    limit=fetch_batch_size,
                    offset=offset,
                )
                records.extend(chunk)
                if progress_callback is not None:
                    progress_callback(
                        {
                            "event": "file_progress",
                            "source": dataset_key,
                            "documents_total": total_records,
                            "document_index": min(len(records), total_records),
                            "files_completed": min(len(records), total_records),
                        }
                    )

        self._data_by_dataset[dataset_key] = records
        self._latest_dataset = dataset_key

        artifact_stem = self._build_artifact_stem(
            dataset=dataset_key,
            start=effective_start,
            end=effective_end,
            uf=uf_clean,
        )
        raw_path: Optional[Path] = None
        if keep_raw_value:
            raw_path = self._write_raw_snapshot(
                stem=artifact_stem,
                records=records,
            )
        exported_files: List[str] = []
        warnings: List[str] = []
        if requested_format:
            if records:
                try:
                    dataframe = self._records_to_dataframe(records)
                    export_path = self.export(
                        dataframe,
                        format=requested_format,
                        name=artifact_stem,
                    )
                    exported_files.append(str(export_path))
                except Exception as exc:
                    warnings.append(
                        self._build_export_failure_warning(
                            exc=exc,
                            keep_raw=keep_raw_value,
                        )
                    )
            else:
                warnings.append(
                    "No records returned by OpenDataSUS query; export file was not generated. "
                    "Consider widening the date window or removing optional refinements such as UF."
                )
        elif not keep_raw_value:
            warnings.append(
                "No data artifact generated (keep_raw=false and output_format is empty). "
                "Set output_format or enable keep_raw."
            )

        manifest_path = self._write_manifest(
            dataset=dataset_key,
            resource_id=selected_resource_id,
            start_year=start_year_value,
            end_year=end_year_value,
            start=start,
            end=end,
            effective_start=effective_start,
            effective_end=effective_end,
            uf=uf_clean,
            total_records=total_records,
            records_downloaded=len(records),
            raw_path=raw_path,
            keep_raw=keep_raw_value,
            output_format=requested_format,
            exported_files=exported_files,
            api_base_url=client.base_url,
            warnings=warnings,
        )

        if progress_callback is not None:
            progress_callback(
                {
                    "event": "download_complete",
                    "source": dataset_key,
                    "documents_total": total_records,
                    "downloaded_count": len(records),
                    "failed_count": 0,
                    "skipped_count": max(total_records - len(records), 0),
                    "output_dir": str(self.output_path),
                }
            )

        payload: Dict[str, object] = {
            "documents_found": total_records,
            "downloaded_count": len(records),
            "skipped_count": max(total_records - len(records), 0),
            "failed_count": 0,
            "manifest_path": str(manifest_path),
            "output_dir": str(self.output_path),
            "dataset": dataset_key,
            "resource_id": selected_resource_id,
            "start_year": start_year_value,
            "end_year": end_year_value,
            "start_date": start.isoformat() if start else None,
            "end_date": end.isoformat() if end else None,
            "query_start_date": effective_start.isoformat(),
            "query_end_date": effective_end.isoformat(),
            "uf": uf_clean,
            "api_base_url": client.base_url,
            "raw_file": str(raw_path) if raw_path else None,
            "keep_raw": keep_raw_value,
            "output_format": requested_format,
            "exported_files": exported_files,
        }
        export_warning = self._combine_warnings(warnings)
        if export_warning:
            payload["export_warning"] = export_warning
        return payload

    def load_dataframe(self, dataset: Optional[str] = None) -> pl.DataFrame:
        """Load downloaded OpenDataSUS records into Polars."""

        selected = (dataset or self._latest_dataset or "").strip().lower()
        if not selected:
            raise ValueError("No OpenDataSUS dataset loaded yet. Run download() first.")
        # Coletas grandes ficam no buffer com derramamento em disco, e não na
        # lista em memória; nesse caso os registros vêm das partes gravadas.
        buffer = self._buffers_by_dataset.get(selected)
        if buffer is not None and buffer.spilled:
            frame = buffer.frame()
            return frame.collect() if isinstance(frame, pl.LazyFrame) else frame

        records = self._data_by_dataset.get(selected)
        if records is None:
            raise ValueError(
                f"Dataset '{selected}' not available in memory. Run download() for this dataset first."
            )
        if not records:
            return pl.DataFrame()
        return pl.DataFrame(records)

    def export(
        self,
        df: Union[pl.DataFrame, pl.LazyFrame],
        format: str,
        name: str,
    ) -> Path:  # noqa: A003
        """Export records to CSV, Parquet or SQLite.

        Aceita um plano lazy, escrito em streaming, para que uma coleta que não
        coube em memória também não precise ser reunida na hora de gravar.
        """

        normalized = format.strip().lower()
        is_lazy = isinstance(df, pl.LazyFrame)

        if normalized == "csv":
            path = self.output_path / f"{name}.csv"
            df.sink_csv(path) if is_lazy else df.write_csv(path)
            return path

        if normalized == "parquet":
            path = self.output_path / f"{name}.parquet"
            df.sink_parquet(path) if is_lazy else df.write_parquet(path)
            return path

        if normalized == "sqlite":
            path = self.output_path / f"{name}.sqlite"
            table_name = "opendatasus_records"
            frame = df.collect() if is_lazy else df
            with sqlite3.connect(path) as connection:
                frame.to_pandas().to_sql(
                    table_name, connection, if_exists="replace", index=False
                )
            return path

        raise ValueError(
            f"Unsupported OpenDataSUS export format '{format}'. Allowed: csv, parquet, sqlite"
        )

    def _resolve_client(self, api_base_url: Optional[str]) -> OpenDataSUSClient:
        if api_base_url and api_base_url.strip():
            return OpenDataSUSClient(base_url=api_base_url)
        if self._client is not None:
            return self._client
        return OpenDataSUSClient()

    def _resolve_resource_id(
        self,
        *,
        client: OpenDataSUSClient,
        spec: OpenDataSUSDatasetSpec,
        resource_id: Optional[str],
    ) -> str:
        if resource_id and resource_id.strip():
            return resource_id.strip()

        try:
            package_payload = client.package_show(spec.package_id)
        except OpenDataSUSClientError as exc:
            raise self._annotate_client_error(
                exc,
                context=(
                    "OpenDataSUS CKAN metadata lookup failed while resolving "
                    f"package '{spec.package_id}'"
                ),
            ) from exc
        resources = package_payload.get("resources")
        if not isinstance(resources, list):
            raise OpenDataSUSClientError(
                "OpenDataSUS package metadata did not return a resources list."
            )

        preferred = [item.lower() for item in spec.preferred_resource_terms]
        fallback_id: Optional[str] = None

        for resource in resources:
            if not isinstance(resource, Mapping):
                continue
            candidate_id = str(resource.get("id") or "").strip()
            if not candidate_id:
                continue
            if fallback_id is None:
                fallback_id = candidate_id

            if not bool(resource.get("datastore_active")):
                continue

            searchable = " ".join(
                [
                    str(resource.get("name") or ""),
                    str(resource.get("description") or ""),
                    str(resource.get("url") or ""),
                ]
            ).lower()
            if any(term in searchable for term in preferred):
                return candidate_id

        if fallback_id is not None:
            return fallback_id

        raise OpenDataSUSClientError(
            f"No resource identifier could be resolved for package '{spec.package_id}'."
        )

    def _download_from_demas(
        self,
        *,
        spec: OpenDataSUSDatasetSpec,
        dataset: str,
        start_year: int,
        end_year: int,
        effective_start: date,
        effective_end: date,
        start: Optional[date],
        end: Optional[date],
        uf: Optional[str],
        batch_size: int,
        max_pages: int,
        requested_format: Optional[str],
        resource_id: Optional[str],
        keep_raw: bool,
        client: OpenDataSUSClient,
        api_params: Mapping[str, object],
        progress_callback: Optional[Callable[[Dict[str, object]], None]],
    ) -> Dict[str, object]:
        endpoints = self._resolve_demas_endpoints(
            spec=spec,
            dataset=dataset,
            start_year=start_year,
            end_year=end_year,
            api_params=api_params,
        )
        # Antes de anunciar o início da coleta: alguns endpoints só respondem
        # com um filtro específico, e o 400 da origem não identifica a fonte.
        for endpoint_spec in endpoints:
            demas_quirks.check_required_filters(
                endpoint_spec.path,
                {**api_params, **endpoint_spec.query_params},
            )

        years = list(range(start_year, end_year + 1))
        page_size = min(max(1, int(batch_size)), 1000)
        max_pages_per_year = min(max(1, int(max_pages)), 200000)
        # Teto, não total: a API não informa quantas páginas existem. Mandar o
        # teto como ``documents_total`` fazia a interface mostrar "2 / 1000"
        # numa coleta que terminava na terceira página. O total real fica
        # desconhecido (0) e o teto segue à parte, em ``pages_cap``.
        pages_cap = max(1, len(endpoints) * max_pages_per_year)

        if progress_callback is not None:
            progress_callback(
                {
                    "event": "download_start",
                    "source": dataset,
                    "documents_total": 0,
                    "pages_cap": pages_cap,
                }
            )

        # Acumulador com derramamento em disco: uma coleta anual grande não
        # cabe como lista de dicionários (ver guaraci/opendatasus/buffer.py).
        records = PagedRecordBuffer()
        pages_scanned = 0
        truncated = False
        # Páginas que falharam de novo depois das pausas, quando já havia
        # linhas coletadas nesta rodada: (endpoint, página, offset, erro).
        interrompidas: List[tuple[str, int, int, str]] = []
        uf_conferivel = True
        repaired_values = 0

        for endpoint_spec in endpoints:
            endpoint = endpoint_spec.path
            uf_param_name = self._select_uf_param(
                tuple(
                    nome
                    for nome in endpoint_spec.uf_params
                    if nome not in demas_quirks.local_only_params(endpoint)
                )
            )
            for page in range(max_pages_per_year):
                params: Dict[str, object] = dict(endpoint_spec.query_params)
                params.update(
                    demas_quirks.pagination_params(
                        endpoint, page=page, page_size=page_size
                    )
                )
                if uf and uf_param_name:
                    params[uf_param_name] = uf

                try:
                    payload = self._demas_page_with_pauses(client, endpoint, params)
                except OpenDataSUSClientError as exc:
                    # A origem quebra em offset profundo (502 ou timeout por
                    # volta de 1 milhão de linhas, medido em 2026-10-15). Com
                    # linhas já coletadas, derrubar o job jogava fora horas de
                    # coleta sem deixar arquivo; agora o endpoint para ali e o
                    # parcial sai com o aviso de onde parou. Sem nada coletado,
                    # ou com erro que não é passageiro, o job falha como antes.
                    if getattr(exc, "retryable", False) and pages_scanned > 0:
                        offset = page * page_size
                        logger.warning(
                            f"DEMAS {endpoint} stopped at page {page + 1} "
                            f"(offset {offset}) after repeated failures: {exc}"
                        )
                        interrompidas.append((endpoint, page + 1, offset, str(exc)))
                        break
                    raise self._annotate_client_error(
                        exc,
                        context=(
                            "OpenDataSUS DEMAS request failed for "
                            f"dataset '{dataset}' at endpoint '{endpoint}' page {page + 1}"
                        ),
                    ) from exc
                fetched = self._extract_demas_rows(payload)
                if not fetched:
                    break
                fetched, repaired = repair_double_encoded_rows(fetched)
                repaired_values += repaired

                # A origem aceita o filtro de UF e nem sempre o aplica, então o
                # recorte é reconferido aqui. Só quando as linhas trazem a UF:
                # do contrário o recorte apagaria tudo em vez de recortar.
                if uf is not None and not self._rows_have_uf_field(fetched):
                    uf_conferivel = False
                filtered_rows = self._filter_demas_rows(
                    rows=fetched,
                    start=start,
                    end=end,
                    uf=uf if uf_conferivel else None,
                )
                records.extend(filtered_rows)
                pages_scanned += 1

                if progress_callback is not None:
                    page_label = f"{endpoint_spec.label}_page_{page + 1}"
                    progress_callback(
                        {
                            "event": "file_completed",
                            "source": dataset,
                            "documents_total": 0,
                            "pages_cap": pages_cap,
                            "document_index": pages_scanned,
                            "files_completed": pages_scanned,
                            "file_path": page_label,
                        }
                    )

                if len(fetched) < page_size:
                    break
            else:
                truncated = True

        self._data_by_dataset[dataset] = records.records
        self._buffers_by_dataset[dataset] = records
        self._latest_dataset = dataset

        # Consulta pontual: o molde "{codigo_cnes}" vira o código pedido no
        # nome do arquivo, em vez de sair literal.
        stem_dataset = re.sub(
            r"\{(\w+)\}",
            lambda m: str(api_params.get(m.group(1), m.group(1))),
            dataset,
        )
        artifact_stem = self._build_artifact_stem(
            dataset=stem_dataset,
            start=effective_start,
            end=effective_end,
            uf=uf,
        )
        raw_path: Optional[Path] = None
        if keep_raw:
            raw_path = records.write_jsonl(
                self.output_path / "raw" / f"{artifact_stem}.jsonl"
            )

        exported_files: List[str] = []
        warnings: List[str] = []
        if requested_format:
            if records:
                try:
                    # `frame()` devolve plano lazy quando a coleta derramou
                    # para disco, e a escrita então acontece em streaming.
                    export_path = self.export(
                        records.frame(),
                        format=requested_format,
                        name=artifact_stem,
                    )
                    exported_files.append(str(export_path))
                except Exception as exc:
                    warnings.append(
                        self._build_export_failure_warning(
                            exc=exc,
                            keep_raw=keep_raw,
                        )
                    )
            else:
                warnings.append(
                    "No records returned by OpenDataSUS query; export file was not generated. "
                    "Consider widening the date window or removing optional refinements such as UF."
                )
        elif not keep_raw:
            warnings.append(
                "No data artifact generated (keep_raw=false and output_format is empty). "
                "Set output_format or enable keep_raw."
            )

        if repaired_values:
            warnings.append(
                f"{repaired_values} text value(s) arrived double-encoded from the origin "
                "(e.g. 'JURUÃ\x81' for 'JURUÁ') and were repaired."
            )

        if truncated:
            warnings.append(
                "OpenDataSUS query reached max_pages limit before exhausting remote pages. "
                f"Increase max_pages (current={max_pages_per_year}) or narrow the selected date window."
            )

        for endpoint_parado, pagina, offset, erro in interrompidas:
            warnings.append(
                f"OpenDataSUS DEMAS stopped at endpoint '{endpoint_parado}' page {pagina} "
                f"(offset {offset}) after repeated failures ({erro}). The export holds only "
                "the rows collected before that point. The origin is known to fail at deep "
                "offsets (around 1 million rows): narrow the request with the source's "
                "filters (UF, municipality, period) or use its file-based source when "
                "there is one."
            )

        if uf is not None and not uf_conferivel:
            warnings.append(
                f"UF filter '{uf}' was sent to the origin but could not be verified: "
                "the returned records carry no UF field. Some DEMAS endpoints accept "
                "the parameter and ignore it, so the result may cover other states."
            )

        endpoint_slug = ",".join([item.path.lstrip("/") for item in endpoints]) or dataset
        resolved_resource = (
            resource_id.strip()
            if resource_id and resource_id.strip()
            else f"demas:{endpoint_slug}"
        )
        manifest_path = self._write_manifest(
            dataset=dataset,
            resource_id=resolved_resource,
            start_year=start_year,
            end_year=end_year,
            start=start,
            end=end,
            effective_start=effective_start,
            effective_end=effective_end,
            uf=uf,
            total_records=len(records),
            records_downloaded=len(records),
            raw_path=raw_path,
            keep_raw=keep_raw,
            output_format=requested_format,
            exported_files=exported_files,
            api_base_url=client.base_url,
            warnings=warnings,
            extra_metadata={
                "api_mode": "demas",
                "years": years,
                "endpoints": [item.path for item in endpoints],
                "pages_scanned": pages_scanned,
                "max_pages": max_pages_per_year,
                "batch_size": page_size,
                "truncated": truncated,
                "stopped_endpoints": [
                    {"path": e, "page": pg, "offset": off}
                    for e, pg, off, _ in interrompidas
                ],
                "api_params": dict(api_params),
                "endpoint_query_params": [
                    {"path": item.path, "params": dict(item.query_params)}
                    for item in endpoints
                ],
            },
        )

        if progress_callback is not None:
            progress_callback(
                {
                    "event": "download_complete",
                    "source": dataset,
                    "documents_total": 0,
                    "downloaded_count": len(records),
                    "pages_scanned": pages_scanned,
                    "failed_count": len(interrompidas),
                    "skipped_count": 0,
                    "output_dir": str(self.output_path),
                }
            )

        payload: Dict[str, object] = {
            "documents_found": len(records),
            "downloaded_count": len(records),
            "skipped_count": 0,
            # Cada endpoint interrompido conta como falha: com linhas
            # entregues, o resultado fica em partial_success, não em sucesso.
            "failed_count": len(interrompidas),
            "manifest_path": str(manifest_path),
            "output_dir": str(self.output_path),
            "dataset": dataset,
            "resource_id": resolved_resource,
            "start_year": start_year,
            "end_year": end_year,
            "start_date": start.isoformat() if start else None,
            "end_date": end.isoformat() if end else None,
            "query_start_date": effective_start.isoformat(),
            "query_end_date": effective_end.isoformat(),
            "uf": uf,
            "api_base_url": client.base_url,
            "raw_file": str(raw_path) if raw_path else None,
            "keep_raw": keep_raw,
            "output_format": requested_format,
            "exported_files": exported_files,
            "api_params": dict(api_params),
            # Os avisos e a marca de truncamento acompanham o resultado, e não
            # só o manifesto em disco: sem isso a CLI e a API mostravam sucesso
            # limpo para uma coleta cortada no limite de páginas.
            "warnings": list(warnings),
            "truncated": truncated,
            "pages_scanned": pages_scanned,
        }
        export_warning = self._combine_warnings(warnings)
        if export_warning:
            payload["export_warning"] = export_warning
        return payload

    def _resolve_demas_endpoints(
        self,
        *,
        spec: OpenDataSUSDatasetSpec,
        dataset: str,
        start_year: int,
        end_year: int,
        api_params: Mapping[str, object],
    ) -> List[DemasEndpointPlan]:
        if spec.demas_strategy == "pni_yearly":
            by_year = {item.year: item for item in self._demas_catalog}
            selected: List[DemasEndpointPlan] = []
            for year in range(start_year, end_year + 1):
                from_catalog = by_year.get(year)
                if from_catalog is not None:
                    selected.append(
                        DemasEndpointPlan(
                            path=from_catalog.path,
                            label=f"{dataset}_year_{year}",
                            uf_params=from_catalog.uf_params,
                            query_params=self._build_endpoint_query_params(
                                from_catalog.path,
                                api_params=api_params,
                            ),
                        )
                    )
                    continue
                fallback_path = f"/vacinacao/doses-aplicadas-pni-{year}"
                selected.append(
                    DemasEndpointPlan(
                        path=fallback_path,
                        label=f"{dataset}_year_{year}",
                        uf_params=self._fallback_uf_params_for_year(year),
                        query_params=self._build_endpoint_query_params(
                            fallback_path,
                            api_params=api_params,
                        ),
                    )
                )
            return selected

        if spec.demas_strategy == "yearly_suffix":
            selected: List[DemasEndpointPlan] = []
            base_path = str(spec.demas_static_path or "").strip()
            # A origem publica um endpoint por ano, e a série não cobre todos
            # os anos. Montar o caminho às cegas fazia a coleta terminar num
            # 404 opaco quando o ano pedido não existia, em vez de dizer qual
            # é a cobertura.
            disponiveis = sorted(
                int(known.rsplit("-", 1)[-1])
                for known in self._demas_get_params_by_path
                if known.startswith(f"{base_path}-")
                and known.rsplit("-", 1)[-1].isdigit()
            )
            for year in range(start_year, end_year + 1):
                path = f"{base_path}-{year}"
                if disponiveis and year not in disponiveis:
                    continue
                params = self._demas_get_params_by_path.get(path, ())
                uf_params = tuple(
                    item for item in params if item in self._candidate_uf_param_names()
                )
                selected.append(
                    DemasEndpointPlan(
                        path=self._resolve_path_template(path, api_params=api_params),
                        label=f"{dataset}_year_{year}",
                        uf_params=uf_params,
                        query_params=self._build_endpoint_query_params(
                            path,
                            api_params=api_params,
                        ),
                    )
                )
            if not selected and disponiveis:
                raise ValueError(
                    f"Dataset '{dataset}' has no endpoint for the requested years "
                    f"({start_year}-{end_year}). Available years: "
                    f"{disponiveis[0]}-{disponiveis[-1]}."
                )
            return selected

        if spec.demas_strategy == "block_ranges":
            # Specialized for SRAG blocks: 2009-2012, 2013-2018, 2019-2026
            blocks = [
                (2009, 2012, "2009-2012"),
                (2013, 2018, "2013-2018"),
                (2019, 2026, "2019-2026"),
            ]
            selected: List[DemasEndpointPlan] = []
            base_path = str(spec.demas_static_path or "").strip()
            
            # Find which blocks overlap with [start_year, end_year]
            for b_start, b_end, b_label in blocks:
                if max(start_year, b_start) <= min(end_year, b_end):
                    path = f"{base_path}-{b_label}"
                    params = self._demas_get_params_by_path.get(path, ())
                    uf_params = tuple(
                        item for item in params if item in self._candidate_uf_param_names()
                    )
                    selected.append(
                        DemasEndpointPlan(
                            path=self._resolve_path_template(path, api_params=api_params),
                            label=f"{dataset}_block_{b_label}",
                            uf_params=uf_params,
                            query_params=self._build_endpoint_query_params(
                                path,
                                api_params=api_params,
                            ),
                        )
                    )
            return selected

        path = str(spec.demas_static_path or "").strip()
        if not path.startswith("/"):
            path = f"/{path}"
        params = self._demas_get_params_by_path.get(path, ())
        uf_params = tuple(
            item for item in params if item in self._candidate_uf_param_names()
        )
        endpoint_path = self._resolve_path_template(path, api_params=api_params)
        query_params = self._build_endpoint_query_params(path, api_params=api_params)
        if "nu_ano" in params:
            if "nu_ano" in query_params:
                return [
                    DemasEndpointPlan(
                        path=endpoint_path,
                        label=dataset,
                        uf_params=uf_params,
                        query_params=query_params,
                    )
                ]
            return [
                DemasEndpointPlan(
                    path=endpoint_path,
                    label=f"{dataset}_year_{year}",
                    uf_params=uf_params,
                    query_params={**query_params, "nu_ano": year},
                )
                for year in range(start_year, end_year + 1)
            ]

        return [
            DemasEndpointPlan(
                path=endpoint_path,
                label=dataset,
                uf_params=uf_params,
                query_params=query_params,
            )
        ]

    def _build_endpoint_query_params(
        self,
        path_template: str,
        *,
        api_params: Mapping[str, object],
    ) -> Dict[str, object]:
        swagger_params = set(self._demas_get_params_by_path.get(path_template, ()))
        path_params = set(self._extract_path_param_names(path_template))
        # A paginação é responsabilidade do laço de coleta em qualquer um dos
        # esquemas; deixar o usuário passá-la pelos parâmetros da fonte faria a
        # janela ser sobrescrita no meio da varredura.
        ignored = (
            demas_quirks.PAGINATION_PARAM_NAMES
            | path_params
            | set(demas_quirks.local_only_params(path_template))
        )
        query: Dict[str, object] = {}
        for key, value in api_params.items():
            if key in ignored:
                continue
            if swagger_params and key not in swagger_params:
                continue
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            query[key] = value
        return query

    def _resolve_path_template(
        self,
        path_template: str,
        *,
        api_params: Mapping[str, object],
    ) -> str:
        path = path_template if path_template.startswith("/") else f"/{path_template}"
        for name in self._extract_path_param_names(path):
            value = api_params.get(name)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise ValueError(
                    f"Parameter '{name}' is required for OpenDataSUS endpoint '{path_template}'."
                )
            path = path.replace("{" + name + "}", quote(str(value).strip(), safe=""))
        return path

    @staticmethod
    def _extract_path_param_names(path_template: str) -> tuple[str, ...]:
        return tuple(re.findall(r"{([^{}]+)}", path_template))

    @staticmethod
    def _normalize_demas_api_params(api_params: Mapping[str, object]) -> Dict[str, object]:
        normalized: Dict[str, object] = {}
        for key, value in api_params.items():
            if value is None:
                continue
            clean_key = str(key).strip()
            if not clean_key:
                continue
            if isinstance(value, str):
                cleaned = value.strip()
                if not cleaned:
                    continue
                if clean_key in OpenDataSUSDataSource._candidate_uf_param_names():
                    cleaned = cleaned.upper()
                if clean_key == "codigoCatmat":
                    # O portal do BPS mostra o código como "BR0267614"; a API
                    # só casa com "267614" e devolve lista vazia para o resto.
                    cleaned = re.sub(r"^BR0*", "", cleaned, flags=re.IGNORECASE) or cleaned
                normalized[clean_key] = cleaned
                continue
            normalized[clean_key] = value
        return normalized

    def _try_build_generic_spec(self, dataset_key: str) -> Optional[OpenDataSUSDatasetSpec]:
        """Try to build a generic spec by matching the dataset key to a Swagger path.

        The dataset key typically mirrors the API path with slashes replaced by
        underscores (e.g. ``"cnes/estabelecimentos"`` or
        ``"cnes_estabelecimentos"``).  We attempt multiple candidate paths and
        return a static-endpoint spec if one matches.
        """

        # Build candidate paths from the dataset key.
        # The registry uses the raw path as fixed_dataset (e.g. "cnes/estabelecimentos")
        # and the source name uses underscores (e.g. "cnes_estabelecimentos").
        candidates: list[str] = []

        # Candidate 1: treat the dataset key itself as the path (e.g. "cnes/estabelecimentos")
        raw_path = "/" + dataset_key.lstrip("/")
        candidates.append(raw_path)

        # Candidate 2: replace underscores with hyphens and slashes
        # e.g. "sisagua_vigilancia_parametros_basicos" -> try common patterns
        hyphenated = "/" + dataset_key.replace("_", "-")
        candidates.append(hyphenated)

        # Candidate 3: try splitting at the first underscore -> "sisagua/vigilancia-parametros-basicos"
        parts = dataset_key.split("_", 1)
        if len(parts) == 2:
            candidates.append(f"/{parts[0]}/{parts[1].replace('_', '-')}")

        # Candidate 4: try splitting at the second underscore for deeper nesting
        # e.g. "saude_indigena_siasi_modulo_saude_bucal_ficha3"
        # -> "/saude-indigena/siasi-modulo-saude-bucal-ficha3"
        parts2 = dataset_key.split("_", 2)
        if len(parts2) == 3:
            prefix = f"{parts2[0]}-{parts2[1]}"
            suffix = parts2[2].replace("_", "-")
            candidates.append(f"/{prefix}/{suffix}")

        known_paths = set(self._demas_get_params_by_path.keys())

        for candidate in candidates:
            if candidate in known_paths:
                return OpenDataSUSDatasetSpec(
                    package_id=f"generic-{dataset_key}",
                    preferred_resource_terms=(dataset_key,),
                    date_column="",    # no local date filtering for generic sources
                    uf_column="",      # UF is handled via API query params
                    demas_strategy="static",
                    demas_static_path=candidate,
                    ckan_supported=False,
                )

        return None

    @staticmethod
    def _fallback_uf_params_for_year(year: int) -> tuple[str, ...]:
        if year == 2020:
            return ("uf_estabelecimento", "uf_paciente")
        if year in {2021, 2023}:
            return ("uf_estabelecimento",)
        if year == 2022:
            return ("uf_paciente",)
        return ()

    # Nomes sob os quais as fontes DEMAS expõem o recorte por unidade da
    # federação. Servem tanto para mandar o filtro à origem quanto para saber
    # que o usuário pediu um recorte e conferi-lo nas linhas devolvidas.
    _UF_PARAM_NAMES: tuple[str, ...] = (
        "uf",
        "sg_uf",
        "sg_uf_not",
        "sigla_unidade_federacao",
        "sigla_uf",
        "uf_notificacao",
        "uf_residencia",
        "uf_paciente",
        "uf_estabelecimento",
        "uf_ocor",
    )

    # Pausas entre rodadas de tentativas de uma mesma página. O cliente já
    # tenta três vezes com espera de frações de segundo, o que não basta
    # quando a origem engasga em offset profundo: em 2026-09-24 a página 84 de
    # uma coleta de dengue deu três timeouts seguidos e 13 minutos de coleta
    # foram perdidos.
    _DEMAS_PAGE_PAUSES: tuple[float, ...] = (30.0, 90.0)

    def _demas_page_with_pauses(
        self,
        client: OpenDataSUSClient,
        endpoint: str,
        params: Mapping[str, object],
    ) -> Dict[str, object]:
        for pause in self._DEMAS_PAGE_PAUSES + (None,):
            try:
                return client.demas_get(endpoint, params=params)
            except OpenDataSUSClientError as exc:
                if pause is None or not getattr(exc, "retryable", False):
                    raise
                logger.warning(
                    f"DEMAS {endpoint} failed ({exc}); retrying the same page in {pause:.0f}s"
                )
                self._sleep(pause)
        raise AssertionError("unreachable")

    @staticmethod
    def _sleep(seconds: float) -> None:
        time.sleep(seconds)

    @staticmethod
    def _select_uf_param(uf_params: tuple[str, ...]) -> Optional[str]:
        """Nome sob o qual mandar o recorte de UF para este endpoint.

        A precedência entre estabelecimento e paciente vem da vacinação, em que
        os dois existem e o recorte esperado é o do estabelecimento. Os demais
        nomes entram depois: sem eles, um ``uf=SP`` numa fonte que chama o
        filtro de ``sigla_unidade_federacao`` não era enviado à origem.
        """
        if not uf_params:
            return None
        preferidos = ("uf_estabelecimento", "uf_paciente", "uf")
        for nome in preferidos + OpenDataSUSDataSource._UF_PARAM_NAMES:
            if nome in uf_params:
                return nome
        return None

    def _uf_from_api_params(self, api_params: Mapping[str, object]) -> Optional[str]:
        """Recorte de UF pedido por um parâmetro nativo da fonte.

        Nem toda fonte expõe o recorte como ``uf``: a atenção primária usa
        ``sigla_unidade_federacao``, as arboviroses usam ``sg_uf_not``. Sem
        reconhecer esses nomes, o recorte ficava só na consulta à origem, e a
        origem pode ignorá-lo: verificado em 2026-09-03,
        ``cadastro-vinculado-programa-previne-brasil`` devolve o país inteiro
        para qualquer valor de UF, com qualquer um dos nomes aceitos.
        """
        for nome in self._UF_PARAM_NAMES:
            valor = self._normalize_uf(api_params.get(nome))
            if valor is not None:
                return valor
        return None

    @staticmethod
    def _rows_have_uf_field(rows: Sequence[Mapping[str, object]]) -> bool:
        """Diz se dá para conferir a UF nas linhas que a origem devolveu.

        Sem esta guarda, um recorte de UF sobre uma resposta que não traz
        coluna de UF descartaria todas as linhas, trocando um resultado largo
        demais por um resultado vazio. Exigir uma sigla reconhecida cobre também
        o caso de a origem escrever a unidade por extenso, que não casaria com
        a sigla pedida e produziria o mesmo estrago.
        """
        siglas = set(UF_DICT.values())
        return any(
            OpenDataSUSDataSource._extract_record_uf(row) in siglas for row in rows
        )

    @staticmethod
    def _candidate_uf_param_names() -> tuple[str, ...]:
        """Nomes sob os quais um endpoint pode expor o recorte por UF."""
        return OpenDataSUSDataSource._UF_PARAM_NAMES

    @staticmethod
    def _extract_demas_rows(payload: Mapping[str, object]) -> List[Dict[str, object]]:
        for value in payload.values():
            if isinstance(value, list):
                rows: List[Dict[str, object]] = []
                for item in value:
                    if isinstance(item, Mapping):
                        rows.append({str(key): item_value for key, item_value in item.items()})
                return rows
        # Consulta pontual (/cnes/estabelecimentos/{codigo_cnes},
        # /cnes/tipounidades/{codigo}) devolve o próprio registro, sem lista
        # em volta. Antes ele era descartado e o job dizia "No records".
        if payload and not any(isinstance(value, Mapping) for value in payload.values()):
            return [{str(key): value for key, value in payload.items()}]
        return []

    def _filter_demas_rows(
        self,
        *,
        rows: List[Dict[str, object]],
        start: Optional[date],
        end: Optional[date],
        uf: Optional[str],
    ) -> List[Dict[str, object]]:
        accepted: List[Dict[str, object]] = []
        for row in rows:
            if start is not None or end is not None:
                row_date = self._extract_record_date(row)
                if row_date is None:
                    continue
                if start is not None and row_date < start:
                    continue
                if end is not None and row_date > end:
                    continue

            if uf is not None:
                row_uf = self._extract_record_uf(row)
                if row_uf != uf:
                    continue

            accepted.append(row)
        return accepted

    @staticmethod
    def _extract_record_date(row: Mapping[str, object]) -> Optional[date]:
        candidates = [
            "data_vacina",
            "vacina_dataAplicacao",
            "data_aplicacao",
            "dataAplicacao",
            "dt_notific",
            "dt_sin_pri",
            "dt_invest",
            "dt_digita",
            "dt_is",
        ]
        for key in candidates:
            raw_value = row.get(key)
            if raw_value is None:
                continue
            text = str(raw_value).strip()
            if len(text) < 10:
                continue
            candidate = text[:10]
            try:
                return datetime.strptime(candidate, "%Y-%m-%d").date()
            except ValueError:
                pass
            try:
                return datetime.strptime(candidate, "%d/%m/%Y").date()
            except ValueError:
                continue
        return None

    @staticmethod
    def _extract_record_uf(row: Mapping[str, object]) -> Optional[str]:
        uf_fields = [
            "sigla_uf_estabelecimento",
            "uf_estabelecimento",
            "estabelecimento_uf",
            "sigla_uf_paciente",
            "uf_paciente",
            "paciente_endereco_uf",
            "sg_uf_not",
            "sg_uf",
            "sg_uf_resi",
            "uf_lpi",
            # Nomes usados pelos endpoints da atenção primária, cujo filtro de
            # UF a origem aceita e ignora (ver `_UF_PARAM_NAMES`).
            "sigla_unidade_federacao",
            "sigla_uf",
            "uf_ocor",
            "uf",
            # Síndrome gripal leve e ESAVI aceitam `uf` e devolvem o país
            # inteiro (verificado em 2026-09-24); a UF só vem nestes campos, o
            # do ESAVI por extenso.
            "estado_notificacao_ibge",
            "unidade_da_federacao_onde_fica_o_hospital",
            "nome_estado_notificacao",
            "nome_estado",
        ]
        numeric_to_uf = {
            "11": "RO",
            "12": "AC",
            "13": "AM",
            "14": "RR",
            "15": "PA",
            "16": "AP",
            "17": "TO",
            "21": "MA",
            "22": "PI",
            "23": "CE",
            "24": "RN",
            "25": "PB",
            "26": "PE",
            "27": "AL",
            "28": "SE",
            "29": "BA",
            "31": "MG",
            "32": "ES",
            "33": "RJ",
            "35": "SP",
            "41": "PR",
            "42": "SC",
            "43": "RS",
            "50": "MS",
            "51": "MT",
            "52": "GO",
            "53": "DF",
        }
        for field in uf_fields:
            value = row.get(field)
            if value is None:
                continue
            cleaned = str(value).strip().upper()
            if len(cleaned) == 2 and cleaned.isalpha():
                return cleaned
            mapped = numeric_to_uf.get(cleaned) or _UF_BY_NAME.get(_fold(cleaned))
            if mapped:
                return mapped
        return None

    @staticmethod
    def _records_to_dataframe(records: List[Dict[str, object]]) -> pl.DataFrame:
        # Scan all rows to avoid schema mismatch when columns mix numeric/text values.
        return pl.from_dicts(records, infer_schema_length=None)

    def _count_records(
        self,
        *,
        client: OpenDataSUSClient,
        resource_id: str,
        where_clauses: List[str],
    ) -> int:
        where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
        sql = (
            f"SELECT COUNT(*) AS total FROM {self._quote_identifier(resource_id)} "
            f"WHERE {where_sql}"
        )
        try:
            result = client.datastore_search_sql(sql)
        except OpenDataSUSClientError as exc:
            raise self._annotate_client_error(
                exc,
                context=(
                    "OpenDataSUS CKAN count query failed for "
                    f"resource '{resource_id}'"
                ),
            ) from exc
        records = result.get("records")
        if not isinstance(records, list) or not records:
            return 0
        first = records[0]
        if not isinstance(first, Mapping):
            return 0
        raw_total = first.get("total")
        try:
            return max(0, int(raw_total))
        except (TypeError, ValueError):
            return 0

    def _fetch_records(
        self,
        *,
        client: OpenDataSUSClient,
        resource_id: str,
        date_column: str,
        where_clauses: List[str],
        limit: int,
        offset: int,
    ) -> List[Dict[str, object]]:
        where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
        sql = (
            f"SELECT * FROM {self._quote_identifier(resource_id)} "
            f"WHERE {where_sql} "
            f"ORDER BY {self._quote_identifier(date_column)} ASC "
            f"LIMIT {max(1, int(limit))} OFFSET {max(0, int(offset))}"
        )
        try:
            result = client.datastore_search_sql(sql)
        except OpenDataSUSClientError as exc:
            raise self._annotate_client_error(
                exc,
                context=(
                    "OpenDataSUS CKAN page query failed for "
                    f"resource '{resource_id}' at offset {max(0, int(offset))}"
                ),
            ) from exc
        rows = result.get("records")
        if not isinstance(rows, list):
            return []

        normalized: List[Dict[str, object]] = []
        for item in rows:
            if isinstance(item, Mapping):
                normalized.append({str(key): value for key, value in item.items()})
        return normalized

    def _build_where_clauses(
        self,
        *,
        spec: OpenDataSUSDatasetSpec,
        start: date,
        end: date,
        uf: Optional[str],
    ) -> List[str]:
        clauses = [
            f"{self._quote_identifier(spec.date_column)} >= {self._quote_literal(start.isoformat())}",
            f"{self._quote_identifier(spec.date_column)} <= {self._quote_literal(end.isoformat())}",
        ]
        if uf:
            clauses.append(
                f"UPPER({self._quote_identifier(spec.uf_column)}) = {self._quote_literal(uf)}"
            )
        return clauses

    def _build_artifact_stem(
        self,
        *,
        dataset: str,
        start: date,
        end: date,
        uf: Optional[str],
    ) -> str:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        uf_suffix = uf or "ALL"
        safe_dataset = dataset.replace("/", "_")
        return f"{safe_dataset}_{start.strftime('%Y%m%d')}_{end.strftime('%Y%m%d')}_{uf_suffix}_{timestamp}"

    def _write_raw_snapshot(self, *, stem: str, records: List[Dict[str, object]]) -> Path:
        raw_dir = self.output_path / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        file_path = raw_dir / f"{stem}.jsonl"
        with file_path.open("w", encoding="utf-8") as handler:
            for item in records:
                handler.write(json.dumps(item, ensure_ascii=False))
                handler.write("\n")
        return file_path

    def _write_manifest(
        self,
        *,
        dataset: str,
        resource_id: str,
        start_year: int,
        end_year: int,
        start: Optional[date],
        end: Optional[date],
        effective_start: date,
        effective_end: date,
        uf: Optional[str],
        total_records: int,
        records_downloaded: int,
        raw_path: Optional[Path],
        keep_raw: bool,
        output_format: Optional[str],
        exported_files: List[str],
        api_base_url: str,
        warnings: Optional[List[str]] = None,
        extra_metadata: Optional[Mapping[str, object]] = None,
    ) -> Path:
        manifest_path = self.output_path / "manifest.json"
        
        request_filters = {
            "dataset": dataset,
            "resource_id": resource_id,
            "start_year": start_year,
            "end_year": end_year,
            "start_date": start.isoformat() if start else None,
            "end_date": end.isoformat() if end else None,
            "query_start_date": effective_start.isoformat(),
            "query_end_date": effective_end.isoformat(),
            "uf": uf,
            "keep_raw": keep_raw,
            "output_format": output_format,
            "api_base_url": api_base_url,
        }
        
        if extra_metadata:
            request_filters.update(extra_metadata)
            
        materialized_paths = []
        if raw_path:
            materialized_paths.append(str(raw_path))

        manifest = DownloadManifest(
            source=dataset,
            filters=request_filters,
            documents_found=total_records,
            downloaded_files=[],  # tracked as bulk materialized paths
            materialized_paths=materialized_paths,
            exported_files=list(exported_files),
            warnings=list(warnings or []),
        )
        
        manifest_path.write_text(
            json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return manifest_path

    @staticmethod
    def _annotate_client_error(
        exc: OpenDataSUSClientError,
        *,
        context: str,
    ) -> OpenDataSUSClientError:
        return exc.with_context(context)

    @staticmethod
    def _combine_warnings(warnings: List[str]) -> Optional[str]:
        cleaned = [item.strip() for item in warnings if str(item).strip()]
        if not cleaned:
            return None
        return " ".join(cleaned)

    @staticmethod
    def _build_export_failure_warning(
        *,
        exc: Exception,
        keep_raw: bool,
    ) -> str:
        if keep_raw:
            artifact_note = "Raw snapshot and manifest were generated."
        else:
            artifact_note = (
                "Manifest was generated, but no data artifact was preserved. "
                "Re-run with keep_raw=true to retain the raw payload."
            )
        return (
            "OpenDataSUS export failed after download. "
            f"{artifact_note} Error: {exc}"
        )

    @staticmethod
    def _parse_iso_date(value: str, *, field_name: str) -> date:
        try:
            return datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(
                f"Parameter '{field_name}' must use date format YYYY-MM-DD."
            ) from exc

    def _parse_optional_iso_date(self, value: Optional[str], *, field_name: str) -> Optional[date]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        return self._parse_iso_date(cleaned, field_name=field_name)

    @staticmethod
    def _normalize_year_window(
        *,
        start_year: Optional[int],
        end_year: Optional[int],
    ) -> tuple[int, int]:
        default_year = datetime.now(timezone.utc).year - 1
        start_value = int(start_year if start_year is not None else default_year)
        end_value = int(end_year if end_year is not None else start_value)
        if start_value > end_value:
            raise ValueError("Parameter 'start_year' cannot be greater than 'end_year'.")
        if start_value < 1900:
            raise ValueError("Parameter 'start_year' must be >= 1900.")
        return start_value, end_value

    @staticmethod
    def _normalize_uf(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned:
            return None
        if len(cleaned) != 2 or not cleaned.isalpha():
            raise ValueError("Parameter 'uf' must be a two-letter UF code (e.g., SP).")
        return cleaned

    @staticmethod
    def _normalize_output_format(value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not cleaned:
            return None
        if cleaned not in {"csv", "parquet", "sqlite"}:
            raise ValueError(
                f"Unsupported output format '{value}'. Allowed: csv, parquet, sqlite"
            )
        return cleaned

    @staticmethod
    def _quote_identifier(value: str) -> str:
        escaped = value.replace('"', '""')
        return f'"{escaped}"'

    @staticmethod
    def _quote_literal(value: str) -> str:
        escaped = value.replace("'", "''")
        return f"'{escaped}'"
