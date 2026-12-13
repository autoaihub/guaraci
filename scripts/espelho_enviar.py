"""Envia o espelho para o servidor hospedado por SSH (precisa da VPN ligada).

Exemplos::

    python scripts/espelho_enviar.py --raiz C:/dados/espelho --dry-run
    python scripts/espelho_enviar.py --raiz C:/dados/espelho
    python scripts/espelho_enviar.py --raiz C:/dados/espelho --fontes siscan_csv,painel_oncologia

Só manda o que falta ou mudou, em lotes, e para antes se o envio deixar menos que a
reserva livre no disco do servidor. A conta e a porta vêm de ``GUARACI_SSH`` e
``GUARACI_SSH_PORT`` (como em ``deploy/hospedado/baixar-falhas.sh``) ou dos argumentos.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from guaraci.hosted.mirror_send import Remote, SendError, send  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raiz", required=True, help="Pasta local do espelho.")
    parser.add_argument("--destino", default=os.getenv("GUARACI_SSH", "sabia@10.10.20.12"))
    parser.add_argument("--porta", type=int, default=int(os.getenv("GUARACI_SSH_PORT", "9000")))
    parser.add_argument("--pasta-remota", default="~/guaraci-dados/espelho", help="Vira GUARACI_MIRROR_ROOT.")
    parser.add_argument("--fontes", help="Só estas fontes (vírgula).")
    parser.add_argument("--reserva-gb", type=float, default=20.0, help="Livre mínimo no servidor depois do envio.")
    parser.add_argument("--lote-gb", type=float, default=2.0)
    parser.add_argument("--dry-run", action="store_true", help="Só mostra o que seria enviado.")
    args = parser.parse_args(argv)

    remote = Remote(args.destino, args.porta, args.pasta_remota)
    sources = [s.strip() for s in args.fontes.split(",") if s.strip()] if args.fontes else None
    try:
        summary = send(
            Path(args.raiz),
            remote,
            sources=sources,
            reserve_bytes=int(args.reserva_gb * 1024**3),
            batch_bytes=int(args.lote_gb * 1024**3),
            dry_run=args.dry_run,
        )
    except SendError as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1
    print(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
