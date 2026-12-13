#!/usr/bin/env node
/**
 * Opaque-box headless Playwright Chromium probe for Shluz E2E tests.
 * Resolves Playwright & cached Chromium offline without touching workspace node_modules.
 */

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const TABS = ["Обзор", "Серверы", "WARP Хопы", "Журнал", "Настройки"];

function parseArgs(argv) {
  const args = {
    url: "",
    mode: "audit",
    selfCheck: false,
    viewport: "1140x720",
    subUrl: "",
    rawSub: "",
    subName: "E2E Test Sub",
    reducedMotion: false,
    deleteAfter: false,
  };
  for (let i = 2; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === "--url") args.url = argv[++i] || "";
    else if (a === "--mode") args.mode = argv[++i] || "audit";
    else if (a === "--self-check") args.selfCheck = true;
    else if (a === "--viewport") args.viewport = argv[++i] || "1140x720";
    else if (a === "--sub-url") args.subUrl = argv[++i] || "";
    else if (a === "--raw-sub") args.rawSub = argv[++i] || "";
    else if (a === "--sub-name") args.subName = argv[++i] || "E2E Test Sub";
    else if (a === "--reduced-motion") args.reducedMotion = true;
    else if (a === "--delete-after") args.deleteAfter = true;
  }
  return args;
}

async function resolvePlaywright() {
  const req = createRequire(import.meta.url);
  for (const pkg of ["playwright", "playwright-core"]) {
    try {
      const mod = req(pkg);
      if (mod?.chromium) return mod;
    } catch {
      // Try next strategy
    }
  }

  const home = os.homedir();
  const msCache = path.join(home, ".cache", "ms-playwright");

  // Strategy 2: .links/* (e.g. playwright-core 1.65.0 matching chromium-1254)
  const linksDir = path.join(msCache, ".links");
  if (fs.existsSync(linksDir)) {
    for (const entry of fs.readdirSync(linksDir)) {
      const base = path.join(linksDir, entry);
      for (const candidate of [
        path.join(base, "index.js"),
        path.join(base, "index.mjs"),
        path.join(base, "lib", "inprocess.js"),
      ]) {
        if (fs.existsSync(candidate)) {
          try {
            const mod = req(candidate);
            if (mod?.chromium) return mod;
          } catch {
            try {
              const mod = await import(pathToFileURL(candidate).href);
              if (mod?.chromium) return mod;
              if (mod?.default?.chromium) return mod.default;
            } catch {
              // continue
            }
          }
        }
      }
    }
  }

  // Strategy 3: ~/.npm/_npx/*/node_modules/playwright
  const npxDir = path.join(home, ".npm", "_npx");
  if (fs.existsSync(npxDir)) {
    for (const hashDir of fs.readdirSync(npxDir)) {
      for (const pkgName of ["playwright", "playwright-core"]) {
        const idx = path.join(npxDir, hashDir, "node_modules", pkgName, "index.mjs");
        if (fs.existsSync(idx)) {
          try {
            const mod = await import(pathToFileURL(idx).href);
            if (mod?.chromium) return mod;
            if (mod?.default?.chromium) return mod.default;
          } catch {
            // continue
          }
        }
      }
    }
  }

  throw new Error("Could not resolve playwright/playwright-core offline");
}

function resolveChromiumExecutable(pw) {
  if (process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH) {
    const p = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
    if (fs.existsSync(p)) return p;
  }
  try {
    const p = pw.chromium.executablePath();
    if (p && fs.existsSync(p)) return p;
  } catch {
    // fallback scan
  }

  const msCache = path.join(os.homedir(), ".cache", "ms-playwright");
  if (fs.existsSync(msCache)) {
    const entries = fs.readdirSync(msCache).sort().reverse();
    for (const e of entries) {
      if (e.startsWith("chromium_headless_shell-")) {
        const p = path.join(msCache, e, "chrome-headless-shell-linux64", "chrome-headless-shell");
        if (fs.existsSync(p)) return p;
      }
    }
    for (const e of entries) {
      if (e.startsWith("chromium-")) {
        const p = path.join(msCache, e, "chrome-linux64", "chrome");
        if (fs.existsSync(p)) return p;
      }
    }
  }

  for (const sysPath of ["/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"]) {
    if (fs.existsSync(sysPath)) return sysPath;
  }
  return undefined;
}

function isExternalUrl(rawUrl) {
  if (!rawUrl || rawUrl.startsWith("data:") || rawUrl.startsWith("blob:") || rawUrl.startsWith("about:")) {
    return false;
  }
  try {
    const u = new URL(rawUrl);
    return u.hostname !== "127.0.0.1" && u.hostname !== "localhost" && u.hostname !== "[::1]";
  } catch {
    return false;
  }
}

