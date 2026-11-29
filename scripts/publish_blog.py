#!/usr/bin/env python3
"""Publish a Markdown file as a static WinNewsWire blog post."""

import argparse
import base64
import binascii
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from email.utils import format_datetime, parsedate_to_datetime
import hashlib
import html
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from string import Template
import tempfile
import unicodedata
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

try:
    import bleach
    from bs4 import BeautifulSoup
    import markdown
    import yaml
except ImportError as error:
    raise SystemExit(
        "Missing publishing dependency. Run: py -m pip install -r requirements.txt"
    ) from error


ROOT = Path(__file__).resolve().parents[1]
ATOM = "http://www.w3.org/2005/Atom"
CONTENT = "http://purl.org/rss/1.0/modules/content/"
START, END = "<!-- posts:start -->", "<!-- posts:end -->"
IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".ico"}
MEDIA_TYPES = IMAGE_TYPES | {".mp4", ".webm", ".ogg", ".mp3", ".wav", ".m4a"}
ATTACHMENT_TYPES = MEDIA_TYPES | {".pdf", ".txt", ".csv", ".zip"}
DATA_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
    "image/webp": ".webp", "image/avif": ".avif",
}
TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "a", "img", "figure", "figcaption",
    "strong", "em", "b", "i", "s", "del", "ins", "mark", "sub", "sup", "abbr",
    "ul", "ol", "li", "dl", "dt", "dd", "blockquote", "pre", "code", "kbd",
    "samp", "hr", "br", "div", "span", "table", "thead", "tbody", "tr", "th",
    "td", "caption", "details", "summary", "input", "video", "audio", "source",
}
ATTRIBUTES = {
    "*": ["id", "class", "title", "role", "aria-label"],
    "a": ["href", "rel"],
    "img": ["src", "alt", "width", "height", "loading"],
    "ol": ["start", "type"],
    "th": ["align", "colspan", "rowspan", "scope"],
    "td": ["align", "colspan", "rowspan"],
    "details": ["open"],
    "input": ["type", "checked", "disabled"],
    "video": ["src", "poster", "controls", "preload", "muted", "loop", "width", "height"],
    "audio": ["src", "controls", "preload"],
    "source": ["src", "type"],
}


@dataclass
class PublishPlan:
    files: dict[Path, bytes]
    title: str
    url: str


def plain(value):
    return " ".join(value.split())


def metadata_text(metadata, key, default=""):
    value = metadata.get(key, default)
    if not isinstance(value, str) or not plain(value):
        raise ValueError(f"Front matter '{key}' must be nonempty text.")
    if any(ord(char) < 32 and char not in "\t\r\n" for char in value):
        raise ValueError(f"Front matter '{key}' contains control characters.")
    return plain(value)


def read_markdown(source):
    if source.suffix.lower() not in {".md", ".markdown"}:
        raise ValueError("The input must be a .md or .markdown file.")
    lines = source.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    metadata = {}
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
        if end is None:
            raise ValueError("YAML front matter is missing its closing '---'.")
        try:
            metadata = yaml.safe_load("".join(lines[1:end]))
        except yaml.YAMLError as error:
            raise ValueError(f"Invalid YAML front matter: {error}") from error
        if not isinstance(metadata, dict):
            raise ValueError("YAML front matter must contain named fields.")
        unknown = set(metadata) - {"title", "summary", "description", "author", "date", "slug"}
        if unknown:
            raise ValueError(f"Unknown front matter fields: {', '.join(map(str, unknown))}")
        if "summary" in metadata and "description" in metadata:
            raise ValueError("Use either 'summary' or 'description', not both.")
        lines = lines[end + 1:]
    body = "".join(lines).strip()
    if not body:
        raise ValueError("The Markdown file has no post content.")
    return metadata, body


def slugify(value):
    ascii_text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def publication_date(value):
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, time(), timezone.utc)
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError("The date must be ISO 8601, e.g. 2026-11-28T15:00:00-08:00.") from error
        if len(value) == 10:
            result = result.replace(tzinfo=timezone.utc)
    else:
        raise ValueError("The date must be an ISO 8601 date or timestamp.")
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Publication timestamps must include a timezone.")
    return result.astimezone(timezone.utc).replace(microsecond=0)


def display_date(value):
    # Month names must not change with the publisher's OS locale.
    months = ("January February March April May June July August September October November December").split()
    return f"{months[value.month - 1]} {value.day}, {value.year}"


