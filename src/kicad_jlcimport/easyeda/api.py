"""EasyEDA/LCSC HTTP client using only urllib."""

import gzip
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.parse
import urllib.request
import warnings
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# DNS cache — avoids repeated lookups that can trigger CDN rate-limiting.
# Transparent to urllib: SNI, Host headers, and cert verification all still
# use the original hostname.
#
# Two layers:
#   1. In-memory dict — avoids re-resolving within a single session.
#   2. Persistent JSON file — falls back to last known good IPs when DNS
#      fails entirely (e.g. CDN blocking automated lookups).
# ---------------------------------------------------------------------------
_dns_cache: Dict[tuple, list] = {}
_original_getaddrinfo = socket.getaddrinfo


def _dns_cache_path() -> str:
    """Path to the persistent DNS cache file."""
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Preferences/kicad")
    elif sys.platform == "win32":
        base = os.path.join(os.environ.get("APPDATA", ""), "kicad")
    else:
        base = os.path.expanduser("~/.config/kicad")
    return os.path.join(base, "jlcimport_dns_cache.json")


def _load_dns_cache() -> dict:
    """Load the persistent DNS cache from disk."""
    try:
        with open(_dns_cache_path(), encoding="utf-8") as f:
            return json.loads(f.read())
    except (OSError, ValueError):
        return {}


def _save_dns_cache(cache: dict) -> None:
    """Persist the DNS cache to disk."""
    path = _dns_cache_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cache, f)
    except OSError:
        pass  # non-fatal — cache is best-effort


def _result_to_json(result: list) -> list:
    """Convert getaddrinfo result (list of tuples) to JSON-safe lists."""
    return [[fam, typ, proto, canon, list(addr)] for fam, typ, proto, canon, addr in result]


def _result_from_json(data: list) -> list:
    """Convert JSON lists back to getaddrinfo-style tuples."""
    return [(fam, typ, proto, canon, tuple(addr)) for fam, typ, proto, canon, addr in data]


def _cached_getaddrinfo(*args, **kwargs):
    key = (args, tuple(sorted(kwargs.items())))
    if key in _dns_cache:
        return _dns_cache[key]

    host = args[0] if args else ""
    try:
        result = _original_getaddrinfo(*args, **kwargs)
        _dns_cache[key] = result
        # Persist successful lookups keyed by hostname
        if host:
            disk = _load_dns_cache()
            disk[host] = _result_to_json(result)
            _save_dns_cache(disk)
        return result
    except socket.gaierror:
        # DNS failed — try the persistent cache
        if host:
            disk = _load_dns_cache()
            if host in disk:
                logger.debug("DNS lookup failed for %s, using cached address", host)
                result = _result_from_json(disk[host])
                _dns_cache[key] = result
                return result
        raise


socket.getaddrinfo = _cached_getaddrinfo

_CACERTS_PEM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cacerts.pem")

# Only the KiCad plugin loads the bundled cacerts.pem. KiCad's bundled Python
# can't see the OS certificate store, so it needs its own roots. Everywhere
# else (pip-installed CLI/GUI, the PyInstaller binaries) the OS store is used.
_USE_BUNDLED_CACERTS = False


def _bundled_ssl_context():
    """Context trusting only the bundled endpoint-specific root CAs."""
    import ssl

    if not os.path.isfile(_CACERTS_PEM):
        return None
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cafile=_CACERTS_PEM)
    except Exception:
        logger.debug("TLS: cacerts.pem exists but failed to load", exc_info=True)
        return None
    logger.debug("TLS: using bundled cacerts.pem")
    return ctx


def _truststore_ssl_context():
    """Context that verifies through the OS trust store via truststore."""
    import ssl

    try:
        import truststore
    except ImportError:
        return None
    try:
        ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        logger.debug("TLS: truststore available but failed to load", exc_info=True)
        return None
    logger.debug("TLS: using OS trust store via truststore")
    return ctx


