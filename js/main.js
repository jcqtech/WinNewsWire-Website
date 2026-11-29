/* WinNewsWire site — small, dependency-free interactions */
(function () {
  "use strict";

  /* ---- Theme: persisted, respects system preference by default ---- */
  var root = document.documentElement;
  var stored = null;
  try { stored = localStorage.getItem("wnw-theme"); } catch (e) {}
  if (stored === "dark" || stored === "light") {
    root.setAttribute("data-theme", stored);
  } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
    root.setAttribute("data-theme", "dark");
  }

  function toggleTheme() {
    var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("wnw-theme", next); } catch (e) {}
  }

  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-theme-toggle]");
    if (t) { toggleTheme(); }

    var nav = e.target.closest("[data-nav-toggle]");
    if (nav) {
      var menu = document.getElementById("primary-nav");
      if (menu) { menu.classList.toggle("open"); }
    }
  });

  /* ---- Active nav link by current page ---- */
  document.querySelectorAll(".nav a[href]").forEach(function (a) {
    var url = new URL(a.getAttribute("href"), location.href);
    var path = location.pathname.replace(/index\.html$/, "");
    var target = url.pathname.replace(/index\.html$/, "");
    if (url.origin === location.origin && !url.hash &&
        (target === path || (target.endsWith("/blog/") && path.startsWith(target)))) {
      a.classList.add("active");
      a.setAttribute("aria-current", target === path ? "page" : "location");
    }
  });

  /* ---- Reveal on scroll ---- */
  var revealEls = document.querySelectorAll(".reveal");
  if ("IntersectionObserver" in window && revealEls.length) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });
    revealEls.forEach(function (el) { io.observe(el); });
  } else {
    revealEls.forEach(function (el) { el.classList.add("in"); });
  }

  /* ---- Fluent "reveal" pointer highlight on cards ---- */
  document.querySelectorAll(".card").forEach(function (card) {
    card.addEventListener("pointermove", function (e) {
      var r = card.getBoundingClientRect();
      card.style.setProperty("--mx", (e.clientX - r.left) + "px");
      card.style.setProperty("--my", (e.clientY - r.top) + "px");
    });
  });

  /* ---- Help page: scrollspy for side nav ---- */
  var helpLinks = document.querySelectorAll(".help-nav a[href^='#']");
  if (helpLinks.length && "IntersectionObserver" in window) {
    var map = {};
    helpLinks.forEach(function (a) { map[a.getAttribute("href").slice(1)] = a; });
    var spy = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (en.isIntersecting) {
          helpLinks.forEach(function (a) { a.classList.remove("active"); });
          var link = map[en.target.id];
          if (link) { link.classList.add("active"); }
        }
      });
    }, { rootMargin: "-30% 0px -60% 0px", threshold: 0 });
    document.querySelectorAll(".help-section[id]").forEach(function (s) { spy.observe(s); });
  }

  /* ---- Footer year ---- */
  var y = document.getElementById("year");
  if (y) { y.textContent = new Date().getFullYear(); }
})();
