"""Site estático do Bem-te-vi em /bem-te-vi no modo hospedado, com uma pasta falsa."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from guaraci.api import main as api_main
from guaraci.hosted import bemtevi as bt

_ENV_KEYS = (
    "GUARACI_MODE",
    "GUARACI_SECRET_KEY",
    "GUARACI_OUTPUT_ROOT",
    "GUARACI_DB_PATH",
    "GUARACI_COOKIE_SECURE",
    "GUARACI_MIN_FREE_DISK_GB",
    "GUARACI_JANITOR_SECONDS",
    "GUARACI_ORIGIN_PROBE_SECONDS",
    "GUARACI_CAPTCHA",
    "GUARACI_BEMTEVI_DIR",
    "GUARACI_BEMTEVI_PUBLIC",
    "GUARACI_RATE_IP_PER_MINUTE",
    "GUARACI_RATE_BEMTEVI_PER_MINUTE",
)
INLINE = "document.documentElement.setAttribute('data-theme','light');"
INDEX = (
    "<!doctype html><html><head><script>" + INLINE + "</script>"
    '<script type="module" src="/assets/main-AMvkDCIP.js"></script></head>'
    "<body><div id=\"root\"></div></body></html>"
)
CUBE = json.dumps({"linhas": [[i, i * 2, "UF"] for i in range(2000)]})


def _site(tmp_path: Path) -> Path:
    root = tmp_path / "site"
    (root / "assets").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "index.html").write_text(INDEX, encoding="utf-8")
    (root / "assets" / "main-AMvkDCIP.js").write_text("console.log(1);" * 200, encoding="utf-8")
    (root / "assets" / "fonte-Dx4kXJAl.woff2").write_bytes(b"\x00woff" * 400)
    (root / "data" / "cubo.json").write_text(CUBE, encoding="utf-8")
    (root / "data" / "pequeno.json").write_text("{}", encoding="utf-8")
    (tmp_path / "segredo.txt").write_text("fora da pasta", encoding="utf-8")
    return root


def _boot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **extra: str):
    env = {
        "GUARACI_MODE": "hosted",
        "GUARACI_SECRET_KEY": "x" * 48,
        "GUARACI_OUTPUT_ROOT": str(tmp_path / "saidas"),
        "GUARACI_DB_PATH": str(tmp_path / "estado" / "guaraci.db"),
        "GUARACI_COOKIE_SECURE": "false",
        "GUARACI_MIN_FREE_DISK_GB": "0",
        "GUARACI_JANITOR_SECONDS": "3600",
        "GUARACI_ORIGIN_PROBE_SECONDS": "0",
        "GUARACI_CAPTCHA": "false",
        **extra,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    module = importlib.reload(api_main)
    return SimpleNamespace(module=module, runtime=module.runtime, client=TestClient(module.app))


@pytest.fixture
def make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    booted = []

    def start(**extra: str):
        app = _boot(tmp_path, monkeypatch, **extra)
        booted.append(app)
        return app

    yield start
    for app in booted:
        app.runtime.stop()
        app.runtime.db.close()
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    importlib.reload(api_main)


def test_not_mounted_without_variable_or_with_missing_folder(make, tmp_path: Path) -> None:
    assert make().client.get("/bem-te-vi/").status_code == 401  # nada montado: cai no login
    missing = make(GUARACI_BEMTEVI_DIR=str(tmp_path / "nao-existe"))
    assert missing.runtime.bemtevi is None
    assert missing.client.get("/bem-te-vi/").status_code == 401


def test_auth_me_exposes_bemtevi_url_only_when_mounted(make, tmp_path: Path) -> None:
    assert make().client.get("/auth/me").json()["bemtevi_url"] is None
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    assert app.client.get("/auth/me").json()["bemtevi_url"] == "/bem-te-vi/"


def test_front_has_header_link_and_context_links() -> None:
    static = Path(api_main.__file__).parent / "static"
    index = (static / "index.html").read_text(encoding="utf-8")
    app_js = (static / "app.js").read_text(encoding="utf-8")
    hosted_js = (static / "hosted.js").read_text(encoding="utf-8")
    assert 'id="topbar-bemtevi"' in index and 'href="/bem-te-vi/"' in index
    assert 'id="form-bemtevi"' in index
    for source, base in (("inca_rhc", "rhc"), ("painel_oncologia", "painel"), ("sim", "sim"), ("siscan_csv", "siscan")):
        assert f'{source}: "{base}"' in app_js
    assert "?a=cancer&b=" in app_js
    assert app_js.count("bemtevi_explore:") == 2  # pt e en
    assert "bemtevi_url" in hosted_js


def test_public_by_default_and_with_login_when_asked(make, tmp_path: Path) -> None:
    root = _site(tmp_path)
    app = make(GUARACI_BEMTEVI_DIR=str(root))
    page = app.client.get("/bem-te-vi/")
    assert page.status_code == 200 and "root" in page.text
    assert app.client.get("/sources").status_code == 401  # o resto continua fechado
    closed = make(GUARACI_BEMTEVI_DIR=str(root), GUARACI_BEMTEVI_PUBLIC="false")
    assert closed.client.get("/bem-te-vi/").status_code == 401
    assert closed.client.get("/bem-te-vi/data/cubo.json").status_code == 401


def test_redirect_without_slash_and_spa_fallback(make, tmp_path: Path) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    redirect = app.client.get("/bem-te-vi?uf=PR", follow_redirects=False)
    assert redirect.status_code == 301 and redirect.headers["location"] == "/bem-te-vi/?uf=PR"
    assert app.client.get("/bem-te-vi/graficos/dengue").text == INDEX  # sem arquivo: index.html
    assert app.client.get("/bem-te-vi/data/nao-existe.json").status_code == 404
    assert app.client.post("/bem-te-vi/").status_code in {401, 405}


def test_gzip_once_per_file_and_identity_otherwise(make, tmp_path: Path) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    gz = app.client.get("/bem-te-vi/data/cubo.json", headers={"Accept-Encoding": "gzip"})
    assert gz.headers["content-encoding"] == "gzip" and gz.headers["vary"] == "Accept-Encoding"
    assert json.loads(gz.content) == json.loads(CUBE)  # o cliente já descomprimiu
    assert int(gz.headers["content-length"]) < len(CUBE) / 3  # tamanho em trânsito
    plain = app.client.get("/bem-te-vi/data/cubo.json", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.text == CUBE
    small = app.client.get("/bem-te-vi/data/pequeno.json", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in small.headers
    font = app.client.get("/bem-te-vi/assets/fonte-Dx4kXJAl.woff2", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in font.headers
    # A segunda resposta sai do cache: o gzip é o mesmo objeto de bytes, sem nova compressão.
    cache = app.runtime.bemtevi.cache
    assert len(cache._items) >= 1
    before = {k: v[1] for k, v in cache._items.items()}
    app.client.get("/bem-te-vi/data/cubo.json", headers={"Accept-Encoding": "gzip"})
    assert all(cache._items[k][1] is v for k, v in before.items())


def test_gzip_cache_respects_limit_and_refreshes_on_change(tmp_path: Path) -> None:
    cache = bt._GzipCache(limit=20000)
    arq = tmp_path / "a.json"
    arq.write_text(CUBE, encoding="utf-8")
    first = cache.get(arq, (1, 1))
    assert cache.get(arq, (1, 1)) is first
    assert cache.get(arq, (2, 1)) is not first  # arquivo mudou: comprime de novo
    big = tmp_path / "b.json"
    big.write_bytes(__import__("os").urandom(40000))
    cache.get(big, (1, 1))
    assert cache._size <= 20000 and str(big) not in cache._items  # maior que o teto: não guarda


def test_etag_and_304(make, tmp_path: Path) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    gz = {"Accept-Encoding": "gzip"}
    first = app.client.get("/bem-te-vi/data/cubo.json", headers=gz)
    etag = first.headers["etag"]
    assert first.headers["cache-control"] == "no-cache" and "-gz-" in etag
    again = app.client.get("/bem-te-vi/data/cubo.json", headers={**gz, "If-None-Match": etag})
    assert again.status_code == 304 and not again.content
    weak = app.client.get("/bem-te-vi/data/cubo.json", headers={**gz, "If-None-Match": "W/" + etag})
    assert weak.status_code == 304
    # O ETag sem gzip é outro: quem não aceita gzip não recebe 304 de uma variante comprimida.
    other = app.client.get("/bem-te-vi/data/cubo.json", headers={"Accept-Encoding": "identity", "If-None-Match": etag})
    assert other.status_code == 200
    index = app.client.get("/bem-te-vi/")
    assert index.headers["cache-control"] == "no-cache"
    assert app.client.get("/bem-te-vi/", headers={"If-None-Match": index.headers["etag"]}).status_code == 304


def test_etag_follows_the_csp_and_304_carries_it(make, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    first = app.client.get("/bem-te-vi/")
    etag = first.headers["etag"]
    csp = first.headers["content-security-policy"]
    # O 304 também leva a política, junto com ETag, Cache-Control e Vary.
    cached = app.client.get("/bem-te-vi/", headers={"If-None-Match": etag})
    assert cached.status_code == 304
    assert cached.headers["content-security-policy"] == csp
    assert cached.headers["etag"] == etag
    assert cached.headers["cache-control"] == "no-cache" and cached.headers["vary"] == "Accept-Encoding"
    # ETag antigo (só mtime e tamanho, sem o sufixo da política) recebe 200 com a CSP atual.
    legacy = etag.rsplit("-", 1)[0] + '"'
    renewed = app.client.get("/bem-te-vi/", headers={"If-None-Match": legacy})
    assert renewed.status_code == 200 and renewed.headers["content-security-policy"] == csp
    # Mudou a política, com o mesmo arquivo: o ETag muda e o ETag velho recebe 200 com a CSP nova.
    real = bt.csp_for
    monkeypatch.setattr(bt, "csp_for", lambda base, html=None: real(base, html) + "; object-src 'none'")
    changed = app.client.get("/bem-te-vi/", headers={"If-None-Match": etag})
    assert changed.status_code == 200
    assert changed.headers["etag"] != etag
    assert changed.headers["content-security-policy"].endswith("; object-src 'none'")


def test_assets_with_hash_are_immutable(make, tmp_path: Path) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    for name in ("main-AMvkDCIP.js", "fonte-Dx4kXJAl.woff2"):
        response = app.client.get("/bem-te-vi/assets/" + name)
        assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert "javascript" in app.client.get("/bem-te-vi/assets/main-AMvkDCIP.js").headers["content-type"]


def test_csp_blob_only_under_bemtevi_and_hash_for_inline_script(make, tmp_path: Path) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    site = app.client.get("/bem-te-vi/").headers["content-security-policy"]
    assert "img-src 'self' data: blob:" in site
    assert "'unsafe-inline'" not in site.split("style-src")[0]  # scripts seguem sem unsafe-inline
    assert "script-src 'self' 'sha256-" in site
    asset = app.client.get("/bem-te-vi/assets/main-AMvkDCIP.js").headers["content-security-policy"]
    assert "blob:" in asset and "sha256-" not in asset
    for path in ("/", "/health", "/static/app.js"):
        csp = app.client.get(path).headers["content-security-policy"]
        assert "blob:" not in csp and "sha256-" not in csp
    # Só img-src e script-src mudam; o resto da política fica igual.
    base = app.client.get("/").headers["content-security-policy"]
    strip = lambda text: text.replace(" blob:", "").replace("font-src 'self' data:", "font-src 'self'")  # noqa: E731
    assert strip(site.split("script-src 'self'")[1].split(";")[1:].__repr__()) == strip(
        base.split("script-src 'self'")[1].split(";")[1:].__repr__()
    )


def test_csp_hash_normalizes_crlf_like_the_browser() -> None:
    import base64
    import hashlib

    body_crlf = "\r\nvar a = 1;\r\nvar b = 2;\rvar c = 3;\r\n"
    body_lf = "\nvar a = 1;\nvar b = 2;\nvar c = 3;\n"
    html = ("<html><script>" + body_crlf + "</script></html>").encode("utf-8")
    want = base64.b64encode(hashlib.sha256(body_lf.encode("utf-8")).digest()).decode("ascii")
    csp = bt.csp_for("script-src 'self'; img-src 'self' data:", html)
    assert "'sha256-" + want + "'" in csp


def test_csp_font_src_gets_data_from_the_real_base_csp() -> None:
    from guaraci.hosted import runtime

    assert "font-src 'self' https://fonts.gstatic.com" in runtime._CSP
    csp = bt.csp_for(runtime._CSP)
    assert "font-src 'self' data: https://fonts.gstatic.com" in csp
    assert "font-src 'self' data:" not in runtime._CSP


def test_path_traversal_refused(make, tmp_path: Path) -> None:
    root = _site(tmp_path)
    app = make(GUARACI_BEMTEVI_DIR=str(root))
    for url in (
        "/bem-te-vi/%2e%2e/segredo.txt",
        "/bem-te-vi/..%2fsegredo.txt",
        "/bem-te-vi/data/%2e%2e/%2e%2e/segredo.txt",
        "/bem-te-vi/%5c..%5csegredo.txt",
    ):
        response = app.client.get(url)
        assert response.status_code == 404 and "fora da pasta" not in response.text, url
    site = app.runtime.bemtevi
    assert site.locate("../segredo.txt") == (False, None)
    assert site.locate("data/../../segredo.txt") == (False, None)
    assert site.locate("data/cubo.json")[1] == root / "data" / "cubo.json"


def test_symlink_out_of_folder_refused(make, tmp_path: Path) -> None:
    root = _site(tmp_path)
    try:
        (root / "data" / "fuga.json").symlink_to(tmp_path / "segredo.txt")
    except OSError:
        pytest.skip("sem permissão para link simbólico")
    app = make(GUARACI_BEMTEVI_DIR=str(root))
    assert app.client.get("/bem-te-vi/data/fuga.json").status_code == 404


def test_visit_is_counted_apart(make, tmp_path: Path) -> None:
    app = make(GUARACI_BEMTEVI_DIR=str(_site(tmp_path)))
    app.client.get("/bem-te-vi/")
    app.client.get("/bem-te-vi/data/cubo.json")
    app.client.get("/bem-te-vi/assets/main-AMvkDCIP.js")
    stats = app.runtime.tracker.stats(days=1)
    assert stats["bemtevi_visits"] == 1 and stats["visits"] == 0
    app.client.get("/")
    assert app.runtime.tracker.stats(days=1)["visits"] == 1


def test_bemtevi_reads_have_their_own_rate_bucket(make, tmp_path: Path) -> None:
    app = make(
        GUARACI_BEMTEVI_DIR=str(_site(tmp_path)),
        GUARACI_RATE_IP_PER_MINUTE="5",
        GUARACI_RATE_BEMTEVI_PER_MINUTE="30",
    )
    # Uma carga do painel com mais arquivos que o limite geral não esgota o Guaraci.
    for _ in range(12):
        assert app.client.get("/bem-te-vi/data/pequeno.json").status_code == 200
    assert app.client.get("/health").status_code == 200
    # O balde do Bem-te-vi também tem fim.
    codes = [app.client.get("/bem-te-vi/data/pequeno.json").status_code for _ in range(30)]
    assert 429 in codes