def _populated_system_ssl_context():
    """System store context, but only when OpenSSL actually found CA certs."""
    import ssl

    try:
        ctx = ssl.create_default_context()
    except Exception:
        logger.debug("TLS: system certificate store unavailable", exc_info=True)
        return None
    if ctx.cert_store_stats().get("x509_ca", 0) == 0:
        logger.debug("TLS: system certificate store has no CA certificates loaded")
        return None
    logger.debug("TLS: using system certificate store")
    return ctx


def _certifi_ssl_context():
    """Context trusting certifi's Mozilla CA bundle, if certifi is installed."""
    import ssl

    try:
        import certifi
    except ImportError:
        return None
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        logger.debug("TLS: certifi available but failed to load", exc_info=True)
        return None
    logger.debug("TLS: using certifi CA bundle")
    return ctx


def _system_ssl_context():
    """System store context, even if OpenSSL found no CA certs up front."""
    import ssl

    try:
        ctx = ssl.create_default_context()
    except Exception:
        logger.debug("TLS: system certificate store unavailable", exc_info=True)
        return None
    logger.debug("TLS: using system certificate store")
    return ctx


def _make_ssl_context():
    """Create a verified SSL context from the best available CA source.

    Inside KiCad (after ``use_bundled_cacerts()``):
    1. Bundled cacerts.pem
    2. certifi
    3. System certificate store

    Everywhere else:
    1. OS trust store via truststore, if installed
    2. System certificate store, if OpenSSL found CA certificates
    3. certifi
    4. System certificate store, unconditionally

    Returns None only if no certificate source is usable.
    """
    if _USE_BUNDLED_CACERTS:
        sources = (_bundled_ssl_context, _certifi_ssl_context, _system_ssl_context)
    else:
        sources = (
            _truststore_ssl_context,
            _populated_system_ssl_context,
            _certifi_ssl_context,
            _system_ssl_context,
        )
    for source in sources:
        ctx = source()
        if ctx is not None:
            return ctx
    return None


_SSL_CTX = None
_SSL_CTX_INITIALIZED = False
_SSL_AVAILABLE = None  # None = not yet checked


def _check_ssl_available():
    """Check whether the ssl module can actually be imported."""
    global _SSL_AVAILABLE
    if _SSL_AVAILABLE is None:
        try:
            import ssl as _ssl_test  # noqa: F811,F401

            _SSL_AVAILABLE = True
        except ImportError:
            _SSL_AVAILABLE = False
            logger.debug("ssl module unavailable — will use curl fallback")
    return _SSL_AVAILABLE


def _get_ssl_ctx():
    global _SSL_CTX, _SSL_CTX_INITIALIZED
    if not _SSL_CTX_INITIALIZED:
        if _check_ssl_available():
            _SSL_CTX = _make_ssl_context()
        _SSL_CTX_INITIALIZED = True
    return _SSL_CTX


def use_bundled_cacerts() -> None:
    """Verify TLS against the bundled cacerts.pem instead of the OS store.

    Called by the KiCad plugin at load time, because KiCad's bundled Python
    can't read the OS certificate store. The CLI and standalone GUI never call
    it.
    """
    global _USE_BUNDLED_CACERTS, _SSL_CTX, _SSL_CTX_INITIALIZED
    _USE_BUNDLED_CACERTS = True
    _SSL_CTX = None
    _SSL_CTX_INITIALIZED = False


# ---------------------------------------------------------------------------
# curl subprocess fallback — used when the ssl module cannot be loaded
# (e.g. OpenSSL version mismatch inside an AppImage).
# ---------------------------------------------------------------------------
_CURL_PATH: Optional[str] = None


def _get_curl_path() -> Optional[str]:
    """Lazily resolve and cache the path to the curl binary."""
    global _CURL_PATH
    if _CURL_PATH is None:
        _CURL_PATH = shutil.which("curl") or ""
    return _CURL_PATH or None


