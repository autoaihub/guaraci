"""Cobertura temporal declarada de cada fonte, para a dica do formulário.

O formulário precisa dizer ao usuário em que anos existe dado, e o schema só
traz ``minimum``/``maximum`` nos parâmetros de ano. Em muitas fontes o máximo
não é cobertura: é o ano corrente (ou o seguinte), um teto para o pedido não
cair no futuro. Apresentar esse teto como "dados disponíveis" faria o usuário
coletar um ano vazio. Por isso a cobertura sai em dois tipos:

- ``known``: o início, e o fim quando há, vêm de algo declarado e não de um
  relógio. Fontes: lista finita de anos do próprio parâmetro (``anos`` com
  ``allowed_values``), teto fixo no adapter (``maximum`` abaixo do ano
  corrente, como o SISCAN, que acaba em 2015), tabela de último ano publicado
  conferido ao vivo (``LATEST_PUBLISHED_YEAR``) e tabela de início de série
  abaixo (``SERIES_START``). Fim ``None`` quer dizer "até o mais recente".
- ``accepted``: só o limite que o formulário aceita. Vale quando o início é o
  marcador genérico de 1900 ou quando só há um teto sem início declarado.

Nada aqui faz rede: tudo sai do schema já montado mais as tabelas deste
módulo, então abrir o formulário continua sem custo.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Mapping, Optional, Sequence

from guaraci.core.contracts import MINIMUM_YEAR, SourceParameterSpec
from guaraci.services.publication_years import LATEST_PUBLISHED_YEAR

#: Fontes cujo último ano corre com o relógio por regra de publicação (o censo
#: do ano Y sai em Y+1), então ``maximum`` é um teto móvel e não cobertura.
ROLLING_END_PREFIXES = ("inep_censo_escolar",)

#: Início de série das fontes que só recortam por data ou por lista livre de
#: anos, onde o schema não traz ``minimum``. O valor vem da descrição da
#: própria fonte (NASA POWER "desde 1981", PNCP "dados desde 2021").
SERIES_START: Dict[str, int] = {
    "nasa_power": 1981,
    "pncp_contratacoes": 2021,
}


def _int_or_none(value: object) -> Optional[int]:
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return None


def _years_of(spec: SourceParameterSpec) -> Optional[list]:
    values = [_int_or_none(item) for item in (spec.allowed_values or [])]
    if not values or any(item is None for item in values):
        return None
    return sorted(set(values))  # type: ignore[arg-type]


def _entry(kind: str, start: Optional[int], end: Optional[int], basis: str,
           unit: str = "year", years: Optional[Sequence[int]] = None) -> Dict[str, object]:
    return {"kind": kind, "unit": unit, "start": start, "end": end,
            "basis": basis, "years": list(years) if years else None}


def coverage_for(
    source: str,
    specs: Sequence[SourceParameterSpec],
    *,
    current_year: Optional[int] = None,
) -> Optional[Dict[str, object]]:
    """Cobertura da fonte, ou ``None`` quando o schema não permite afirmar nada."""
    now = current_year if current_year is not None else datetime.now().year
    by_name: Mapping[str, SourceParameterSpec] = {item.name: item for item in specs}
    rolling = source.startswith(ROLLING_END_PREFIXES)
    probed_end = LATEST_PUBLISHED_YEAR.get(source)

    def open_end(limit: Optional[int]) -> bool:
        return limit is None or limit >= now or rolling

    start_spec = by_name.get("start_year")
    end_spec = by_name.get("end_year")
    if start_spec is not None and end_spec is not None:
        first = _int_or_none(start_spec.minimum)
        last = _int_or_none(end_spec.maximum)
        if first is not None and first <= MINIMUM_YEAR:
            first = None  # 1900 é o marcador genérico, não início de série
            placeholder = True
        else:
            placeholder = False
        if probed_end is not None and first is not None:
            return _entry("known", first, probed_end, "probed")
        if first is not None:
            if open_end(last):
                return _entry("known", first, None, "series_start")
            return _entry("known", first, last, "adapter_cap")
        # Sem início declarado: só dá para repetir o limite do formulário.
        if placeholder and last is not None and not open_end(last):
            return _entry("accepted", MINIMUM_YEAR, last, "form_limit")
        if placeholder:
            return _entry("accepted", MINIMUM_YEAR, None, "form_limit")
        if last is not None and not open_end(last):
            return _entry("accepted", None, last, "form_limit")
        return None

    anos = by_name.get("anos")
    if anos is not None:
        years = _years_of(anos)
        if years:
            gaps = len(years) != years[-1] - years[0] + 1
            end = None if open_end(years[-1]) else years[-1]
            return _entry("known", years[0], end, "allowed_years",
                          years=years if gaps else None)

    if source in SERIES_START:
        return _entry("known", SERIES_START[source], None, "series_start",
                      unit="date" if "start_date" in by_name else "year")
    return None
