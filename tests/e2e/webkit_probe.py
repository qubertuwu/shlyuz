#!/usr/bin/env python3
"""Real Linux GTK 3 + WebKit2 4.1 offscreen DOM/computed-style probe for Shluz."""

from __future__ import annotations

import os

os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

import argparse
import json
import sys
import urllib.parse

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")

from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

_USER_SCRIPT_JS = """
window.__shluzProbeErrors = [];
(function() {
  const origErr = console.error;
  console.error = function(...args) {
    try {
      window.__shluzProbeErrors.push("console.error: " + args.map(String).join(" "));
    } catch (e) {}
    return origErr.apply(console, args);
  };
  window.addEventListener("error", function(ev) {
    window.__shluzProbeErrors.push("onerror: " + (ev.message || ev.type));
  });
  window.addEventListener("unhandledrejection", function(ev) {
    window.__shluzProbeErrors.push("unhandledrejection: " + String(ev.reason));
  });
})();
"""

_AUDIT_ASYNC_JS = """
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await document.fonts.ready;
await sleep(200);

function parseRgb(str) {
  if (!str) return null;
  const m = str.match(/rgba?\\(\\s*([\\d.]+)\\s*,\\s*([\\d.]+)\\s*,\\s*([\\d.]+)(?:\\s*,\\s*([\\d.]+))?\\s*\\)/i);
  if (!m) return null;
  return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) };
}

function compositeOver(fg, bg) {
  if (!fg) return bg;
  if (!bg) return fg;
  const a = Math.max(0, Math.min(1, fg.a));
  return { r: fg.r * a + bg.r * (1 - a), g: fg.g * a + bg.g * (1 - a), b: fg.b * a + bg.b * (1 - a), a: 1 };
}

function effectiveBackground(el) {
  const chain = [];
  let cur = el;
  while (cur) {
    const bg = parseRgb(getComputedStyle(cur).backgroundColor);
    if (bg) chain.push(bg);
    cur = cur.parentElement;
  }
  let out = { r: 255, g: 255, b: 255, a: 1 };
  for (let i = chain.length - 1; i >= 0; i -= 1) {
    out = compositeOver(chain[i], out);
  }
  return out;
}

function effectiveForeground(el, effBg) {
  const fg = parseRgb(getComputedStyle(el).color);
  if (!fg) return null;
  return fg.a < 1 ? compositeOver(fg, effBg) : fg;
}

function relLum(rgb) {
  if (!rgb) return null;
  const c = [rgb.r, rgb.g, rgb.b].map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}

function contrastRatio(fg, bg) {
  const l1 = relLum(fg);
  const l2 = relLum(bg);
  if (l1 === null || l2 === null) return null;
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

function isElementVisible(el) {
  let cur = el;
  while (cur && cur !== document.documentElement) {
    const cs = getComputedStyle(cur);
    if (cs.display === "none" || cs.visibility === "hidden" || cs.opacity === "0") {
      return false;
    }
    cur = cur.parentElement;
  }
  return true;
}

function measurePhraseGaps(phrase) {
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const segments = [];
  let full = "";
  let node;
  while ((node = walker.nextNode())) {
    const val = node.nodeValue || "";
    const p = node.parentElement;
    if (!val || !p || !isElementVisible(p)) continue;
    const r = p.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) continue;
    const start = full.length;
    full += val;
    segments.push({ node, start, end: full.length });
  }
  const collapsedPhrase = phrase.replace(/\\s+/g, "");
  const bodyVisText = document.body ? document.body.innerText || "" : "";
  const hasCollapsed = full.includes(collapsedPhrase) || bodyVisText.includes(collapsedPhrase);
  const hasSpaced = full.includes(phrase);
  const idx = full.indexOf(phrase);
  if (idx === -1) {
    return { found: false, hasCollapsed, hasSpaced, gaps: [] };
  }
  const words = phrase.split(" ");
  const gaps = [];
  let cursor = idx;
  const rects = [];
  for (const w of words) {
    const pos = full.indexOf(w, cursor);
    if (pos === -1) break;
    const endPos = pos + w.length;
    cursor = endPos;
    const sSeg = segments.find((s) => pos >= s.start && pos < s.end);
    const eSeg = segments.find((s) => endPos > s.start && endPos <= s.end);
    if (sSeg && eSeg) {
      const range = document.createRange();
      range.setStart(sSeg.node, pos - sSeg.start);
      range.setEnd(eSeg.node, endPos - eSeg.start);
      const r = range.getBoundingClientRect();
      rects.push({ word: w, left: r.left, right: r.right, top: r.top, bottom: r.bottom });
    }
  }
  for (let i = 0; i + 1 < rects.length; i += 1) {
    const a = rects[i];
    const b = rects[i + 1];
    const wrapped = b.top >= a.bottom - 2;
    const px = wrapped ? b.top - a.bottom : Number((b.left - a.right).toFixed(2));
    gaps.push({ after: a.word, before: b.word, px, wrapped });
  }
  return { found: true, hasCollapsed, hasSpaced, gaps };
}

function collectVisibleBorders(selector, tabName) {
  const out = [];
  for (const el of document.querySelectorAll(selector)) {
    const s = getComputedStyle(el);
    const topW = parseFloat(s.borderTopWidth) || 0;
    const botW = parseFloat(s.borderBottomWidth) || 0;
    if (s.borderTopStyle !== "none" && topW > 0) {
      out.push({ tab: tabName, side: "top", borderColor: s.borderTopColor, borderWidth: s.borderTopWidth, rgb: parseRgb(s.borderTopColor) });
    }
    if (s.borderBottomStyle !== "none" && botW > 0) {
      out.push({ tab: tabName, side: "bottom", borderColor: s.borderBottomColor, borderWidth: s.borderBottomWidth, rgb: parseRgb(s.borderBottomColor) });
    }
  }
  return out;
}

async function clickTabByName(name) {
  const btns = Array.from(document.querySelectorAll("nav button, aside button, [role='tab'], button")).filter((b) => {
    const r = b.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && isElementVisible(b);
  });
  const target = btns.find((b) => (b.innerText || "").includes(name));
  if (!target) return { clicked: false, active: false };
  target.click();
  await sleep(280);
  const active = Array.from(document.querySelectorAll('[aria-current="page"], [role="tab"][aria-selected="true"]')).some((el) =>
    (el.innerText || "").includes(name)
  );
  return { clicked: true, active };
}

// 1. Overview checks
const overviewBodyText = document.body ? document.body.innerText || "" : "";
const overviewMainEl = document.querySelector("main");
const idlePhraseCheck = measurePhraseGaps("Нет активного выхода");
const fonts = [];
for (const f of document.fonts) {
  fonts.push({ family: f.family.replace(/^["']|["']$/g, ""), weight: String(f.weight), status: f.status });
}
const loadedFontFamilies = Array.from(new Set(fonts.filter((f) => f.status === "loaded").map((f) => f.family)));
const bodyStyle = getComputedStyle(document.body);
const rootStyle = getComputedStyle(document.documentElement);

// 2. Visit all 5 tabs and collect tab texts, borders across all 5 tabs & control styles
const tabNav = {};
const tabTexts = { "Обзор": overviewBodyText };
const mainTexts = { "Обзор": overviewMainEl ? (overviewMainEl.innerText || "").trim() : "" };
let nodesSelects = [];
let nodesDropdown = null;
const rowBorders = [...collectVisibleBorders("tbody tr", "Обзор")];
const divideBorders = [...collectVisibleBorders('[class*="divide-y"] > *, .card-mono > *', "Обзор")];

for (const tab of ["Серверы", "WARP Хопы", "Журнал", "Настройки"]) {
  tabNav[tab] = await clickTabByName(tab);
  tabTexts[tab] = document.body ? document.body.innerText || "" : "";
  const mEl = document.querySelector("main");
  mainTexts[tab] = mEl ? (mEl.innerText || "").trim() : "";

  rowBorders.push(...collectVisibleBorders("tbody tr", tab));
  divideBorders.push(...collectVisibleBorders('[class*="divide-y"] > *, .card-mono > *', tab));

  if (tab === "Серверы") {
    nodesSelects = Array.from(document.querySelectorAll("select")).map((el) => {
      const s = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      const effBg = effectiveBackground(el);
      const effFg = effectiveForeground(el, effBg);
      return {
        ariaLabel: el.getAttribute("aria-label") || "",
        appearance: s.appearance || s.webkitAppearance || "",
        backgroundColor: s.backgroundColor,
        color: s.color,
        bgLuminance: relLum(effBg),
        fgLuminance: relLum(effFg),
        contrast: contrastRatio(effFg, effBg),
        width: r.width,
        height: r.height,
      };
    });

    const candidates = Array.from(document.querySelectorAll("button, [role='combobox'], [aria-haspopup]")).filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && isElementVisible(el);
    });
    const trigger =
      candidates.find((el) => {
        const txt = (el.innerText || el.textContent || "").toLowerCase();
        const al = (el.getAttribute("aria-label") || "").toLowerCase();
        const tt = (el.getAttribute("title") || "").toLowerCase();
        return txt.includes("все страны") || al.includes("стран") || tt.includes("стран");
      }) ||
      candidates.find((el) => el.hasAttribute("aria-haspopup") || el.getAttribute("role") === "combobox") ||
      candidates.find((el) => {
        const txt = (el.innerText || el.textContent || "").toLowerCase();
        return txt.includes("все источники") || txt.includes("фильтр");
      });

    if (trigger) {
      const ts = getComputedStyle(trigger);
      const tEffBg = effectiveBackground(trigger);
      const tEffFg = effectiveForeground(trigger, tEffBg);
      const triggerStyles = {
        backgroundColor: ts.backgroundColor,
        color: ts.color,
        bgLuminance: relLum(tEffBg),
        fgLuminance: relLum(tEffFg),
        contrast: contrastRatio(tEffFg, tEffBg),
        text: (trigger.innerText || "").trim(),
      };

      trigger.click();
      await sleep(180);

      const findPopup = () => {
        const rolePopups = Array.from(document.querySelectorAll('[role="listbox"], [role="menu"]')).filter((el) => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0 && isElementVisible(el);
        });
        return (
          rolePopups[0] ||
          Array.from(document.querySelectorAll("div, ul")).find((el) => {
            const r = el.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0 || !isElementVisible(el)) return false;
            if (el.contains(trigger)) return false;
            const s = getComputedStyle(el);
            const txt = el.innerText || "";
            const visOpts = Array.from(el.querySelectorAll("button, [role='option']")).filter((o) => {
              const or = o.getBoundingClientRect();
              return or.width > 0 && or.height > 0 && isElementVisible(o);
            });
            return (
              r.height > 40 &&
              r.width > 60 &&
              visOpts.length >= 2 &&
              (s.position === "absolute" || s.position === "fixed" || txt.includes("Все страны") || txt.includes("DE") || txt.includes("NL"))
            );
          }) ||
          null
        );
      };

      const popup = findPopup();
      let menuStyles = null;
      if (popup) {
        const ps = getComputedStyle(popup);
        const pEffBg = effectiveBackground(popup);
        const pEffFg = effectiveForeground(popup, pEffBg);
        const firstOpt = popup.querySelector("[role='option'], button");
        let optStyles = {};
        if (firstOpt) {
          const os = getComputedStyle(firstOpt);
          const oEffBg = effectiveBackground(firstOpt);
          const oEffFg = effectiveForeground(firstOpt, oEffBg);
          optStyles = {
            optionBg: os.backgroundColor,
            optionColor: os.color,
            optionBgLuminance: relLum(oEffBg),
            optionFgLuminance: relLum(oEffFg),
            optionContrast: contrastRatio(oEffFg, oEffBg),
          };
        }
        menuStyles = {
          backgroundColor: ps.backgroundColor,
          color: ps.color,
          bgLuminance: relLum(pEffBg),
          fgLuminance: relLum(pEffFg),
          contrast: contrastRatio(pEffFg, pEffBg),
          optionCount: popup.querySelectorAll("[role='option'], button").length,
          ...optStyles,
        };
      }

      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", bubbles: true }));
      await sleep(100);
      if (findPopup()) {
        trigger.click();
        await sleep(100);
      }

      nodesDropdown = {
        ...triggerStyles,
        triggerStyles,
        menuStyles,
      };
    }
  }
}

tabNav["Обзор"] = await clickTabByName("Обзор");

return JSON.stringify({
  innerWidth: window.innerWidth,
  innerHeight: window.innerHeight,
  scrollWidth: document.documentElement.scrollWidth,
  colorScheme: rootStyle.colorScheme || bodyStyle.colorScheme || "",
  bodyFontFamily: bodyStyle.fontFamily,
  fonts,
  loadedFontFamilies,
  idlePhraseCheck,
  tabNav,
  tabTexts,
  mainTexts,
  nodesSelects,
  nodesDropdown,
  rowBorders,
  divideBorders,
  probeErrors: window.__shluzProbeErrors || [],
});
"""