class _CurlResponse:
    """Minimal file-like response wrapper around curl output."""

    def __init__(self, data: bytes, status: int = 200, url: str = ""):
        self._data = data
        self.status = status
        self.url = url

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def _curl_fetch(
    url: str, headers: dict = None, data: bytes = None, timeout: int = 30, insecure: bool = False
) -> _CurlResponse:
    """Fetch a URL using the system curl binary.

    Raises APIError on failure.
    """
    curl = _get_curl_path()
    if not curl:
        raise APIError("SSL module unavailable and curl not found on this system. Cannot make HTTPS requests.")
    # Write the HTTP status code to stderr via -w so it never gets
    # conflated with the response body on stdout.
    cmd = [curl, "-sS", "-L", "--max-time", str(timeout), "-o", "-", "-w", "%{stderr}%{http_code}"]
    if insecure:
        cmd.append("-k")
    if headers:
        for k, v in headers.items():
            cmd.extend(["-H", f"{k}: {v}"])
    if data is not None:
        cmd.extend(["-X", "POST", "--data-binary", "@-"])
    cmd.append("--")
    cmd.append(url)
    try:
        proc = subprocess.run(
            cmd,
            input=data,
            capture_output=True,
            timeout=timeout + 5,
        )
    except FileNotFoundError as e:
        raise APIError("curl binary not found") from e
    except subprocess.TimeoutExpired as e:
        raise APIError(f"curl timed out fetching {url}") from e

    body = proc.stdout
    stderr = proc.stderr.decode("utf-8", errors="replace").strip()

    # -w wrote the status code as the last token on stderr
    try:
        status = int(stderr.rsplit(None, 1)[-1]) if stderr else 0
    except (ValueError, IndexError):
        status = 0

    if proc.returncode != 0 or status == 0:
        raise APIError(f"curl error fetching {url}: {stderr}")

    if status >= 400:
        raise APIError(f"HTTP {status} fetching {url}")

    return _CurlResponse(body, status=status, url=url)


def validate_lcsc_id(lcsc_id: str) -> str:
    """Validate and normalize an LCSC part number.

    Raises ValueError if the ID doesn't match the expected C<digits> format.
    """
    lcsc_id = lcsc_id.strip().upper()
    if not lcsc_id.startswith("C"):
        lcsc_id = "C" + lcsc_id
    if not re.match(r"^C\d{1,12}$", lcsc_id):
        raise ValueError(f"Invalid LCSC part number: {lcsc_id}")
    return lcsc_id


EASYEDA_API = "https://easyeda.com/api"
EASYEDA_3D_BUCKET = "https://modules.easyeda.com/qAxj6KHrDKw4blvCG8QJPs7Y"
EASYEDA_3D_API = "https://easyeda.com/analyzer/api/3dmodel"

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


class APIError(Exception):
    """Raised when an API call fails."""

    pass


class SSLCertError(APIError):
    """Raised when TLS certificate verification fails.

    This is a subclass of APIError so existing ``except APIError`` handlers
    still work as a fallback.  UIs can catch ``SSLCertError`` first to show
    a targeted warning and offer an ``--insecure`` override.
    """

    pass


_allow_unverified = False


def allow_unverified_ssl():
    """Enable unverified HTTPS for the remainder of this process.

    Once called, ``_urlopen`` will skip certificate verification.  The flag
    is write-once (False → True) and never reset, so it is safe under the
    GIL without additional locking.
    """
    global _allow_unverified
    _allow_unverified = True


