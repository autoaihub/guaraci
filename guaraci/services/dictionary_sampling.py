"""
Per-source samplers used to fill in the Guaraci data dictionary.

Each sampler takes a live DownloadService (or a gov.br DataSource class) and a
source key, makes the smallest safe real request it can, and returns a plain
dict shaped like a guaraci/data/field_dictionary.json entry:

    {"status": "ok", "rows_sampled": int, "fields": [str, ...]}
    {"status": "empty" | "error" | "needs_credential", "note": str}

Every sampler swallows its own exceptions — a single bad source must never
abort a batch run.
"""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Literal

import polars as pl

# The 22 sources already covered by the original hand-picked DOWNLOAD_SAMPLES /
# DISCOVER_ONLY lists in scripts/sample_sources.py. Left untouched by this pass
# — they already carry real field names (or a deliberate discover-only status).
FTP_LEGACY_SOURCES = frozenset(
    {
        "sih", "sim", "sinan", "sinasc", "pni", "painel_oncologia", "dengue",
        "srag_demas", "doses_aplicadas_pni", "zikavirus", "chikungunya",
        "nasa_power", "nasa_firms", "nasa_gpm",
        "sia", "cnes", "ciha", "cih", "siscan", "sisprenatal", "resp", "pce",
        # CETESB não é FTP nem legado: entra neste conjunto porque ele é, na
        # prática, "fontes preenchidas à mão, fora do escopo do amostrador"
        # (o mesmo motivo das nasa_* acima). O amostrador genérico monta uma
        # janela DEMAS com start_year/end_year, parâmetros que as fontes CETESB
        # não aceitam, então a varredura só produziria um erro falso.
        "cetesb_qualar", "cetesb_estacoes", "cetesb_qualar_horario",
        # Leva de outubro/2026: mesmo motivo. Transportes próprios (CKAN do
        # MMA, arquivos HTTP, SICONFI, microdados IBGE, WFS do INPE) ou, no
        # SIAPS, competências com milhões de linhas que a amostra DEMAS
        # genérica não recorta. Entradas preenchidas à mão no dicionário.
        "mma_monitorar",
        "atencao_primaria_siaps_atendimento_individual",
        "atencao_primaria_siaps_cadastro_individual",
        "vigitel", "ibama_agrotoxicos_comercializacao", "farmacia_popular_indicadores",
        "fns_repasses_fundo_a_fundo", "siconfi_dca_despesa_funcao",
        "ibge_pns", "ibge_pense", "ibge_pof",
        "inpe_deter_amazonia", "inpe_deter_cerrado", "inpe_prodes",
        # Leva 2: SIDRA do Censo, microdados, TabNet, arquivos e APIs próprias.
        "ibge_censo_cor_raca_idade_sexo", "ibge_censo_alfabetizacao", "ibge_censo_indigena",
        "ibge_censo_quilombola", "ibge_censo_adensamento", "ibge_censo_paredes",
        "ibge_censo_deficiencia", "ibge_pnadc_visita1", "inep_censo_escolar",
        "ibge_pnadc_visita5", "ibge_pnadc_trimestre1", "ibge_pnadc_trimestre2",
        "ibge_pnadc_trimestre3", "ibge_pnadc_trimestre4",
        "mgdi_samu", "mgdi_upa", "mgdi_raps", "mgdi_emulti", "mgdi_academia_saude",
        "mgdi_saude_bucal", "mgdi_telessaude",
        "prf_acidentes_ocorrencias", "prf_acidentes_pessoas", "inca_rhc",
        "sim_obitos_fetais", "pni_doses_aplicadas_arquivos", "sisvan_estado_nutricional_arquivos",
        "siconfi_rreo_saude", "siops_indicadores_municipios", "siops_indicadores_estados",
        # Leva 5: SIDRA, microdados, arquivos, FTP em CSV e o Solr do MI Social.
        "esus_notifica_chagas_cronica", "ibge_censo2022_amostra", "ibge_censo_autismo",
        "ibge_censo_dificuldade_funcional", "ibge_censo_obitos", "ibge_obitos_fetais_rc",
        "ibge_obitos_residencia_rc", "ibge_pnad_covid19", "ibge_pnad_saude",
        "inpe_area_queimada_biomas", "inpe_sisam", "pni_cobertura_vacinal_residencia",
        "mgdi_cancer_colo_mama", "mgdi_cirurgias_especialistas", "mgdi_equidade",
        "mgdi_residencias_saude", "mgdi_rnds", "mgdi_saude_bucal_fluoretacao",
        "mds_misocial", "siscan_csv",
        # Leva 6 (onda 1): SIDRA, arquivos, WFS, FTP do MTE, APIs públicas e fontes estaduais.
        "ibge_pam_lavouras", "ibge_ppm_rebanhos", "ibge_ppm_aquicultura",
        "ibge_ppm_producao_animal", "ibge_pevs_extracao_vegetal", "ibge_pevs_silvicultura",
        "ibge_censo_agro_2017_agrotoxicos", "ibge_censo_agro_2017_estabelecimentos",
        "ibge_censo_agro_2017_produtor", "ibge_censo_rendimento",
        "ibge_censo_frequencia_escolar", "ibge_censo_fecundidade", "sim_obitos_exterior",
        "anvisa_hemoprod", "anvisa_nucleos_seguranca_paciente",
        "anvisa_produtos_saude_registrados", "anvisa_produtos_saude_modelos",
        "anvisa_produtos_irregulares", "sgb_risco_geologico", "sgb_suscetibilidade",
        "funai_terras_indigenas", "funai_aldeias", "mte_novo_caged_movimentacoes",
        "mte_novo_caged_fora_prazo", "mte_novo_caged_exclusoes", "mte_rais_vinculos",
        "mte_rais_estabelecimentos", "ibama_rapp_emissoes_atmosfericas",
        "ibama_rapp_efluentes_liquidos", "ibama_autos_infracao", "ibama_termos_embargo",
        "mdhc_disque100", "senappen_sisdepen", "isp_rj_delegacias_mensal",
        "isp_rj_municipios_mensal", "detran_sp_infosiga_sinistros",
        "detran_sp_infosiga_pessoas", "detran_sp_infosiga_veiculos",
        "transferegov_transferencias_especiais", "transferegov_fundo_a_fundo",
        "obrasgov_projetos_investimento", "ipeadata_series", "ipeadata_metadados",
        "cvesp_sifilis_congenita", "cvesp_sifilis_gestante", "cvesp_sifilis_adquirida",
        "cvesp_hiv_gestante", "cvesp_aids_adulto", "cvesp_hiv", "rio_iqar_diario",
        # Leva 6 (onda 2): CGU, Compras.gov.br, PNCP, IBGE por arquivo, IDEB, MapBiomas,
        # Ligue 180 e SSP-SP.
        "cgu_bpc", "cgu_despesas_execucao", "cgu_emendas_parlamentares",
        "cgu_novo_bolsa_familia", "cgu_transferencias", "compras_gov_catmat_saude",
        "ibge_censo2022_setores", "ibge_censo2022_renda_responsavel", "ibge_munic",
        "ibge_projecoes_populacao_2024", "inep_ideb_municipios",
        "mapbiomas_cobertura_municipios", "mapbiomas_vegetacao_secundaria_municipios",
        "mdhc_ligue180", "pncp_contratacoes", "ssp_sp_dados_criminais",
        # Leva 6 (onda 2, registro em novembro/2026): CKAN federal e estadual, CNPJ e SICOR.
        "mma_unidades_conservacao", "mma_especies_ameacadas", "inss_cat",
        "inss_beneficios_concedidos", "inss_beneficios_mantidos", "inss_beneficios_cessados",
        "inss_beneficios_indeferidos", "senatran_renaest", "bndes_operacoes_financiamento",
        "bndes_desembolsos_mensais", "mapa_agrofit", "mapa_sif", "mapa_sipeagro",
        "receita_cnpj_estabelecimentos", "receita_cnpj_empresas", "receita_cnpj_socios",
        "receita_cnpj_simples", "receita_cnpj_tabelas", "recife_dengue", "recife_chikungunya",
        "recife_zika", "poa_gercon_consultas", "fhemig_indicadores_hospitalares",
        "mg_hanseniase", "mg_aids_hiv", "mg_tuberculose", "mg_acidentes_transporte",
        "bcb_sicor_custeio_municipio", "bcb_sicor_investimento_municipio",
        "bcb_sicor_comercializacao_uf",
        # Leva 7 (registro em novembro/2026): transportes próprios (TabNet, arquivos, CKAN, SIDRA, API do IBGE),
        # preenchidos à mão no dicionário.
        "ibge_localidades_municipios", "ibge_localidades_distritos", "sigtap_tabela_unificada",
        "cid10_datasus", "cnae_subclasses", "cnae_classes", "tse_municipios_ibge",
        "siab_situacao_saude", "siab_producao_marcadores", "siab_cadastro_familiar",
        "siab_saneamento", "hiperdia_cadastro", "ibge_ipca_serie", "ibge_inpc_serie",
        "ibge_ipca15_serie", "ibge_ipca_grupos", "ibge_inpc_grupos", "ibge_ipca15_grupos",
        "ibge_munic_edicoes", "ibge_estadic", "ibge_munic_saneamento", "ibge_censo2010_amostra",
        "ibge_censo2000_amostra", "mte_rais_vinculos_historico",
        "mte_rais_estabelecimentos_historico", "mte_caged_antigo", "mte_caged_antigo_ajustes",
        "inep_taxas_rendimento", "inep_distorcao_idade_serie", "inep_adequacao_formacao_docente",
        "inep_inse", "inep_esforco_docente", "inep_regularidade_docente",
        "inep_complexidade_gestao", "inep_alunos_por_turma", "inep_horas_aula",
        "inep_docentes_curso_superior", "inep_censo_escolar_matricula",
        "inep_censo_escolar_docente", "inep_censo_escolar_turma", "inep_censo_escolar_gestor",
        "inep_censo_escolar_curso_tecnico", "inep_ideb_escolas", "inep_ideb_brasil_ufs",
        "siconfi_dca_anexos", "siconfi_rreo_anexos", "seade_obitos_sp_serie",
        "seade_obitos_sp_ano_corrente", "seade_nascidos_vivos_sp_serie",
        "seade_nascidos_vivos_sp_ano_corrente", "seade_mortalidade_geral_sp",
        "seade_mortalidade_infantil_sp", "seade_esperanca_vida_sp", "seade_fecundidade_sp",
        "seade_saude_painel_sp", "seade_ipvs_2022", "seade_ipvs_2010", "ses_go_mapa_leitos",
        "ses_go_dengue", "ses_go_zika_chikungunya", "ses_go_arboviroses_internacao",
        "ses_go_srag", "ses_go_sindrome_gripal", "ses_go_mortalidade", "ses_go_hiv_aids",
        "ses_go_sifilis", "ses_go_hepatites", "ses_go_tuberculose", "ses_go_hanseniase",
        "ses_go_regulacao_indicadores", "ses_go_oncologia", "iarc_ci5_xii",
        "iarc_monografias_classificacoes", "sb_brasil_1986", "sb_brasil_1996", "sb_brasil_2003",
        "pnds_2006", "covitel_2022", "covitel_2023", "cetic_tic_saude_estabelecimentos",
        "cetic_tic_domicilios",
        # Leva 8 (registro em dezembro/2026): transportes próprios, preenchidos à mão no dicionário. As
        # fontes por ponto ou estação também ficam aqui, porque o amostrador genérico não as recorta.
        "ine_cv_indicadores", "oms_gho", "banco_mundial_wdi",
        "onu_ods", "era5_ponto", "chirps_v3_diario", "chirps_v3_mensal", "openaq_arquivo",
    }
)

