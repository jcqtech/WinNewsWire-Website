const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const root = join(__dirname, "..");
const script = readFileSync(join(root, "js", "main.js"), "utf8");

function navigation(file, pathname) {
  const html = readFileSync(join(root, ...file.split("/")), "utf8");
  const nav = html.match(/<nav\b[^>]*>([\s\S]*?)<\/nav>/)[1];
  const links = [...nav.matchAll(/<a\b([^>]*)>([^<]*)<\/a>/g)].map((match) => {
    const attrs = Object.fromEntries(
      [...match[1].matchAll(/([\w-]+)="([^"]*)"/g)].map((attr) => [attr[1], attr[2]])
    );
    const classes = new Set();
    return {
      label: match[2],
      attrs,
      classList: { add: (value) => classes.add(value) },
      getAttribute: (name) => attrs[name],
      setAttribute: (name, value) => { attrs[name] = value; },
      classes,
    };
  });
  runInNewContext(script, {
    URL,
    location: {
      href: `https://example.test${pathname}`,
      pathname,
      origin: "https://example.test",
    },
    localStorage: { getItem: () => null },
    window: {},
    document: {
      documentElement: {},
      addEventListener() {},
      getElementById: () => null,
      querySelectorAll: (selector) => selector === ".nav a[href]" ? links : [],
    },
  });
  return links;
}

test("blog navigation stays active on the index and individual posts", () => {
  for (const [file, path, current] of [
    ["blog/index.html", "/blog/", "page"],
    ["blog/index.html", "/blog/index.html", "page"],
    ["blog/welcome.html", "/blog/welcome.html", "location"],
    ["blog/welcome.html", "/preview/blog/welcome.html", "location"],
  ]) {
    const active = navigation(file, path).filter((link) => link.classes.has("active"));
    assert.deepEqual(active.map((link) => link.label), ["Blog"]);
    assert.equal(active[0].attrs["aria-current"], current);
  }
});

test("existing top-level navigation still identifies the current page", () => {
  for (const [file, path, expected] of [
    ["index.html", "/", "Home"],
    ["index.html", "/index.html", "Home"],
    ["help.html", "/help.html", "Help"],
    ["download.html", "/download.html", "Download"],
    ["privacy/index.html", "/privacy/", null],
  ]) {
    const active = navigation(file, path).filter((link) => link.classes.has("active"));
    assert.deepEqual(active.map((link) => link.label), expected ? [expected] : []);
  }
});