def _urlopen(req, timeout=30):
    """Open a URL with certificate verification.

    Uses the best available verified SSL context (bundled CAs → certifi →
    system store).  Falls back to unverified HTTPS **only** when no CA source
    could be loaded at all, and emits a warning each time this happens.

    When the ssl module is entirely unusable (e.g. OpenSSL version mismatch
    in an AppImage), falls back to the system curl binary.

    When a verified context *is* available but the remote certificate cannot
    be validated, raises ``SSLCertError`` so the UI layer can decide how to
    handle it (e.g. prompt the user or accept ``--insecure``).

    If ``allow_unverified_ssl()`` has been called, all requests use an
    unverified context regardless of ``_SSL_CTX``.
    """
    if not _check_ssl_available():
        # ssl module broken — use curl fallback
        url = req.full_url if hasattr(req, "full_url") else str(req)
        headers = dict(getattr(req, "headers", {})) if hasattr(req, "headers") else {}
        # Also include unredirected headers (set via add_header / add_unredirected_header)
        if hasattr(req, "unredirected_hdrs"):
            headers.update(req.unredirected_hdrs)
        data = getattr(req, "data", None)
        return _curl_fetch(url, headers=headers, data=data, timeout=timeout, insecure=_allow_unverified)

    import ssl

    if _allow_unverified:
        return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())

    ctx = _get_ssl_ctx()
    if ctx is not None:
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLCertVerificationError):
                raise SSLCertError(
                    f"TLS certificate verification failed: {e.reason}. "
                    "A proxy or firewall may be intercepting HTTPS traffic. "
                    "Use --insecure to bypass certificate checks."
                ) from e
            raise

    warnings.warn(
        "No TLS certificate source available — using unverified HTTPS. "
        "Run 'python -m kicad_jlcimport.easyeda.fetch_cacerts' to fix this.",
        stacklevel=2,
    )
    return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())


def _get_json(url: str) -> Any:
    """Fetch JSON from a URL."""
    req = urllib.request.Request(url, headers=_HEADERS)
    try:
        with _urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except APIError:
        raise  # curl fallback already wraps errors as APIError
    except urllib.error.HTTPError as e:
        raise APIError(f"HTTP {e.code} fetching {url}") from e
    except urllib.error.URLError as e:
        raise APIError(f"Network error fetching {url}: {e.reason}") from e
    return data


def fetch_component_uuids(lcsc_id: str) -> List[Dict[str, Any]]:
    """Get component UUIDs from LCSC part number.

    Returns list of dicts with 'component_uuid' keys.
    Last entry is footprint, earlier entries are symbol parts.
    """
    url = f"{EASYEDA_API}/products/{lcsc_id}/svgs"
    data = _get_json(url)
    if not data.get("success") or not data.get("result"):
        raise APIError(f"No component found for {lcsc_id}")
    return data["result"]


def fetch_component_data(uuid: str) -> Dict[str, Any]:
    """Get component shape data by UUID."""
    url = f"{EASYEDA_API}/components/{uuid}"
    data = _get_json(url)
    if not data.get("result"):
        raise APIError(f"No data for component UUID {uuid}")
    return data["result"]


JLCPCB_SEARCH_API = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"