# Sources whose sole non-defaulted required parameter must be "seeded" from
# another source's sample (e.g. a CNES code). Deliberately out of scope for
# the automated pass: low reference value (unit lookups by ID, not bulk
# datasets) and they'd add a fragile inter-source dependency to the batch run.
SEEDED_SOURCES = frozenset(
    {
        "cnes_tipounidades_{codigo_tipo_unidade}",
        "cnes_estabelecimentos_{codigo_cnes}",
    }
)

GOVBR_SOURCES = frozenset({"snis", "sinisa"})

# The "opendatasus files" family (guaraci/opendatasus/portal_files.py):
# bulk S3-hosted files (SRAG + all 14 SISAGUA packages), a different
# transport from the record-oriented DEMAS/CKAN API (mode="opendatasus
# files" vs "opendatasus api"). classify_source() cannot see the
# DownloadService descriptor's `mode`, so this list is hand-maintained,
# mirroring FTP_LEGACY_SOURCES/GOVBR_SOURCES above. Keep in sync with
# guaraci/services/sources/opendatasus_files.py.
OPENDATASUS_FILES_SOURCES = frozenset(
    {
        "srag_arquivos",
        "sisagua_controle_mensal_parametros_basicos",
        "sisagua_controle_semestral",
        "sisagua_vigilancia_parametros_basicos",
        "sisagua_tratamento_agua",
        "sisagua_populacao_abastecida",
        "sisagua_controle_mensal_demais_parametros",
        "sisagua_controle_mensal_amostras_fora_do_padrao",
        "sisagua_controle_mensal_plano_amostragem",
        "sisagua_controle_mensal_infraestrutura_operacional",
        "sisagua_vigilancia_demais_parametros",
        "sisagua_vigilancia_cianobacterias_e_cianotoxinas",
        "sisagua_pontos_de_captacao",
        "sisagua_cadastro_carro_pipa_procedencia",
        "sisagua_cadastro_carro_pipa_populacao",
    }
)

