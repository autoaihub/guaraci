"""Testes offline das fontes internacionais (INE Cabo Verde, OMS, Banco Mundial, ONU)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import polars as pl
import pytest

from guaraci.core.http import ApiClientError
from guaraci.gestao_publica.rest import JsonApiClient
from guaraci.internacional import (
    BancoMundialWdiDataSource,
    IneCvIndicadoresDataSource,
    OmsGhoDataSource,
    OnuOdsDataSource,
)
from guaraci.internacional.ine_cv import decode_period
from guaraci.internacional.paises import normalize_alpha3, to_m49
from guaraci.services.downloads import DownloadService
from guaraci.services.sources import internacional as registro


class FakeClient(JsonApiClient):
    """Cliente falso: ``handler(path, params)`` devolve o corpo já decodificado (números como texto)."""

    def __init__(self, handler):
        super().__init__("http://exemplo.invalid/api")
        self.handler = handler
        self.calls = []

    def get_json(self, path="", params=None, *, headers=None):
        self.calls.append((path, params))
        return self.handler(path, params)


def _csv(tmp_path, name):
    return pl.read_csv(tmp_path / f"{name}.csv", infer_schema=False)


# --- INE Cabo Verde ---------------------------------------------------------

def _ine_body():
    def dado(periodo, ano, valor, unidade="%"):
        return {"codigo_periodo_referencia": periodo, "ano_referencia": ano, "valor": valor,
                "unidade_medida": unidade, "descricao": None, "data_producao": None,
                "codigo_estado_geral": "3"}

    return [
        {"codigo": "12", "nome": "Acesso a eletricidade",
         "site_t_indicador_categoria": {"nome": "População e condições de vida"},
         "site_t_indicador_periodicidade": {"nome": "Anual"},
         "site_t_indicador_dados": [dado("32", "2010", "79.7"), dado("30", "2012", "87.20")]},
        {"codigo": "1", "nome": "IPC",
         "site_t_indicador_categoria": {"nome": "Preços"},
         "site_t_indicador_periodicidade": {"nome": "Mensal"},
         "site_t_indicador_dados": [dado("21", "2026", "124.49", "UNI"), dado("99", "2026", "1")]},
        {"codigo": "37", "nome": "Confiança",
         "site_t_indicador_categoria": None,
         "site_t_indicador_periodicidade": {"nome": "Trimestral"},
         "site_t_indicador_dados": [dado("10", "2026", "18")]},
    ]


def test_decode_period_segue_as_faixas_confirmadas():
    assert decode_period("Mensal", "12") == "M01"
    assert decode_period("Mensal", "23") == "M12"
    assert decode_period("Mensal", "24") == ""
    assert decode_period("Trimestral", "8") == "T1"
    assert decode_period("Trimestral", "11") == "T4"
    assert decode_period("Trimestral", "61") == ""
    assert decode_period("Anual", "32") == "A"


def test_ine_tabela_longa_decifra_periodo_e_preserva_digitos(tmp_path):
    client = FakeClient(lambda path, params: _ine_body())
    result = IneCvIndicadoresDataSource(output_path=str(tmp_path), client=client).download(
        output_dir=str(tmp_path)
    )
    assert client.calls == [("Indicator/indicator", None)]
    assert result["rows"] == 5 and result["rows_by_indicator"] == {"12": 2, "1": 2, "37": 1}
    frame = _csv(tmp_path, "ine_cv_indicadores")
    assert frame.columns[:9] == [
        "indicador_codigo", "indicador", "categoria", "periodicidade", "ano", "periodo",
        "periodo_codigo", "valor", "unidade",
    ]
    assert frame["valor"].to_list()[:2] == ["79.7", "87.20"]
    assert frame["periodo"].to_list() == ["A", "A", "M10", None, "T3"]
    assert "fora das faixas" in result["export_warning"]


def test_ine_filtra_indicador_e_ano(tmp_path):
    client = FakeClient(lambda path, params: _ine_body())
    result = IneCvIndicadoresDataSource(output_path=str(tmp_path), client=client).download(
        indicadores=["12", "999"], start_year=2011, end_year=2020, output_dir=str(tmp_path)
    )
    assert result["rows"] == 1
    assert "999" in result["export_warning"]
    assert _csv(tmp_path, "ine_cv_indicadores")["ano"].to_list() == ["2012"]


def test_ine_recorte_vazio_nao_cria_arquivo(tmp_path):
    client = FakeClient(lambda path, params: _ine_body())
    result = IneCvIndicadoresDataSource(output_path=str(tmp_path), client=client).download(
        start_year=1900, end_year=1901, output_dir=str(tmp_path)
    )
    assert result["rows"] == 0 and result["exported_files"] == []


# --- OMS GHO ----------------------------------------------------------------

def _gho_row(i, pais, ano):
    return {"Id": str(i), "IndicatorCode": "X", "SpatialDim": pais, "TimeDim": str(ano),
            "Value": "71.8 [71.3-72.4]", "NumericValue": "71.800000000"}


def test_gho_filtra_paises_e_anos_e_pagina(tmp_path):
    def handler(path, params):
        if path == "VAZIO":
            return {"value": []}
        skip = int(params["$skip"])
        total = 1500  # força a segunda página
        return {"value": [_gho_row(i, "BRA", 2020) for i in range(skip, min(skip + 1000, total))]}

    client = FakeClient(handler)
    result = OmsGhoDataSource(output_path=str(tmp_path), client=client).download(
        indicators=["WHOSIS_000001", "VAZIO"], start_year=2019, end_year=2020, output_dir=str(tmp_path)
    )
    first = client.calls[0][1]["$filter"]
    assert first == "SpatialDim in ('BRA','CPV') and TimeDim ge 2019 and TimeDim le 2020"
    assert [c[1]["$skip"] for c in client.calls if c[0] == "WHOSIS_000001"] == [0, 1000]
    assert result["rows"] == 1500 and "VAZIO" in result["export_warning"]
    assert _csv(tmp_path, "oms_gho")["Value"][0] == "71.8 [71.3-72.4]"


def test_gho_falha_de_um_indicador_nao_derruba_os_outros(tmp_path):
    def handler(path, params):
        if path == "RUIM":
            raise ApiClientError("boom", category="api_error", retryable=False)
        return {"value": [_gho_row(1, "CPV", 2019)]}

    result = OmsGhoDataSource(output_path=str(tmp_path), client=FakeClient(handler)).download(
        indicators="RUIM,BOM", output_dir=str(tmp_path)
    )
    assert result["failed_count"] == 1 and result["rows"] == 1
    assert "RUIM" in result["export_warning"]


def test_gho_padrao_e_codigo_invalido(tmp_path):
    client = FakeClient(lambda path, params: {"value": []})
    source = OmsGhoDataSource(output_path=str(tmp_path), client=client)
    source.download(output_dir=str(tmp_path))
    assert len(client.calls) == 9 and client.calls[0][0] == "WHOSIS_000001"
    with pytest.raises(ValueError, match="inválido"):
        source.download(indicators=["X?$top=1"], output_dir=str(tmp_path))
    with pytest.raises(ValueError, match="start_year"):
        source.download(start_year=2022, end_year=2020, output_dir=str(tmp_path))


# --- Banco Mundial ----------------------------------------------------------

def _wb_row(pais, iso3, ano, valor):
    return {"indicator": {"id": "SP.POP.TOTL", "value": "Population, total"},
            "country": {"id": pais, "value": "Pais"}, "countryiso3code": iso3, "date": str(ano),
            "value": valor, "unit": "", "obs_status": "", "decimal": "0"}


def test_wb_achata_pagina_e_preserva_valor(tmp_path):
    def handler(path, params):
        assert path == "country/BRA;CPV/indicator/SP.POP.TOTL"
        assert params["date"] == "2020:2021" and params["format"] == "json"
        page = int(params["page"])
        meta = {"page": str(page), "pages": "2", "per_page": "1", "total": "2"}
        rows = [_wb_row("BR", "BRA", 2020, "208660842")] if page == 1 else [_wb_row("CV", "CPV", 2021, None)]
        return [meta, rows]

    result = BancoMundialWdiDataSource(output_path=str(tmp_path), client=FakeClient(handler)).download(
        indicators=["SP.POP.TOTL"], start_year=2020, end_year=2021, output_dir=str(tmp_path)
    )
    assert result["rows"] == 2
    frame = _csv(tmp_path, "banco_mundial_wdi")
    assert frame["countryiso3code"].to_list() == ["BRA", "CPV"]
    assert frame["value"].to_list() == ["208660842", None]
    assert frame["indicator_id"][0] == "SP.POP.TOTL"


def test_wb_erro_da_api_vira_falha_da_consulta(tmp_path):
    def handler(path, params):
        return [{"message": [{"id": "120", "key": "Invalid value", "value": "..."}]}]

    result = BancoMundialWdiDataSource(output_path=str(tmp_path), client=FakeClient(handler)).download(
        indicators=["XX.NAO.EXISTE"], output_dir=str(tmp_path)
    )
    assert result["failed_count"] == 1 and result["rows"] == 0
    assert "XX.NAO.EXISTE" in result["export_warning"]


def test_wb_aceita_iso2_e_usa_o_padrao_de_paises(tmp_path):
    client = FakeClient(lambda path, params: [{"pages": "1"}, []])
    BancoMundialWdiDataSource(output_path=str(tmp_path), client=client).download(
        indicators=["A.B"], countries=["br", "cv", "PRT"], output_dir=str(tmp_path)
    )
    assert client.calls[0][0] == "country/BRA;CPV;PRT/indicator/A.B"
    assert "date" not in client.calls[0][1]


# --- ONU ODS ----------------------------------------------------------------

def _ods_row(area, nome, ano):
    return {"goal": ["3"], "target": ["3.1"], "indicator": ["3.1.1"], "series": "SH_STA_MORT",
            "seriesDescription": "Maternal mortality ratio", "geoAreaCode": area, "geoAreaName": nome,
            "timePeriodStart": f"{ano}.0", "value": "110.21407", "valueType": "Float",
            "upperBound": "163.8", "lowerBound": "73.6", "footnotes": [""], "time_detail": None,
            "attributes": {"Nature": "M", "Units": "PER_100000_LIVE_BIRTHS"},
            "dimensions": {"Sex": "FEMALE"}}


def test_ods_repete_areacode_filtra_anos_e_achata(tmp_path):
    def handler(path, params):
        assert path.startswith("Series/Data?")
        query = parse_qs(urlparse(path).query)
        assert query["seriesCode"] == ["SH_STA_MORT"] and query["areaCode"] == ["76", "132"]
        page = int(query["page"][0])
        rows = [_ods_row("76", "Brazil", 2014), _ods_row("132", "Cabo Verde", 2015)]
        return {"totalPages": "2", "data": rows if page == 1 else [_ods_row("132", "Cabo Verde", 2016)]}

    result = OnuOdsDataSource(output_path=str(tmp_path), client=FakeClient(handler)).download(
        series=["SH_STA_MORT"], start_year=2015, end_year=2016, output_dir=str(tmp_path)
    )
    assert result["rows"] == 2
    frame = _csv(tmp_path, "onu_ods")
    assert frame["ano"].to_list() == ["2015", "2016"]
    assert frame["goal"][0] == "3" and frame["attr_Nature"][0] == "M" and frame["dim_Sex"][0] == "FEMALE"
    assert frame["value"][0] == "110.21407" and frame["footnotes"][0] is None


def test_ods_area_fora_da_tabela_pede_m49(tmp_path):
    source = OnuOdsDataSource(output_path=str(tmp_path), client=FakeClient(lambda p, q: {"data": []}))
    with pytest.raises(ValueError, match="M49"):
        source.download(areas=["XYZ"], output_dir=str(tmp_path))


# --- Países e registro ------------------------------------------------------

def test_paises_normalizam_e_tem_padrao():
    assert normalize_alpha3(None) == ["BRA", "CPV"]
    assert normalize_alpha3(["br", "132", "ago"]) == ["BRA", "CPV", "AGO"]
    assert to_m49(None) == ["76", "132"]
    assert to_m49(["CV", "BRA", "76", "24"]) == ["132", "76", "24"]
    with pytest.raises(ValueError, match="inválido"):
        normalize_alpha3(["B1"])


def test_registro_responde_schema_das_quatro_chaves():
    service = DownloadService(sources=registro.build_sources())
    for key in ("ine_cv_indicadores", "oms_gho", "banco_mundial_wdi", "onu_ods"):
        schema = service.get_source_schema(key)
        assert schema
    with pytest.raises(ValueError):
        service.validate_source_params(source="oms_gho", params={"parametro_inventado": 1})