def search_components(
    keyword: str, page: int = 1, page_size: int = 10, part_type: Optional[str] = None
) -> Dict[str, Any]:
    """Search JLCPCB parts library.

    Args:
        keyword: Search term
        page: Page number (1-based)
        page_size: Results per page
        part_type: Filter by "base" or "expand" (None = all)

    Returns dict with 'total' and 'results' list. Each result has:
        lcsc, name, model, brand, package, category, stock, type, price, description
    """
    payload = {
        "keyword": keyword,
        "currentPage": page,
        "pageSize": page_size,
    }
    if part_type:
        payload["componentLibraryType"] = part_type

    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        JLCPCB_SEARCH_API,
        data=data,
        headers={
            **_HEADERS,
            "Content-Type": "application/json",
            "Origin": "https://jlcpcb.com",
            "Referer": "https://jlcpcb.com/parts",
        },
    )
    try:
        with _urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except APIError:
        raise  # curl fallback already wraps errors as APIError
    except (urllib.error.HTTPError, urllib.error.URLError) as e:
        raise APIError(f"Search failed: {e}") from e

    page_info = raw.get("data") or {}
    page_info = page_info.get("componentPageInfo") or {}
    total = page_info.get("total", 0)
    items = page_info.get("list") or []

    results = []
    for item in items:
        prices = item.get("componentPrices", [])
        unit_price = prices[0]["productPrice"] if prices else None
        lcsc_code = item.get("componentCode", "")
        url = item.get("lcscGoodsUrl") or ""
        if not url and lcsc_code and not lcsc_code.startswith("C99"):
            url = f"https://www.lcsc.com/product-detail/{lcsc_code}.html"
        results.append(
            {
                "lcsc": lcsc_code,
                "name": item.get("componentName", ""),
                "model": item.get("componentModelEn", ""),
                "brand": item.get("componentBrandEn", ""),
                "manufacturer": item.get("componentBrandEn", ""),
                "package": item.get("componentSpecificationEn", ""),
                "category": item.get("componentTypeEn", ""),
                "stock": item.get("stockCount", 0),
                "type": "Basic" if item.get("componentLibraryType") == "base" else "Extended",
                "price": unit_price,
                "description": item.get("describe", ""),
                "url": url,
                "datasheet": item.get("dataManualUrl", ""),
            }
        )

    return {"total": total, "results": results}


LCEDA_SEARCH_API = "https://lceda.cn/api/eda/product/search"
PRO_LCEDA_SEARCH_BY_CODES_API = "https://pro.lceda.cn/api/v2/devices/searchByCodes"
SZLCSC_SEARCH_API = LCEDA_SEARCH_API
SZLCSC_ATTA_BASE = "https://atta.szlcsc.com"


def _parse_cn_stock(raw_stock: Any) -> int:
    """Safely parse stockNumber (string or int) from LCEDA search results."""
    if raw_stock is None:
        return 0
    try:
        return int(raw_stock)
    except (ValueError, TypeError):
        return 0


def _extract_cn_image(raw_image: Optional[str]) -> str:
    """Extract the first product image URL from LCEDA '<$>' delimited image string."""
    if not raw_image:
        return ""
    for part in raw_image.split("<$>"):
        url = part.strip()
        if url:
            return url
    return ""


def _extract_cn_datasheet(pdf_url: Optional[str]) -> str:
    """Resolve datasheet PDF URL from LCEDA pdfFileUrl field."""
    if not pdf_url:
        return ""
    if pdf_url.startswith(("http://", "https://")):
        return pdf_url
    if pdf_url.startswith("/"):
        return f"{SZLCSC_ATTA_BASE}{pdf_url}"
    return ""


