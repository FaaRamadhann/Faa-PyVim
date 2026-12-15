/* Faa PyVim docs — theme, language, copy buttons, nav highlight */
(function () {
  "use strict";

  var root = document.documentElement;
  var STORE_THEME = "pyvim-theme";
  var STORE_LANG = "pyvim-lang";

  function readStore(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (err) {
      return null;
    }
  }

  function writeStore(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (err) {
      /* private mode / disabled storage */
    }
  }

  /* Apply theme and language before paint to avoid flashing. */
  var initialTheme = readStore(STORE_THEME);
  if (initialTheme !== "light" && initialTheme !== "dark") {
    initialTheme = window.matchMedia("(prefers-color-scheme: light)").matches
      ? "light"
      : "dark";
  }
  root.dataset.theme = initialTheme;

  var initialLang = readStore(STORE_LANG);
  if (initialLang !== "id" && initialLang !== "en") {
    initialLang = "id";
  }
  root.lang = initialLang;
  root.dataset.lang = initialLang;

  function inlineFormat(text) {
    var escaped = String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    return escaped.replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function ready(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn, { once: true });
    } else {
      fn();
    }
  }

  ready(function () {
    var lang = root.dataset.lang === "en" ? "en" : "id";

    var textNodes = [];
    document.querySelectorAll("[data-en]").forEach(function (el) {
      textNodes.push({
        el: el,
        idText: el.textContent.trim(),
        en: el.getAttribute("data-en"),
        isTitle: el.tagName === "TITLE",
      });
    });

    var htmlNodes = [];
    document.querySelectorAll("[data-en-html]").forEach(function (el) {
      htmlNodes.push({
        el: el,
        idHtml: el.innerHTML,
        enHtml: el.getAttribute("data-en-html"),
      });
    });

    var metaNodes = [];
    document.querySelectorAll("meta[data-en-content]").forEach(function (el) {
      metaNodes.push({
        el: el,
        idContent: el.getAttribute("content") || "",
        enContent: el.getAttribute("data-en-content") || "",
      });
    });

    var ariaNodes = [];
    document.querySelectorAll("[data-en-aria-label]").forEach(function (el) {
      ariaNodes.push({
        el: el,
        idLabel: el.getAttribute("aria-label") || "",
        enLabel: el.getAttribute("data-en-aria-label") || "",
      });
    });

    var langButtons = Array.prototype.slice.call(
      document.querySelectorAll("[data-lang-btn]")
    );

    var copyButtons = [];

    function copyLabel() {
      return lang === "en" ? "Copy" : "Salin";
    }

    function copiedLabel() {
      return lang === "en" ? "Copied!" : "Tersalin!";
    }

    function refreshCopyLabels() {
      copyButtons.forEach(function (btn) {
        if (btn.dataset.state !== "copied") {
          btn.textContent = copyLabel();
        }
      });
    }

    function applyLanguage(next) {
      lang = next === "en" ? "en" : "id";
      root.lang = lang;
      root.dataset.lang = lang;

      textNodes.forEach(function (item) {
        if (item.isTitle) {
          document.title = lang === "en" ? item.en : item.idText;
        } else {
          item.el.innerHTML = inlineFormat(lang === "en" ? item.en : item.idText);
        }
      });

      htmlNodes.forEach(function (item) {
        item.el.innerHTML = lang === "en" ? item.enHtml : item.idHtml;
      });

      metaNodes.forEach(function (item) {
        item.el.setAttribute(
          "content",
          lang === "en" ? item.enContent : item.idContent
        );
      });

      ariaNodes.forEach(function (item) {
        item.el.setAttribute(
          "aria-label",
          lang === "en" ? item.enLabel : item.idLabel
        );
      });

      langButtons.forEach(function (btn) {
        var active = btn.dataset.langBtn === lang;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
      });

      refreshCopyLabels();
      writeStore(STORE_LANG, lang);
    }

    langButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        applyLanguage(btn.dataset.langBtn);
      });
    });

    var themeToggle = document.getElementById("theme-toggle");
    if (themeToggle) {
      themeToggle.addEventListener("click", function () {
        var next = root.dataset.theme === "dark" ? "light" : "dark";
        root.dataset.theme = next;
        writeStore(STORE_THEME, next);
      });
    }

    /* Copy buttons for code blocks. */
    document.querySelectorAll("pre.code-block, pre.code-inline").forEach(function (pre) {
      var code = pre.querySelector("code");
      if (!code) {
        return;
      }
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "copy-btn";
      btn.textContent = copyLabel();
      btn.addEventListener("click", function () {
        copyText(code.innerText).then(function (ok) {
          if (!ok) {
            return;
          }
          btn.dataset.state = "copied";
          btn.textContent = copiedLabel();
          window.setTimeout(function () {
            delete btn.dataset.state;
            btn.textContent = copyLabel();
          }, 1600);
        });
      });
      pre.appendChild(btn);
      copyButtons.push(btn);
    });

    function copyText(text) {
      if (navigator.clipboard && window.isSecureContext) {
        return navigator.clipboard.writeText(text).then(
          function () {
            return true;
          },
          function () {
            return legacyCopy(text);
          }
        );
      }
      return Promise.resolve(legacyCopy(text));
    }

    function legacyCopy(text) {
      var area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.top = "-1000px";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      var ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (err) {
        ok = false;
      }
      document.body.removeChild(area);
      return ok;
    }

    /* Highlight the current section in the top nav. */
    var navLinks = Array.prototype.slice.call(document.querySelectorAll(".nav a"));
    if ("IntersectionObserver" in window && navLinks.length) {
      var byId = {};
      navLinks.forEach(function (link) {
        var id = link.getAttribute("href").slice(1);
        if (id) {
          byId[id] = link;
        }
      });

      var observer = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (!entry.isIntersecting) {
              return;
            }
            navLinks.forEach(function (link) {
              link.classList.remove("is-active");
            });
            var active = byId[entry.target.id];
            if (active) {
              active.classList.add("is-active");
            }
          });
        },
        { rootMargin: "-45% 0px -50% 0px", threshold: 0 }
      );

      document.querySelectorAll("main section[id]").forEach(function (section) {
        observer.observe(section);
      });
    }

    applyLanguage(lang);
  });
})();
