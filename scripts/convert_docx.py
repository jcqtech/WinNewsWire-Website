#!/usr/bin/env python3
"""Convert a Word document into a reviewable draft, never a live post."""

import argparse
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import posixpath
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote
from uuid import uuid4
import webbrowser
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

try:
    import mammoth
    from bs4 import BeautifulSoup
    from PIL import Image, ImageOps
    import yaml
except ImportError as error:
    raise SystemExit(
        "Missing conversion dependency. Run: py -m pip install -r requirements.txt"
    ) from error

import publish_blog as publisher


ROOT = Path(__file__).resolve().parents[1]
MARKER = ".word-draft"
STYLE_MAP = "\n".join([
    "p[style-name='Title'] => h1.docx-title:fresh",
    "p[style-name='Caption'] => p.docx-caption:fresh",
    *[f"p[style-name='Heading {level}'] => h{min(level + 1, 6)}:fresh"
      for level in range(1, 7)],
])
IMAGE_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
    "image/webp": ".webp", "image/avif": ".avif", "image/svg+xml": ".svg",
    "image/x-icon": ".ico",
}
DRAWING_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
WORD_DRAWING_NS = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
PICTURE_NS = "{http://schemas.openxmlformats.org/drawingml/2006/picture}"
OFFICE_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
CONTENT_TYPE_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"
EMU_PER_PIXEL = 9525


def crop_fraction(value):
    return float(value[:-1]) / 100 if value.endswith("%") else int(value) / 100000


def crop_image(data, crop):
    try:
        with Image.open(BytesIO(data)) as original:
            if getattr(original, "is_animated", False):
                raise ValueError("Convert the animated picture to a still PNG before cropping it in Word.")
            image = ImageOps.exif_transpose(original)
            width, height = image.size
            left, top, right, bottom = crop
            box = (round(width * left), round(height * top),
                   round(width * (1 - right)), round(height * (1 - bottom)))
            cropped_width, cropped_height = box[2] - box[0], box[3] - box[1]
            if (min(cropped_width, cropped_height) <= 0
                    or cropped_width * cropped_height > Image.MAX_IMAGE_PIXELS):
                raise ValueError("The crop rectangle is empty or too large.")
            if min(crop) < 0 or image.mode in {"P", "PA"} or "transparency" in image.info:
                image = image.convert("RGBA")
            elif image.mode not in {"1", "L", "LA", "RGB", "RGBA", "I;16"}:
                image = image.convert("RGB")
            output = BytesIO()
            image.crop(box).save(output, format="PNG")
            return output.getvalue()
    except (OSError, OverflowError, ValueError, Image.DecompressionBombError) as error:
        raise ValueError(f"Unable to apply a Word picture crop: {error}") from error


def apply_picture_crops(document, part, original, content_types, replacements):
    pictures = []
    for fill in document.iter(PICTURE_NS + "blipFill"):
        rect, blip = fill.find(DRAWING_NS + "srcRect"), fill.find(DRAWING_NS + "blip")
        if rect is None or blip is None or not blip.get(OFFICE_REL_NS + "embed"):
            continue
        crop = tuple(crop_fraction(rect.get(side, "0")) for side in "ltrb")
        if any(crop):
            pictures.append((fill, rect, blip, crop))
    if not pictures:
        return False

    directory, name = posixpath.split(part)
    rel_path = posixpath.join(directory, "_rels", name + ".rels")
    relationships = ET.fromstring(original.read(rel_path))
    by_id = {rel.get("Id"): rel for rel in relationships}
    for fill, rect, blip, crop in pictures:
        rel = by_id.get(blip.get(OFFICE_REL_NS + "embed"))
        if (rel is None or rel.get("Type") != OFFICE_REL_NS[1:-1] + "/image"
                or rel.get("TargetMode") == "External"):
            raise ValueError("A cropped Word picture must be embedded in the document.")
        target = unquote(rel.get("Target", ""))
        source = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
        if source not in original.namelist():
            raise ValueError(f"Missing embedded picture: {target}")
        # A relationship can be shared by multiple placements with different crops.
        key = uuid4().hex
        relative = f"media/word-crop-{key}.png"
        cropped_part = posixpath.join(directory, relative)
        replacements[cropped_part] = crop_image(original.read(source), crop)
        ET.SubElement(content_types, CONTENT_TYPE_NS + "Override",
                      PartName="/" + cropped_part, ContentType="image/png")
        ET.SubElement(relationships, PACKAGE_REL_NS + "Relationship",
                      Id="crop" + key, Type=rel.get("Type"), Target=relative)
        blip.set(OFFICE_REL_NS + "embed", "crop" + key)
        fill.remove(rect)
    replacements[rel_path] = ET.tostring(relationships, encoding="utf-8")
    return True