# SISAGUA sources verified live (2026-08-18) to ship their CSV resource
# WITHOUT a header row (unlike every other SISAGUA package, which has one).
# read_csv would otherwise silently treat the first data row as headers.
_HEADERLESS_OPENDATASUS_FILES_SOURCES = frozenset({"sisagua_cadastro_carro_pipa_procedencia"})

SourceCategory = Literal["ftp_legacy", "seeded", "govbr", "demas_generic", "opendatasus_files"]


class RateLimited(Exception):
    """Raised instead of returning a dict entry, so the orchestrator's circuit
    breaker can count consecutive occurrences across sources without polluting
    the field dictionary with a non-standard status value."""


def classify_source(source: str) -> SourceCategory:
    if source in FTP_LEGACY_SOURCES:
        return "ftp_legacy"
    if source in SEEDED_SOURCES or "{" in source:
        return "seeded"
    if source in GOVBR_SOURCES:
        return "govbr"
    if source in OPENDATASUS_FILES_SOURCES:
        return "opendatasus_files"
    return "demas_generic"


def schema_of(svc: Any, source: str) -> Any:
    """Parameter names accepted by `source`, matching the plain string-list shape
    already stored in guaraci/data/field_dictionary.json and consumed by
    `guaraci fetch fields` (guaraci/cli/fetch_cli.py:309 does ", ".join(entry["filters"])
    — it must stay a list of strings, not the richer per-param objects)."""
    try:
        sch = svc.get_source_schema(source)
        return [p["name"] for p in sch["params"]]
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def _classify_exception(exc: Exception) -> str:
    msg = str(exc).lower()
    # Specific enough to not collide with unrelated errors that happen to contain
    # the word "token" (e.g. an HTML parser's "expected name token" message).
    if any(k in msg for k in ("map_key", "earthdata login", "guaraci_firms", "guaraci_earthdata")):
        return "needs_credential"
    return "error"


