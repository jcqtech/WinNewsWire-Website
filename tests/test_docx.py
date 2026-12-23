import base64
from io import BytesIO
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from zipfile import ZipFile

from bs4 import BeautifulSoup
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import convert_docx as converter
import publish_blog as publisher


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def paragraph(text, style="Normal"):
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'


PICTURE = """<w:r><w:drawing><wp:inline><wp:docPr id="1" name="Photo" descr="Meaningful alt text"/>
<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="image1"/>
</pic:blipFill></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"""


def write_docx(path, body, image_type="image/png", image_data=PNG):
    with ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", f"""<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="png" ContentType="{image_type}"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""")
        archive.writestr("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="doc" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""")
        archive.writestr("word/document.xml", f"""<w:document
xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
<w:body>{body}</w:body></w:document>""")
        archive.writestr("word/_rels/document.xml.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="styles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="numbers" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>
<Relationship Id="image1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>
<Relationship Id="link1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://example.com/?a=1&amp;b=2" TargetMode="External"/>
<Relationship Id="mail" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="mailto:hello@example.com" TargetMode="External"/>
</Relationships>""")
        styles = [("Normal", "Normal"), ("Title", "Title"), ("Caption", "Caption")]
        styles += [(f"Heading{i}", f"Heading {i}") for i in range(1, 7)]
        archive.writestr("word/styles.xml",
                        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        + "".join(f'<w:style w:type="paragraph" w:styleId="{key}"><w:name w:val="{name}"/></w:style>'
                                  for key, name in styles) + "</w:styles>")
        archive.writestr("word/numbering.xml", """<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/></w:lvl>
<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/></w:lvl></w:abstractNum>
<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>""")
        archive.writestr("word/media/image1.png", image_data)


class DocxTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.source = self.folder / "sample.docx"
        self.site = self.folder / "site"
        self.site.mkdir()
        for name in ("blog", "assets", "css", "js", "privacy"):
            shutil.copytree(ROOT / name, self.site / name)
        for name in ("index.html", "download.html", "help.html", "rss.xml"):
            shutil.copy2(ROOT / name, self.site / name)
        shutil.copytree(ROOT / "scripts" / "templates", self.site / "scripts" / "templates")
        self.output = self.site / ".drafts" / "sample"

    def create(self, **kwargs):
        return converter.create_draft(self.source, self.output, root=self.site, **kwargs)

    def snapshot_live(self):
        return {p.relative_to(self.site): p.read_bytes() for p in self.site.rglob("*")
                if p.is_file() and ".drafts" not in p.parts}

    def test_headings_pictures_captions_links_and_publishing_handoff(self):
        write_docx(self.source, paragraph("A Word title", "Title")
                   + paragraph("A Unicode introduction: caf\u00e9 &amp; tea.")
                   + "".join(paragraph(f"Level {i}", f"Heading{i}") for i in range(1, 7))
                   + '<w:p><w:bookmarkStart w:id="1" w:name="target"/><w:r><w:t>Destination</w:t></w:r><w:bookmarkEnd w:id="1"/></w:p>'
                   + """<w:p><w:hyperlink r:id="link1"><w:r><w:rPr><w:b/></w:rPr><w:t>Web link</w:t></w:r></w:hyperlink>
<w:hyperlink r:id="mail"><w:r><w:t>Email</w:t></w:r></w:hyperlink>
<w:hyperlink w:anchor="target"><w:r><w:t>Jump</w:t></w:r></w:hyperlink></w:p>"""
                   + f"<w:p>{PICTURE}</w:p>" + paragraph("Figure 1: A caption", "Caption")
                   + f"<w:p><w:r><w:t>Prose alongside a floating image.</w:t></w:r>{PICTURE}</w:p>"
                   + """<w:p><w:pPr><w:pStyle w:val="Caption"/></w:pPr><w:r><w:t xml:space="preserve">Figure </w:t></w:r>
<w:fldSimple w:instr=" SEQ Figure "><w:r><w:t>2</w:t></w:r></w:fldSimple><w:r><w:t>: Another caption</w:t></w:r></w:p>""")
        before = self.snapshot_live()
        source_before = self.source.read_bytes()
        markdown, slug, warnings, update = self.create()
        self.assertFalse(update)
        self.assertEqual(self.source.read_bytes(), source_before)
        self.assertEqual(self.snapshot_live(), before)
        preview = self.output / "preview"
        post = BeautifulSoup((preview / "blog" / f"{slug}.html").read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(post.h1.get_text(), "A Word title")
        body = post.select_one(".post-content")
        self.assertIn("caf\u00e9 & tea", body.get_text())
        self.assertEqual([body.find(f"h{i}").get_text() for i in range(2, 7)],
                         [f"Level {i}" for i in range(1, 6)])
        self.assertEqual(len(body.find_all("h6")), 2)
        self.assertEqual(len(body.select("figure img")), 2)
        self.assertEqual(len(body.select("figure figcaption")), 2)
        self.assertEqual(body.select("figure figcaption")[1].get_text(), "Figure 2: Another caption")
        self.assertFalse(any("fldSimple" in warning for warning in warnings))
        self.assertIn("Prose alongside", body.get_text())
        self.assertEqual(body.select_one("a strong").get_text(), "Web link")
        self.assertIsNotNone(body.find("a", href="https://example.com/?a=1&b=2"))
        self.assertIsNotNone(body.find("a", href="mailto:hello@example.com"))
        self.assertIsNotNone(body.find("a", href="#target"))
        self.assertIsNotNone(body.find(id="target"))
        for image in body.find_all("img"):
            self.assertEqual(image["alt"], "Meaningful alt text")
            self.assertEqual((preview / image["src"].lstrip("/")).read_bytes(), PNG)
        self.assertEqual(len(list((markdown.parent / "media").iterdir())), 1)
        plan = publisher.build_plan(markdown, self.site)
        self.assertIn(self.site / "blog" / f"{slug}.html", plan.files)
        self.assertEqual(self.snapshot_live(), before)

    def test_lists_tables_and_no_title_style(self):
        body = paragraph("Introduction")
        for level, text in [(0, "One"), (1, "Nested"), (0, "Two")]:
            body += f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'
        body += "<w:tbl><w:tr><w:tc>" + paragraph("Cell") + "</w:tc></w:tr></w:tbl>"
        write_docx(self.source, body)
        self.create()
        post = BeautifulSoup((self.output / "preview" / "blog" / "sample.html").read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(post.h1.get_text(), "sample")
        self.assertIsNotNone(post.select_one(".post-content ol li ol li"))
        self.assertEqual(post.select_one(".post-content td").get_text(), "Cell")

    def test_picture_crops_are_applied_per_placement_in_preview_and_publisher(self):
        image = Image.new("RGB", (8, 8))
        image.putdata([(x * 30, y * 30, 0) for y in range(8) for x in range(8)])
        original = BytesIO()
        image.save(original, format="PNG")

        def picture(rect, width, height, placement="inline"):
            drawing = PICTURE.replace("wp:inline", "wp:" + placement)
            drawing = drawing.replace("<wp:docPr", f'<wp:extent cx="{width * 9525}" cy="{height * 9525}"/><wp:docPr')
            return "<w:p>" + drawing.replace("</pic:blipFill>", rect + "</pic:blipFill>") + "</w:p>"

        write_docx(self.source, picture('<a:srcRect l="25000" t="12500" r="12500" b="25000"/>', 120, 110)
                   + paragraph("A cropped picture", "Caption")
                   + picture('<a:srcRect r="50%"/>', 60, 120, "anchor")
                   + picture("<a:srcRect/>", 80, 80) + picture("<a:srcRect/>", 160, 160),
                   image_data=original.getvalue())
        markdown, slug, _, _ = self.create()
        preview = self.output / "preview"
        article = preview / "blog" / f"{slug}.html"
        post = BeautifulSoup(article.read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(post.select_one("figure figcaption").get_text(), "A cropped picture")
        pictures = post.select(".post-content img")
        self.assertEqual([(img.get("width"), img.get("height")) for img in pictures],
                         [("120", "110"), ("60", "120"), ("80", "80"), ("160", "160")])
        self.assertTrue(all(img["alt"] == "Meaningful alt text" for img in pictures))
        exported = [preview / img["src"].lstrip("/") for img in pictures]
        first, second, uncropped, repeated = exported
        self.assertEqual(uncropped, repeated)
        for path, box in ((first, (2, 1, 7, 6)), (second, (0, 0, 4, 8))):
            expected = image.crop(box)
            with Image.open(path) as actual:
                self.assertEqual(actual.size, expected.size)
                self.assertEqual(actual.convert("RGB").tobytes(), expected.tobytes())
        self.assertEqual(uncropped.read_bytes(), original.getvalue())
        plan = publisher.build_plan(markdown, self.site)
        published = BeautifulSoup(plan.files[self.site / "blog" / f"{slug}.html"], "html.parser")
        self.assertEqual(published.select_one("figure img")["width"], "120")
        for path in exported:
            self.assertEqual(plan.files[self.site / path.relative_to(preview)], path.read_bytes())

    def test_overwrite_is_explicit_atomic_and_restricted_to_generated_drafts(self):
        write_docx(self.source, paragraph("Original body"))
        self.create()
        markdown = self.output / "post.md"
        before = markdown.read_bytes()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.create()
        write_docx(self.source, paragraph("Changed body"))
        self.create(overwrite=True)
        self.assertNotEqual(markdown.read_bytes(), before)
        before = markdown.read_bytes()
        write_docx(self.source, f"<w:p>{PICTURE}</w:p>", image_type="image/x-emf")
        with self.assertRaisesRegex(ValueError, "Unsupported Word image"):
            self.create(overwrite=True)
        self.assertEqual(markdown.read_bytes(), before)
        (self.output / converter.MARKER).unlink()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.create(overwrite=True)
        with self.assertRaisesRegex(ValueError, "live site"):
            converter.create_draft(self.source, self.site / "blog", root=self.site, overwrite=True)

    def test_metadata_and_existing_post_preview(self):
        write_docx(self.source, paragraph("A revised welcome"))
        before = self.snapshot_live()
        markdown, slug, _, update = self.create(
            slug="welcome", title="Revised welcome", author="Editor", summary="Summary",
        )
        self.assertTrue(update)
        post = BeautifulSoup((self.output / "preview" / "blog" / "welcome.html").read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(post.h1.get_text(), "Revised welcome")
        self.assertIn("Editor", post.select_one(".post-meta").get_text())
        self.assertEqual(self.snapshot_live(), before)
        self.assertIsNotNone(publisher.build_plan(markdown, self.site, update=True))


if __name__ == "__main__":
    unittest.main()
