"""Monta o espelho dos dados de câncer numa máquina que alcança o FTP do DATASUS.

Exemplos (da raiz do repositório)::

    python scripts/espelho_montar.py --raiz C:/dados/espelho --fontes painel_oncologia
    python scripts/espelho_montar.py --raiz C:/dados/espelho --fontes siscan_csv --tabelas MAMOGRAFIA --anos 2023
    python scripts/espelho_montar.py --raiz C:/dados/espelho --fontes sim --desde 2015 --ufs PR,SP
    python scripts/espelho_montar.py --raiz C:/dados/espelho --relatorio

Cada fonte pode rodar num processo próprio ao mesmo tempo. Rodar de novo só baixa o
que falta ou mudou de tamanho na origem (``--forcar`` refaz tudo).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from guaraci.hosted import mirror_build as build  # noqa: E402

# Faixa de anos de cada fonte DBC; o teto é só um limite superior, a origem decide o que existe.
_RANGES = {"siscan": (2006, 2015), "painel_oncologia": (2013, 2030), "sim": (1996, 2030)}


def _csv(value: str | None) -> list[str] | None:
    return [item.strip() for item in value.split(",") if item.strip()] if value else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raiz", required=True, help="Pasta do espelho (fora dos repositórios).")
    parser.add_argument("--fontes", default="", help="siscan_csv,painel_oncologia,siscan,sim (vírgula).")
    parser.add_argument("--desde", type=int, help="Primeiro ano (padrão: o da fonte).")
    parser.add_argument("--ate", type=int, help="Último ano (padrão: o último publicado).")
    parser.add_argument("--anos", help="Anos explícitos, separados por vírgula (vale para siscan_csv).")
    parser.add_argument("--tabelas", help="Tabelas do siscan_csv, separadas por vírgula.")
    parser.add_argument("--grupos", help="Grupos das fontes DBC (CC,CM no siscan).")
    parser.add_argument("--ufs", help="UFs das fontes DBC (padrão: todas).")
    parser.add_argument("--forcar", action="store_true", help="Refaz partições já gravadas.")
    parser.add_argument("--relatorio", action="store_true", help="Só imprime os tamanhos do índice.")
    args = parser.parse_args(argv)

    root = Path(args.raiz)
    build.write_readme(root)
    if args.relatorio:
        print(json.dumps(build.size_report(root), indent=2, ensure_ascii=False))
        return 0

    for source in [s.strip() for s in args.fontes.split(",") if s.strip()]:
        if source == "siscan_csv":
            years = [int(y) for y in _csv(args.anos) or []] or None
            if args.desde or args.ate:
                years = list(range(args.desde or 2013, (args.ate or 2100) + 1))
            build.build_siscan_csv(root, tables=_csv(args.tabelas), years=years, force=args.forcar)
        elif source in _RANGES:
            first, last = _RANGES[source]
            build.build_dbc_source(
                root,
                source,
                years=range(args.desde or first, (args.ate or last) + 1),
                groups=_csv(args.grupos),
                states=_csv(args.ufs),
                force=args.forcar,
            )
        else:
            parser.error(f"Fonte sem espelho: {source}")
    print(json.dumps(build.size_report(root), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