def _is_external_uri(uri: str) -> bool:
    if not uri or uri.startswith(("data:", "blob:", "about:")):
        return False
    parsed = urllib.parse.urlsplit(uri)
    host = (parsed.hostname or "").lower()
    return host not in ("127.0.0.1", "localhost", "::1")


def run_webkit_probe(url: str, *, timeout_sec: float = 15.0) -> dict:
    result: dict = {
        "ok": False,
        "url": url,
        "gtkVersion": f"{Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}",
        "webkitVersion": (
            f"{WebKit2.get_major_version()}.{WebKit2.get_minor_version()}.{WebKit2.get_micro_version()}"
        ),
        "externalRequests": [],
        "httpErrors": [],
        "loadError": None,
        "crashed": False,
        "data": None,
    }

    ucm = WebKit2.UserContentManager()
    ucm.add_script(
        WebKit2.UserScript(
            _USER_SCRIPT_JS,
            WebKit2.UserContentInjectedFrames.ALL_FRAMES,
            WebKit2.UserScriptInjectionTime.START,
            None,
            None,
        )
    )

    wv = WebKit2.WebView.new_with_user_content_manager(ucm)
    win = Gtk.OffscreenWindow()
    win.set_default_size(1140, 720)
    win.add(wv)
    win.show_all()

    state = {"done": False}
    subresource_errors: list[str] = []

    def _finish() -> bool:
        if not state["done"]:
            state["done"] = True
            Gtk.main_quit()
        return False

    def _on_timeout() -> bool:
        if not state["done"]:
            result["loadError"] = f"Timeout after {timeout_sec}s"
            _finish()
        return False

    def _on_res_finished(res: WebKit2.WebResource) -> None:
        resp = res.get_response()
        if resp is None:
            return
        status = int(resp.get_status_code() or 0)
        if status >= 400:
            uri = res.get_uri() or ""
            result["httpErrors"].append({"url": uri, "status": status})
            subresource_errors.append(f"HTTP {status}: {uri}")

    def _on_res_failed(res: WebKit2.WebResource, err: GLib.Error) -> None:
        uri = res.get_uri() or ""
        msg = err.message if err else "resource load failed"
        result["httpErrors"].append({"url": uri, "error": msg})
        subresource_errors.append(f"resource failed ({uri}): {msg}")

    def _on_resource(_wv: WebKit2.WebView, resource: WebKit2.WebResource, _req: WebKit2.URIRequest) -> None:
        uri = resource.get_uri() or ""
        if _is_external_uri(uri):
            result["externalRequests"].append(uri)
        resource.connect("finished", _on_res_finished)
        resource.connect("failed", _on_res_failed)

    def _on_load_failed(_wv: WebKit2.WebView, _event: WebKit2.LoadEvent, failing_uri: str, error: GLib.Error) -> bool:
        result["loadError"] = f"{failing_uri}: {error.message}"
        _finish()
        return False

    def _on_crashed(_wv: WebKit2.WebView) -> None:
        result["crashed"] = True
        result["loadError"] = "WebKit2 web process crashed"
        _finish()

    def _on_js_done(obj: WebKit2.WebView, res: object) -> None:
        try:
            js_val = obj.call_async_javascript_function_finish(res)
            raw_json = js_val.to_string()
            data = json.loads(raw_json)
            probe_errors = list(data.get("probeErrors") or []) + list(subresource_errors)
            data["probeErrors"] = probe_errors
            result["data"] = data
            result["ok"] = (
                not result["crashed"]
                and result["loadError"] is None
                and len(result["externalRequests"]) == 0
                and len(result["httpErrors"]) == 0
                and len(probe_errors) == 0
            )
        except Exception as exc:
            result["loadError"] = f"JS evaluation error: {exc}"
        finally:
            _finish()

    def _run_js() -> bool:
        wv.call_async_javascript_function(_AUDIT_ASYNC_JS, -1, None, None, None, None, _on_js_done)
        return False

    def _on_load_changed(_wv: WebKit2.WebView, load_event: WebKit2.LoadEvent) -> None:
        if load_event == WebKit2.LoadEvent.FINISHED:
            GLib.timeout_add(300, _run_js)

    wv.connect("resource-load-started", _on_resource)
    wv.connect("load-failed", _on_load_failed)
    wv.connect("web-process-crashed", _on_crashed)
    wv.connect("load-changed", _on_load_changed)

    GLib.timeout_add(int(timeout_sec * 1000), _on_timeout)
    wv.load_uri(url)
    Gtk.main()
    win.destroy()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Shluz GTK3/WebKit2 4.1 E2E probe")
    ap.add_argument("--url", required=True, help="Target http://127.0.0.1:<port>/ URL")
    ap.add_argument("--self-check", action="store_true", help="Run self-check mode")
    ap.add_argument("--timeout", type=float, default=15.0, help="Timeout seconds")
    args = ap.parse_args()

    res = run_webkit_probe(args.url, timeout_sec=args.timeout)
    sys.stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
