"""Camada ``origens`` da verificação semanal e o resumo que sobrevive a job cancelado.

Em 2026-11-03 o bucket do MapBiomas passou a responder 403 e a verificação
semanal não acusou: as camadas ``rotas`` e ``conteudo`` estouravam o limite de
5 horas e morriam sem escrever o resumo. Aqui a rede é simulada.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _origens  # noqa: E402
import verificar_origens as vo  # noqa: E402

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "verificacao-semanal.yml"


def _alvo(chave: str, url: str, grupo: str = "recurso", periodo: bool = False) -> vo.Alvo:
    return vo.Alvo(chave, url, grupo, periodo)


def test_403_on_a_spec_file_is_a_visible_failure() -> None:
    alvo = _alvo("mapbiomas_cobertura_municipios", "https://storage.googleapis.com/x/COL.10.xlsx")
    linhas = vo.julga([alvo], {alvo: vo.Resposta(403)})
    assert [l.nivel for l in linhas] == ["FALHA"]
    assert "HTTP 403" in linhas[0].texto and alvo.url in linhas[0].texto
    assert linhas[0].formatar().startswith("FALHA ")  # entra no grep do resumo


def test_404_and_timeout_fail_and_200_passes() -> None:
    a, b, c = (_alvo("k", f"https://h.gov.br/{i}") for i in "abc")
    linhas = vo.julga([a, b, c], {a: vo.Resposta(404), b: vo.Resposta(None, erro="ReadTimeout: x"), c: vo.Resposta(206)})
    assert len(linhas) == 2 and {l.nivel for l in linhas} == {"FALHA"}


def test_permanent_redirect_to_another_address_is_a_failure() -> None:
    alvo = _alvo("vigitel", "https://www.gov.br/saude/a/arquivo.zip")
    ok_mas_movido = vo.Resposta(200, movido_para="https://www.gov.br/saude/b/arquivo.zip")
    linhas = vo.julga([alvo], {alvo: ok_mas_movido})
    assert linhas and linhas[0].nivel == "FALHA" and "mudou" in linhas[0].texto
    # http para https e barra final não são mudança de endereço
    assert not vo.mudou_de_endereco("http://h.gov.br/a/", "https://h.gov.br/a")
    assert vo.mudou_de_endereco("https://h.gov.br/a", "https://outro.gov.br/a")
    mesmo = vo.Resposta(200, movido_para="https://h.gov.br/a")
    ok = _alvo("k", "http://h.gov.br/a/")
    assert vo.julga([ok], {ok: mesmo}) == []


def test_unpublished_periods_are_normal_unless_all_fail() -> None:
    meses = [_alvo("pni", f"https://s3.exemplo/pni_2026_{m:02d}.zip", periodo=True) for m in (1, 2, 3)]
    algum_ok = {meses[0]: vo.Resposta(200), meses[1]: vo.Resposta(403), meses[2]: vo.Resposta(403)}
    assert vo.julga(meses, algum_ok) == []
    nenhum = {m: vo.Resposta(403) for m in meses}
    assert len(vo.julga(meses, nenhum)) == 3


def test_portal_entry_page_only_warns() -> None:
    alvo = _alvo("portal:ibge api", "https://servicodados.ibge.gov.br/", grupo="portal")
    linhas = vo.julga([alvo], {alvo: vo.Resposta(500)})
    assert [l.nivel for l in linhas] == ["AVISO"]
    # 403 ou 404 na raiz de um bucket ou de uma API é o host respondendo: sem linha.
    assert vo.julga([alvo], {alvo: vo.Resposta(403)}) == []


def test_unreachable_runner_host_downgrades_to_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vo.ALCANCE, "resultados", {"servicodados.ibge.gov.br": False})
    linhas = [vo.Linha("FALHA", "ibge_x", "HTTP None em https://servicodados.ibge.gov.br/x")]
    assert vo.rebaixa_inalcancaveis(linhas)[0].nivel == "AVISO"


def test_runner_executes_with_pause_per_host_and_collects_all() -> None:
    chamadas = []
    alvos = [_alvo("k", f"https://h.gov.br/{i}") for i in range(3)] + [_alvo("j", "https://o.gov.br/x")]

    def sonda(alvo: vo.Alvo) -> vo.Resposta:
        chamadas.append(alvo.url)
        return vo.Resposta(200)

    respostas = vo.executa(alvos, sonda, workers=4, pausa=0.0)
    assert len(respostas) == 4 and sorted(chamadas) == sorted(a.url for a in alvos)


def test_real_catalog_targets_include_mapbiomas_and_portals() -> None:
    alvos = vo.enumera_alvos()
    chaves = {a.chave for a in alvos}
    assert {"mapbiomas_cobertura_municipios", "mapbiomas_vegetacao_secundaria_municipios"} <= chaves
    assert any(c.startswith("portal:") for c in chaves)
    assert all(a.url.startswith(("http://", "https://")) for a in alvos)
    # Spec de período entra por amostra, não com os 154 meses.
    assert sum(1 for a in alvos if a.chave == "cgu_despesas_execucao") <= vo.AMOSTRA_POR_SPEC


def test_slices_cover_everything_once() -> None:
    itens = list(range(10))
    partes = [_origens.aplica_fatia(itens, f"{i}/3") for i in (1, 2, 3)]
    assert sorted(x for p in partes for x in p) == itens
    assert _origens.aplica_fatia(itens, "1/1") == itens
    for ruim in ("0/3", "4/3", "x", "1-3"):
        with pytest.raises(SystemExit):
            _origens.aplica_fatia(itens, ruim)


def test_workflow_writes_summary_even_when_the_layer_is_cancelled() -> None:
    wf = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = wf["jobs"]["verificar"]
    camadas = {(m["camada"], m["fatia"]) for m in job["strategy"]["matrix"]["include"]}
    assert ("origens", "1/1") in camadas
    assert {f for c, f in camadas if c == "rotas"} == {f"{i}/4" for i in range(1, 5)}
    assert {f for c, f in camadas if c == "conteudo"} == {f"{i}/4" for i in range(1, 5)}
    passos = {step.get("name"): step for step in job["steps"]}
    assert passos["Verificar"]["id"] == "verificar"
    resumo = passos["Resumo"]
    assert resumo["if"] == "always()"
    assert "steps.verificar.outcome" in resumo["env"]["RESULTADO"]
    assert "[parcial]" in resumo["run"] and "cancelled" in resumo["run"]
    # O Verificar não escreve mais o resumo: ele só roda as camadas.
    assert "resumo.md" not in passos["Verificar"]["run"]
    # Cada fatia sobe um artefato com nome próprio, para o relato juntar todos.
    upload = [s for s in job["steps"] if "upload-artifact" in str(s.get("uses", ""))][0]
    assert "job-index" in upload["with"]["name"]
