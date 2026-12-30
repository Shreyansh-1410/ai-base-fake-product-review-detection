import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Optional, Tuple

logger = logging.getLogger("reviewguard.http_client")

SCRAPER_API_ENDPOINT = "https://api.scraperapi.com/"


def get_scraper_api_key() -> str:
    """Returns the configured ScraperAPI key from environment (trimmed), or empty string."""
    return os.getenv("SCRAPER_API_KEY", "").strip()


def is_scraper_api_configured() -> bool:
    return bool(get_scraper_api_key())


def build_scraper_api_url(target_url: str, api_key: str, country_code: Optional[str] = None) -> str:
    """Builds a properly encoded ScraperAPI request URL targeting Indian e-commerce by default."""
    country = (country_code or os.getenv("SCRAPER_API_COUNTRY", "in")).strip() or "in"
    params = {
        "api_key": api_key,
        "url": target_url,
        "country_code": country,
    }
    return f"{SCRAPER_API_ENDPOINT}?{urllib.parse.urlencode(params)}"


def _get_scraper_api_timeout() -> float:
    raw = os.getenv("SCRAPER_API_TIMEOUT", "18.0").strip()
    try:
        val = float(raw)
        return max(3.0, min(val, 45.0))
    except ValueError:
        return 18.0


def fetch_page_html(
    url: str,
    headers: Dict[str, str],
    direct_timeout: float = 4.0,
) -> Tuple[Optional[str], str, bool]:
    """
    Fetches HTML for an e-commerce page.

    When SCRAPER_API_KEY is configured, routes the request through ScraperAPI with
    geo-targeting (country_code='in' by default) and reads the 'sa-final-url' header
    to preserve short-link redirects. Falls back cleanly to a direct request when
    SCRAPER_API_KEY is unset or if ScraperAPI fails.

    Returns:
        (html_or_none, resolved_url, used_scraper_api)
    """
    api_key = get_scraper_api_key()
    if api_key:
        proxy_url = build_scraper_api_url(url, api_key)
        timeout = _get_scraper_api_timeout()
        try:
            req = urllib.request.Request(
                proxy_url,
                headers={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as response:
                final_url = (
                    response.headers.get("sa-final-url")
                    or response.headers.get("SA-Final-Url")
                    or url
                )
                html = response.read().decode("utf-8", errors="ignore")
                return html, final_url, True
        except urllib.error.HTTPError as exc:
            # Never log proxy_url because it contains the API key query parameter
            logger.warning("ScraperAPI request returned HTTP %s for target host %s", exc.code, urllib.parse.urlparse(url).netloc)
        except Exception as exc:
            logger.warning("ScraperAPI request failed (%s) for target host %s", type(exc).__name__, urllib.parse.urlparse(url).netloc)

    # Direct fetch fallback (used locally or when ScraperAPI is not configured/unavailable)
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=direct_timeout) as response:
            final_url = response.geturl() or url
            html = response.read().decode("utf-8", errors="ignore")
            return html, final_url, False
    except Exception:
        return None, url, False
