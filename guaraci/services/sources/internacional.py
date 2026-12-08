"""Fontes internacionais do registro padrão: INE Cabo Verde, OMS, Banco Mundial e ONU."""

from typing import List

from guaraci.core.contracts import SourceParameterSpec
from guaraci.internacional import (
    BancoMundialWdiDataSource as _BancoMundial,
    IneCvIndicadoresDataSource as _IneCv,
    OmsGhoDataSource as _OmsGho,
    OnuOdsDataSource as _OnuOds,
)
from guaraci.internacional import banco_mundial as _wb_mod
from guaraci.internacional import oms_gho as _gho_mod
from guaraci.internacional import onu_ods as _ods_mod
from guaraci.services.downloads import (
    EXPORT_FORMAT_VALUES,
    ApiDownloadSource,
    DownloadSource,
    SourceDescriptor,
)

_MODE = "api internacional"


def _technical(timeout_default: int, api_name: str) -> List[SourceParameterSpec]:
    return [
        SourceParameterSpec(
            name="output_dir", phase="tecnica", param_type="string",
            description="Output directory for downloaded files.",
            required=False, default=None,
        ),
        SourceParameterSpec(
            name="output_format", phase="exportacao", param_type="string",
            description="Export format (padrão csv), tudo como texto.",
            required=False, default=None, allowed_values=EXPORT_FORMAT_VALUES,
        ),
        SourceParameterSpec(
            name="timeout", phase="tecnica", param_type="integer",
            description="HTTP timeout in seconds.",
            required=False, default=timeout_default, minimum=1,
        ),
        SourceParameterSpec(
            name="api_base_url", phase="tecnica", param_type="string",
            description=f"Optional {api_name} base URL override.",
            required=False, default=None,
        ),
    ]


def _years() -> List[SourceParameterSpec]:
    return [
        SourceParameterSpec(
            name="start_year", phase="coleta", param_type="integer",
            description="Primeiro ano (padrão: sem limite inferior).",
            required=False, default=None, minimum=1900,
        ),
        SourceParameterSpec(
            name="end_year", phase="coleta", param_type="integer",
            description="Último ano (padrão: sem limite superior).",
            required=False, default=None, minimum=1900,
        ),
    ]


def _pause() -> SourceParameterSpec:
    return SourceParameterSpec(
        name="pause_ms", phase="tecnica", param_type="integer",
        description="Pausa entre consultas, em milissegundos.",
        required=False, default=0, minimum=0,
    )


def _countries(name: str, description: str) -> SourceParameterSpec:
    return SourceParameterSpec(
        name=name, phase="coleta", param_type="string_list",
        description=description, required=False, default=None,
    )


def build_sources() -> List[DownloadSource]:
    """Retorna as fontes internacionais na ordem canônica."""
    ine_params = _technical(_IneCv.DEFAULT_TIMEOUT, "INE Cabo Verde") + [
        SourceParameterSpec(
            name="indicadores", phase="coleta", param_type="string_list",
            description=(
                "Códigos numéricos dos indicadores do INE Cabo Verde (coluna "
                "indicador_codigo). Padrão: os 59 indicadores nacionais."
            ),
            required=False, default=None,
        ),
    ] + _years()
    gho_params = _technical(_OmsGho.DEFAULT_TIMEOUT, "OMS GHO OData") + [
        SourceParameterSpec(
            name="indicators", phase="coleta", param_type="string_list",
            description=(
                "Códigos de indicador do GHO (lista em ghoapi.azureedge.net/api/Indicator). "
                f"Padrão: {len(_gho_mod.DEFAULT_INDICATOR_CODES)} indicadores de saúde "
                "(expectativa de vida, mortalidade infantil, neonatal, de menores de 5 anos e "
                "materna, cobertura de DTP3 e de sarampo, tuberculose e malária)."
            ),
            required=False, default=None,
        ),
        _countries("countries", "Países em ISO alfa-3 ou alfa-2 (padrão: BRA e CPV)."),
    ] + _years() + [_pause()]
    wb_params = _technical(_BancoMundial.DEFAULT_TIMEOUT, "Banco Mundial") + [
        SourceParameterSpec(
            name="indicators", phase="coleta", param_type="string_list",
            description=(
                "Códigos de indicador do WDI (por exemplo SP.POP.TOTL). Padrão: "
                f"{len(_wb_mod.DEFAULT_INDICATOR_CODES)} indicadores de população, saúde e renda."
            ),
            required=False, default=None,
        ),
        _countries("countries", "Países em ISO alfa-3 ou alfa-2 (padrão: BRA e CPV)."),
    ] + _years() + [_pause()]
    ods_params = _technical(_OnuOds.DEFAULT_TIMEOUT, "ONU ODS") + [
        SourceParameterSpec(
            name="series", phase="coleta", param_type="string_list",
            description=(
                "Códigos de série dos ODS (por exemplo SH_STA_MORT). Padrão: "
                f"{len(_ods_mod.DEFAULT_SERIES_CODES)} séries do ODS 3 (saúde)."
            ),
            required=False, default=None,
        ),
        _countries(
            "areas",
            "Áreas em M49 numérico (76 Brasil, 132 Cabo Verde) ou ISO da tabela interna "
            "(padrão: Brasil e Cabo Verde).",
        ),
    ] + _years() + [_pause()]
    return [
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source=_IneCv.DATASET,
                title="INE Cabo Verde - Indicadores nacionais",
                mode=_MODE,
            ),
            datasource_cls=_IneCv,
            params_schema=ine_params,
        ),
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source=_OmsGho.DATASET,
                title="OMS - Global Health Observatory (indicadores por país)",
                mode=_MODE,
            ),
            datasource_cls=_OmsGho,
            params_schema=gho_params,
        ),
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source=_BancoMundial.DATASET,
                title="Banco Mundial - World Development Indicators",
                mode=_MODE,
            ),
            datasource_cls=_BancoMundial,
            params_schema=wb_params,
        ),
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source=_OnuOds.DATASET,
                title="ONU - Base global dos Indicadores dos ODS",
                mode=_MODE,
            ),
            datasource_cls=_OnuOds,
            params_schema=ods_params,
        ),
    ]
