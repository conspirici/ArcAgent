import html2text
from bs4 import BeautifulSoup
from typing import Dict, Any

class ArtifactNormalizer:
    """
    Standardizes raw HTML artifacts before they enter any reasoning pipeline.
    Ensures that LLMs and capabilities only ever deal with clean, uniform data formats.
    """
    @staticmethod
    def normalize(raw_html: str, source_url: str) -> Dict[str, Any]:
        soup = BeautifulSoup(raw_html, "html.parser")
        
        # Extract key metadata
        title = soup.title.string if soup.title else ""
        meta_tags = {
            meta.get('name', meta.get('property')): meta.get('content') 
            for meta in soup.find_all('meta') 
            if meta.get('name') or meta.get('property')
        }
                     
        canonical = soup.find('link', rel='canonical')
        canonical_url = canonical['href'] if canonical else source_url
        
        # Convert structural HTML to Markdown for LLM consumption
        h2t = html2text.HTML2Text()
        h2t.ignore_links = False
        h2t.ignore_images = True
        h2t.body_width = 0 # No wrapping
        markdown_content = h2t.handle(raw_html)
        
        return {
            "source_url": source_url,
            "canonical_url": canonical_url,
            "title": title,
            "metadata": meta_tags,
            "markdown": markdown_content
        }