def _fetch_cn_part_types(codes: List[str]) -> Dict[str, str]:
    """Batch-lookup Basic/Extended SMT library class via pro.lceda.cn.

    Best-effort helper: returns a mapping of ``{lcsc_code: "Basic" | "Extended"}``
    and falls back to an empty dict on any network or parse failure so the main
    search is never blocked.
    """
    if not codes:
        return {}

    data = json.dumps({"codes": codes}).encode("utf-8")
    req = urllib.request.Request(
        PRO_LCEDA_SEARCH_BY_CODES_API,
        data=data,
        headers={
            **_HEADERS,
            "Content-Type": "application/json",
            "Origin": "https://pro.lceda.cn",
            "Referer": "https://pro.lceda.cn/",
        },
    )
    try:
        with _urlopen(req, timeout=8) as resp:
            raw_bytes = resp.read()
            if raw_bytes[:2] == b"\x1f\x8b":
                raw_bytes = gzip.decompress(raw_bytes)
            raw = json.loads(raw_bytes.decode("utf-8"))
    except (APIError, urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
        logger.debug("Batch SMT part type lookup failed (non-fatal): %s", e)
        return {}

    part_types: Dict[str, str] = {}
    for item in raw.get("result") or []:
        if not isinstance(item, dict):
            continue
        attrs = item.get("attributes") or {}
        code = attrs.get("Supplier Part") or item.get("product_code") or ""
        if not code:
            continue
        part_class = str(attrs.get("JLCPCB Part Class") or "")
        part_types[code] = "Basic" if "basic" in part_class.lower() else "Extended"
    return part_types


def search_components_cn(keyword: str, page: int = 1, page_size: int = 50) -> Dict[str, Any]:
    """Search the domestic Chinese SZLCSC (立创商城) parts library.

    Uses the public LCEDA product search endpoint (``lceda.cn``) for live
    pricing, stock, images, and datasheets, then enriches Basic/Extended SMT
    part classification in a single batch call via ``pro.lceda.cn``.

    Uses the same return format as :func:`search_components` so callers can
    swap between international and Chinese endpoints transparently.

    Args:
        keyword: Search term.
        page: Logical page number (1-based).
        page_size: Desired number of results (1..100).

    Returns dict with 'total' and 'results' list (same schema as
    :func:`search_components`).
    """
    page_size = max(1, min(page_size, 100))
    body = urllib.parse.urlencode(
        {
            "keyword": keyword,
            "currPage": page,
            "pageSize": page_size,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        LCEDA_SEARCH_API,
        data=body,
        headers={
            **_HEADERS,
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": "https://lceda.cn",
            "Referer": "https://lceda.cn/",
        },
    )
    try:
        with _urlopen(req, timeout=15) as resp:
            raw_bytes = resp.read()
            if raw_bytes[:2] == b"\x1f\x8b":
                raw_bytes = gzip.decompress(raw_bytes)
            raw = json.loads(raw_bytes.decode("utf-8"))
    except APIError:
        raise
    except (urllib.error.HTTPError, urllib.error.URLError) as e:
        raise APIError(f"Search failed: {e}") from e
    except ValueError as e:
        raise APIError(f"Invalid JSON in CN search response: {e}") from e

    if raw.get("code") not in (None, 200) or raw.get("ok") is False:
        msg = raw.get("msg") or f"code {raw.get('code')}"
        raise APIError(f"Search failed: {msg}")

    search_result = raw.get("result") or {}
    total = search_result.get("total") or 0
    items = search_result.get("productList") or []

    codes = [item.get("code", "") for item in items if item.get("code")]
    part_types = _fetch_cn_part_types(codes)

    results = []
    for item in items[:page_size]:
        price_list = item.get("priceList") or []
        unit_price = price_list[0].get("price") if price_list else None

        lcsc_code = item.get("code") or ""
        product_id = item.get("id") or ""
        results.append(
            {
                "lcsc": lcsc_code,
                "name": item.get("name") or "",
                "model": item.get("model") or "",
                "brand": item.get("brandName") or "",
                "manufacturer": item.get("brandName") or "",
                "package": item.get("standard") or "",
                "category": item.get("catalogName") or "",
                "stock": _parse_cn_stock(item.get("stockNumber")),
                "type": part_types.get(lcsc_code, "Extended"),
                "price": unit_price,
                "currency": "¥",
                "description": item.get("name") or "",
                "url": f"https://item.szlcsc.com/{product_id}.html" if product_id else "",
                "datasheet": _extract_cn_datasheet(item.get("pdfFileUrl")),
                "image_url": _extract_cn_image(item.get("image")),
            }
        )

    return {"total": total, "results": results}


def filter_by_min_stock(results: list, min_stock: int) -> list:
    """Filter search results by minimum stock count.

    Args:
        results: List of result dicts from search_components()
        min_stock: Minimum stock threshold (0 means no filter)

    Returns filtered list (original list unchanged).
    """
    if min_stock <= 0:
        return list(results)
    return [r for r in results if r.get("stock") and r["stock"] >= min_stock]


def filter_by_type(results: list, part_type: str) -> list:
    """Filter search results by part type.

    Args:
        results: List of result dicts from search_components()
        part_type: "Basic", "Extended", or None/empty for all

    Returns filtered list (original list unchanged).
    """
    if not part_type:
        return list(results)
    return [r for r in results if r.get("type") == part_type]


def _is_allowed_image_host(hostname: Optional[str]) -> bool:
    """SSRF protection: check if hostname belongs to LCSC/SZLCSC/JLCPCB domains."""
    if not hostname:
        return False
    host = hostname.lower()
    return any(host == domain or host.endswith("." + domain) for domain in ("szlcsc.com", "lcsc.com", "jlcpcb.com"))


def fetch_product_image(lcsc_url: str, direct_image_url: str = "") -> Optional[bytes]:
    """Fetch product image. Returns image bytes or None.

    If *direct_image_url* is provided (e.g. from the CN search API's
    ``bigImageUrl``), it is fetched directly.
    Otherwise, *lcsc_url* is checked (if it's a direct image URL) or fetched as
    an HTML page and scraped for product image URLs.
    """
    if direct_image_url:
        img_bytes = _fetch_direct_image(direct_image_url)
        if img_bytes:
            return img_bytes

    if not lcsc_url:
        return None

    # Check if lcsc_url itself is a direct image URL
    url_lower = lcsc_url.split("?")[0].lower()
    if (
        url_lower.endswith((".jpg", ".jpeg", ".png", ".webp"))
        or "/upload/public/product/" in url_lower
        or "/images/lcsc/" in url_lower
    ):
        return _fetch_direct_image(lcsc_url)

    # Scrape HTML page if lcsc_url is a web page URL (e.g. item.szlcsc.com or lcsc.com)
    try:
        from urllib.parse import urlparse

        parsed = urlparse(lcsc_url)
        if not _is_allowed_image_host(parsed.hostname):
            return None
        if parsed.scheme not in ("http", "https"):
            return None
    except Exception:
        return None

    req = urllib.request.Request(
        lcsc_url,
        headers={
            "User-Agent": _UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en-US,en;q=0.8",
        },
    )
    try:
        with _urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, APIError):
        return None

    # Find product image URL on domestic or international LCSC CDN
    match = re.search(
        r'https://(?:assets\.lcsc\.com/images/lcsc/900x900|alimg\.szlcsc\.com/upload/public/product/(?:source|breviary))/[^\s"<>]+(?:\.jpg|\.png|\.webp)?',
        html,
    )
    if match:
        return _fetch_direct_image(match.group(0))

    return None


def _fetch_direct_image(image_url: str) -> Optional[bytes]:
    """Fetch an image directly from a CDN URL (e.g. alimg.szlcsc.com or assets.lcsc.com)."""
    if not image_url:
        return None
    try:
        from urllib.parse import urlparse

        parsed = urlparse(image_url)
        if not _is_allowed_image_host(parsed.hostname):
            return None
        if parsed.scheme not in ("http", "https"):
            return None
    except Exception:
        return None

    req = urllib.request.Request(
        image_url,
        headers={
            "User-Agent": _UA,
            "Accept": "image/jpeg,image/png,image/webp,image/*;q=0.8,*/*;q=0.5",
            "Accept-Language": "zh-CN,zh;q=0.9,en-US,en;q=0.8",
            "Referer": "https://item.szlcsc.com/",
        },
    )
    try:
        with _urlopen(req, timeout=10) as resp:
            return resp.read()
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, APIError):
        return None


