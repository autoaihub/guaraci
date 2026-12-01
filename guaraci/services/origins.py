"""Servidor de origem de cada base, quando a coleta depende de FTP.

O modo hospedado roda numa rede que pode fechar portas de saída. As bases
servidas por FTP (porta 21) são as primeiras a cair quando isso acontece, e o
mapa abaixo diz, pelo modo da fonte, qual servidor cada uma precisa alcançar.
"""

from __future__ import annotations

from typing import Dict, Optional

FTP_PORT = 21

# Modo da fonte (``SourceDescriptor.mode``) para o servidor FTP que ela usa.
FTP_HOST_BY_MODE: Dict[str, str] = {
    "datasus ftp": "ftp.datasus.gov.br",
    "datasus ftp file": "ftp.datasus.gov.br",
    "datasus ftp csv": "ftp.datasus.gov.br",
    "referencias ftp": "ftp2.datasus.gov.br",
    "mte ftp files": "ftp.mtps.gov.br",
}


def ftp_host(mode: Optional[str]) -> Optional[str]:
    """Servidor FTP de que a fonte depende, ou ``None`` se ela não usa FTP."""
    return FTP_HOST_BY_MODE.get((mode or "").strip().lower())
