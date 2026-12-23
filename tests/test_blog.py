from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
VOID_ELEMENTS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


class PageParser(HTMLParser):
    def __init__(self, path):
        super().__init__(convert_charrefs=True)
        self.root = ET.Element("document")
        self.stack = [self.root]
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        element = ET.SubElement(self.stack[-1], tag, dict(attrs))
        if tag not in VOID_ELEMENTS:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.stack[-1].tag != tag:
            raise ValueError(f"Unbalanced HTML: expected {self.stack[-1].tag}, got {tag}")
        self.stack.pop()

    def handle_data(self, data):
        element = self.stack[-1]
        if len(element):
            element[-1].tail = (element[-1].tail or "") + data
        else:
            element.text = (element.text or "") + data


def text(element):
    return " ".join("".join(element.itertext()).split())


def local_path(url):
    path = ROOT / unquote(urlparse(url).path).lstrip("/")
    return path / "index.html" if path.is_dir() else path


class BlogTests(unittest.TestCase):
    def setUp(self):
        self.feed = ET.parse(ROOT / "rss.xml").getroot()
        self.channel = self.feed.find("channel")
        self.blog = PageParser(ROOT / "blog" / "index.html").root

    def test_feed_contract_and_permanent_identifiers(self):
        self.assertEqual(self.feed.attrib["version"], "2.0")
        for field in ("title", "link", "description", "language"):
            self.assertTrue(self.channel.findtext(field))
        self_link = self.channel.find("{http://www.w3.org/2005/Atom}link")
        self.assertEqual(self_link.attrib["rel"], "self")
        self.assertEqual(local_path(self_link.attrib["href"]), ROOT / "rss.xml")
        items = self.channel.findall("item")
        self.assertTrue(items)
        guids = [item.findtext("guid") for item in items]
        self.assertTrue(all(guids))
        self.assertEqual(len(guids), len(set(guids)))
        dates = [parsedate_to_datetime(item.findtext("pubDate")) for item in items]
        self.assertTrue(all(date.tzinfo is not None for date in dates))
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertGreaterEqual(
            parsedate_to_datetime(self.channel.findtext("lastBuildDate")), max(dates)
        )
        origin = urlparse(self.channel.findtext("link"))
        for url in [self_link.attrib["href"]] + [item.findtext("link") for item in items]:
            parsed = urlparse(url)
            self.assertEqual(parsed.scheme, "https")
            self.assertEqual(parsed.netloc, origin.netloc)
            self.assertTrue(local_path(url).is_file(), url)

    def test_feed_matches_index_and_articles(self):
        cards = [
            article for article in self.blog.iter("article")
            if "post-card" in article.attrib.get("class", "").split()
        ]
        items = self.channel.findall("item")
        self.assertEqual(len(cards), len(items))
        for card, item in zip(cards, items):
            with self.subTest(post=item.findtext("title")):
                link = card.find("h2/a")
                self.assertEqual(text(link), item.findtext("title"))
                self.assertEqual(
                    urljoin(self.channel.findtext("link"), link.attrib["href"]),
                    item.findtext("link"),
                )
                summary = card.find("p[@class='post-excerpt']")
                self.assertEqual(text(summary), item.findtext("description"))
                article = PageParser(local_path(item.findtext("link"))).root
                self.assertEqual(text(article.find(".//h1")), item.findtext("title"))
                meta = article.find(".//meta[@name='description']")
                self.assertEqual(meta.attrib["content"], item.findtext("description"))
                published = parsedate_to_datetime(item.findtext("pubDate"))
                for page in (card, article):
                    timestamp = page.find(".//time").attrib["datetime"]
                    self.assertEqual(datetime.fromisoformat(timestamp), published)

    def test_feed_discovery_and_blog_resources_resolve(self):
        for file in ROOT.rglob("*.html"):
            if ".drafts" in file.relative_to(ROOT).parts:
                continue
            with self.subTest(page=file.relative_to(ROOT)):
                page = PageParser(file).root
                base = "https://example.test/" + file.relative_to(ROOT).as_posix()
                alternate = page.find(".//link[@type='application/rss+xml']")
                self.assertIsNotNone(alternate)
                self.assertEqual(alternate.attrib["rel"], "alternate")
                self.assertEqual(local_path(urljoin(base, alternate.attrib["href"])), ROOT / "rss.xml")
                blog_link = page.find(".//nav/a[.='Blog']")
                self.assertIsNotNone(blog_link)
                self.assertEqual(
                    local_path(urljoin(base, blog_link.attrib["href"])),
                    ROOT / "blog" / "index.html",
                )
                if file.parent != ROOT / "blog":
                    continue
                for element in page.iter():
                    target = element.attrib.get("href") or element.attrib.get("src")
                    if target and urlparse(target).netloc == "":
                        self.assertTrue(local_path(urljoin(base, target)).is_file(), target)


if __name__ == "__main__":
    unittest.main()