def _is_rate_limited(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in ("429", "too many requests", "rate limit"))


def _clean_note(text: str, *, limit: int = 300) -> str:
    """Collapse whitespace/newlines so a note always renders as one Markdown bullet
    (some upstream error bodies are raw multi-line HTML, e.g. a 404 page)."""
    return " ".join(str(text).split())[:limit]


def sample_generic_demas(svc: Any, source: str, *, batch_size: int = 10, max_pages: int = 1) -> Dict[str, Any]:
    """Sample any auto-generated OpenDataSUS/DEMAS source with a tiny, generic window.

    Deliberately does not set uf/ano/etc: the schema scan already confirmed
    that (outside SEEDED_SOURCES) every DEMAS parameter is optional or has a
    default, so omitting them is safe (validate_source_params only rejects a
    missing value when required=True and default is None). batch_size x
    max_pages caps the volume regardless of how large the real dataset is.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="guaraci_sample_") as tmp:
            res = svc.run(
                source,
                output_format="parquet",
                output_dir=tmp,
                batch_size=batch_size,
                max_pages=max_pages,
                keep_raw=False,
            )
            payload = res.to_dict() if hasattr(res, "to_dict") else dict(res)
            files = payload.get("exported_files") or []
            if not files:
                warning = payload.get("export_warning") or "no rows returned"
                return {"status": "empty", "note": _clean_note(warning)}
            df = pl.read_parquet(files[0])
            return {"status": "ok", "rows_sampled": df.height, "fields": df.columns}
    except RateLimited:
        raise
    except Exception as exc:  # noqa: BLE001
        if _is_rate_limited(exc):
            raise RateLimited(str(exc)) from exc
        return {"status": _classify_exception(exc), "note": _clean_note(exc)}


def _read_columns_any_format(path: Path) -> List[str]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        df = pl.read_csv(path, n_rows=5, infer_schema_length=5, truncate_ragged_lines=True)
        return df.columns
    if suffix in (".xlsx", ".xls"):
        df = pl.read_excel(path)
        return df.columns
    raise ValueError(f"unsupported sample file extension: {suffix}")


def sample_govbr_single_document(datasource_cls: Any, source: str, *, max_file_mb: int = 50) -> Dict[str, Any]:
    """Sample snis/sinisa by listing documents (no download) and fetching exactly one.

    Uses the public list_documents() plus the private _download_documents()
    (both defined on SinisaDataSource and inherited by SnisDataSource) to
    avoid pulling every published spreadsheet, which download() would do.
    """
    try:
        ds = datasource_cls()
        module = ds.VALID_MODULES[0]
        documents = ds.list_documents(file_kinds=["planilhas"], modules=[module])
        if not documents:
            return {"status": "empty", "note": f"no documents matched file_kinds=planilhas, module={module}"}
        with tempfile.TemporaryDirectory(prefix="guaraci_sample_") as tmp:
            raw_dir = Path(tmp) / "raw"
            raw_dir.mkdir(parents=True)
            state = ds._download_documents(  # noqa: SLF001 -- sampling-only, isolated here
                documents=[documents[0]],
                raw_dir=raw_dir,
                extracted_dir=None,
                extract_archives=False,
                overwrite=True,
                timeout=60,
            )
            if not state.downloaded:
                return {"status": "empty", "note": f"failed to fetch sample document: {state.failed}"}
            sample_path = Path(state.downloaded[0])
            if sample_path.stat().st_size > max_file_mb * 1024 * 1024:
                return {"status": "empty", "note": f"sample document exceeds {max_file_mb}MB, skipped"}
            fields = _read_columns_any_format(sample_path)
            return {"status": "ok", "rows_sampled": None, "fields": fields}
    except RateLimited:
        raise
    except Exception as exc:  # noqa: BLE001
        if _is_rate_limited(exc):
            raise RateLimited(str(exc)) from exc
        return {"status": _classify_exception(exc), "note": _clean_note(exc)}


def _read_columns_from_portal_file(path: Path, *, source: str) -> List[str]:
    """Read column names from a materialized 'opendatasus files' resource.

    SISAGUA ships CSV wrapped in a per-format ``.zip`` (semicolon-delimited,
    latin-1 encoded — verified live 2026-08-18); SRAG ships raw ``.parquet``.
    One SISAGUA package (``sisagua_cadastro_carro_pipa_procedencia``) ships
    its CSV member with NO header row (verified live 2026-08-18) — every
    other SISAGUA CSV does have one.
    """
    has_header = source not in _HEADERLESS_OPENDATASUS_FILES_SOURCES

    def _read_csv_bytes(raw: bytes) -> List[str]:
        # polars' `encoding=` kwarg only accepts utf8/utf8-lossy (not
        # latin1/cp1252); SISAGUA CSVs are latin-1, so transcode to UTF-8
        # ourselves before handing polars a handful of lines to parse.
        text = raw.decode("latin1")
        import io as _io

        df = pl.read_csv(
            _io.StringIO(text),
            n_rows=5,
            infer_schema_length=5,
            separator=";",
            has_header=has_header,
            truncate_ragged_lines=True,
        )
        return df.columns

    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            members = [name for name in archive.namelist() if not name.endswith("/")]
            if not members:
                raise ValueError("zip archive is empty")
            csv_members = [name for name in members if name.lower().endswith(".csv")]
            member = csv_members[0] if csv_members else members[0]
            with archive.open(member) as handle:
                # Only read enough lines to get a header + a few rows —
                # some of these CSVs are tens of MB uncompressed.
                head = b"".join(handle.readline() for _ in range(8))
            return _read_csv_bytes(head)
    if path.suffix.lower() == ".csv":
        return _read_csv_bytes(path.read_bytes()[:65536])
    if path.suffix.lower() == ".parquet":
        df = pl.read_parquet(path, n_rows=5)
        return df.columns
    raise ValueError(f"unsupported sample file extension: {path.suffix}")


def sample_opendatasus_files(
    datasource_cls: Any, source: str, *, max_download_mb: int = 20
) -> Dict[str, Any]:
    """Sample an 'opendatasus files' bulk S3-file source (SRAG/SISAGUA).

    Runs a real ``discover(..., fetch_sizes=True)`` first (no download) to
    find the smallest known resource; refuses to download anything above
    ``max_download_mb`` (these packages range from ~40KB to >100MB — see
    docs/handoffs/_QUADRO.md for the sizes verified live 2026-08-18) rather
    than pulling a "controle mensal"-scale file just to read its header.
    Downloads that one resource into an isolated temp dir, then reads
    columns directly from the materialized ``.zip``/``.csv``/``.parquet``
    file (this family's ``load_dataframe()`` deliberately raises
    NotImplementedError, unlike the DEMAS/CKAN sources).
    """
    try:
        ds = datasource_cls()
        discovery = ds.discover(source, fetch_sizes=True)
        resources = discovery.get("resources") or []
        if not resources:
            return {"status": "empty", "note": "discover() returned no resources"}

        sized = [r for r in resources if r.get("size_bytes") is not None]
        candidate = min(sized, key=lambda r: r["size_bytes"]) if sized else resources[0]
        size_bytes = candidate.get("size_bytes")
        if size_bytes is not None and size_bytes > max_download_mb * 1024 * 1024:
            return {
                "status": "empty",
                "note": (
                    f"smallest known resource is {size_bytes / 1024 / 1024:.1f}MB, over "
                    f"the {max_download_mb}MB sampling cap ({size_bytes} bytes) - not downloaded"
                ),
            }

        with tempfile.TemporaryDirectory(prefix="guaraci_sample_") as tmp:
            sample_ds = datasource_cls(output_path=tmp)
            result = sample_ds.download(
                source,
                resource_filter=candidate.get("name"),
                keep_raw=True,
            )
            materialized = result.get("materialized_paths") or []
            if not materialized:
                warning = result.get("export_warning") or "no files materialized"
                return {"status": "empty", "note": _clean_note(warning)}
            path = Path(materialized[0])
            if path.stat().st_size > max_download_mb * 1024 * 1024:
                return {
                    "status": "empty",
                    "note": (
                        f"downloaded file is {path.stat().st_size / 1024 / 1024:.1f}MB, "
                        f"over the {max_download_mb}MB sampling cap"
                    ),
                }
            fields = _read_columns_from_portal_file(path, source=source)
            return {"status": "ok", "rows_sampled": None, "fields": fields}
    except RateLimited:
        raise
    except Exception as exc:  # noqa: BLE001
        if _is_rate_limited(exc):
            raise RateLimited(str(exc)) from exc
        return {"status": _classify_exception(exc), "note": _clean_note(exc)}