async function clickTab(page, tabName) {
  const t0 = Date.now();
  let locator = page
    .locator("nav button:visible, aside button:visible, [role='tab']:visible")
    .filter({ hasText: tabName })
    .first();
  if ((await locator.count()) === 0) {
    locator = page.locator("button:visible").filter({ hasText: tabName }).first();
  }
  if ((await locator.count()) === 0) {
    return {
      tab: tabName,
      clicked: false,
      elapsedMs: Date.now() - t0,
      ariaCurrentMatched: false,
      activeText: "",
    };
  }
  await locator.waitFor({ state: "visible", timeout: 5000 });
  await locator.click();
  await page.waitForTimeout(260);
  const elapsedMs = Date.now() - t0;
  let activeLoc = page.locator(`[aria-current="page"]:visible, [role="tab"][aria-selected="true"]:visible`);
  if ((await activeLoc.count()) === 0) {
    activeLoc = page.locator(`[aria-current="page"], [role="tab"][aria-selected="true"]`);
  }
  const activeCount = await activeLoc.count();
  const activeText = activeCount > 0 ? await activeLoc.first().innerText() : "";
  return {
    tab: tabName,
    clicked: true,
    elapsedMs,
    ariaCurrentMatched: activeText.includes(tabName),
    activeText: activeText.trim(),
  };
}

