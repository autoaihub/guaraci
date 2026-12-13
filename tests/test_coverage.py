"""Cobertura temporal no schema: o limite do formulário não vira "dado disponível"."""

from __future__ import annotations

import importlib.util

import pytest

from guaraci.core.contracts import SourceParameterSpec
from guaraci.services.coverage import coverage_for


def _years(minimum, maximum):
    return [
        SourceParameterSpec("start_year", "integer", "", minimum=minimum, maximum=maximum),
        SourceParameterSpec("end_year", "integer", "", minimum=minimum, maximum=maximum),
    ]


def test_teto_fixo_abaixo_do_ano_corrente_e_cobertura_conhecida() -> None:
    cov = coverage_for("siscan", _years(2006, 2015), current_year=2026)
    assert cov["kind"] == "known"
    assert (cov["start"], cov["end"]) == (2006, 2015)
    assert cov["basis"] == "adapter_cap"


def test_teto_igual_ao_ano_corrente_nao_vira_fim_de_cobertura() -> None:
    cov = coverage_for("inca_rhc", _years(1985, 2026), current_year=2026)
    assert cov["kind"] == "known"
    assert cov["start"] == 1985
    assert cov["end"] is None


def test_teto_de_ano_seguinte_tambem_e_relogio() -> None:
    cov = coverage_for("prf_x", _years(2007, 2027), current_year=2026)
    assert cov["end"] is None


def test_censo_escolar_tem_teto_movel() -> None:
    cov = coverage_for("inep_censo_escolar", _years(2007, 2025), current_year=2026)
    assert cov["end"] is None


def test_marcador_1900_vira_limite_do_formulario() -> None:
    cov = coverage_for("qualquer", _years(1900, 2026), current_year=2026)
    assert cov["kind"] == "accepted"
    assert cov["start"] == 1900
    assert cov["end"] is None


def test_ultimo_ano_publicado_conferido_limita_o_fim() -> None:
    cov = coverage_for("sim", _years(1979, 2026), current_year=2026)
    assert (cov["kind"], cov["start"], cov["end"], cov["basis"]) == ("known", 1979, 2024, "probed")


def test_lista_de_anos_continua_e_com_lacuna() -> None:
    spec = SourceParameterSpec(
        "anos", "string_list", "", allowed_values=[str(y) for y in range(2013, 2026)]
    )
    cov = coverage_for("siscan_csv", [spec], current_year=2026)
    assert (cov["start"], cov["end"], cov["years"]) == (2013, 2025, None)

    gap = SourceParameterSpec("anos", "string_list", "", allowed_values=["2019", "2021", "2023"])
    cov = coverage_for("x", [gap], current_year=2026)
    assert cov["years"] == [2019, 2021, 2023]


def test_lista_de_anos_ate_o_corrente_fica_sem_fim() -> None:
    spec = SourceParameterSpec(
        "anos", "string_list", "", allowed_values=[str(y) for y in range(2020, 2027)]
    )
    assert coverage_for("cgu_x", [spec], current_year=2026)["end"] is None


def test_fonte_so_com_datas_usa_a_tabela_de_inicio_de_serie() -> None:
    specs = [SourceParameterSpec("start_date", "string", ""), SourceParameterSpec("end_date", "string", "")]
    cov = coverage_for("nasa_power", specs, current_year=2026)
    assert (cov["unit"], cov["start"], cov["end"]) == ("date", 1981, None)
    assert coverage_for("ana_hidro", specs, current_year=2026) is None


def test_sem_parametro_de_periodo_nao_ha_cobertura() -> None:
    assert coverage_for("anvisa_cmed_precos", [SourceParameterSpec("uf", "string", "")]) is None


def test_todo_schema_registrado_tem_cobertura_coerente() -> None:
    from guaraci.services.downloads import DownloadService

    service = DownloadService()
    schemas = service.list_source_schemas()
    assert len(schemas) > 300
    com_cobertura = 0
    for schema in schemas:
        cov = schema["coverage"]
        if cov is None:
            continue
        com_cobertura += 1
        assert cov["kind"] in {"known", "accepted"}, schema["source"]
        assert cov["start"] is not None or cov["end"] is not None, schema["source"]
        if cov["start"] is not None and cov["end"] is not None:
            assert cov["start"] <= cov["end"], schema["source"]
    assert com_cobertura > 150


def test_siscan_expoe_2006_a_2015_e_siscan_csv_expoe_2013_a_2025() -> None:
    from guaraci.services.downloads import DownloadService

    service = DownloadService()
    siscan = service.get_source_schema("siscan")["coverage"]
    assert (siscan["kind"], siscan["start"], siscan["end"]) == ("known", 2006, 2015)
    csv = service.get_source_schema("siscan_csv")["coverage"]
    assert (csv["start"], csv["end"]) == (2013, 2025)


@pytest.mark.skipif(importlib.util.find_spec("fastapi") is None, reason="Requires fastapi")
def test_endpoint_devolve_o_campo_coverage() -> None:
    from fastapi.testclient import TestClient

    from guaraci.api import main as api_main

    client = TestClient(api_main.app)
    payload = client.get("/sources/siscan/schema").json()
    assert payload["coverage"]["kind"] == "known"
    assert payload["coverage"]["end"] == 2015
    sem = client.get("/sources/anvisa_cmed_precos/schema").json()
    assert sem["coverage"] is None