def mark_picture_sizes(document, sizes):
    changed = False
    picture_path = f"{DRAWING_NS}graphic/{DRAWING_NS}graphicData/{PICTURE_NS}pic"
    for drawing in document.iter():
        if drawing.tag not in {WORD_DRAWING_NS + "inline", WORD_DRAWING_NS + "anchor"}:
            continue
        extent = drawing.find(WORD_DRAWING_NS + "extent")
        props = drawing.find(WORD_DRAWING_NS + "docPr")
        if extent is None or props is None or drawing.find(picture_path) is None:
            continue
        try:
            width, height = (int(extent.get(axis, "0")) for axis in ("cx", "cy"))
        except ValueError:
            continue
        if min(width, height) <= 0:
            continue
        # Mammoth exposes alt text but not drawing extents. Carry a per-placement
        # marker through conversion and restore the original alt text in the callback.
        alt = props.get("descr")
        if not alt or not alt.strip():
            alt = props.get("title", "")
        marker = "word-picture-" + uuid4().hex
        sizes[marker] = {
            "alt": alt, "class": "word-picture",
            "width": str(max(1, round(width / EMU_PER_PIXEL))),
            "height": str(max(1, round(height / EMU_PER_PIXEL))),
        }
        props.set("descr", marker)
        changed = True
    return changed


def prepare_document(source, sizes):
    """Keep cached field results, picture crops, and display sizes for conversion."""
    converted = BytesIO()
    field_tag = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}fldSimple"
    with ZipFile(source) as original, ZipFile(converted, "w") as archive:
        replacements = {}
        content_types = ET.fromstring(original.read("[Content_Types].xml"))
        cropped = False
        for part in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml"):
            if part not in original.namelist():
                continue
            document = ET.fromstring(original.read(part))
            changed = apply_picture_crops(document, part, original, content_types, replacements)
            cropped |= changed
            changed |= mark_picture_sizes(document, sizes)
            for parent in reversed(list(document.iter())):
                for child in list(parent):
                    if child.tag == field_tag:
                        index = list(parent).index(child)
                        parent.remove(child)
                        for offset, result in enumerate(child):
                            parent.insert(index + offset, result)
                        changed = True
            if changed:
                replacements[part] = ET.tostring(document, encoding="utf-8", xml_declaration=True)
        if cropped:
            replacements["[Content_Types].xml"] = ET.tostring(content_types, encoding="utf-8")
        for entry in original.infolist():
            data = replacements.pop(entry.filename) if entry.filename in replacements else original.read(entry)
            archive.writestr(entry, data)
        for name, data in replacements.items():
            archive.writestr(name, data)
    converted.seek(0)
    return converted


def convert_document(source, folder, *, title=None, slug=None, summary=None, author=None):
    images = {}
    sizes = {}

    @mammoth.images.img_element
    def convert_image(image):
        suffix = IMAGE_TYPES.get(image.content_type)
        if suffix is None:
            raise ValueError(
                f"Unsupported Word image type: {image.content_type}. "
                "In Word, replace it with a PNG or JPEG and try again."
            )
        with image.open() as stream:
            data = stream.read()
        name = hashlib.sha256(data).hexdigest()[:16] + suffix
        images[name] = data
        return {"src": "media/" + name, **sizes.get(image.alt_text, {})}

    with prepare_document(source, sizes) as stream:
        result = mammoth.convert_to_html(
            stream, style_map=STYLE_MAP, convert_image=convert_image,
            external_file_access=False,
        )
    soup = BeautifulSoup(result.value, "html.parser")
    document_title = soup.select_one(".docx-title")
    if document_title:
        title = title or document_title.get_text(" ", strip=True)
        # Preserve bookmarks pointing at the Word title.
        bookmarks = [anchor.extract() for anchor in document_title.find_all("a", id=True)]
        document_title.name = "p"
        document_title.clear()
        document_title.extend(bookmarks)
        document_title.attrs.pop("class", None)
    title = title or source.stem
    slug = slug if slug is not None else publisher.slugify(source.stem)
    if not slug or slug == "index" or publisher.slugify(slug) != slug:
        raise ValueError("Choose a slug containing lowercase letters, numbers, and hyphens (not 'index').")

    for caption in soup.select("p.docx-caption"):
        previous = caption.find_previous_sibling()
        following = caption.find_next_sibling()
        # Word can anchor a floating image in a paragraph that also contains prose.
        picture = next(
            (node for node in (previous, following)
             if node is not None and node.name == "p" and node.find("img")),
            None,
        )
        caption.attrs.pop("class", None)
        if picture is not None:
            figure = soup.new_tag("figure")
            picture.insert_after(figure)
            for image in list(picture.find_all("img")):
                # Keep linked pictures clickable.
                figure.append(image.parent.extract() if image.parent.name == "a" else image.extract())
            if not picture.get_text(strip=True) and not picture.find("img"):
                picture.decompose()
            caption.name = "figcaption"
            figure.append(caption.extract())

    metadata = {"title": title, "slug": slug}
    for key, value in (("summary", summary), ("author", author)):
        if value is not None:
            metadata[key] = value
    # Raw HTML in Markdown retains Word's nested lists, tables, links and captions
    # without a lossy second conversion. The existing publisher sanitizes it.
    markdown = "---\n" + yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False) + "---\n\n"
    markdown += str(soup) + "\n"
    path = folder / "post.md"
    path.write_text(markdown, encoding="utf-8")
    if images:
        (folder / "media").mkdir()
        for name, data in images.items():
            (folder / "media" / name).write_bytes(data)
    return path, slug, [message.message for message in result.messages]