def validate_svg(data):
    try:
        svg = ET.fromstring(data, parser=ET.XMLParser(target=ET.TreeBuilder(insert_pis=True)))
    except ET.ParseError as error:
        raise ValueError(f"Invalid SVG image: {error}") from error
    allowed = {
        "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
        "text", "tspan", "title", "desc", "defs", "linearGradient", "radialGradient",
        "stop", "clipPath", "mask", "pattern", "symbol", "use", "marker",
    }
    if svg.tag.split("}")[-1] != "svg":
        raise ValueError("SVG images must have an <svg> root.")
    for element in svg.iter():
        if not isinstance(element.tag, str) or element.tag.split("}")[-1] not in allowed:
            raise ValueError("SVG images must be static: scripts, embedded HTML, and animations are not supported.")
        for key, value in element.attrib.items():
            name = key.split("}")[-1].lower()
            if (name.startswith("on") or name == "style"
                    or (name in {"href", "src"} and not value.startswith("#"))
                    or ("url(" in value.lower() and not re.fullmatch(r"url\(#[\w.-]+\)", value))):
                raise ValueError("SVG images cannot contain event handlers, inline styles, or external references.")
    # Do not copy document-level processing instructions or DTDs into the public asset.
    return ET.tostring(svg, encoding="utf-8", xml_declaration=True)


class Assets:
    def __init__(self, source, root, slug):
        self.source = source
        self.root = root
        self.directory = root / "assets" / "blog" / slug
        self.files = {}

    def rewrite(self, target, kind):
        url = urlsplit(target)
        if url.scheme == "data":
            if kind != "image":
                raise ValueError("Data URLs are supported only for embedded raster images.")
            match = re.fullmatch(r"data:([^;,]+);base64,([\s\S]+)", target)
            if not match or match[1] not in DATA_TYPES:
                raise ValueError("Embedded images must be base64 PNG, JPEG, GIF, WebP, or AVIF.")
            try:
                data = base64.b64decode(re.sub(r"\s+", "", match[2]), validate=True)
            except binascii.Error as error:
                raise ValueError("Invalid base64 image data.") from error
            if not data:
                raise ValueError("Embedded image data is empty.")
            name = "embedded" + DATA_TYPES[match[1]]
        elif url.scheme or url.netloc:
            if url.scheme not in ({"http", "https", "mailto"} if kind == "link" else {"http", "https"}):
                raise ValueError(f"Unsupported URL: {target}")
            if url.scheme in {"http", "https"} and not url.netloc:
                raise ValueError(f"HTTP URLs must include a hostname: {target}")
            return target
        elif not url.path:
            return target
        elif url.path.startswith("/"):
            path = (self.root / unquote(url.path).lstrip("/")).resolve()
            exists = path.is_file() or (kind == "link" and path.is_dir() and (path / "index.html").is_file())
            if not path.is_relative_to(self.root) or not exists:
                raise ValueError(f"Site resource does not exist: {target}")
            return target
        else:
            path = (self.source.parent / unquote(url.path)).resolve()
            if not path.is_relative_to(self.source.parent):
                raise ValueError(f"Local assets must stay inside the Markdown file's folder: {target}")
            if not path.is_file():
                raise ValueError(f"Local asset does not exist: {target}")
            name = path.name
            data = path.read_bytes()
        suffix = Path(name).suffix.lower()
        allowed = IMAGE_TYPES if kind == "image" else MEDIA_TYPES if kind == "media" else ATTACHMENT_TYPES
        if suffix not in allowed:
            raise ValueError(f"Unsupported local {kind} file type: {name}")
        if suffix == ".svg":
            data = validate_svg(data)
        digest = hashlib.sha256(data).hexdigest()[:16]
        filename = f"{digest}-{slugify(Path(name).stem) or 'asset'}{suffix}"
        destination = self.directory / filename
        if destination.exists() and destination.read_bytes() != data:
            raise ValueError(f"Refusing to overwrite an existing asset: {destination}")
        self.files[destination] = data
        return urlunsplit(("", "", "/" + quote(destination.relative_to(self.root).as_posix()), url.query, url.fragment))


