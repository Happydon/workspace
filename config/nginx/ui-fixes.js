// OpenClaw UI hardening for non-technical users.
// - Collapses verbose tool/trace blocks
// - Hides the model selector (model is preselected via openclaw.json)
// - Adds a "Скачать последний отчёт" button when an export exists
(function () {
    "use strict";

    var COLLAPSE_LABELS = [
        "tool", "tool call", "tool output", "tool result",
        "рабочие задачи", "инструмент", "task", "trace", "debug",
        "error", "unsupported_date_filter", "schema", "raw"
    ];

    var HIDE_SELECTOR_HINTS = [
        "model selector", "выбор модели", "model picker",
        "advanced options", "расширенные настройки", "developer"
    ];
    var SIDEBAR_HINTS = [
        "chat", "control", "agent", "settings",
        "чат", "настройки"
    ];

    var styleEl = document.createElement("style");
    styleEl.textContent = [
        "details[open] > summary{font-weight:500}",
        "[data-testid='model-picker'],",
        "[data-test='model-picker'],",
        "[aria-label*='model' i][role='button'],",
        "[aria-label*='модел' i][role='button']{display:none !important}",
        "body.oc-chat-only [data-sidebar='sidebar'],",
        "body.oc-chat-only [data-slot='sidebar'],",
        "body.oc-chat-only [data-testid*='sidebar' i],",
        "body.oc-chat-only [class*='sidebar' i],",
        "body.oc-chat-only aside[aria-label*='nav' i],",
        "body.oc-chat-only aside[aria-label*='menu' i]{display:none !important}",
        "body.oc-chat-only main,",
        "body.oc-chat-only [role='main']{width:100% !important;max-width:none !important}",
        ".oc-export-btn{position:fixed;right:18px;bottom:18px;padding:10px 14px;",
        "background:#3a63ff;color:#fff;border-radius:10px;border:0;cursor:pointer;",
        "box-shadow:0 6px 20px rgba(0,0,0,.25);font-weight:600;z-index:9999}",
        ".oc-export-btn:hover{filter:brightness(1.1)}"
    ].join("");
    document.head.appendChild(styleEl);

    function shouldCollapse(text) {
        var t = (text || "").toLowerCase().trim();
        return COLLAPSE_LABELS.some(function (label) { return t.indexOf(label) !== -1; });
    }

    function shouldHide(text) {
        var t = (text || "").toLowerCase().trim();
        return HIDE_SELECTOR_HINTS.some(function (h) { return t.indexOf(h) !== -1; });
    }

    function countSidebarHints(text) {
        var t = (text || "").toLowerCase();
        return SIDEBAR_HINTS.reduce(function (acc, hint) {
            return acc + (t.indexOf(hint) !== -1 ? 1 : 0);
        }, 0);
    }

    function applyChatOnlyLayout() {
        var best = null;
        var bestScore = 0;
        document.querySelectorAll("aside, nav, [role='navigation'], [data-sidebar='sidebar'], [class*='sidebar' i]").forEach(function (el) {
            var rect = el.getBoundingClientRect();
            if (!rect || rect.width < 120 || rect.width > 420 || rect.left > 40) return;
            var score = countSidebarHints(el.textContent || "");
            if (score >= 3 && score > bestScore) {
                best = el;
                bestScore = score;
            }
        });
        if (!best) return;
        best.style.display = "none";
        document.body.classList.add("oc-chat-only");
        var parent = best.parentElement;
        if (!parent) return;
        var display = window.getComputedStyle(parent).display;
        if (display.indexOf("grid") !== -1) {
            parent.style.gridTemplateColumns = "1fr";
        } else if (display.indexOf("flex") !== -1) {
            parent.style.display = "block";
        }
    }

    function tightenUi() {
        applyChatOnlyLayout();
        document.querySelectorAll("details[open]").forEach(function (d) {
            var s = d.querySelector("summary");
            if (s && shouldCollapse(s.textContent)) d.removeAttribute("open");
        });
        document.querySelectorAll("[aria-label],[title]").forEach(function (el) {
            var t = el.getAttribute("aria-label") || el.getAttribute("title") || "";
            if (shouldHide(t)) el.style.display = "none";
        });
    }

    function ensureExportButton() {
        if (document.querySelector(".oc-export-btn")) return;
        var btn = document.createElement("button");
        btn.className = "oc-export-btn";
        btn.textContent = "Скачать последний отчёт";
        btn.onclick = function () {
            window.open("/exports/latest", "_blank");
        };
        document.body.appendChild(btn);
    }

    var observer = new MutationObserver(function () { tightenUi(); });
    observer.observe(document.documentElement, { childList: true, subtree: true });
    setInterval(tightenUi, 1500);
    window.addEventListener("load", function () {
        tightenUi();
        ensureExportButton();
    });
    setTimeout(function () {
        tightenUi();
        ensureExportButton();
    }, 1200);
})();
