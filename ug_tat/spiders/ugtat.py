import scrapy
import hashlib
import os
import datetime
import re
from urllib.parse import urlparse, unquote

class TatSpider(scrapy.Spider):
    name = 'tat_spider'
    allowed_domains = ['tat.go.ug']
    start_urls = ['https://tat.go.ug/']

    def parse(self, response):
        """
        Parses the main page and finds links to the different sections.
        """
        self.logger.info('Starting to parse the main page...')

        # Find and follow links for fiscal years under the 'Rulings' menu
        rulings_links = response.xpath("//a[text()='Rulings']/ancestor::li//a[contains(text(), 'FY')]/@href").getall()
        for link in rulings_links:
            yield response.follow(link, self.parse_rulings_documents)

        # Find the 'Causelist' link and follow it
        causelist_link = response.xpath("//a[text()='Causelist']/@href").get()
        if causelist_link:
            yield response.follow(causelist_link, self.parse_final_documents)

        # Find the 'Notices' link and follow it
        notices_link = response.xpath("//a[text()='Notices']/@href").get()
        if notices_link:
            yield response.follow(notices_link, self.parse_final_documents)

    def parse_rulings_documents(self, response):
        """
        Parses the fiscal year pages to find the final document links.
        """
        self.logger.info(f"Parsing documents from {response.url}")
        
        next_layer_links = response.xpath("//div[contains(@class, 'elementor-widget-wrap')]//a[contains(@href, 'rulings')]/@href").getall()
        
        if next_layer_links:
            for link in next_layer_links:
                yield response.follow(link, self.parse_final_documents)
        else:
            yield from self.parse_final_documents(response)

    def parse_final_documents(self, response):
        """
        A general-purpose method to find and yield document links from any final page.
        """
        self.logger.info(f"Scraping final documents from {response.url}")

        # This new XPath finds all downloadable documents based on the `wpdm_icon` class
        pdf_links = response.xpath("//a[contains(@class,'img-') and .//img[contains(@class,'wpdm_icon')]]/@href").getall()

        if not pdf_links:
            self.logger.warning(f"No PDF links found on {response.url}")
        
        for link in pdf_links:
            full_link = response.urljoin(link)
            
            # Determine the section and slug
            if 'causelist' in response.url:
                section = 'causelist'
            elif 'notices' in response.url:
                section = 'notices'
            elif 'rulings' in response.url or 'misc' in response.url:
                section = 'rulings'
            else:
                section = 'other'

            slug = self._get_slug_from_url(response.url)

            # Extract the title and prepare the item for the next callback
            title = response.xpath(f"//a[@href='{link}']/text()").get()
            if not title:
                title = response.xpath(f"//a[@href='{link}']/preceding-sibling::div[contains(@class, 'wpdm_title')]/text()").get()

            yield scrapy.Request(
                url=full_link,
                callback=self.parse_document_content,
                meta={
                    'title': title, 
                    'source_url': full_link,
                    'section': section,
                    'slug': slug
                }
            )
            
    def parse_document_content(self, response):
        """
        Processes the downloaded document content and populates the item.
        """
        from ug_tat.items import DocumentItem
        
        # Extract metadata from the URL and meta data
        url_path = urlparse(response.url).path
        file_name = os.path.basename(url_path)
        
        # Get data from the meta dictionary
        meta = response.meta
        section = meta.get('section')
        title = meta.get('title')
        slug = meta.get('slug')
        
        # Compute the SHA-256 hash of the binary content
        source_file = response.body
        file_hash = hashlib.sha256(source_file).hexdigest()
        
        # Populate and yield the DocumentItem
        document_item = DocumentItem(
            url=response.url,
            scraper=self.name,
            version='Version One',
            name=file_name,
            timestamp=datetime.datetime.now(),
            path=f'uganda.tat.{section}',
            title=title.strip() if title else 'No Title',
            section=section,
            slug=slug,
            data={
                "country": "Uganda",
                "title": title.strip() if title else 'No Title',
                "document_type": section.capitalize(),
                "sha256": file_hash,
                "section": section,
                "slug": slug,
            },
            file_content_type=response.headers.get('Content-Type').decode('utf-8') if response.headers.get('Content-Type') else 'application/octet-stream',
            source_file=source_file
        )
        yield document_item

    def _get_slug_from_url(self, url):
        parsed = urlparse(url).path.strip('/').split('/')
        if parsed:
            return parsed[-1]
        return 'no_slug'