def create_draft(source, output, *, root=ROOT, overwrite=False, **metadata):
    source, root = source.resolve(), root.resolve()
    if source.suffix.lower() != ".docx" or not source.is_file():
        raise ValueError("Choose an existing .docx file (save older .doc files as .docx in Word).")
    if output.is_symlink():
        raise ValueError("The draft output directory must not be a symlink.")
    output = output.resolve()
    if output.is_relative_to(root) and not output.is_relative_to(root / ".drafts"):
        raise ValueError("Drafts inside the repository must be stored under .drafts, not in live site folders.")
    if source.is_relative_to(output):
        raise ValueError("The draft output directory must not contain the source document.")
    if output.exists() and not (overwrite and (output / MARKER).is_file()):
        raise ValueError("Output already exists. Use a new folder, or --overwrite for a previously generated draft.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="word-draft-", dir=output.parent) as temporary:
        staging = Path(temporary) / "draft"
        staging.mkdir()
        markdown, slug, warnings = convert_document(source, staging, **metadata)
        preview = staging / "preview"
        preview.mkdir()
        for name in ("assets", "blog", "css", "js", "privacy"):
            shutil.copytree(root / name, preview / name)
        for page in root.glob("*.html"):
            shutil.copy2(page, preview / page.name)
        shutil.copy2(root / "rss.xml", preview / "rss.xml")
        (preview / "scripts" / "templates").mkdir(parents=True)
        shutil.copy2(
            root / "scripts" / "templates" / "post.html.tmpl",
            preview / "scripts" / "templates" / "post.html.tmpl",
        )
        update = (preview / "blog" / (slug + ".html")).exists()
        plan = publisher.build_plan(markdown, preview, update=update)
        publisher.apply_plan(plan)
        (staging / MARKER).write_text("Generated Word draft; safe to replace with --overwrite.\n", encoding="utf-8")
        backup = Path(temporary) / "previous"
        if output.exists():
            output.rename(backup)
        try:
            staging.rename(output)
        except OSError:
            if backup.exists():
                backup.rename(output)
            raise
    return output / "post.md", slug, warnings, update


def serve_preview(directory, slug, port, open_browser=False):
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        url = f"http://127.0.0.1:{server.server_port}/blog/{slug}.html"
        print(f"Review: {url}\nPress Ctrl+C to stop the local preview.", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path)
    parser.add_argument("--output", type=Path, help="Draft folder; defaults to .drafts/<document-slug>.")
    parser.add_argument("--overwrite", action="store_true", help="Replace a previously generated draft, including edits to post.md.")
    for field in ("title", "slug", "summary", "author"):
        parser.add_argument("--" + field)
    parser.add_argument("--serve", action="store_true", help="Serve the isolated preview on loopback until Ctrl+C.")
    parser.add_argument("--open", action="store_true", help="Also serve and open the preview in your browser.")
    parser.add_argument("--port", type=int, default=8000, help="Preview port (default 8000; 0 chooses a free port).")
    args = parser.parse_args(argv)
    try:
        output = args.output or ROOT / ".drafts" / (publisher.slugify(args.document.stem) or "post")
        markdown, slug, warnings, update = create_draft(
            args.document, output, overwrite=args.overwrite,
            **{field: getattr(args, field) for field in ("title", "slug", "summary", "author")},
        )
        for warning in warnings:
            print(f"Word conversion warning: {warning}", file=sys.stderr)
        print(f"Draft: {markdown}\nLive website and RSS unchanged.", flush=True)
        command = [sys.executable, str(ROOT / "scripts" / "publish_blog.py"), str(markdown)]
        if update:
            command.append("--update")
        print("After review, generate in the live worktree with:\n" + subprocess.list2cmdline(command))
        print("Then review/commit/push those files to deploy, or add --publish for automatic deployment.")
        if args.serve or args.open:
            serve_preview(markdown.parent / "preview", slug, args.port, args.open)
        else:
            print("View locally:\n" + subprocess.list2cmdline([
                sys.executable, "-m", "http.server", "8000", "--bind", "127.0.0.1",
                "--directory", str(markdown.parent / "preview"),
            ]))
            print(f"Then open http://127.0.0.1:8000/blog/{slug}.html")
        return 0
    except (OSError, ValueError, KeyError, BadZipFile, ET.ParseError) as error:
        print(f"Word conversion failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
