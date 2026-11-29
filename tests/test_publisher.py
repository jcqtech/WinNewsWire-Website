import base64
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_blog as publisher


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)
NOW = datetime(2026, 11, 28, 23, 0, tzinfo=timezone.utc)


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.site = self.folder / "site"
        self.site.mkdir()
        for name in ("privacy", "css", "js", "scripts"):
            shutil.copytree(ROOT / name, self.site / name, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("index.html", "download.html", "help.html", "rss.xml", "staticwebapp.config.json"):
            shutil.copy2(ROOT / name, self.site / name)
        (self.site / "blog").mkdir()
        for name in ("index.html", "welcome.html"):
            shutil.copy2(ROOT / "blog" / name, self.site / "blog" / name)
        feed = ET.parse(self.site / "rss.xml")
        channel = feed.getroot().find("channel")
        for item in channel.findall("item"):
            if not item.findtext("link").endswith("/blog/welcome.html"):
                channel.remove(item)
        feed.write(self.site / "rss.xml", encoding="utf-8", xml_declaration=True)
        index_path = self.site / "blog" / "index.html"
        index = index_path.read_text(encoding="utf-8")
        before, _, posts = index.partition(publisher.START)
        cards, _, after = posts.partition(publisher.END)
        welcome = next(
            card for card in BeautifulSoup(cards, "html.parser").select("article.post-card")
            if card.select_one("h2 a")["href"] == "welcome.html"
        )
        index_path.write_text(
            before + publisher.START + "\n" + str(welcome) + "\n" + publisher.END + after,
            encoding="utf-8",
        )
        (self.site / "assets").mkdir()
        for name in ("wnw.png", "favicon.ico"):
            shutil.copy2(ROOT / "assets" / name, self.site / "assets" / name)
        (self.site / "tests").mkdir()
        for name in ("test_blog.py", "test_navigation.js"):
            shutil.copy2(ROOT / "tests" / name, self.site / "tests" / name)
        self.source = self.folder / "my-post.md"
        self.source.write_text("# My post\n\nA useful introduction.\n", encoding="utf-8")

    def plan(self, update=False, now=NOW):
        return publisher.build_plan(self.source, self.site, update=update, now=now)

    def snapshot(self):
        return {path.relative_to(self.site): path.read_bytes() for path in self.site.rglob("*") if path.is_file() and ".git" not in path.parts}

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(self.site / "scripts" / "publish_blog.py"), str(self.source), *args],
            cwd=self.folder, capture_output=True, text=True, encoding="utf-8",
        )

    def test_rich_markdown_assets_and_full_content_feed(self):
        (self.folder / "images").mkdir()
        (self.folder / "images" / "screen shot.png").write_bytes(PNG)
        (self.folder / "guide.pdf").write_bytes(b"%PDF-1.4\nsample")
        (self.folder / "clip.mp4").write_bytes(b"test media")
        (self.folder / "diagram.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>',
            encoding="utf-8",
        )
        self.source.write_text(
            """---
title: "A & B: a richer post"
summary: 'Screenshots, code, and more <without manual HTML>.'
author: "The <team>"
date: 2026-11-27T15:00:00-08:00
slug: rich-post
---
# A & B: a richer post

[TOC]

## Code and tables

```python
print("hello")
# ![not an image](does-not-exist.png)
```

| Feature | Ready |
| :--- | ---: |
| Images | **Yes** |

- [x] Shipped
- [ ] Next
    - Nested list

~~Old~~ and ==highlighted== text, a definition, and a footnote.[^one]

Term
: Definition

[^one]: A footnote with `code`.

!!! note "Useful tip"
    Keep your reading calm.

??? details "More information"
    Collapsible content.

![A screenshot](images/screen%20shot.png "A title")
![Reference image][shot]
![Embedded](data:image/png;base64,""" + base64.b64encode(PNG).decode() + """)
![Remote](https://example.test/remote.png)
![Diagram](diagram.svg)

[shot]: images/screen%20shot.png

<figure><img src="images/screen%20shot.png" alt="HTML image" width="640"><figcaption>A caption.</figcaption></figure>

<video controls poster="images/screen%20shot.png"><source src="clip.mp4" type="video/mp4"></video>

[Download the guide](guide.pdf)
[Get the app](/download.html)
[All posts](/blog/)

<script>alert("not allowed")</script>
<img src="images/screen%20shot.png" onerror="alert(1)" alt="Safe image">
<a href="javascript:alert(1)">Unsafe link</a>
""",
            encoding="utf-8",
        )
        plan = self.plan()
        publisher.apply_plan(plan)
        post = BeautifulSoup((self.site / "blog" / "rich-post.html").read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(post.h1.get_text(), "A & B: a richer post")
        self.assertEqual(len(post.find_all("h1")), 1)
        for selector in ("table", "pre code", ".highlight span", "input[checked][disabled]",
                         "del", "mark", "dl", ".footnote", ".admonition", "details summary",
                         "figure figcaption", "#code-and-tables", ".toc"):
            self.assertIsNotNone(post.select_one(selector), selector)
        self.assertEqual(post.select_one("th:last-child")["align"], "right")
        self.assertIsNone(post.select_one("script:not([src])"))
        self.assertNotIn("onerror", str(post))
        self.assertNotIn("javascript:", str(post))
        self.assertEqual(post.select_one("figure img")["width"], "640")
        for link in post.select(".toc a"):
            self.assertIsNotNone(post.find(id=link["href"].lstrip("#")), link["href"])
        for target in [post.select_one("video")["poster"], post.select_one("source")["src"]]:
            self.assertTrue((self.site / target.lstrip("/")).is_file())
        images = post.select(".post-content img")
        local_images = [image for image in images if image["src"].startswith("/assets/blog/")]
        self.assertEqual(len(local_images), 6)
        for image in local_images:
            self.assertTrue((self.site / image["src"].lstrip("/")).is_file())
            self.assertEqual(image["loading"], "lazy")
        self.assertEqual(len(set(image["src"] for image in local_images)), 3)
        self.assertEqual(images[3]["src"], "https://example.test/remote.png")
        channel = ET.parse(self.site / "rss.xml").getroot().find("channel")
        item = channel.find("item")
        self.assertEqual(item.findtext("title"), "A & B: a richer post")
        self.assertEqual(item.findtext("description"), "Screenshots, code, and more <without manual HTML>.")
        encoded = BeautifulSoup(item.findtext(f"{{{publisher.CONTENT}}}encoded"), "html.parser")
        self.assertIsNotNone(encoded.find("table"))
        for element in encoded.select("[href], [src], [poster]"):
            target = element.get("href") or element.get("src") or element.get("poster")
            self.assertTrue(target.startswith("https://"), target)
        publisher.validate_site(self.site)

    def test_defaults_updates_and_backdated_post_order(self):
        publisher.apply_plan(self.plan())
        original = ET.parse(self.site / "rss.xml").find("channel/item")
        self.assertEqual(original.findtext("title"), "My post")
        self.assertEqual(original.findtext("description"), "A useful introduction.")
        self.source.write_text(
            "---\ntitle: Revised title\nauthor: Editor\n---\n\nRevised **content**.\n",
            encoding="utf-8",
        )
        publisher.apply_plan(self.plan(update=True, now=datetime(2026, 11, 29, tzinfo=timezone.utc)))
        revised = ET.parse(self.site / "rss.xml").find("channel/item")
        self.assertEqual(revised.findtext("guid"), original.findtext("guid"))
        self.assertEqual(revised.findtext("pubDate"), original.findtext("pubDate"))
        self.assertEqual(revised.findtext("title"), "Revised title")
        self.assertEqual(len(ET.parse(self.site / "rss.xml").findall("channel/item")), 2)
        self.source.write_text("---\nslug: older\ndate: 2026-11-01\n---\n\nAn older post.", encoding="utf-8")
        publisher.apply_plan(self.plan())
        titles = [item.findtext("title") for item in ET.parse(self.site / "rss.xml").findall("channel/item")]
        self.assertEqual(titles, ["Revised title", "Welcome to the WinNewsWire blog", "my post"])
        publisher.validate_site(self.site)

    def test_dry_run_and_invalid_input_do_not_modify_the_site(self):
        before = self.snapshot()
        result = self.run_cli("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Would publish: My post", result.stdout)
        self.assertEqual(self.snapshot(), before)
        for content, message in [
            ("---\ntitle: Missing close\n", "closing"),
            ("---\nunknown: value\n---\nBody", "Unknown"),
            ("---\ndate: 2026-11-27T15:00:00\n---\nBody", "timezone"),
            ("---\ndate: 2099-01-01\n---\nBody", "Future"),
            ("---\nslug: ../escape\n---\nBody", "slug"),
            ("---\nslug: index\n---\nBody", "slug"),
            ("# Only a title", "no publishable content"),
            ("![missing](missing.png)", "does not exist"),
            ("![outside](../outside.png)", "inside"),
            ("![bad data](data:image/png;base64,invalid!)", "base64"),
            ('<img src="data:text/html;base64,PHNjcmlwdD4=">', "base64 PNG"),
            ("[bad](file:///private.txt)", "Unsupported URL"),
        ]:
            with self.subTest(content=content):
                self.source.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    self.plan()
                self.assertEqual(self.snapshot(), before)

    def test_failed_checks_roll_back_and_collisions_are_explicit(self):
        (self.folder / "image.png").write_bytes(PNG)
        self.source.write_text("# My post\n\nContent.\n\n![image](image.png)", encoding="utf-8")
        before = self.snapshot()

        def fail():
            raise ValueError("Site checks failed")

        with self.assertRaisesRegex(ValueError, "Site checks failed"):
            publisher.apply_plan(self.plan(), fail)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.site / "assets" / "blog").exists())
        publisher.apply_plan(self.plan())
        with self.assertRaisesRegex(ValueError, "--update"):
            self.plan()
        self.source.write_text("---\nslug: missing\n---\n\nContent.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            self.plan(update=True)
        self.source.write_text("---\nslug: orphan\n---\n\nContent.", encoding="utf-8")
        (self.site / "blog" / "orphan.html").write_text("Do not overwrite", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
            self.plan()
        self.assertEqual((self.site / "blog" / "orphan.html").read_text(), "Do not overwrite")

    def test_existing_welcome_can_be_updated_without_changing_its_identity(self):
        original = ET.parse(self.site / "rss.xml").find("channel/item")
        self.source.write_text("---\nslug: welcome\n---\n# Updated welcome\n\nNew content.", encoding="utf-8")
        publisher.apply_plan(self.plan(update=True))
        revised = ET.parse(self.site / "rss.xml").find("channel/item")
        self.assertEqual(revised.findtext("guid"), original.findtext("guid"))
        self.assertEqual(revised.findtext("pubDate"), original.findtext("pubDate"))
        self.assertIn("WinNewsWire", (self.site / "blog" / "welcome.html").read_text(encoding="utf-8"))
        publisher.validate_site(self.site)

    def test_svg_active_content_is_rejected(self):
        self.source.write_text("![diagram](diagram.svg)", encoding="utf-8")
        (self.folder / "diagram.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "static"):
            self.plan()
        (self.folder / "diagram.svg").write_text(
            '<?xml-stylesheet href="https://example.test/style.css"?>'
            '<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>',
            encoding="utf-8",
        )
        svg = next(data for path, data in self.plan().files.items() if path.suffix == ".svg")
        self.assertNotIn(b"xml-stylesheet", svg)

    def test_symlink_output_escape_is_rejected(self):
        (self.site / "assets" / "blog").mkdir()
        link = self.site / "assets" / "blog" / "my-post"
        try:
            link.symlink_to(self.folder, target_is_directory=True)
        except OSError:
            self.skipTest("Windows does not grant symlink privileges.")
        self.source.write_text("![image](image.png)", encoding="utf-8")
        (self.folder / "image.png").write_bytes(PNG)
        with self.assertRaisesRegex(ValueError, "escapes"):
            self.plan()

    def test_cli_generates_and_checks_the_site(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.site / "blog" / "my-post.html").is_file())
        self.assertIn("Files are ready locally", result.stdout)
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--update", result.stderr)

    @unittest.skipUnless(shutil.which("git"), "Git is required")
    def test_opt_in_publishing_pushes_only_generated_files_to_local_remote(self):
        def git(*args):
            return subprocess.run(
                ["git", *args], cwd=self.site, check=True, capture_output=True, text=True,
            ).stdout.strip()

        remote = self.folder / "remote.git"
        git("init", "--bare", str(remote))
        git("init", "-b", "main")
        git("config", "user.name", "Publisher Test")
        git("config", "user.email", "publisher@example.invalid")
        git("config", "commit.gpgsign", "false")
        git("config", "core.hooksPath", str(self.folder / "no-hooks"))
        git("add", ".")
        git("commit", "-m", "Test fixture")
        git("remote", "add", "origin", str(remote))
        git("push", "--set-upstream", "origin", "main")
        (self.site / "unrelated.txt").write_text("Do not commit this", encoding="utf-8")
        result = self.run_cli("--publish")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Committed and pushed", result.stdout)
        changed = git("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").splitlines()
        self.assertEqual(set(changed), {"blog/my-post.html", "blog/index.html", "rss.xml"})
        self.assertEqual(git("rev-parse", "HEAD"), git("rev-parse", "origin/main"))
        self.assertIn("?? unrelated.txt", git("status", "--short"))
        self.source.write_text("# Staged conflict\n\nContent", encoding="utf-8")
        git("add", "unrelated.txt")
        before = self.snapshot()
        result = self.run_cli("--update", "--publish")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