def render_markdown(body, metadata, assets):
    rendered = markdown.markdown(
        body,
        extensions=[
            "extra", "sane_lists", "toc", "admonition", "pymdownx.superfences",
            "pymdownx.highlight", "pymdownx.tasklist", "pymdownx.details",
            "pymdownx.tilde", "pymdownx.mark",
        ],
        extension_configs={"pymdownx.highlight": {"css_class": "highlight", "guess_lang": False}},
    )
    soup = BeautifulSoup(rendered, "html.parser")
    for element in soup.select("script, style, iframe, object, embed, form"):
        element.decompose()
    first_heading = soup.find("h1")
    default_title = first_heading.get_text(" ", strip=True) if first_heading else assets.source.stem.replace("-", " ")
    title = metadata_text(metadata, "title", default_title)
    title_id = ""
    if first_heading and plain(first_heading.get_text(" ", strip=True)) == title:
        title_id = first_heading.get("id", "")
        first_heading.decompose()
    for heading in soup.find_all("h1"):
        heading.name = "h2"
    for element in soup.find_all(True):
        for attribute in ("href", "src", "poster"):
            target = element.get(attribute, "")
            scheme = urlsplit(target).scheme.lower()
            if scheme == "file" or (len(scheme) == 1 and target[1:2] == ":"):
                raise ValueError(f"Unsupported URL: {target}. Use an asset path relative to the Markdown file.")
    for cell in soup.find_all(["th", "td"]):
        alignment = re.fullmatch(r"text-align:\s*(left|center|right);?", cell.get("style", ""))
        if alignment:
            cell["align"] = alignment[1]
    for element in soup.find_all("input"):
        if element.get("type") == "checkbox":
            element["disabled"] = ""
        else:
            element.decompose()
    cleaned = bleach.clean(str(soup), tags=TAGS, attributes=ATTRIBUTES, protocols={"http", "https", "mailto", "data"}, strip=True)
    soup = BeautifulSoup(cleaned, "html.parser")
    for element in soup.find_all(["img", "video", "audio", "source", "a"]):
        attributes = ["href"] if element.name == "a" else ["src", "poster"] if element.name == "video" else ["src"]
        for attribute in attributes:
            if element.has_attr(attribute):
                kind = "link" if element.name == "a" else "image" if element.name == "img" or attribute == "poster" else "media"
                element[attribute] = assets.rewrite(element[attribute], kind)
        if element.name == "img":
            if not element.get("src"):
                raise ValueError("Images must have a supported, nonempty src URL.")
            element["loading"] = "lazy"
            if not element.has_attr("alt"):
                element["alt"] = ""
    if not soup.get_text(strip=True) and soup.find(["img", "video", "audio"]) is None:
        raise ValueError("The post has no publishable content after removing its title.")
    paragraph = next((p for p in soup.find_all("p") if p.get_text(strip=True)), None)
    default_summary = plain(paragraph.get_text(" ", strip=True)) if paragraph else title
    if len(default_summary) > 240:
        default_summary = default_summary[:237].rsplit(" ", 1)[0] + "..."
    summary_key = "description" if "description" in metadata else "summary"
    summary = metadata_text(metadata, summary_key, default_summary)
    return title, summary, str(soup), title_id


def feed_html(body, article_url):
    soup = BeautifulSoup(body, "html.parser")
    for element in soup.find_all(True):
        for attribute in ("href", "src", "poster"):
            if element.has_attr(attribute):
                element[attribute] = urljoin(article_url, element[attribute])
    return str(soup)


