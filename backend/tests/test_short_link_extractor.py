import os
import unittest
from unittest.mock import MagicMock, patch
from app.extractors.media_resolver import (
    is_generic_product_title,
    parse_clean_title_from_url,
    resolve_product_image,
)
from app.extractors.flipkart_extractor import FlipkartExtractor
from app.extractors.amazon_extractor import AmazonExtractor
from app.extractors.http_client import build_scraper_api_url, fetch_page_html, is_scraper_api_configured
from app.extractors.manager import ExtractionManager


class TestShortLinkAndBrandExtractor(unittest.TestCase):
    """
    Unit tests for URL parsing, mobile short links, and brand extraction.
    """

    def setUp(self):
        self.fk_extractor = FlipkartExtractor()
        self.amz_extractor = AmazonExtractor()

    def test_flipkart_short_link_detection(self):
        url = "https://dl.flipkart.com/s/mPjUNUNNNN"
        self.assertTrue(self.fk_extractor.can_handle(url))

        title, brand = parse_clean_title_from_url(url)
        self.assertTrue(len(title) > 0)
        self.assertIn(brand, ["boAt", "CASIO", "Apple", "Verified Brand", "Verified Flipkart Seller"])

    def test_flipkart_short_link_casio_slug(self):
        url = "https://www.flipkart.com/casio-ga-140-1a1dr-g-shock-black-dial-resin-strap-analog-digital-watch-men/p/itmc317ad7d8cc8f"
        title, brand = parse_clean_title_from_url(url)
        self.assertIn("casio", title.lower())
        self.assertEqual(brand, "CASIO")

    def test_apple_raw_query_formatting(self):
        query = "iphone 17"
        title, brand = parse_clean_title_from_url(query)
        self.assertEqual(title, "Apple Iphone 17")
        self.assertEqual(brand, "Apple")

    def test_amazon_asin_catalog(self):
        asin_url = "https://www.amazon.in/dp/B0CHX1W1XY"
        title, brand = parse_clean_title_from_url(asin_url)
        self.assertIn("iPhone 15", title)
        self.assertEqual(brand, "Apple")

    def test_resolve_product_image(self):
        img_watch = resolve_product_image("Casio G-Shock Smartwatch", "https://example.com/watch")
        self.assertTrue(img_watch.startswith("http"))

        img_phone = resolve_product_image("Apple iPhone 15", "https://example.com/phone")
        self.assertTrue(img_phone.startswith("http"))

    def test_generic_title_detection(self):
        self.assertTrue(is_generic_product_title("Smart Consumer Product"))
        self.assertTrue(is_generic_product_title("Smart Consumer Product #B01234"))
        self.assertTrue(is_generic_product_title("Amazon Product"))
        self.assertFalse(is_generic_product_title("Apple iPhone 15 (128 GB)"))

    def test_amazon_short_link_uses_resolved_url_when_html_blocked(self):
        resolved = "https://www.amazon.in/Apple-iPhone-15-128-GB-Black/dp/B0CHX1W1XY"
        with patch.object(self.amz_extractor, "_resolve_redirect_url", return_value=resolved), \
             patch("urllib.request.urlopen", side_effect=TimeoutError("blocked")):
            result = self.amz_extractor.extract("https://amzn.in/d/abc1234")
        self.assertEqual(result.product_id, "B0CHX1W1XY")
        self.assertIn("iPhone 15", result.product_name)
        self.assertEqual(result.brand, "Apple")
        self.assertEqual(result.product_url, resolved)
        self.assertEqual(result.extraction_status, "success")
        self.assertIsNone(result.product_rating)

    def test_amazon_unresolvable_short_link_marks_anti_bot_restricted(self):
        short_url = "https://amzn.in/d/abc1234"
        with patch.object(self.amz_extractor, "_resolve_redirect_url", return_value=short_url), \
             patch("urllib.request.urlopen", side_effect=TimeoutError("blocked")):
            result = self.amz_extractor.extract(short_url)
        self.assertEqual(result.extraction_status, "anti_bot_restricted")
        self.assertTrue(result.requires_fallback)
        self.assertIsNone(result.product_rating)
        self.assertEqual(result.reviews, [])

        manager = ExtractionManager()
        manager.extractors = [self.amz_extractor]
        with patch.object(self.amz_extractor, "_resolve_redirect_url", return_value=short_url), \
             patch("urllib.request.urlopen", side_effect=TimeoutError("blocked")):
            managed = manager.extract_product(short_url)
        self.assertEqual(managed.extraction_status, "anti_bot_restricted")
        self.assertEqual(managed.reviews, [])

    def test_amazon_bot_check_detection(self):
        self.assertTrue(self.amz_extractor._is_bot_check_page("<html><title>Robot Check</title></html>"))
        self.assertTrue(self.amz_extractor._is_bot_check_page("Enter the characters you see below"))
        self.assertFalse(self.amz_extractor._is_bot_check_page("<h1 id='productTitle'>Sony Headphones</h1>"))

    def test_scraper_api_url_builder_and_header_resolution(self):
        built = build_scraper_api_url("https://amzn.in/d/abc1234", "dummy_test_key", "in")
        self.assertTrue(built.startswith("https://api.scraperapi.com/?"))
        self.assertIn("api_key=dummy_test_key", built)
        self.assertIn("country_code=in", built)
        self.assertIn("url=https%3A%2F%2Famzn.in%2Fd%2Fabc1234", built)

        fake_resp = MagicMock()
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.headers = {"sa-final-url": "https://www.amazon.in/Apple-iPhone-15-128-GB/dp/B0CHX1W1XY"}
        fake_resp.read.return_value = b"<html><h1 id='productTitle'>Apple iPhone 15 (128 GB) - Black</h1></html>"

        with patch.dict(os.environ, {"SCRAPER_API_KEY": "dummy_test_key"}), \
             patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
            self.assertTrue(is_scraper_api_configured())
            html, final_url, used_proxy = fetch_page_html("https://amzn.in/d/abc1234", {})
            self.assertTrue(used_proxy)
            self.assertEqual(final_url, "https://www.amazon.in/Apple-iPhone-15-128-GB/dp/B0CHX1W1XY")
            self.assertIn("Apple iPhone 15", html)
            called_url = mock_open.call_args[0][0].full_url
            self.assertTrue(called_url.startswith("https://api.scraperapi.com/?"))

    def test_amazon_extractor_with_scraper_api_short_link(self):
        fake_html = "<html><h1 id='productTitle'>Sony WH-1000XM4 Headphones</h1><span id='bylineInfo'>Brand: Sony</span></html>"
        resolved = "https://www.amazon.in/Sony-WH-1000XM4/dp/B08P12D1ZX"
        with patch.dict(os.environ, {"SCRAPER_API_KEY": "dummy_test_key"}), \
             patch("app.extractors.amazon_extractor.fetch_page_html", return_value=(fake_html, resolved, True)):
            result = self.amz_extractor.extract("https://amzn.in/d/abc1234")
        self.assertEqual(result.product_id, "B08P12D1ZX")
        self.assertEqual(result.product_name, "Sony WH-1000XM4 Headphones")
        self.assertEqual(result.brand, "Sony")
        self.assertEqual(result.product_url, resolved)
        self.assertEqual(result.extraction_status, "success")

    def test_resolve_redirect_falls_back_from_head_404_to_get(self):
        import urllib.error
        head_err = urllib.error.HTTPError("https://amzn.in/d/xyz", 404, "Not Found", {}, None)
        get_redir = urllib.error.HTTPError(
            "https://amzn.in/d/xyz",
            302,
            "Found",
            {"Location": "https://www.amazon.in/Apple-iPhone-16/dp/B0DGJHBX5Y"},
            None,
        )
        final_resp = MagicMock()
        final_resp.__enter__.return_value = final_resp
        final_resp.geturl.return_value = "https://www.amazon.in/Apple-iPhone-16/dp/B0DGJHBX5Y"
        final_resp.read.return_value = b"<html></html>"

        fake_opener = MagicMock()
        fake_opener.open.side_effect = [head_err, get_redir, final_resp, final_resp]
        with patch("urllib.request.build_opener", return_value=fake_opener):
            out = self.amz_extractor._resolve_redirect_url("https://amzn.in/d/xyz", timeout=2.0)
        self.assertEqual(out, "https://www.amazon.in/Apple-iPhone-16/dp/B0DGJHBX5Y")

    def test_amazon_uses_cached_metadata_when_bot_blocked(self):
        cached = {
            "product_name": "Apple iPhone 16 128 GB",
            "product_url": "https://www.amazon.in/dp/B0DGJHBX5Y",
            "brand": "Apple",
            "image_url": "https://example.com/iphone16.jpg",
            "product_rating": 4.6,
            "total_reviews_count": 120,
        }
        with patch.object(self.amz_extractor, "_resolve_redirect_url", return_value="https://www.amazon.in/dp/B0DGJHBX5Y"), \
             patch("app.extractors.amazon_extractor.fetch_page_html", return_value=("Robot Check", "https://www.amazon.in/dp/B0DGJHBX5Y", False)), \
             patch("app.sqlite_db.find_cached_product_metadata", return_value=cached):
            result = self.amz_extractor.extract("https://amzn.in/d/somecode")
        self.assertEqual(result.product_name, "Apple iPhone 16 128 GB")
        self.assertEqual(result.brand, "Apple")
        self.assertEqual(result.product_rating, 4.6)
        self.assertEqual(result.extraction_status, "success")


if __name__ == "__main__":
    unittest.main()
