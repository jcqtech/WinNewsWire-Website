# WinNewsWire Website

The marketing and documentation website for **WinNewsWire** — a fast, native, open-source RSS reader for Windows, inspired by [NetNewsWire](https://netnewswire.com).

Built as a lightweight static site: plain HTML, CSS, and a small amount of vanilla JavaScript. No server, site build step, or browser dependencies are required. The optional Markdown publishing tool uses Python packages.

## Pages

- **`index.html`** — landing page (hero, features, showcase sections, CTA)
- **`download.html`** — download, system requirements, and install instructions
- **`help.html`** — getting-started guide, keyboard shortcuts, and FAQ
- **`blog/index.html`** — blog index, newest posts first
- **`blog/welcome.html`** — introductory blog post
- **`rss.xml`** — RSS 2.0 feed with post summaries and permanent identifiers

## Publishing a blog post

Give the publisher a Markdown file. It generates the article, inserts it into the blog index in date order, updates RSS (including the full article), copies local media, and runs the site checks.

### Word documents: convert and review first

Install the packages once with `py -m pip install -r requirements.txt`, then run:

```powershell
py scripts\convert_docx.py "C:\posts\Designing an Icon in Microsoft.docx" --open
```

This extracts embedded pictures, applies Word's rectangular crops and display sizes,
and creates a draft under `.drafts\<document-slug>\`. Uncropped pictures keep their
original bytes. Pictures shrink proportionally if the article is narrower than their
Word display size.
It opens an isolated copy of the website in your browser, served only on `127.0.0.1`.
**It does not change the live blog, index, or RSS, commit, push, or deploy.**
Keep the terminal running while reviewing; press Ctrl+C to stop the server. Use `--serve`
instead of `--open` to print the local URL without opening a browser, or omit both to
generate files and print a separate preview-server command. Use `--port 8001` if port 8000 is busy.

In Word, use **Title** for the post title, **Heading 1–5** for nested sections
(rendered as HTML h2–h6 below the page title), and **References > Insert Caption**
or the **Caption** paragraph style immediately before or after a picture paragraph.
Heading 6 also renders as h6, since HTML has no h7. A caption beside an image paragraph
containing prose is associated with its picture without dropping the prose. An unmatched
caption remains ordinary text. Standard numbered/bulleted lists, nested lists, tables,
bold/italic text, image alt text, web/email hyperlinks, and internal bookmark links are
preserved. Automatic caption numbers use the saved values from Word; update fields and
save the document before converting. Add hyperlinks with Word's **Insert Link** command; merely typing an address
without making it a hyperlink does not create one.

The converter uses semantic Word styles rather than matching the printed layout.
Fonts, page breaks, wrapping of floating pictures, SmartArt, charts, equations,
and text boxes are not guaranteed to match Word; review conversion warnings and the preview.
Unsupported embedded image types (such as EMF/WMF) fail with instructions to use PNG/JPEG.
Use a still raster image if you need to crop an animated or vector picture in Word.
Linked external image files are not read; embed pictures in the document instead.
Documents must be `.docx`; save legacy `.doc` files as `.docx` in Word first.

Optional `--title`, `--slug`, `--summary`, and `--author` override the defaults.
Without a Title paragraph, the filename supplies the title. The filename also supplies
the default URL slug. Keep the slug unchanged when revising a post. Use `--output`
to choose another draft folder (inside this repository, it must be under `.drafts`).
After editing the Word document, repeat the command with `--overwrite` to replace the
generated draft and preview, including any manual edits to its `post.md`. Your original
Word file is never modified.

After review, use **Publish Blog.cmd** to select the generated `post.md`, or run:

```powershell
py scripts\publish_blog.py ".drafts\designing-an-icon-in-microsoft\post.md"
```

The generated Markdown contains YAML metadata and HTML to retain Word formatting;
the existing publisher sanitizes it and copies its accompanying `media` files as usual.
This second step changes the live worktree, but still does not deploy until you commit
and push. Add `--publish` for the existing automatic commit/push workflow.
For a previously published slug, use `--update` (or check **Update an existing post**).
The converter prints the appropriate handoff command. Draft files are ignored by Git;
retain the Word document or generated Markdown/media for future revisions.

### Desktop interface (Windows)

Double-click **`Publish Blog.cmd`** in the repository root. No terminal commands or Python file associations are needed.

1. Click **Browse...** and select your Markdown file. You can also drag a Markdown file onto the launcher to preselect it.
2. Click **Preview changes (no writes)** to validate the input and see which files would be generated.
3. Click **Generate post locally** to create the article, copy media, update the index/RSS, and run checks. Check **Update an existing post** when editing a previously generated post.
4. To deploy automatically instead, check **Also commit and push to main** and click **Publish to website**. A confirmation appears before anything is changed; the same Git safeguards as `--publish` apply.

The progress log shows command output and errors without blocking the interface. Closing is disabled while an operation is running, so a publish cannot be interrupted accidentally.

Python 3.10+ with Tcl/Tk and Node.js 22+ must be installed. If publishing packages are missing, click **Install dependencies** in the GUI and confirm; it installs `requirements.txt` into the Python installation used by the launcher. Node.js is needed for generation/publishing checks, but not for a dry run. Reopen the GUI after installing Node.js. The windowed Python launcher is preferred; a console fallback is used if only console Python is available.

### Command-line interface

Install Python 3.10+ and Node.js 22+, then install the publishing dependencies once from the repository root:

```powershell
py -m pip install -r requirements.txt
```

Publish locally with one command:

```powershell
py scripts\publish_blog.py "C:\posts\my-update.md"
```

The site remains entirely static and works without JavaScript. Review the generated files, then commit and push to `main` to deploy to Azure. To also commit and push automatically:

```powershell
py scripts\publish_blog.py "C:\posts\my-update.md" --publish
```

`--publish` requires `main` with an upstream, an empty staging area, and no existing changes to the generated output paths. It commits **only** the generated article, index, feed, and media; unrelated changes and your source Markdown are not committed. Commit the initial blog/publisher implementation before using this option. If push fails, the local commit remains and the command explains how to retry.

On macOS/Linux, use `python` or `python3` and the platform's path separators instead of `py`.

### Markdown and metadata

Any `.md` or `.markdown` file works. YAML front matter is optional:

````markdown
---
title: "What's new in WinNewsWire"
summary: "A quick look at the latest improvements."
author: WinNewsWire
slug: whats-new
date: 2026-11-28T14:00:00-08:00
---

# What's new in WinNewsWire

An introduction with **bold**, *italic*, ~~deleted~~, and ==highlighted== text.

## Screenshots

![The updated reading view](images/reading-view.png "Reading view")

## Improvements

| Feature | Status |
| :--- | ---: |
| Keyboard navigation | Ready |

- [x] Improved navigation
- [ ] More themes

```python
print("Hello, readers!")
```

!!! note "Reading tip"
    Subscribe to the RSS feed to follow new posts.

??? details "Technical details"
    This section is collapsible.

There's more to say.[^details]

[^details]: A footnote with a [link](https://example.com).
````

If omitted, the title comes from the first `#` heading (or filename), the summary comes from the first paragraph, the author is `WinNewsWire`, and the date is the current UTC time. `description` is an alias for `summary`. A duplicate title heading is removed from the article body.

The URL slug defaults to the filename, normalized to lowercase letters, numbers, and hyphens. Set `slug` explicitly to choose a permanent URL. Datetimes must include a timezone; date-only values mean midnight UTC. Future-dated posts are rejected rather than accidentally published early.

Supported formatting includes nested lists, blockquotes, tables with alignment, fenced code with syntax highlighting, checklists, footnotes, definition lists, abbreviations, heading anchors, and `[TOC]`. Callouts use `!!!` and collapsible sections use `???`; indent their content by four spaces. Safe HTML such as `<figure>`, `<figcaption>`, `<details>`, `<kbd>`, `<video controls>`, and `<audio controls>` is also supported. Scripts, iframes, event handlers, and inline styles are removed; this does not execute Markdown or arbitrary JavaScript. Diagrams can be embedded as static SVG images.

### Images and attachments

- Markdown images, reference-style images, and HTML `<img src="...">` work. Keep meaningful alt text for accessibility.
- Local paths resolve relative to the Markdown file, including its subfolders. For the example above, put the screenshot at `C:\posts\images\reading-view.png`. Spaces in URLs can be percent-encoded (`screen%20shot.png`).
- Local images and media are copied into `assets/blog/<slug>/` with content-hashed filenames, and links are rewritten automatically. Original files are not changed. Old published media are retained during updates so existing links stay valid.
- Base64 `data:image/...;base64,...` raster images are extracted to files. HTTPS image URLs are kept as-is; remote resources are not downloaded.
- Supported local images: PNG, JPEG, GIF, WebP, AVIF, ICO, and static SVG. SVGs cannot contain scripts, animations, inline styles, or external references.
- Local MP4, WebM, Ogg, MP3, WAV, and M4A media, plus linked PDF, TXT, CSV, and ZIP attachments, are copied too. HTML video posters are handled as images.
- Local files must stay within the Markdown file's folder or subfolders; `../` escapes, `file:` URLs, and symlinks outside that folder are rejected. Use site-root URLs such as `/download.html` or `/assets/wnw.png` for existing website resources, and absolute HTTPS URLs for external pages.

### Updating, previewing, and checks

```powershell
# See planned files without changing anything.
py scripts\publish_blog.py "C:\posts\my-update.md" --dry-run

# Update an existing post using the same filename or explicit slug.
py scripts\publish_blog.py "C:\posts\my-update.md" --update

# Update, check, commit generated files, and push.
py scripts\publish_blog.py "C:\posts\my-update.md" --update --publish

# Run the complete test suite.
py -m unittest discover -s tests
node --test tests\test_navigation.js
```

Updates preserve the RSS GUID and, unless supplied explicitly, the original publication date and author. Duplicate posts require `--update`; files not registered in RSS are never overwritten. Invalid metadata or missing assets fail before writing, and failed site checks roll generated changes back. Save your Markdown and original media for future updates; the script does not copy the source Markdown into the deployed website.

Preview with the static server described below. The Azure workflow installs the publishing dependencies and runs the complete test suite before deploying; the publisher itself runs the blog/feed and navigation checks, not its own integration tests.

Feed URLs currently use `https://polite-island-01108741e.7.azurestaticapps.net`, the production hostname confirmed in Azure's deployment log. The publisher reads the RSS channel link as the canonical blog URL. If changing hosts, update the channel link, Atom self link, and existing item links in `rss.xml` first; existing canonical links and absolute article/media URLs should also be updated. Azure serves the feed as `application/rss+xml` via `staticwebapp.config.json`.

## Design

- Microsoft Fluent–inspired: layered surfaces, subtle elevation, crisp typography (Segoe UI)
- Light and dark themes with a persisted toggle that respects the system preference
- Fully responsive, accessible, and fast

## Local development

Any static file server works. For example:

```bash
python -m http.server 8000
# then open http://localhost:8000
```

## License

Open source under the MIT License.

> Not affiliated with NetNewsWire or Ranchero Software.
