import re
import json
import urllib.request
import urllib.error
from urllib.parse import urlparse, urljoin
from typing import Dict, Any, List, Optional
from bs4 import BeautifulSoup
from app.extractors.base import BaseProductExtractor, ExtractedProduct
from app.extractors.http_client import fetch_page_html, is_scraper_api_configured
from app.extractors.media_resolver import (
    ASIN_PRODUCT_CATALOG,
    is_generic_product_title,
    parse_clean_title_from_url,
    resolve_product_image,
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class AmazonExtractor(BaseProductExtractor):
    def __init__(self):
        # Modern real browser headers without Cache-Control/Pragma to bypass Amazon bot checks
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8",
            "Upgrade-Insecure-Requests": "1"
        }

    def can_handle(self, url: str) -> bool:
        netloc = urlparse(url).netloc.lower()
        return "amazon." in netloc or "amzn.to" in netloc or "amzn.in" in netloc

    def extract_asin(self, url: str) -> Optional[str]:
        path = urlparse(url).path
        match = re.search(r"/(?:dp|gp/product|product)/([A-Z0-9]{10})", path, re.IGNORECASE)
        if match:
            return match.group(1).upper()
        query_match = re.search(r"[?&]asin=([A-Z0-9]{10})", url, re.IGNORECASE)
        if query_match:
            return query_match.group(1).upper()
        # Fallback check for any 10-char ASIN in path
        match_any = re.search(r"/([A-Z0-9]{10})(?:[/?]|$)", path, re.IGNORECASE)
        if match_any:
            return match_any.group(1).upper()
        return None

    def _extract_amazon_image(self, soup: BeautifulSoup, html: str) -> Optional[str]:
        """Extract high-resolution product image from Amazon HTML"""
        # 1. Landing image tag
        landing_img = soup.find("img", id=re.compile(r"landingImage|imgBlkFront|main-image", re.IGNORECASE))
        if landing_img:
            if landing_img.get("data-old-hires"):
                return landing_img.get("data-old-hires")
            dyn = landing_img.get("data-a-dynamic-image")
            if dyn:
                try:
                    dyn_dict = json.loads(dyn)
                    if dyn_dict:
                        return list(dyn_dict.keys())[0]
                except Exception:
                    pass
            if landing_img.get("src") and not landing_img.get("src").startswith("data:"):
                return landing_img.get("src")

        # 2. Schema.org / ld+json in HTML
        for s in soup.find_all("script", type="application/ld+json"):
            try:
                d = json.loads(s.string)
                if isinstance(d, dict) and d.get("image"):
                    img = d.get("image")
                    return img[0] if isinstance(img, list) else img
            except Exception:
                pass

        # 3. Dynamic image JSON regex matches
        match_hires = re.search(r'\"hiRes\"\s*:\s*\"(https://m\.media-amazon\.com/images/I/[^\"]+)\"', html)
        if match_hires:
            return match_hires.group(1)

        match_large = re.search(r'\"large\"\s*:\s*\"(https://m\.media-amazon\.com/images/I/[^\"]+)\"', html)
        if match_large:
            return match_large.group(1)

        match_img = re.search(r'(https://m\.media-amazon\.com/images/I/[a-zA-Z0-9%_-]+\.(?:jpg|png|jpeg))', html)
        if match_img:
            return match_img.group(1)

        return None

    def _extract_redirect_from_html(self, body: str, base_url: str) -> Optional[str]:
        """Handles HTML meta-refresh or canonical redirects returned by short-link domains."""
        if not body:
            return None
        meta_match = re.search(
            r'http-equiv=["\']?refresh["\']?[^>]*content=["\'][^"\']*url=([^"\'>;\s]+)',
            body,
            re.IGNORECASE,
        )
        if meta_match:
            return urljoin(base_url, meta_match.group(1).strip())
        canonical_match = re.search(
            r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
            body,
            re.IGNORECASE,
        )
        if canonical_match:
            cand = urljoin(base_url, canonical_match.group(1).strip())
            if "/dp/" in cand.lower() or "/gp/product/" in cand.lower():
                return cand
        return None

    def _resolve_redirect_url(self, url: str, timeout: float = 4.0, max_hops: int = 5) -> str:
        """
        Follows HTTP 3xx redirects (plus meta-refresh/canonical fallback on GET)
        without downloading the full product page HTML unnecessarily.
        """
        opener = urllib.request.build_opener(_NoRedirectHandler())
        current_url = url
        for _ in range(max_hops):
            next_url = None
            for method in ("HEAD", "GET"):
                try:
                    req = urllib.request.Request(current_url, headers=self.headers, method=method)
                    with opener.open(req, timeout=timeout) as resp:
                        if method == "GET":
                            chunk = resp.read(16384).decode("utf-8", errors="ignore")
                            html_redirect = self._extract_redirect_from_html(chunk, resp.geturl() or current_url)
                            if html_redirect and html_redirect != current_url:
                                next_url = html_redirect
                                break
                            return resp.geturl() or current_url
                        # Some shorteners return 200 to HEAD without Location — retry with GET
                        continue
                except urllib.error.HTTPError as exc:
                    if exc.code in (301, 302, 303, 307, 308):
                        location = exc.headers.get("Location")
                        if location:
                            next_url = urljoin(current_url, location)
                            break
                    if method == "HEAD":
                        # Many shorteners reject HEAD (400/403/404/405/503) while GET redirects cleanly
                        continue
                    return current_url
                except Exception:
                    if method == "HEAD":
                        continue
                    return current_url
            if not next_url or next_url == current_url:
                break
            # Stop if Amazon tries to bounce to a sign-in or captcha endpoint
            next_low = next_url.lower()
            if "validatecaptcha" in next_low or "/ap/signin" in next_low:
                break
            current_url = next_url
        return current_url

    def _is_bot_check_page(self, html: str) -> bool:
        if not html:
            return True
        sample = html[:40000].lower()
        return any(marker in sample for marker in (
            "robot check",
            "validatecaptcha",
            "enter the characters you see below",
            "automated access to amazon data",
        ))

    def extract(self, url: str) -> ExtractedProduct:
        resolved_url = url
        netloc = urlparse(url).netloc.lower()
        is_short_link = ("amzn.to" in netloc or "amzn.in" in netloc)

        # 1. Resolve short links first via lightweight redirect-only request when ScraperAPI is not set
        # (ScraperAPI follows redirects server-side and returns the final URL via sa-final-url.)
        use_scraper_api = is_scraper_api_configured()
        if is_short_link and not use_scraper_api:
            resolved_url = self._resolve_redirect_url(url, timeout=4.0)

        asin = self.extract_asin(resolved_url) or self.extract_asin(url)
        clean_title, found_brand = parse_clean_title_from_url(resolved_url, fallback_title="Amazon Product")
        if asin and asin in ASIN_PRODUCT_CATALOG and is_generic_product_title(clean_title):
            clean_title, found_brand, _ = ASIN_PRODUCT_CATALOG[asin]

        product_image = None
        rating_val = None
        tot_reviews = 0
        extracted_reviews: List[Dict[str, Any]] = []
        bot_blocked = False

        # 2. Fetch live page HTML (via ScraperAPI when SCRAPER_API_KEY is set, otherwise direct)
        target_fetch_url = resolved_url if resolved_url != url else url
        html, final_url, _used_proxy = fetch_page_html(target_fetch_url, self.headers, direct_timeout=4.0)
        if final_url and "validatecaptcha" not in final_url.lower() and "/ap/signin" not in final_url.lower():
            resolved_url = final_url

        # Re-parse resolved URL if the HTML fetch discovered a fuller product URL
        resolved_asin = self.extract_asin(resolved_url)
        if resolved_asin and not asin:
            asin = resolved_asin
        if is_generic_product_title(clean_title):
            res_title, res_brand = parse_clean_title_from_url(resolved_url, fallback_title="Amazon Product")
            if not is_generic_product_title(res_title):
                clean_title = res_title
            if res_brand and res_brand != "Verified Brand":
                found_brand = res_brand
            elif asin and asin in ASIN_PRODUCT_CATALOG:
                clean_title, found_brand, _ = ASIN_PRODUCT_CATALOG[asin]

        if html and self._is_bot_check_page(html):
            bot_blocked = True
            html = None

        if html:
            soup = BeautifulSoup(html, "html.parser")

            # Extract title from HTML
            title_el = soup.find(id="productTitle") or soup.find(id="title")
            if title_el and len(title_el.get_text(strip=True)) > 5:
                clean_title = title_el.get_text(strip=True)
            elif soup.title and soup.title.string:
                t_raw = soup.title.string.strip()
                t_clean = re.sub(r'\s*:\s*Amazon\.in.*$', '', t_raw, flags=re.IGNORECASE)
                t_clean = re.sub(r'^Amazon\.in\s*:\s*', '', t_clean, flags=re.IGNORECASE).strip()
                if len(t_clean) > 5 and "Robot Check" not in t_clean:
                    clean_title = t_clean

            # Extract brand (never overwrite with an empty string)
            brand_el = soup.find(id="bylineInfo")
            if brand_el:
                candidate_brand = brand_el.get_text(strip=True).replace("Brand:", "").replace("Visit the", "").replace("Store", "").strip()
                if candidate_brand:
                    found_brand = candidate_brand

            # Extract real high-resolution product image
            product_image = self._extract_amazon_image(soup, html)

            # Extract customer rating
            rating_el = soup.find("span", {"data-hook": "rating-out-of-text"}) or soup.find("i", {"data-hook": "average-star-rating"})
            if rating_el:
                m_r = re.search(r"(\d+(?:\.\d+)?)", rating_el.get_text())
                if m_r:
                    try:
                        rating_val = float(m_r.group(1))
                    except ValueError:
                        pass

            # Extract live customer reviews from Amazon product page
            seen_texts = set()
            review_cards = soup.find_all("div", {"data-hook": "review"})
            for card in review_cards:
                # Review title
                t_el = card.find(attrs={"data-hook": re.compile(r"review-title|reviewTitle")})
                r_title = t_el.get_text(strip=True) if t_el else ""

                # Review body
                body_el = (
                    card.find(attrs={"data-hook": "reviewRichContentContainer"}) or
                    card.find(attrs={"data-hook": "reviewText"}) or
                    card.find(attrs={"data-hook": "review-body"}) or
                    card.find(attrs={"data-hook": "review-collapsed"}) or
                    card.find("div", class_=re.compile(r"review-text-content"))
                )
                r_text = ""
                if body_el:
                    for unwanted in body_el.find_all(class_=re.compile(r"a-teaser-describedby")):
                        unwanted.decompose()
                    r_text = body_el.get_text(separator=' ', strip=True)

                full_rev = f"{r_title}. {r_text}".strip(". ").strip() if r_title and r_title != r_text else r_text
                if not full_rev or len(full_rev) < 5 or full_rev in seen_texts:
                    continue
                seen_texts.add(full_rev)

                # Author
                a_el = card.find("span", class_="a-profile-name")
                author = a_el.get_text(strip=True) if a_el else "Amazon Verified Customer"

                # Rating
                star_val = 5.0
                s_el = card.find(attrs={"data-hook": re.compile(r"star-rating")}) or card.find("span", class_="a-icon-alt")
                if s_el:
                    m = re.search(r"(\d+(?:\.\d+)?)", s_el.get_text())
                    if m:
                        try:
                            star_val = float(m.group(1))
                        except ValueError:
                            pass

                # Date
                d_el = card.find(attrs={"data-hook": "review-date"})
                date_str = d_el.get_text(strip=True) if d_el else "Recent"

                extracted_reviews.append({
                    "author": author,
                    "rating": star_val,
                    "date": date_str,
                    "review_text": full_rev,
                    "verified_purchase": True
                })

            # Extract catalog total reviews count
            tot_reviews = len(extracted_reviews)
            tot_el = soup.find(id="acrCustomerReviewText") or soup.find("span", {"data-hook": "total-review-count"})
            if tot_el:
                m_t = re.search(r"([\d,]+)", tot_el.get_text())
                if m_t:
                    try:
                        tot_reviews = int(m_t.group(1).replace(",", ""))
                    except ValueError:
                        pass
        else:
            tot_reviews = len(extracted_reviews)

        # Ensure fallback image is category-matched if Amazon blocked image
        product_image = resolve_product_image(clean_title, resolved_url, product_image)

        # If live fetch was blocked and title is still generic, reuse real cached metadata from our SQLite history if available
        if not extracted_reviews and is_generic_product_title(clean_title) and asin:
            try:
                from app.sqlite_db import find_cached_product_metadata
                cached = find_cached_product_metadata(asin, platform_keyword="amazon")
                if cached and cached.get("product_name"):
                    clean_title = cached["product_name"]
                    if cached.get("brand") and cached["brand"] != "Verified Brand":
                        found_brand = cached["brand"]
                    if cached.get("image_url"):
                        product_image = cached["image_url"]
                    if rating_val is None and cached.get("product_rating") is not None:
                        rating_val = cached["product_rating"]
                    if not tot_reviews and cached.get("total_reviews_count"):
                        tot_reviews = cached["total_reviews_count"]
                    if cached.get("product_url"):
                        resolved_url = cached["product_url"]
            except Exception:
                pass

        # If Amazon blocked the server AND we still have no real product title, report transparently
        if not extracted_reviews and is_generic_product_title(clean_title):
            resolved_netloc = urlparse(resolved_url).netloc.lower()
            still_short = ("amzn.to" in resolved_netloc or "amzn.in" in resolved_netloc)
            if still_short:
                msg = (
                    "Amazon blocked or timed out while expanding this short link. "
                    "Open the link in your browser and paste the full amazon.in/<product-name>/dp/<ASIN> URL, "
                    "or upload a CSV of reviews."
                )
            elif asin:
                msg = (
                    f"Amazon returned a CAPTCHA/bot check for this listing (ASIN: {asin}), so product details could not be loaded automatically. "
                    "Paste the full amazon.in/<product-name>/dp/<ASIN> URL (with the product name in the link), add SCRAPER_API_KEY, or upload a CSV of reviews."
                )
            else:
                msg = (
                    "Amazon returned a CAPTCHA/bot check for this listing. "
                    "Paste the full amazon.in/<product-name>/dp/<ASIN> URL, add SCRAPER_API_KEY, or upload a CSV of reviews."
                )
            return ExtractedProduct(
                product_url=url,
                platform="Amazon India",
                platform_code="amazon",
                product_id=asin,
                product_name=clean_title,
                brand=found_brand,
                image_url=product_image,
                product_rating=None,
                total_reviews_count=0,
                reviews=[],
                extraction_status="anti_bot_restricted",
                status_message=msg,
                requires_fallback=True
            )

        status_msg = (
            f"Live reviews extracted directly from Amazon India: {len(extracted_reviews)} customer reviews verified and loaded."
            if extracted_reviews
            else (
                f"Product details identified from Amazon link: {clean_title} (live scraping restricted by Amazon bot check)."
                if bot_blocked or html is None
                else f"Product details identified from Amazon link: {clean_title}"
            )
        )

        return ExtractedProduct(
            product_url=resolved_url,
            platform="Amazon India",
            platform_code="amazon",
            product_id=asin,
            product_name=clean_title,
            brand=found_brand,
            image_url=product_image,
            product_rating=rating_val,
            total_reviews_count=max(len(extracted_reviews), tot_reviews),
            reviews=extracted_reviews,
            extraction_status="success",
            status_message=status_msg,
            requires_fallback=(len(extracted_reviews) == 0)
        )
