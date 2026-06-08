# WinNewsWire Website

The marketing and documentation website for **WinNewsWire** — a fast, native, open-source RSS reader for Windows, inspired by [NetNewsWire](https://netnewswire.com).

Built as a lightweight static site: plain HTML, CSS, and a small amount of vanilla JavaScript — no build step, no dependencies.

## Pages

- **`index.html`** — landing page (hero, features, showcase sections, CTA)
- **`download.html`** — download, system requirements, and install instructions
- **`help.html`** — getting-started guide, keyboard shortcuts, and FAQ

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
