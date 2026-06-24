from __future__ import annotations

import unittest

from worker import _extract_image_urls, _extract_title, _looks_like_product_url


class WorkerTests(unittest.TestCase):
    def test_product_url_heuristic_accepts_product_and_rejects_blog(self) -> None:
        self.assertTrue(_looks_like_product_url("https://example.com/products/awesome-item", "https://example.com"))
        self.assertFalse(_looks_like_product_url("https://example.com/blog/hello-world", "https://example.com"))

    def test_extract_title_prefers_h1_then_title_then_slug(self) -> None:
        self.assertEqual(
            _extract_title("<html><body><h1>  Awesome Product </h1></body></html>", "https://example.com/p/awesome"),
            "Awesome Product",
        )
        self.assertEqual(
            _extract_title("<html><head><title>Fallback Title</title></head></html>", "https://example.com/p/awesome"),
            "Fallback Title",
        )

    def test_extract_image_urls_reads_meta_and_img_sources(self) -> None:
        html = """
        <html>
          <head><meta property="og:image" content="/a.jpg"/></head>
          <body><img src="/b.jpg" srcset="/c.jpg 1x, /d.jpg 2x"></body>
        </html>
        """
        urls = _extract_image_urls(html, "https://example.com")
        self.assertIn("https://example.com/a.jpg", urls)
        self.assertIn("https://example.com/b.jpg", urls)
        self.assertIn("https://example.com/c.jpg", urls)


if __name__ == "__main__":
    unittest.main()
