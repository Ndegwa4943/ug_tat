import scrapy
import hashlib
import os
import datetime
import re
from urllib.parse import urlparse, unquote
import base64
from ug_tat.items import DocumentItem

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

        # Use the more specific XPath to find all the document containers
        document_items = response.xpath("//div[contains(@class,'link-template-widget') and .//img[contains(@class,'wpdm_icon')]]")

        if not document_items:
            self.logger.warning(f"No document containers found on {response.url}")
        
        for item in document_items:
            # Within each container, find the title and the link
            title = item.xpath(".//div[contains(@class, 'item-title')]//text()").get()
            link = item.xpath(".//a[contains(@class,'img-') and .//img[contains(@class,'wpdm_icon')]]/@href").get()

            if not link:
                continue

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

            # The slug should be based on a consistent part of the URL
            slug = self._get_slug_from_url(response.url)
            
            # Get the filename from the URL, which is a reliable extraction
            file_name = self._get_filename_from_url(full_link)

            # --- CRUCIAL FIX: Use the filename as a fallback for the title ---
            # If the title XPath failed, use the filename instead.
            if not title:
                title = file_name.replace('.pdf', '').replace('-', ' ').replace('_', ' ').strip().title()

            yield scrapy.Request(
                url=full_link,
                callback=self.parse_document_content,
                meta={
                    'title': title, 
                    'source_url': full_link,
                    'section': section,
                    'slug': slug,
                    'name': file_name
                }
            )
            
    def parse_document_content(self, response):
        """
        Processes the downloaded document content and populates the item.
        """
        from ug_tat.items import DocumentItem
        
        # Get data from the meta dictionary
        meta = response.meta
        file_name = meta.get('name')
        section = meta.get('section')
        title = meta.get('title')
        slug = meta.get('slug')
        
        # Compute the SHA-256 hash of the binary content
        source_file = response.body
        file_hash = hashlib.sha256(source_file).hexdigest()
        
        # Construct the full path string before encoding
        full_path_string = f'uganda.tat.{section}.{file_name}'
        
        # Base32 encode the ENTIRE path string as you requested
        base32_encoded_path = base64.b32encode(full_path_string.encode('utf-8')).decode('utf-8').lower()
        
        # Populate and yield the DocumentItem
        document_item = DocumentItem(
            url=response.url,
            scraper=self.name,
            version='Version One',
            name=file_name,
            timestamp=datetime.datetime.now(),
            path=base32_encoded_path,  # Now just the single encoded string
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
        """
        Extracts a valid slug from a URL.
        """
        parsed = urlparse(url).path.strip('/').split('/')
        if parsed and parsed[-1]:
            return parsed[-1]
        return 'no_slug'

    def _get_filename_from_url(self, url, title=None):
        """
        Extracts a filename from the URL, or uses the title as a fallback.
        """
        parsed = urlparse(url)
        # Unquote the path to handle URL-encoded characters
        path = unquote(parsed.path)

        # Extract the last part of the path as the filename
        filename = os.path.basename(path.strip('/'))

        # If we successfully extracted a filename from the path, add a .pdf extension.
        if filename:
            return filename + '.pdf'
        
        # If the path doesn't have a filename, try to use the title as a fallback.
        if title:
            # Use a regex to make the title a valid filename
            return re.sub(r'[^a-zA-Z0-9_.]', '_', title).strip('_') + '.pdf'
        
        return 'downloaded_file.pdf'