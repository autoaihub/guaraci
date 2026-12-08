"""Fontes de clima em grade e de qualidade do ar da leva 8: ERA5 (ARCO-ERA5), CHIRPS v3 e OpenAQ.

Coleta sob demanda por ponto (latitude e longitude) ou por estação, no molde do ``nasa.py``; ficam
fora da varredura automática. Os normalizadores moram aqui para não tocar em ``normalizers.py``.
"""

from typing import Dict, List

from guaraci.clima import (
    ChirpsV3DiarioDataSource,
    ChirpsV3MensalDataSource,
    Era5PontoDataSource,
    OpenAqArquivoDataSource,
)
from guaraci.clima.base import normalize_clima_params
from guaraci.clima.era5 import VARIABLES as ERA5_VARIABLES
from guaraci.core.contracts import SourceParameterSpec
from guaraci.services.downloads import (
    EXPORT_FORMAT_VALUES,
    ApiDownloadSource,
    DownloadSource,
    SourceDescriptor,
)


def _normalize_era5(params: Dict[str, object]) -> Dict[str, object]:
    normalized = normalize_clima_params(params, list_keys=("variables",))
    step = normalized.get("step_hours")
    if isinstance(step, str):
        stripped = step.strip()
        if stripped:
            normalized["step_hours"] = int(stripped)
        else:
            normalized.pop("step_hours", None)
    return normalized


def _normalize_chirps_diario(params: Dict[str, object]) -> Dict[str, object]:
    return normalize_clima_params(params, lowercase=("disaggregation",))


def _normalize_chirps_mensal(params: Dict[str, object]) -> Dict[str, object]:
    return normalize_clima_params(params)


def _normalize_openaq(params: Dict[str, object]) -> Dict[str, object]:
    return normalize_clima_params(params, list_keys=("location_ids", "parameters"))


def _common() -> List[SourceParameterSpec]:
    return [
        SourceParameterSpec(
            name="output_dir", phase="tecnica", param_type="string",
            description="Output directory for downloaded files.", required=False, default=None,
        ),
        SourceParameterSpec(
            name="output_format", phase="exportacao", param_type="string",
            description="Optional export format for the series.", required=False, default=None,
            allowed_values=EXPORT_FORMAT_VALUES,
        ),
    ]


def _tail(timeout_default: int, raw_text: str) -> List[SourceParameterSpec]:
    return [
        SourceParameterSpec(
            name="keep_raw", phase="tecnica", param_type="boolean", description=raw_text,
            required=False, default=False,
        ),
        SourceParameterSpec(
            name="timeout", phase="tecnica", param_type="integer",
            description="HTTP timeout in seconds.", required=False, default=timeout_default,
            minimum=1,
        ),
        SourceParameterSpec(
            name="api_base_url", phase="tecnica", param_type="string",
            description="Optional base URL override.", required=False, default=None,
        ),
    ]


def _point_specs() -> List[SourceParameterSpec]:
    return [
        SourceParameterSpec(
            name="latitude", phase="coleta", param_type="string",
            description="Latitude do ponto (decimal). Ex.: -23.55 para São Paulo.",
            required=True, default=None,
        ),
        SourceParameterSpec(
            name="longitude", phase="coleta", param_type="string",
            description="Longitude do ponto (decimal). Ex.: -46.63 para São Paulo.",
            required=True, default=None,
        ),
    ]


def _dates(start_text: str, end_text: str = "Data final (YYYY-MM-DD).") -> List[SourceParameterSpec]:
    return [
        SourceParameterSpec(
            name="start_date", phase="coleta", param_type="string", description=start_text,
            required=True, default=None,
        ),
        SourceParameterSpec(
            name="end_date", phase="coleta", param_type="string", description=end_text,
            required=True, default=None,
        ),
    ]