def build_plan(source, root=ROOT, update=False, now=None):
    root, source = root.resolve(), source.resolve()
    now = publication_date(now or datetime.now(timezone.utc))
    metadata, body = read_markdown(source)
    slug = metadata_text(metadata, "slug", slugify(source.stem))
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or slug == "index":
        raise ValueError("The slug must use lowercase letters, numbers, and hyphens, and cannot be 'index'.")
    tree = ET.parse(root / "rss.xml")
    channel = tree.getroot().find("channel")
    if channel is None:
        raise ValueError("rss.xml is missing its channel.")
    blog_url = channel.findtext("link", "")
    if urlsplit(blog_url).scheme != "https" or not blog_url.endswith("/blog/"):
        raise ValueError("The RSS channel link must be an absolute HTTPS URL ending in /blog/.")
    url = urljoin(blog_url, slug + ".html")
    output = root / "blog" / (slug + ".html")
    items = channel.findall("item")
    matches = [item for item in items if item.findtext("link") == url]
    if len(matches) > 1:
        raise ValueError(f"The RSS feed contains duplicate entries for {url}.")
    existing = matches[0] if matches else None
    if existing is not None and not output.is_file():
        raise ValueError("The existing feed entry has no article file.")
    if output.exists() and existing is None:
        raise ValueError(f"Refusing to overwrite a file not registered in the RSS feed: {output}")
    if existing is not None and not update:
        raise ValueError(f"Post '{slug}' already exists. Use --update to edit it without changing its GUID.")
    if existing is None and update:
        raise ValueError(f"Post '{slug}' does not exist. Omit --update to create it.")
    published = publication_date(metadata["date"]) if "date" in metadata else (
        parsedate_to_datetime(existing.findtext("pubDate")) if existing is not None else now
    )
    if published > now:
        raise ValueError("Future publication dates are not supported; run the publisher when the post should go live.")
    assets = Assets(source, root, slug)
    title, summary, rendered, title_id = render_markdown(body, metadata, assets)
    if existing is not None:
        old_page = BeautifulSoup(output.read_text(encoding="utf-8"), "html.parser")
        old_meta = old_page.select_one(".post-meta")
        old_time = old_meta.find("time") if old_meta else None
        if old_time is None:
            raise ValueError("The existing article is missing publication metadata.")
        old_time.extract()
        default_author = old_meta.get_text(" ", strip=True).lstrip("\u00b7 ").strip()
    else:
        default_author = "WinNewsWire"
    author = metadata_text(metadata, "author", default_author)
    template = Template((root / "scripts" / "templates" / "post.html.tmpl").read_text(encoding="utf-8"))
    page = template.substitute(
        title=html.escape(title), summary=html.escape(summary), author=html.escape(author),
        title_anchor=f' id="{html.escape(title_id)}"' if title_id else "",
        date_iso=published.isoformat(), date_display=display_date(published),
        body=rendered, year=str(now.year), url=html.escape(url),
    )
    item = ET.Element("item")
    guid = existing.find("guid") if existing is not None else None
    if existing is not None and (guid is None or not guid.text):
        raise ValueError("The existing RSS item is missing its permanent GUID.")
    for name, value in [
        ("title", title), ("link", url),
        ("guid", guid.text if guid is not None else f"urn:winnewswire:blog:{slug}"),
        ("pubDate", format_datetime(published, usegmt=True)), ("description", summary),
        (f"{{{CONTENT}}}encoded", feed_html(rendered, url)),
    ]:
        element = ET.SubElement(item, name)
        element.text = value
        if name == "guid":
            element.attrib.update(guid.attrib if guid is not None else {"isPermaLink": "false"})
    items = [entry for entry in items if entry is not existing] + [item]
    items.sort(key=lambda entry: parsedate_to_datetime(entry.findtext("pubDate")), reverse=True)

    index = (root / "blog" / "index.html").read_text(encoding="utf-8")
    if index.count(START) != 1 or index.count(END) != 1 or index.index(END) < index.index(START):
        raise ValueError("blog/index.html must contain one ordered posts:start/posts:end marker pair.")
    start, end = index.index(START) + len(START), index.index(END)
    fragment = BeautifulSoup(index[start:end], "html.parser")
    cards = {}
    for card in fragment.select("article.post-card"):
        link = card.select_one("h2 a[href]")
        if link is None:
            raise ValueError("An existing post card has no article link.")
        key = urljoin(blog_url, link["href"])
        if key in cards:
            raise ValueError(f"Duplicate post card: {key}")
        cards[key] = str(card)
    if set(cards) != {entry.findtext("link") for entry in channel.findall("item")}:
        raise ValueError("The blog index and RSS feed disagree. Repair their entries before publishing.")
    cards[url] = (
        '      <article class="card post-card">\n'
        f'        <p class="post-meta"><time datetime="{published.isoformat()}">{display_date(published)}</time> &middot; {html.escape(author)}</p>\n'
        f'        <h2><a href="{slug}.html">{html.escape(title)}</a></h2>\n'
        f'        <p class="post-excerpt">{html.escape(summary)}</p>\n'
        f'        <p><a href="{slug}.html">Read the post &rarr;</a></p>\n'
        '      </article>'
    )
    index = index[:start] + "\n" + "\n".join(cards[entry.findtext("link")] for entry in items) + "\n      " + index[end:]
    for entry in channel.findall("item"):
        channel.remove(entry)
    channel.extend(items)
    last_build = channel.find("lastBuildDate")
    if last_build is None:
        last_build = ET.SubElement(channel, "lastBuildDate")
    last_build.text = format_datetime(now, usegmt=True)
    ET.register_namespace("atom", ATOM)
    ET.register_namespace("content", CONTENT)
    ET.indent(tree, space="  ")
    files = {
        **assets.files,
        output: page.encode("utf-8"),
        root / "blog" / "index.html": index.encode("utf-8"),
        root / "rss.xml": ET.tostring(tree.getroot(), encoding="utf-8", xml_declaration=True) + b"\n",
    }
    for destination in files:
        if not destination.resolve().is_relative_to(root):
            raise ValueError(f"Output path escapes the website directory: {destination}")
    return PublishPlan(files, title, url)