def download_step(uuid_3d: str) -> Optional[bytes]:
    """Download STEP file binary for a 3D model UUID."""
    url = f"{EASYEDA_3D_BUCKET}/{uuid_3d}"
    req = urllib.request.Request(url, headers=_HEADERS)
    try:
        with _urlopen(req, timeout=60) as resp:
            data = resp.read()
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            return data
    except (urllib.error.HTTPError, urllib.error.URLError, APIError):
        return None


def download_wrl_source(uuid_3d: str) -> Optional[str]:
    """Download OBJ-like text source for WRL conversion."""
    url = f"{EASYEDA_3D_API}/{uuid_3d}"
    req = urllib.request.Request(url, headers=_HEADERS)
    try:
        with _urlopen(req, timeout=60) as resp:
            data = resp.read()
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            return data.decode("utf-8")
    except (urllib.error.HTTPError, urllib.error.URLError, APIError):
        return None


def _strip_cjk_parens(text: str) -> str:
    """Strip parenthesized CJK text from strings like 'UMW(友台半导体)'."""
    return re.sub(r"\([^\x00-\x7F]+\)", "", text).strip()


def fetch_full_component(lcsc_id: str, pre_fetched_uuids: Optional[List[Dict]] = None) -> Dict[str, Any]:
    """High-level: fetch all data needed for a component.

    Args:
        lcsc_id: LCSC part number.
        pre_fetched_uuids: Optional pre-fetched result from fetch_component_uuids().
            When provided, the initial UUID lookup is skipped (saves one HTTP call).

    Returns dict with keys:
        title, prefix, lcsc_id, datasheet,
        symbol_uuids, footprint_uuid,
        symbol_data (list of shape data dicts),
        footprint_data (shape data dict),
        description, manufacturer, manufacturer_part
    """
    lcsc_id = validate_lcsc_id(lcsc_id)
    uuids = pre_fetched_uuids if pre_fetched_uuids is not None else fetch_component_uuids(lcsc_id)

    # Last UUID is footprint, others are symbol parts
    footprint_uuid = uuids[-1]["component_uuid"]
    symbol_uuids = [u["component_uuid"] for u in uuids[:-1]]

    # Fetch footprint data (from the footprint UUID)
    fp_data = fetch_component_data(footprint_uuid)

    # Fetch symbol data (from first symbol UUID - contains packageDetail too)
    sym_data_list = []
    for suuid in symbol_uuids:
        sym_data_list.append(fetch_component_data(suuid))

    # Primary symbol data has the main metadata
    primary = sym_data_list[0] if sym_data_list else fp_data

    # Extract metadata from primary symbol's c_para
    c_para = {}
    if sym_data_list:
        c_para = primary.get("dataStr", {}).get("head", {}).get("c_para", {})

    # Fallback to footprint head c_para
    fp_c_para = fp_data.get("dataStr", {}).get("head", {}).get("c_para", {})

    prefix = c_para.get("pre", fp_c_para.get("pre", "U?"))
    if prefix.endswith("?"):
        prefix = prefix[:-1]

    datasheet = c_para.get("link", fp_c_para.get("link", ""))
    if datasheet and not datasheet.startswith("http"):
        datasheet = "https:" + datasheet if datasheet.startswith("//") else ""

    # 3D model UUID from footprint head
    uuid_3d = fp_data.get("dataStr", {}).get("head", {}).get("uuid_3d", "")

    return {
        "title": primary.get("title", fp_data.get("title", lcsc_id)),
        "prefix": prefix,
        "lcsc_id": lcsc_id,
        "datasheet": datasheet,
        "description": primary.get("description", ""),
        "package": c_para.get("package", fp_c_para.get("package", "")),
        "manufacturer": _strip_cjk_parens(c_para.get("Manufacturer", "")),
        "manufacturer_part": c_para.get("Manufacturer Part", ""),
        "symbol_uuids": symbol_uuids,
        "footprint_uuid": footprint_uuid,
        "symbol_data_list": sym_data_list,
        "footprint_data": fp_data,
        "uuid_3d": uuid_3d,
        "fp_origin_x": fp_data.get("dataStr", {}).get("head", {}).get("x", 0),
        "fp_origin_y": fp_data.get("dataStr", {}).get("head", {}).get("y", 0),
        "sym_origin_x": primary.get("dataStr", {}).get("head", {}).get("x", 0) if sym_data_list else 0,
        "sym_origin_y": primary.get("dataStr", {}).get("head", {}).get("y", 0) if sym_data_list else 0,
    }