async function inspectDomMetrics(page) {
  return page.evaluate(async () => {
    await document.fonts.ready;

    function parseRgb(str) {
      if (!str) return null;
      const m = str.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
      if (!m) return null;
      return {
        r: Number(m[1]),
        g: Number(m[2]),
        b: Number(m[3]),
        a: m[4] === undefined ? 1 : Number(m[4]),
      };
    }

    function compositeOver(fg, bg) {
      if (!fg) return bg;
      if (!bg) return fg;
      const a = Math.max(0, Math.min(1, fg.a));
      return {
        r: fg.r * a + bg.r * (1 - a),
        g: fg.g * a + bg.g * (1 - a),
        b: fg.b * a + bg.b * (1 - a),
        a: 1,
      };
    }

    function effectiveBackground(el) {
      const chain = [];
      let cur = el;
      while (cur) {
        const bg = parseRgb(getComputedStyle(cur).backgroundColor);
        if (bg) chain.push(bg);
        cur = cur.parentElement;
      }
      // Browser default root canvas is white if html/body are transparent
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
      const chan = [rgb.r, rgb.g, rgb.b].map((v) => {
        const s = v / 255;
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * chan[0] + 0.7152 * chan[1] + 0.0722 * chan[2];
    }

    function contrastRatio(fg, bg) {
      const l1 = relLum(fg);
      const l2 = relLum(bg);
      if (l1 === null || l2 === null) return null;
      const hi = Math.max(l1, l2);
      const lo = Math.min(l1, l2);
      return (hi + 0.05) / (lo + 0.05);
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

    const fonts = [];
    for (const f of document.fonts) {
      fonts.push({
        family: f.family.replace(/^["']|["']$/g, ""),
        weight: String(f.weight),
        style: f.style,
        status: f.status,
      });
    }

    const bodyStyle = getComputedStyle(document.body);
    const rootStyle = getComputedStyle(document.documentElement);

    // Measure word gaps for "Нет активного выхода" if present in visible DOM text nodes
    function measurePhraseGaps(phrase) {
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      const segments = [];
      let full = "";
      let node;
      while ((node = walker.nextNode())) {
        const val = node.nodeValue || "";
        if (!val) continue;
        const p = node.parentElement;
        if (!p || !isElementVisible(p)) continue;
        const r = p.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) continue;
        const start = full.length;
        full += val;
        segments.push({ node, start, end: full.length });
      }

      const collapsedPhrase = phrase.replace(/\s+/g, "");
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
        const range = document.createRange();
        const sSeg = segments.find((s) => pos >= s.start && pos < s.end);
        const eSeg = segments.find((s) => endPos > s.start && endPos <= s.end);
        if (sSeg && eSeg) {
          range.setStart(sSeg.node, pos - sSeg.start);
          range.setEnd(eSeg.node, endPos - eSeg.start);
          const r = range.getBoundingClientRect();
          rects.push({ word: w, left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height });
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

    // Native <select> check (compositing transparent/semi-transparent backgrounds)
    const selects = Array.from(document.querySelectorAll("select")).map((el) => {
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

    // Divider colors across table rows and divide-y / card-mono children (Tailwind v4 uses border-bottom-width > 0)
    function collectVisibleBorders(selector) {
      const out = [];
      for (const el of document.querySelectorAll(selector)) {
        const s = getComputedStyle(el);
        const topW = parseFloat(s.borderTopWidth) || 0;
        const botW = parseFloat(s.borderBottomWidth) || 0;
        if (s.borderTopStyle !== "none" && topW > 0) {
          out.push({
            side: "top",
            borderColor: s.borderTopColor,
            borderWidth: s.borderTopWidth,
            rgb: parseRgb(s.borderTopColor),
          });
        }
        if (s.borderBottomStyle !== "none" && botW > 0) {
          out.push({
            side: "bottom",
            borderColor: s.borderBottomColor,
            borderWidth: s.borderBottomWidth,
            rgb: parseRgb(s.borderBottomColor),
          });
        }
      }
      return out;
    }

    const rowBorders = collectVisibleBorders("tbody tr");
    const divideChildren = collectVisibleBorders('[class*="divide-y"] > *, .card-mono > *');

    // Measure Latin & Cyrillic Range rects
    function measureSampleBox(sample) {
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const val = node.nodeValue || "";
        const idx = val.indexOf(sample);
        if (idx !== -1) {
          const r = document.createRange();
          r.setStart(node, idx);
          r.setEnd(node, idx + sample.length);
          const rect = r.getBoundingClientRect();
          if (rect.width > 0 && rect.height > 0) {
            return { found: true, width: rect.width, height: rect.height };
          }
        }
      }
      return { found: false, width: 0, height: 0 };
    }

    const navButtons = Array.from(document.querySelectorAll("nav button, aside button, [role='tab']")).map((b) => {
      const r = b.getBoundingClientRect();
      const visible = r.width > 0 && r.height > 0 && isElementVisible(b);
      return {
        text: (b.innerText || b.textContent || "").trim(),
        visible,
        ariaCurrent: b.getAttribute("aria-current") || b.getAttribute("aria-selected") || "",
      };
    });

    const bodyText = document.body ? document.body.innerText || "" : "";
    const mainEl = document.querySelector("main");
    const mainText = mainEl ? (mainEl.innerText || "").trim() : "";
    const ariaLabels = Array.from(document.querySelectorAll("[aria-label]")).map((el) => el.getAttribute("aria-label") || "");

    return {
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
      scrollWidth: document.documentElement.scrollWidth,
      overflowX: document.documentElement.scrollWidth > window.innerWidth,
      colorScheme: rootStyle.colorScheme || bodyStyle.colorScheme || "",
      bodyFontFamily: bodyStyle.fontFamily,
      bodyBackgroundColor: bodyStyle.backgroundColor,
      bodyColor: bodyStyle.color,
      fonts,
      loadedFontFamilies: Array.from(new Set(fonts.filter((f) => f.status === "loaded").map((f) => f.family))),
      reducedMotionMatches: window.matchMedia("(prefers-reduced-motion: reduce)").matches,
      idlePhraseCheck: measurePhraseGaps("Нет активного выхода"),
      latinBox: measureSampleBox("Shluz"),
      cyrillicBox: measureSampleBox("Обзор"),
      selects,
      rowBorders,
      divideChildren,
      navButtons,
      bodyText,
      mainText,
      ariaLabels,
      hasBacktickShortcut: /\(`U`\)/.test(bodyText),
    };
  });
}

async function inspectDropdownOnNodesTab(page) {
  await clickTab(page, "Серверы");

  const snapLayout = async () =>
    page.evaluate(() => {
      const container = document.querySelector("main table, main .card-mono, main");
      const r = container ? container.getBoundingClientRect() : { top: 0, left: 0, width: 0, height: 0 };
      return {
        scrollWidth: document.documentElement.scrollWidth,
        scrollHeight: document.documentElement.scrollHeight,
        innerWidth: window.innerWidth,
        containerRect: { top: r.top, left: r.left, width: r.width, height: r.height },
      };
    });

  const layoutBefore = await snapLayout();

  // Inspect ALL <select> elements if any are present
  const nativeSelectCount = await page.locator("select").count();
  if (nativeSelectCount > 0) {
    const nativeInfo = await page.evaluate(() => {
      function parseRgb(str) {
        if (!str) return null;
        const m = str.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
        return m ? { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) } : null;
      }
      function compositeOver(fg, bg) {
        if (!fg) return bg;
        const a = Math.max(0, Math.min(1, fg.a));
        return { r: fg.r * a + bg.r * (1 - a), g: fg.g * a + bg.g * (1 - a), b: fg.b * a + bg.b * (1 - a), a: 1 };
      }
      function effectiveBg(el) {
        const chain = [];
        let cur = el;
        while (cur) {
          const bg = parseRgb(getComputedStyle(cur).backgroundColor);
          if (bg) chain.push(bg);
          cur = cur.parentElement;
        }
        let out = { r: 255, g: 255, b: 255, a: 1 };
        for (let i = chain.length - 1; i >= 0; i -= 1) out = compositeOver(chain[i], out);
        return out;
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

      const selects = Array.from(document.querySelectorAll("select")).map((el) => {
        const s = getComputedStyle(el);
        const effBg = effectiveBg(el);
        const rawFg = parseRgb(s.color);
        const effFg = rawFg && rawFg.a < 1 ? compositeOver(rawFg, effBg) : rawFg;
        return {
          ariaLabel: el.getAttribute("aria-label") || "",
          appearance: s.appearance || s.webkitAppearance || "",
          backgroundColor: s.backgroundColor,
          color: s.color,
          bgLuminance: relLum(effBg),
          fgLuminance: relLum(effFg),
          contrast: contrastRatio(effFg, effBg),
        };
      });
      const worstBg = Math.max(...selects.map((x) => (x.bgLuminance === null ? 1 : x.bgLuminance)));
      const worstContrast = Math.min(...selects.map((x) => (x.contrast === null ? 0 : x.contrast)));
      const anyAuto = selects.some((x) => x.appearance === "auto");
      return {
        kind: "native_select",
        nativeSelectCount: selects.length,
        selects,
        appearance: anyAuto ? "auto" : selects[0].appearance,
        backgroundColor: selects[0].backgroundColor,
        color: selects[0].color,
        bgLuminance: worstBg,
        contrast: worstContrast,
      };
    });
    return {
      ...nativeInfo,
      menuVisibleBeforeEscape: false,
      menuClosedAfterEscape: false,
      scrollWidthBefore: layoutBefore.scrollWidth,
      scrollWidthDuring: layoutBefore.scrollWidth,
      scrollWidthAfter: layoutBefore.scrollWidth,
      maxScrollWidthDelta: 0,
      containerDeltaPx: 0,
    };
  }

  // Prioritize Country filter trigger using JS Unicode-safe .toLowerCase() matching before generic combobox/haspopup
  const foundTrigger = await page.evaluate(() => {
    for (const old of document.querySelectorAll("[data-shluz-probe-trigger]")) {
      old.removeAttribute("data-shluz-probe-trigger");
    }
    const isVis = (el) => {
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return false;
      let cur = el;
      while (cur && cur !== document.documentElement) {
        const cs = getComputedStyle(cur);
        if (cs.display === "none" || cs.visibility === "hidden") return false;
        cur = cur.parentElement;
      }
      return true;
    };
    const candidates = Array.from(document.querySelectorAll("button, [role='combobox'], [aria-haspopup]")).filter(isVis);
    let chosen =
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

    if (!chosen) return false;
    chosen.setAttribute("data-shluz-probe-trigger", "1");
    return true;
  });

  if (!foundTrigger) {
    return {
      kind: "none_found",
      nativeSelectCount: 0,
      menuVisibleBeforeEscape: false,
      menuClosedAfterEscape: false,
      scrollWidthBefore: layoutBefore.scrollWidth,
      scrollWidthDuring: layoutBefore.scrollWidth,
      scrollWidthAfter: layoutBefore.scrollWidth,
      maxScrollWidthDelta: 0,
      containerDeltaPx: 0,
    };
  }

  const trigger = page.locator('[data-shluz-probe-trigger="1"]').first();
  const triggerStyles = await trigger.evaluate((el) => {
    function parseRgb(str) {
      if (!str) return null;
      const m = str.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
      return m ? { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) } : null;
    }
    function compositeOver(fg, bg) {
      if (!fg) return bg;
      const a = Math.max(0, Math.min(1, fg.a));
      return { r: fg.r * a + bg.r * (1 - a), g: fg.g * a + bg.g * (1 - a), b: fg.b * a + bg.b * (1 - a), a: 1 };
    }
    function effectiveBg(node) {
      const chain = [];
      let cur = node;
      while (cur) {
        const bg = parseRgb(getComputedStyle(cur).backgroundColor);
        if (bg) chain.push(bg);
        cur = cur.parentElement;
      }
      let out = { r: 255, g: 255, b: 255, a: 1 };
      for (let i = chain.length - 1; i >= 0; i -= 1) out = compositeOver(chain[i], out);
      return out;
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

    const s = getComputedStyle(el);
    const effBg = effectiveBg(el);
    const rawFg = parseRgb(s.color);
    const effFg = rawFg && rawFg.a < 1 ? compositeOver(rawFg, effBg) : rawFg;
    return {
      backgroundColor: s.backgroundColor,
      color: s.color,
      bgLuminance: relLum(effBg),
      fgLuminance: relLum(effFg),
      contrast: contrastRatio(effFg, effBg),
      text: (el.innerText || "").trim(),
    };
  });

  await trigger.click();
  await page.waitForTimeout(180);
  const layoutDuring = await snapLayout();

  const inspectMenu = async () =>
    page.evaluate(() => {
      function parseRgb(str) {
        if (!str) return null;
        const m = str.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
        return m ? { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) } : null;
      }
      function compositeOver(fg, bg) {
        if (!fg) return bg;
        const a = Math.max(0, Math.min(1, fg.a));
        return { r: fg.r * a + bg.r * (1 - a), g: fg.g * a + bg.g * (1 - a), b: fg.b * a + bg.b * (1 - a), a: 1 };
      }
      function effectiveBg(node) {
        const chain = [];
        let cur = node;
        while (cur) {
          const bg = parseRgb(getComputedStyle(cur).backgroundColor);
          if (bg) chain.push(bg);
          cur = cur.parentElement;
        }
        let out = { r: 255, g: 255, b: 255, a: 1 };
        for (let i = chain.length - 1; i >= 0; i -= 1) out = compositeOver(chain[i], out);
        return out;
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
      function isVis(el) {
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return false;
        let cur = el;
        while (cur && cur !== document.documentElement) {
          const cs = getComputedStyle(cur);
          if (cs.display === "none" || cs.visibility === "hidden" || cs.opacity === "0") return false;
          cur = cur.parentElement;
        }
        return true;
      }

      const triggerEl = document.querySelector('[data-shluz-probe-trigger="1"]');
      const rolePopups = Array.from(document.querySelectorAll('[role="listbox"], [role="menu"]')).filter(isVis);
      const popup =
        rolePopups[0] ||
        Array.from(document.querySelectorAll("div, ul")).find((el) => {
          if (!isVis(el)) return false;
          if (triggerEl && el.contains(triggerEl)) return false;
          const r = el.getBoundingClientRect();
          const s = getComputedStyle(el);
          const txt = el.innerText || "";
          const visOpts = Array.from(el.querySelectorAll("button, [role='option']")).filter(isVis);
          return (
            r.height > 40 &&
            r.width > 60 &&
            visOpts.length >= 2 &&
            (s.position === "absolute" || s.position === "fixed" || txt.includes("Все страны") || txt.includes("DE") || txt.includes("NL"))
          );
        });

      if (!popup) return null;
      const s = getComputedStyle(popup);
      const effBg = effectiveBg(popup);
      const rawFg = parseRgb(s.color);
      const effFg = rawFg && rawFg.a < 1 ? compositeOver(rawFg, effBg) : rawFg;

      const firstOpt = popup.querySelector("[role='option'], button");
      let optStyles = {};
      if (firstOpt) {
        const os = getComputedStyle(firstOpt);
        const optEffBg = effectiveBg(firstOpt);
        const optRawFg = parseRgb(os.color);
        const optEffFg = optRawFg && optRawFg.a < 1 ? compositeOver(optRawFg, optEffBg) : optRawFg;
        optStyles = {
          optionBg: os.backgroundColor,
          optionColor: os.color,
          optionBgLuminance: relLum(optEffBg),
          optionFgLuminance: relLum(optEffFg),
          optionContrast: contrastRatio(optEffFg, optEffBg),
        };
      }

      return {
        backgroundColor: s.backgroundColor,
        color: s.color,
        borderColor: s.borderColor,
        bgLuminance: relLum(effBg),
        fgLuminance: relLum(effFg),
        contrast: contrastRatio(effFg, effBg),
        optionCount: popup.querySelectorAll("[role='option'], button").length,
        ...optStyles,
      };
    });

  const menuStyles = await inspectMenu();
  const menuVisibleBeforeEscape = Boolean(menuStyles && menuStyles.optionCount >= 1);

  // Press Escape and verify menu closes without layout shift
  await page.keyboard.press("Escape").catch(() => {});
  await page.waitForTimeout(180);
  const menuAfterEscape = await inspectMenu();
  const menuClosedAfterEscape = menuVisibleBeforeEscape && menuAfterEscape === null;
  const layoutAfter = await snapLayout();

  await page.evaluate(() => {
    for (const old of document.querySelectorAll("[data-shluz-probe-trigger]")) {
      old.removeAttribute("data-shluz-probe-trigger");
    }
  });

  const maxScrollWidthDelta = Math.max(
    Math.abs(layoutDuring.scrollWidth - layoutBefore.scrollWidth),
    Math.abs(layoutAfter.scrollWidth - layoutBefore.scrollWidth),
  );
  const rectDelta = (a, b) =>
    Math.max(Math.abs(a.top - b.top), Math.abs(a.left - b.left), Math.abs(a.width - b.width));
  const containerDeltaPx = Number(
    Math.max(
      rectDelta(layoutBefore.containerRect, layoutDuring.containerRect),
      rectDelta(layoutBefore.containerRect, layoutAfter.containerRect),
    ).toFixed(2),
  );

  return {
    kind: "custom_dropdown",
    nativeSelectCount: 0,
    triggerStyles,
    menuStyles,
    menuVisibleBeforeEscape,
    menuClosedAfterEscape,
    scrollWidthBefore: layoutBefore.scrollWidth,
    scrollWidthDuring: layoutDuring.scrollWidth,
    scrollWidthAfter: layoutAfter.scrollWidth,
    innerWidth: layoutBefore.innerWidth,
    maxScrollWidthDelta,
    containerDeltaPx,
  };
}

async function runAudit(page, args) {
  const tabsReport = [];
  const allTexts = {};
  const allMainTexts = {};
  const allAria = [];
  const tabMetrics = {};

  for (const tab of TABS) {
    const nav = await clickTab(page, tab);
    tabsReport.push(nav);
    const m = await inspectDomMetrics(page);
    allTexts[tab] = m.bodyText;
    allMainTexts[tab] = m.mainText;
    allAria.push(...m.ariaLabels);
    tabMetrics[tab] = {
      overflowX: m.overflowX,
      scrollWidth: m.scrollWidth,
      innerWidth: m.innerWidth,
      selects: m.selects,
      rowBorders: m.rowBorders,
      divideChildren: m.divideChildren,
      hasBacktickShortcut: m.hasBacktickShortcut,
      navButtons: m.navButtons,
      idlePhraseCheck: m.idlePhraseCheck,
    };
  }

  // Return to Обзор for baseline typography & idle check
  await clickTab(page, "Обзор");
  const overviewMetrics = await inspectDomMetrics(page);
  const dropdownCheck = await inspectDropdownOnNodesTab(page);

  return {
    tabsReport,
    tabMetrics,
    overviewMetrics,
    dropdownCheck,
    allTexts,
    allMainTexts,
    allAria: Array.from(new Set(allAria)),
  };
}

async function runReducedMotion(page) {
  const sampleAnims = () =>
    page.evaluate(() => {
      const els = Array.from(
        document.querySelectorAll(".flap-char, .dot-live, .orb-spinner, .skeleton-box, [data-testid='tab-panel'], main > div"),
      );
      return els.map((el) => {
        const s = getComputedStyle(el);
        return {
          cls: typeof el.className === "string" ? el.className : String(el.getAttribute("class") || ""),
          animationName: s.animationName,
          animationDuration: s.animationDuration,
          transitionDuration: s.transitionDuration,
          opacity: s.opacity,
        };
      });
    });

  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.waitForTimeout(150);
  await clickTab(page, "Обзор");
  const unreducedStyles = await sampleAnims();

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForTimeout(150);
  const before = await inspectDomMetrics(page);
  const switch1 = await clickTab(page, "Серверы");
  const switch2 = await clickTab(page, "Обзор");
  const reducedStyles = await sampleAnims();
  const reducedMotionMatches = await page.evaluate(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  return {
    reducedMotionMatches: before.reducedMotionMatches && reducedMotionMatches,
    switch1,
    switch2,
    animCheck: {
      reducedMotionMatches,
      unreducedStyles,
      styles: reducedStyles,
    },
  };
}

async function runSubscriptionsScenario(page, args) {
  await clickTab(page, "Серверы");

  const urlSelector =
    'input[placeholder*="http" i], input[placeholder*="URL" i], input[type="url"], input[name="url"], input[aria-label*="URL" i]';
  const rawSelector =
    'textarea[placeholder*="подпис" i], textarea[placeholder*="vless" i], textarea[name="raw_content"], textarea';

  const isVisibleAny = async (sel) => {
    const loc = page.locator(sel);
    const cnt = await loc.count();
    for (let i = 0; i < cnt; i += 1) {
      if (await loc.nth(i).isVisible().catch(() => false)) return true;
    }
    return false;
  };

  let inputVisible = await isVisibleAny(args.subUrl ? urlSelector : rawSelector);
  if (!inputVisible) {
    let openBtn = page.locator("button:visible").filter({ hasText: /Добавить подписк/i }).first();
    if ((await openBtn.count()) === 0) {
      openBtn = page.locator("button:visible").filter({ hasText: /Подписк/i }).first();
    }
    if ((await openBtn.count()) === 0) {
      return { ok: false, error: "Subscription management button/panel not found in Серверы UI" };
    }
    await openBtn.click();
    await page.waitForTimeout(250);
    inputVisible = await isVisibleAny(args.subUrl ? urlSelector : rawSelector);
  }

  // If rawSub requested and textarea isn't visible yet, check for a Raw/Paste mode toggle button
  if (args.rawSub && !(await isVisibleAny(rawSelector))) {
    const rawModeBtn = page.locator("button:visible").filter({ hasText: /Вставить|Текст|Список|Raw|Импорт/i }).first();
    if ((await rawModeBtn.count()) > 0) {
      await rawModeBtn.click();
      await page.waitForTimeout(150);
    }
  }

  const activeInput = page.locator(`${args.subUrl ? urlSelector : rawSelector}:visible`).first();
  if ((await activeInput.count()) === 0) {
    return {
      ok: false,
      error: args.subUrl ? "Subscription URL input not found in UI" : "Raw subscription textarea not found in UI",
    };
  }

  // Scope form container around the active input (never click global .last() submit button)
  let container = activeInput.locator("xpath=ancestor::form[1]");
  if ((await container.count()) === 0) {
    container = activeInput.locator("xpath=ancestor::*[@role='dialog'][1]");
  }
  if ((await container.count()) === 0) {
    container = activeInput.locator("xpath=ancestor::*[contains(@class,'card-mono') or self::section][1]");
  }

  const nameInput = container
    .locator('input[placeholder*="назван" i], input[name="name"], input[aria-label*="назван" i]')
    .first();
  if ((await nameInput.count()) > 0 && (await nameInput.isVisible())) {
    await nameInput.fill(args.subName);
  }

  await activeInput.fill(args.subUrl || args.rawSub);

  let submitBtn = container.locator("button[type='submit']:visible").first();
  if ((await submitBtn.count()) === 0) {
    submitBtn = container.locator("button:visible").filter({ hasText: /Добавить|Сохранить|Импортировать/i }).first();
  }
  if ((await submitBtn.count()) === 0) {
    return { ok: false, error: "Scoped subscription submit button not found" };
  }
  await submitBtn.click();
  await page.waitForTimeout(750);

  const readMain = () => page.evaluate(() => (document.querySelector("main")?.innerText || document.body.innerText || ""));
  const afterAddText = await readMain();

  // Trigger health check if button exists
  const checkBtn = page.locator("button:visible").filter({ hasText: /Проверить|Прозвонить/i }).first();
  let checkTriggered = false;
  if ((await checkBtn.count()) > 0) {
    await checkBtn.click();
    checkTriggered = true;
    await page.waitForTimeout(900);
  }
  const afterCheckText = await readMain();
  const hasHealthBadges = /(?:Живой|Офлайн|\d+\s*ms)/i.test(afterCheckText);

  // Trigger UI subscription refresh if present
  const refreshTriggered = await page.evaluate(() => {
    const btns = Array.from(document.querySelectorAll("main button"));
    const cand = btns.find((b) => {
      const r = b.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return false;
      const txt = (b.innerText || "").toLowerCase();
      const al = (b.getAttribute("aria-label") || "").toLowerCase();
      const tt = (b.getAttribute("title") || "").toLowerCase();
      const all = `${txt} ${al} ${tt}`;
      return all.includes("обнов") && !all.includes("хоп");
    });
    if (!cand) return false;
    cand.click();
    return true;
  });
  if (refreshTriggered) {
    await page.waitForTimeout(600);
  }
  const afterRefreshText = await readMain();

  // Reload page and verify persistence
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForTimeout(450);
  await clickTab(page, "Серверы");
  const afterReloadText = await readMain();

  let deleteTriggered = false;
  let afterDeleteText = afterReloadText;
  if (args.deleteAfter) {
    // Ensure subscription list is visible if behind a toggle
    const hasDelNow = await page.evaluate(() =>
      Array.from(document.querySelectorAll("main button")).some((b) => {
        const r = b.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return false;
        const s = `${b.innerText || ""} ${b.getAttribute("aria-label") || ""} ${b.getAttribute("title") || ""}`.toLowerCase();
        return s.includes("удал");
      }),
    );
    if (!hasDelNow) {
      const toggleBtn = page.locator("button:visible").filter({ hasText: /Подписк/i }).first();
      if ((await toggleBtn.count()) > 0) {
        await toggleBtn.click();
        await page.waitForTimeout(250);
      }
    }
    deleteTriggered = await page.evaluate(() => {
      const btns = Array.from(document.querySelectorAll("main button"));
      const delBtn = btns.find((b) => {
        const r = b.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return false;
        const s = `${b.innerText || ""} ${b.getAttribute("aria-label") || ""} ${b.getAttribute("title") || ""}`.toLowerCase();
        return s.includes("удал");
      });
      if (!delBtn) return false;
      delBtn.click();
      return true;
    });
    if (deleteTriggered) {
      await page.waitForTimeout(300);
      // Confirm dialog if one opened
      await page.evaluate(() => {
        const dlg = document.querySelector("[role='dialog']");
        if (!dlg) return;
        const confirmBtn = Array.from(dlg.querySelectorAll("button")).find((b) =>
          /удал|подтверд|да/i.test(b.innerText || ""),
        );
        if (confirmBtn) confirmBtn.click();
      });
      await page.waitForTimeout(500);
    }
    afterDeleteText = await readMain();
  }

  return {
    ok: true,
    checkTriggered,
    hasHealthBadges,
    refreshTriggered,
    deleteTriggered,
    afterAddText,
    afterCheckText,
    afterRefreshText,
    afterReloadText,
    afterDeleteText,
  };
}

async function runShortcutsGuardScenario(page) {
  await clickTab(page, "Серверы");
  const searchInput = page.locator('input[type="text"]:visible, input[type="search"]:visible, input:not([type]):visible').first();
  if ((await searchInput.count()) === 0) {
    return { ok: false, error: "No input element found on Серверы" };
  }
  await searchInput.click();
  await searchInput.type("rqumc");
  await page.waitForTimeout(250);
  const val = await searchInput.inputValue();
  return { ok: val === "rqumc", typedValue: val };
}

async function runQolScenario(page) {
  const checkCopyAndFastest = async () =>
    page.evaluate(() => {
      const btns = Array.from(document.querySelectorAll("main button, aside button"));
      const vis = btns.filter((b) => {
        const r = b.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
      });
      const hasCopy = vis.some((b) => {
        const s = `${b.innerText || ""} ${b.getAttribute("aria-label") || ""} ${b.getAttribute("title") || ""}`.toLowerCase();
        return s.includes("копир") || s.includes("copy") || s.includes("http_proxy");
      });
      const hasFastest = vis.some((b) => {
        const s = `${b.innerText || ""} ${b.getAttribute("aria-label") || ""} ${b.getAttribute("title") || ""}`.toLowerCase();
        return s.includes("быстрейш");
      });
      return { hasCopy, hasFastest };
    });

  await clickTab(page, "Обзор");
  const ovRes = await checkCopyAndFastest();

  await clickTab(page, "Серверы");
  const srvRes = await checkCopyAndFastest();

  const favoriteToggled = await page.evaluate(() => {
    const btns = Array.from(document.querySelectorAll("main button"));
    const fav = btns.find((b) => {
      const r = b.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return false;
      const txt = b.innerText || "";
      const al = (b.getAttribute("aria-label") || "").toLowerCase();
      const tt = (b.getAttribute("title") || "").toLowerCase();
      return al.includes("избран") || tt.includes("избран") || txt.includes("★") || txt.includes("☆") || al.includes("star") || al.includes("pin");
    });
    if (!fav) return false;
    fav.click();
    return true;
  });
  if (favoriteToggled) {
    await page.waitForTimeout(250);
  }

  await clickTab(page, "Настройки");
  const settingsText = await page.evaluate(() => document.querySelector("main")?.innerText || document.body.innerText || "");
  const hasAutoConnect = /автоподключ|auto.?connect/i.test(settingsText);
  const hasBackup = /резервн|экспорт|backup/i.test(settingsText);

  return {
    ok: true,
    hasCopyBtn: ovRes.hasCopy || srvRes.hasCopy,
    hasFastestBtn: ovRes.hasFastest || srvRes.hasFastest,
    favoriteToggled,
    hasAutoConnect,
    hasBackup,
    settingsText,
  };
}

async function main() {
  const args = parseArgs(process.argv);
  if (!args.url) {
    console.error("Missing --url");
    process.exit(2);
  }

  const [vw, vh] = args.viewport.split("x").map((v) => Number(v) || 0);
  const viewport = { width: vw || 1140, height: vh || 720 };

  const pw = await resolvePlaywright();
  const executablePath = resolveChromiumExecutable(pw);
  const browser = await pw.chromium.launch({
    headless: true,
    executablePath,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });

  const consoleErrors = [];
  const pageErrors = [];
  const externalRequests = [];
  const httpErrors = [];

  try {
    const context = await browser.newContext({
      viewport,
      reducedMotion: args.reducedMotion ? "reduce" : "no-preference",
    });
    await context.grantPermissions(["clipboard-read", "clipboard-write"]).catch(() => {});
    const page = await context.newPage();

    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });
    page.on("pageerror", (err) => {
      pageErrors.push(String(err));
    });
    page.on("request", (req) => {
      const u = req.url();
      if (isExternalUrl(u)) externalRequests.push(u);
    });
    page.on("response", (resp) => {
      if (resp.status() >= 500) {
        httpErrors.push({ url: resp.url(), status: resp.status() });
      }
    });

    await page.goto(args.url, { waitUntil: "domcontentloaded", timeout: 15000 });
    await page.waitForTimeout(450);

    let data = {};
    if (args.selfCheck) {
      const audit = await runAudit(page, args);
      const rm = await runReducedMotion(page);
      data = {
        selfCheck: true,
        tabsVisited: audit.tabsReport.length,
        fontsLoaded: audit.overviewMetrics.loadedFontFamilies,
        reducedMotionOk: rm.reducedMotionMatches,
        tabsReport: audit.tabsReport,
      };
    } else if (args.mode === "audit" || args.mode === "narrow") {
      data = await runAudit(page, args);
    } else if (args.mode === "reduced-motion") {
      data = await runReducedMotion(page);
    } else if (args.mode === "subscriptions") {
      data = await runSubscriptionsScenario(page, args);
    } else if (args.mode === "shortcuts") {
      data = await runShortcutsGuardScenario(page);
    } else if (args.mode === "qol") {
      data = await runQolScenario(page);
    } else {
      throw new Error(`Unknown --mode: ${args.mode}`);
    }

    const result = {
      ok: consoleErrors.length === 0 && pageErrors.length === 0 && externalRequests.length === 0 && httpErrors.length === 0,
      mode: args.selfCheck ? "self-check" : args.mode,
      viewport,
      executablePath: executablePath || null,
      consoleErrors,
      pageErrors,
      externalRequests,
      httpErrors,
      data,
    };
    process.stdout.write(JSON.stringify(result) + "\n");
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  process.stderr.write((err && err.stack) || String(err));
  process.stdout.write(JSON.stringify({ ok: false, fatalError: String(err) }) + "\n");
  process.exit(1);
});
