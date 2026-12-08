"""Códigos de país aceitos pelas fontes internacionais (ISO 3166 e M49 da ONU).

As APIs falam códigos diferentes: OMS e Banco Mundial usam ISO alfa-3, a base dos ODS
da ONU usa o M49 numérico. A tabela abaixo cobre os países mais úteis para comparar com
o Brasil e com Cabo Verde (lusófonos e vizinhos de região); fora dela, um código alfa-3
segue direto para OMS e Banco Mundial, e a ONU exige o M49 numérico.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Tuple

__all__ = ["DEFAULT_COUNTRIES", "normalize_alpha3", "to_m49"]

#: Padrão das fontes: Brasil e Cabo Verde, para as séries servirem de comparação.
DEFAULT_COUNTRIES: Tuple[str, ...] = ("BRA", "CPV")

# alfa-2, alfa-3, M49
_TABLE: Tuple[Tuple[str, str, str], ...] = (
    ("BR", "BRA", "76"), ("CV", "CPV", "132"), ("AO", "AGO", "24"), ("MZ", "MOZ", "508"),
    ("GW", "GNB", "624"), ("ST", "STP", "678"), ("TL", "TLS", "626"), ("PT", "PRT", "620"),
    ("GQ", "GNQ", "226"), ("SN", "SEN", "686"), ("GM", "GMB", "270"), ("GN", "GIN", "324"),
    ("MR", "MRT", "478"), ("MA", "MAR", "504"), ("ZA", "ZAF", "710"), ("NG", "NGA", "566"),
    ("AR", "ARG", "32"), ("UY", "URY", "858"), ("PY", "PRY", "600"), ("CL", "CHL", "152"),
    ("CO", "COL", "170"), ("PE", "PER", "604"), ("BO", "BOL", "68"), ("VE", "VEN", "862"),
    ("EC", "ECU", "218"), ("MX", "MEX", "484"), ("CU", "CUB", "192"), ("US", "USA", "840"),
    ("CA", "CAN", "124"), ("ES", "ESP", "724"), ("FR", "FRA", "250"), ("GB", "GBR", "826"),
    ("DE", "DEU", "276"), ("IN", "IND", "356"), ("CN", "CHN", "156"),
)
_BY_A2: Dict[str, Tuple[str, str]] = {a2: (a3, m49) for a2, a3, m49 in _TABLE}
_BY_A3: Dict[str, str] = {a3: m49 for _, a3, m49 in _TABLE}
_BY_M49: Dict[str, str] = {m49: a3 for _, a3, m49 in _TABLE}


def _clean(codes: Sequence[str]) -> List[str]:
    return list(dict.fromkeys(str(code).strip().upper() for code in codes if str(code).strip()))


def normalize_alpha3(codes: Optional[Sequence[str]]) -> List[str]:
    """Lista de ISO alfa-3 (aceita alfa-2 e M49 da tabela); vazio devolve Brasil e Cabo Verde."""
    items = _clean(codes or [])
    if not items:
        return list(DEFAULT_COUNTRIES)
    result: List[str] = []
    for code in items:
        if code in _BY_A2:
            result.append(_BY_A2[code][0])
        elif code in _BY_M49:
            result.append(_BY_M49[code])
        elif re.fullmatch(r"[A-Z]{3}", code):
            result.append(code)
        else:
            raise ValueError(
                f"Código de país inválido: '{code}'. Use ISO alfa-3 (BRA, CPV) ou alfa-2 (BR, CV)."
            )
    return list(dict.fromkeys(result))


def to_m49(codes: Optional[Sequence[str]]) -> List[str]:
    """Lista de códigos M49 para a ONU (aceita alfa-2, alfa-3 da tabela e o próprio M49)."""
    items = _clean(codes or [])
    if not items:
        return [_BY_A3[code] for code in DEFAULT_COUNTRIES]
    result: List[str] = []
    for code in items:
        if code in _BY_A2:
            result.append(_BY_A2[code][1])
        elif code in _BY_A3:
            result.append(_BY_A3[code])
        elif re.fullmatch(r"\d{1,3}", code):
            result.append(str(int(code)))
        else:
            raise ValueError(
                f"País '{code}' fora da tabela interna: informe o código M49 numérico "
                "(por exemplo 76 para o Brasil, 132 para Cabo Verde)."
            )
    return list(dict.fromkeys(result))