def apply_plan(plan, validate=None):
    originals = {path: path.read_bytes() if path.exists() else None for path in plan.files}
    written = []
    temporary = []
    created_directories = []
    try:
        for path, data in plan.files.items():
            parent = path.parent
            missing = []
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir()
                created_directories.append(directory)
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                handle.write(data)
                temporary.append((Path(handle.name), path))
        for staged, path in temporary:
            staged.replace(path)
            written.append(path)
        if validate:
            validate()
    except (OSError, ValueError, subprocess.CalledProcessError):
        for path in reversed(written):
            if originals[path] is None:
                path.unlink()
            else:
                path.write_bytes(originals[path])
        raise
    finally:
        for staged, _ in temporary:
            staged.unlink(missing_ok=True)
        for directory in reversed(created_directories):
            if directory.exists() and not any(directory.iterdir()):
                directory.rmdir()


def run_command(*args, **kwargs):
    if os.name == "nt" and os.environ.get("WNW_PUBLISHER_GUI") == "1":
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
    return subprocess.run(*args, **kwargs)


def validate_site(root):
    run_command(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_blog.py"],
        cwd=root, check=True,
    )
    run_command([shutil.which("node"), "--test", str(root / "tests" / "test_navigation.js")], cwd=root, check=True)


def git_preflight(root, paths):
    if not shutil.which("git"):
        raise ValueError("Git is required for --publish.")
    staged = run_command(["git", "diff", "--cached", "--exit-code", "--quiet"], cwd=root)
    if staged.returncode == 1:
        raise ValueError("--publish requires an empty staging area; commit or unstage existing staged changes first.")
    staged.check_returncode()
    relative = [path.relative_to(root).as_posix() for path in paths]
    status = run_command(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", *relative],
        cwd=root, check=True, capture_output=True, text=True,
    )
    if status.stdout:
        raise ValueError("--publish requires clean output paths. Commit existing blog/feed/asset changes first.")
    branch = run_command(
        ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout.strip()
    if branch != "main":
        raise ValueError("--publish deploys from main; switch to main or publish through a pull request.")
    run_command(["git", "rev-parse", "--abbrev-ref", "@{upstream}"], cwd=root, check=True, capture_output=True)


def git_publish(root, plan):
    paths = [path.relative_to(root).as_posix() for path in plan.files]
    run_command(["git", "add", "--", *paths], cwd=root, check=True)
    run_command(
        ["git", "commit", "-m", f"Publish blog post: {plan.title}"],
        cwd=root, check=True,
    )
    try:
        run_command(["git", "push"], cwd=root, check=True)
    except subprocess.CalledProcessError as error:
        raise ValueError("The post was committed, but push failed. Resolve the Git error and run 'git push'; no files were rolled back.") from error


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("markdown_file", type=Path)
    parser.add_argument("--update", action="store_true", help="Update an existing slug, preserving its GUID and default publication date.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and list generated files without writing or publishing.")
    parser.add_argument("--publish", action="store_true", help="After checks pass, commit generated files and push main to Azure.")
    args = parser.parse_args(argv)
    try:
        plan = build_plan(args.markdown_file, root=ROOT, update=args.update)
        if args.dry_run:
            print(f"Would publish: {plan.title}\n{plan.url}")
            for path in plan.files:
                print(f"  {path.relative_to(ROOT)}")
            return 0
        if not shutil.which("node"):
            raise ValueError("Node.js is required to run the navigation checks before publishing.")
        if args.publish:
            git_preflight(ROOT, plan.files)
        apply_plan(plan, lambda: validate_site(ROOT))
        print(f"Generated: {plan.url}", flush=True)
        if args.publish:
            git_publish(ROOT, plan)
            print("Committed and pushed. Azure will deploy after its checks pass.")
        else:
            print("Files are ready locally. Review and commit them, or use --publish next time.")
        return 0
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as error:
        print(f"Publishing failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