def build_sources() -> List[DownloadSource]:
    """Retorna as fontes de clima em grade e de qualidade do ar."""
    era5 = Era5PontoDataSource
    chirps_d = ChirpsV3DiarioDataSource
    chirps_m = ChirpsV3MensalDataSource
    openaq = OpenAqArquivoDataSource
    return [
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source="era5_ponto", title="ERA5 horário de um ponto (ARCO-ERA5)",
                mode="era5 zarr",
            ),
            datasource_cls=era5,
            params_schema=[
                *_common(),
                *_point_specs(),
                *_dates(
                    "Data inicial (YYYY-MM-DD). Um bloco global de ~2 MB por hora e variável: "
                    "a janela é limitada a 480 blocos.",
                    "Data final (YYYY-MM-DD, inclusive; dias completos em UTC).",
                ),
                SourceParameterSpec(
                    name="variables", phase="coleta", param_type="string_list",
                    description="Variáveis de superfície do ARCO-ERA5 (unidades originais).",
                    required=False, default=list(era5.DEFAULT_VARIABLES),
                    allowed_values=list(ERA5_VARIABLES),
                ),
                SourceParameterSpec(
                    name="step_hours", phase="coleta", param_type="integer",
                    description="Passo de amostragem em horas (1, 3, 6, 12 ou 24).",
                    required=False, default=era5.DEFAULT_STEP, minimum=1, maximum=24,
                ),
                *_tail(era5.DEFAULT_TIMEOUT, "Se true, salva as linhas em JSON além da exportação."),
            ],
            normalize_params=_normalize_era5,
        ),
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source="chirps_v3_diario", title="CHIRPS v3 diário (precipitação, ponto)",
                mode="chirps geotiff",
            ),
            datasource_cls=chirps_d,
            params_schema=[
                *_common(),
                *_point_specs(),
                *_dates("Data inicial (YYYY-MM-DD). Um arquivo por dia; janela de até 366 dias."),
                SourceParameterSpec(
                    name="disaggregation", phase="coleta", param_type="string",
                    description=(
                        "Repartição do total da pêntada entre os dias: rnl (ERA5, desde 1981) "
                        "ou sat (IMERG, desde 1998)."
                    ),
                    required=False, default=chirps_d.DEFAULT_DISAGGREGATION,
                    allowed_values=list(chirps_d.VALID_DISAGGREGATIONS),
                ),
                *_tail(chirps_d.DEFAULT_TIMEOUT, "Se true, salva as linhas em JSON além da exportação."),
            ],
            normalize_params=_normalize_chirps_diario,
        ),
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source="chirps_v3_mensal", title="CHIRPS v3 mensal (precipitação, ponto)",
                mode="chirps geotiff",
            ),
            datasource_cls=chirps_m,
            params_schema=[
                *_common(),
                *_point_specs(),
                *_dates("Data inicial (YYYY-MM-DD); vale o mês. Cobertura desde 1981."),
                *_tail(chirps_m.DEFAULT_TIMEOUT, "Se true, salva as linhas em JSON além da exportação."),
            ],
            normalize_params=_normalize_chirps_mensal,
        ),
        ApiDownloadSource(
            descriptor=SourceDescriptor(
                source="openaq_arquivo", title="OpenAQ (arquivo público, qualidade do ar)",
                mode="openaq s3",
            ),
            datasource_cls=openaq,
            params_schema=[
                *_common(),
                SourceParameterSpec(
                    name="location_ids", phase="coleta", param_type="string_list",
                    description=(
                        "Ids de estação OpenAQ (obrigatório; o arquivo não tem índice por país). "
                        "Ex.: 5243 (Pinheiros, São Paulo)."
                    ),
                    required=True, default=None,
                ),
                *_dates("Data inicial (YYYY-MM-DD). Um arquivo por estação e dia."),
                SourceParameterSpec(
                    name="parameters", phase="coleta", param_type="string_list",
                    description="Filtro opcional de parâmetros (pm25, pm10, o3, no2, so2, co...).",
                    required=False, default=None,
                ),
                *_tail(openaq.DEFAULT_TIMEOUT, "Se true, salva os CSV brutos além da exportação."),
            ],
            normalize_params=_normalize_openaq,
        ),
    ]
