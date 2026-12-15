"""Serve o site estático do Bem-te-vi em ``/bem-te-vi`` no modo hospedado.

A pasta (``GUARACI_BEMTEVI_DIR``, na prática ``~/bem-te-vi/atual``, um link para a
versão publicada) é lida a cada requisição, então trocar o link publica a versão
nova sem reiniciar. JSON, JS, CSS, SVG e HTML saem em gzip quando o navegador
aceita; cada arquivo é comprimido uma vez e o resultado fica em memória, com
limite, para não pesar numa máquina de 4 GB (os cubos chegam a 26 MB crus e a
cerca de 1,7 MB comprimidos). O gzip não vale para o app inteiro, porque
comprimiria também os downloads grandes das coletas.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import mimetypes
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import Request
from fastapi.responses import FileResponse, RedirectResponse, Response

PREFIX = "/bem-te-vi"
COMPRESSIBLE = {".json", ".js", ".css", ".svg", ".geojson", ".html", ".txt", ".map"}
MIN_GZIP_BYTES = 1024
# Teto da memória dos arquivos comprimidos. Entrada maior que o teto não é guardada.
CACHE_LIMIT_BYTES = 48 * 1024 * 1024
# Arquivo com hash no nome nunca muda; o resto (index.html, data/) revalida por ETag.
_IMMUTABLE = re.compile(r"/assets/.+-[A-Za-z0-9_-]{8}\.(js|css|woff2?)$")
_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)

mimetypes.add_type("application/geo+json", ".geojson")
mimetypes.add_type("font/woff2", ".woff2")


def is_bemtevi_path(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + "/")


def csp_for(base_csp: str, html: Optional[bytes] = None) -> str:
    """CSP do caminho: ``blob:`` em ``img-src`` (exportação do gráfico em PNG),
    ``data:`` em ``font-src`` (o CSS do site embute uma woff2 em ``data:``) e,
    nas páginas HTML, o hash de cada ``<script>`` embutido (a pré-pintura do tema),
    em vez de liberar ``'unsafe-inline'`` nos scripts."""
    csp = base_csp.replace("img-src 'self' data:", "img-src 'self' data: blob:")
    csp = csp.replace("font-src 'self'", "font-src 'self' data:")
    if html:
        hashes: List[str] = []
        for match in _INLINE_SCRIPT.finditer(html.decode("utf-8", "replace")):
            # O parser HTML do navegador normaliza CRLF e CR soltos para LF antes do hash.
            script = match.group(1).replace("\r\n", "\n").replace("\r", "\n")
            digest = hashlib.sha256(script.encode("utf-8")).digest()
            hashes.append("'sha256-" + base64.b64encode(digest).decode("ascii") + "'")
        if hashes:
            csp = csp.replace("script-src 'self'", "script-src 'self' " + " ".join(hashes))
    return csp


class _GzipCache:
    """Cache em memória (LRU por bytes) do gzip de cada arquivo, uma compressão por versão."""

    def __init__(self, limit: int = CACHE_LIMIT_BYTES) -> None:
        self.limit = limit
        self._items: "OrderedDict[str, Tuple[Tuple[int, int], bytes]]" = OrderedDict()
        self._size = 0
        self._lock = threading.Lock()
        self._building: Dict[str, threading.Lock] = {}

    def get(self, path: Path, stamp: Tuple[int, int]) -> bytes:
        key = str(path)
        with self._lock:
            hit = self._items.get(key)
            if hit is not None and hit[0] == stamp:
                self._items.move_to_end(key)
                return hit[1]
            gate = self._building.setdefault(key, threading.Lock())
        with gate:  # quem chega junto espera a compressão em curso em vez de repeti-la
            with self._lock:
                hit = self._items.get(key)
                if hit is not None and hit[0] == stamp:
                    return hit[1]
            data = gzip.compress(path.read_bytes(), compresslevel=6, mtime=0)
            with self._lock:
                old = self._items.pop(key, None)
                if old is not None:
                    self._size -= len(old[1])
                if len(data) <= self.limit:
                    self._items[key] = (stamp, data)
                    self._size += len(data)
                    while self._size > self.limit and self._items:
                        _, (_, dropped) = self._items.popitem(last=False)
                        self._size -= len(dropped)
                self._building.pop(key, None)
            return data


class BemTeViSite:
    def __init__(self, root: Path, base_csp: str, cache_limit: int = CACHE_LIMIT_BYTES) -> None:
        self.root = root
        self.base_csp = base_csp
        self.cache = _GzipCache(cache_limit)

    def locate(self, rel: str) -> Tuple[bool, Optional[Path]]:
        """``(seguro, arquivo)``. Recusa ``..``, barra invertida, NUL e qualquer caminho
        que, resolvido, saia da pasta (inclusive por link simbólico)."""
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if any(p == ".." or "\\" in p or "\0" in p for p in parts):
            return False, None
        root = self.root.resolve()
        target = root.joinpath(*parts).resolve() if parts else root
        try:
            target.relative_to(root)
        except ValueError:
            return False, None
        if target.is_dir():
            target = target / "index.html"
        return True, (target if target.is_file() else None)

    def respond(self, request: Request, rel: str) -> Response:
        safe, target = self.locate(rel)
        if not safe:
            return Response("Not Found", status_code=404, media_type="text/plain")
        if target is None:
            last = rel.rstrip("/").rsplit("/", 1)[-1]
            if "." in last:  # pede um arquivo que não existe
                return Response("Not Found", status_code=404, media_type="text/plain")
            # SPA: caminho sem arquivo cai no index.html.
            _, target = self.locate("index.html")
            if target is None:
                return Response("Not Found", status_code=404, media_type="text/plain")
        stat = target.stat()
        suffix = target.suffix.lower()
        compress = (
            suffix in COMPRESSIBLE
            and stat.st_size >= MIN_GZIP_BYTES
            and "gzip" in request.headers.get("accept-encoding", "").lower()
        )
        is_html = suffix in {".html", ".htm"}
        html = target.read_bytes() if is_html else None
        csp = csp_for(self.base_csp, html)
        # A política entra no ETag: sem isso, o 304 de um arquivo que não mudou deixaria o
        # navegador com a CSP velha guardada do 200 antigo (RFC 9111, atualização do cache).
        policy = hashlib.sha256(csp.encode("utf-8")).hexdigest()[:8]
        etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}{"-gz" if compress else ""}-{policy}"'
        url = request.url.path
        headers = {
            "ETag": etag,
            "Cache-Control": (
                "public, max-age=31536000, immutable" if _IMMUTABLE.search(url) else "no-cache"
            ),
            "Vary": "Accept-Encoding",
            "Content-Security-Policy": csp,
        }
        sent = request.headers.get("if-none-match", "")
        if any(tag.strip().removeprefix("W/") == etag for tag in sent.split(",")):
            return Response(status_code=304, headers=headers)
        media = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if media.startswith("text/") or "json" in media or media.endswith("javascript"):
            media += "; charset=utf-8"
        if compress:
            headers["Content-Encoding"] = "gzip"
            return Response(
                self.cache.get(target, (stat.st_mtime_ns, stat.st_size)),
                media_type=media,
                headers=headers,
            )
        if html is not None:
            return Response(html, media_type=media, headers=headers)
        return FileResponse(target, media_type=media, headers=headers)

    @staticmethod
    def redirect(request: Request) -> Response:
        query = request.url.query
        return RedirectResponse(PREFIX + "/" + ("?" + query if query else ""), status_code=301)
