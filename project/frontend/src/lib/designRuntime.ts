/**
 * Design runtime protocol — the thin "support.js" layer of the Design canvas.
 *
 * A page artifact stays close-to-standard HTML. At RENDER time (never in the
 * stored source) we inject an inline runtime script that gives the sandboxed
 * iframe (opaque origin, postMessage-only) these capabilities:
 *   - props: read the page's declared prop schema, apply values as CSS custom
 *     properties + root data-attributes + toggle/text bindings (deterministic,
 *     no LLM round-trip), with schema-level clamp validation;
 *   - selection: click-to-select with highlight, reporting a structured anchor
 *     (design-id, dom path, text, rect, neighborhood) back to the host;
 *   - editing: apply live inline-style/text patches, report computed styles;
 *   - serialize: hand back the current DOM with every runtime artifact
 *     stripped (used by Edit-save to write the draft into the artifact);
 *   - scan: deterministic checkpoint evidence (overflow, tiny text, missing
 *     alt, console errors) for the red-pen review flow.
 *
 * Prop declaration format (DESIGN DECISION — standard tech, no private DSL):
 *   <script type="application/json" data-design-props>
 *     { "props": [ { "name": "cardRadius", "type": "number", "default": 12,
 *         "min": 0, "max": 40, "step": 1, "unit": "px", "section": "卡片",
 *         "cssVar": "--card-radius", "validation": "clamp" } ] }
 *   </script>
 * Bindings: `cssVar` → custom property on <html>; every prop also lands as
 * data-dp-<name> on <html> (enum/string styling hooks); boolean `toggle` →
 * hide matching selector; string `text` → replace textContent of selector.
 *
 * Element identity: `data-design-id` attributes are ensured ONCE (at import /
 * edit-save) and PERSIST in the stored source — anchors survive reloads.
 */

export type DesignPropType = 'string' | 'boolean' | 'number' | 'enum' | 'color';

export interface PropDefinition {
  name: string;
  label?: string;
  type: DesignPropType;
  default: unknown;
  options?: unknown[];
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  section?: string;
  cssVar?: string;
  /** boolean props: CSS selector hidden when value is false. */
  toggle?: string;
  /** string props: CSS selector whose textContent follows the value. */
  text?: string;
  /** How out-of-range numbers are handled. Executable here — never prompt-only. */
  validation?: 'clamp' | 'reject' | 'warn';
}

export interface DesignAnchor {
  designId: string | null;
  tag: string;
  domPath: string;
  text: string;
  rect: { x: number; y: number; width: number; height: number } | null;
  parentTag: string | null;
  prevTag: string | null;
  nextTag: string | null;
  nearbyText: string;
}

export interface ComputedReport {
  designId: string;
  rect: { x: number; y: number; width: number; height: number };
  sizing: 'hug' | 'fixed' | 'fill';
  styles: Record<string, string>;
  textContent: string;
}

export interface ScanFindings {
  docTitle: string;
  elementCount: number;
  horizontalOverflowPx: number;
  overflowElements: { designId: string | null; path: string; by: number }[];
  smallText: { designId: string | null; size: number; sample: string }[];
  missingAlt: string[];
  consoleErrors: string[];
  /** Rendered height of the page's visible content — near-zero = blank page
   * (e.g. a CSS rule collapsing/hiding the root container). */
  bodyVisibleHeight: number;
  /** Top-level body children that compute display:none (blank-page suspects). */
  hiddenTopLevel: { designId: string | null; path: string }[];
}

/** host → iframe */
export type HostMessage =
  | { type: 'design:apply-props'; values: Record<string, unknown> }
  | { type: 'design:set-zoom'; zoom: number }
  | { type: 'design:set-mode'; mode: 'browse' | 'select' }
  | { type: 'design:apply-style'; designId: string; styles: Record<string, string> }
  | { type: 'design:set-text'; designId: string; text: string }
  | { type: 'design:request-computed'; designId: string }
  | { type: 'design:serialize' }
  | { type: 'design:scan' }
  | { type: 'design:clear-selection' };

/** iframe → host */
export type RuntimeMessage =
  | { type: 'design:ready'; props: PropDefinition[]; title: string }
  | { type: 'design:selected'; anchor: DesignAnchor }
  | { type: 'design:computed'; report: ComputedReport }
  | { type: 'design:serialized'; html: string }
  | { type: 'design:scan-result'; findings: ScanFindings }
  | { type: 'design:prop-warning'; name: string; message: string };

/** Host-side validation twin of the runtime's clamp (double enforcement —
 * the lesson from the reverse-engineering round: prompts don't validate). */
export function validatePropValue(def: PropDefinition, raw: unknown): { value: unknown; warning?: string } {
  if (def.type === 'number') {
    const n = typeof raw === 'number' ? raw : Number(raw);
    if (!Number.isFinite(n)) return { value: def.default, warning: '非法数值，已还原默认值' };
    const mode = def.validation ?? 'clamp';
    const lo = def.min ?? -Infinity;
    const hi = def.max ?? Infinity;
    if (n < lo || n > hi) {
      if (mode === 'reject') return { value: def.default, warning: `超出范围 ${def.min ?? '-∞'}–${def.max ?? '∞'}，已拒绝` };
      if (mode === 'warn') return { value: n, warning: `超出建议范围 ${def.min ?? '-∞'}–${def.max ?? '∞'}` };
      return { value: Math.min(hi, Math.max(lo, n)), warning: `已收敛到边界 ${Math.min(hi, Math.max(lo, n))}` };
    }
    return { value: n };
  }
  if (def.type === 'boolean') return { value: Boolean(raw) };
  if ((def.type === 'enum' || def.type === 'color') && Array.isArray(def.options) && def.options.length > 0) {
    return def.options.some((o) => o === raw) ? { value: raw } : { value: def.default, warning: '不在候选项内，已还原' };
  }
  return { value: raw };
}

/** Parse the page's prop declaration (host side, for panels/save-defaults). */
export function parsePropsSchema(html: string): PropDefinition[] {
  try {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const node = doc.querySelector('script[data-design-props]');
    if (!node?.textContent) return [];
    const parsed = JSON.parse(node.textContent) as { props?: PropDefinition[] };
    return Array.isArray(parsed.props)
      ? parsed.props.filter((p) => p && typeof p.name === 'string' && typeof p.type === 'string')
      : [];
  } catch {
    return [];
  }
}

/** Rewrite the declaration's defaults with the given values (Save as defaults). */
export function updatePropDefaults(html: string, values: Record<string, unknown>): string {
  try {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const node = doc.querySelector('script[data-design-props]');
    if (!node?.textContent) return html;
    const parsed = JSON.parse(node.textContent) as { props?: PropDefinition[] };
    if (!Array.isArray(parsed.props)) return html;
    for (const def of parsed.props) {
      if (def && def.name in values) def.default = values[def.name];
    }
    node.textContent = JSON.stringify(parsed, null, 2);
    return serializeDocument(doc);
  } catch {
    return html;
  }
}

let idCounter = 0;

/** Ensure every body element carries a persistent data-design-id (idempotent).
 * Called at import and at edit-save so anchors stay stable in the SOURCE. */
export function ensureDesignIds(html: string): string {
  try {
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const used = new Set<string>();
    doc.querySelectorAll('[data-design-id]').forEach((el) => used.add(el.getAttribute('data-design-id') as string));
    let changed = false;
    doc.body.querySelectorAll('*').forEach((el) => {
      if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') return;
      if (!el.hasAttribute('data-design-id')) {
        let id = '';
        do {
          idCounter += 1;
          id = `el_${idCounter.toString(36)}${Math.random().toString(36).slice(2, 6)}`;
        } while (used.has(id));
        used.add(id);
        el.setAttribute('data-design-id', id);
        changed = true;
      }
    });
    return changed ? serializeDocument(doc) : html;
  } catch {
    return html;
  }
}

function serializeDocument(doc: Document): string {
  const doctype = doc.doctype ? '<!doctype html>\n' : '';
  return doctype + doc.documentElement.outerHTML;
}

/** Inject the runtime (+ bootstrap prop values + initial zoom) for rendering.
 * The stored source is never mutated by this — the runtime strips itself on
 * serialize. `zoom` uses the standardized CSS zoom: the document re-lays-out
 * at the design viewport but paints at native pixels (crisp at any scale —
 * unlike transform:scale, which rasterizes the frame and blurs text). */
export function instrumentForRender(
  html: string,
  initialValues: Record<string, unknown>,
  zoom = 1,
): string {
  const bootstrap = `<script data-design-runtime="bootstrap">window.__DESIGN_BOOTSTRAP__=${JSON.stringify({
    values: initialValues,
    zoom,
  }).replace(/</g, '\\u003c')}</script>`;
  const runtime = `<script data-design-runtime="core">${RUNTIME_SCRIPT}</script>`;
  const payload = `${bootstrap}${runtime}`;
  if (/<\/body>/i.test(html)) return html.replace(/<\/body>/i, `${payload}</body>`);
  return html + payload;
}

/** Safety net: strip runtime artifacts from a serialized document (the runtime
 * already self-cleans; this guards against partial failures). */
export function stripRuntimeArtifacts(html: string): string {
  return html
    .replace(/<script[^>]*data-design-runtime[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<style[^>]*data-design-runtime[^>]*>[\s\S]*?<\/style>/gi, '')
    .replace(/\s?data-design-(selected|hover|hidden)="[^"]*"/gi, '');
}

/**
 * The inline runtime. Vanilla JS, no dependencies, runs in the sandboxed
 * iframe's own context. Kept as one template string — it IS the protocol
 * implementation, so edit with care and keep it in lockstep with the message
 * types above.
 */
const RUNTIME_SCRIPT = String.raw`
(function () {
  'use strict';
  var consoleErrors = [];
  window.addEventListener('error', function (e) {
    if (consoleErrors.length < 20) consoleErrors.push(String(e.message || e.type));
  });
  var origError = console.error;
  console.error = function () {
    try {
      if (consoleErrors.length < 20) consoleErrors.push(Array.prototype.slice.call(arguments).map(String).join(' '));
    } catch (_) {}
    origError.apply(console, arguments);
  };

  var HOST = '*';
  function post(msg) { try { parent.postMessage(msg, HOST); } catch (_) {} }

  // ── prop schema ─────────────────────────────────────────
  var schema = [];
  try {
    var node = document.querySelector('script[data-design-props]');
    if (node && node.textContent) {
      var parsed = JSON.parse(node.textContent);
      if (parsed && Array.isArray(parsed.props)) schema = parsed.props.filter(function (p) { return p && p.name; });
    }
  } catch (_) {}

  var appliedCssVars = [];
  var textOriginals = {};

  // Standardized CSS zoom: layout stays at the design viewport, painting is
  // native-pixel crisp (transform:scale would rasterize + blur the frame).
  function applyZoom(z) {
    try {
      if (z && isFinite(z) && z > 0 && z !== 1) {
        document.documentElement.style.zoom = String(z);
      } else {
        document.documentElement.style.removeProperty('zoom');
      }
    } catch (_) {}
  }

  function clampValue(def, raw) {
    if (def.type === 'number') {
      var n = typeof raw === 'number' ? raw : Number(raw);
      if (!isFinite(n)) return { v: def['default'] };
      var lo = typeof def.min === 'number' ? def.min : -Infinity;
      var hi = typeof def.max === 'number' ? def.max : Infinity;
      var mode = def.validation || 'clamp';
      if (n < lo || n > hi) {
        if (mode === 'reject') return { v: def['default'], warn: 'rejected out-of-range value' };
        if (mode === 'warn') return { v: n, warn: 'value outside suggested range' };
        return { v: Math.min(hi, Math.max(lo, n)), warn: 'clamped to range' };
      }
      return { v: n };
    }
    if (def.type === 'boolean') return { v: !!raw };
    if ((def.type === 'enum' || def.type === 'color') && Array.isArray(def.options) && def.options.length) {
      for (var i = 0; i < def.options.length; i++) if (def.options[i] === raw) return { v: raw };
      return { v: def['default'], warn: 'value not in options' };
    }
    return { v: raw };
  }

  function applyProps(values) {
    schema.forEach(function (def) {
      var raw = Object.prototype.hasOwnProperty.call(values, def.name) ? values[def.name] : def['default'];
      var res = clampValue(def, raw);
      if (res.warn) post({ type: 'design:prop-warning', name: def.name, message: res.warn });
      var v = res.v;
      var root = document.documentElement;
      if (def.cssVar) {
        var cssVal = def.type === 'number' && def.unit ? String(v) + def.unit : String(v);
        root.style.setProperty(def.cssVar, cssVal);
        if (appliedCssVars.indexOf(def.cssVar) === -1) appliedCssVars.push(def.cssVar);
      }
      root.setAttribute('data-dp-' + def.name.toLowerCase(), String(v));
      if (def.type === 'boolean' && def.toggle) {
        try {
          document.querySelectorAll(def.toggle).forEach(function (el) {
            if (v) el.removeAttribute('data-design-hidden');
            else el.setAttribute('data-design-hidden', '1');
          });
        } catch (_) {}
      }
      if (def.type === 'string' && def.text) {
        try {
          document.querySelectorAll(def.text).forEach(function (el) {
            var id = el.getAttribute('data-design-id') || def.text;
            if (!(id in textOriginals)) textOriginals[id] = el.textContent;
            el.textContent = String(v);
          });
        } catch (_) {}
      }
    });
  }

  // runtime-owned style (hidden toggle + selection outlines)
  var styleTag = document.createElement('style');
  styleTag.setAttribute('data-design-runtime', 'style');
  styleTag.textContent =
    '[data-design-hidden="1"]{display:none !important}' +
    '[data-design-selected="1"]{outline:2px solid #E3A455 !important;outline-offset:2px !important}' +
    '[data-design-hover="1"]{outline:1px dashed rgba(227,164,85,0.6) !important;outline-offset:2px !important}';
  document.head.appendChild(styleTag);

  // ── selection ───────────────────────────────────────────
  var mode = 'browse';
  var selected = null;
  var hovered = null;

  function domPath(el) {
    var parts = [];
    var cur = el;
    while (cur && cur !== document.body && parts.length < 12) {
      var idx = 1;
      var sib = cur;
      while ((sib = sib.previousElementSibling)) idx++;
      parts.unshift(cur.tagName.toLowerCase() + ':nth-child(' + idx + ')');
      cur = cur.parentElement;
    }
    return 'body > ' + parts.join(' > ');
  }

  function shortText(el) {
    var t = (el.textContent || '').replace(/\s+/g, ' ').trim();
    return t.length > 80 ? t.slice(0, 80) + '…' : t;
  }

  function anchorOf(el) {
    var r = el.getBoundingClientRect();
    var parent = el.parentElement;
    return {
      designId: el.getAttribute('data-design-id'),
      tag: el.tagName.toLowerCase(),
      domPath: domPath(el),
      text: shortText(el),
      rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) },
      parentTag: parent ? parent.tagName.toLowerCase() : null,
      prevTag: el.previousElementSibling ? el.previousElementSibling.tagName.toLowerCase() : null,
      nextTag: el.nextElementSibling ? el.nextElementSibling.tagName.toLowerCase() : null,
      nearbyText: parent ? shortText(parent) : ''
    };
  }

  function clearSelection() {
    if (selected) selected.removeAttribute('data-design-selected');
    selected = null;
  }

  document.addEventListener('click', function (e) {
    if (mode !== 'select') return;
    e.preventDefault();
    e.stopPropagation();
    var el = e.target;
    if (!el || el === document.body || el === document.documentElement) { clearSelection(); return; }
    clearSelection();
    selected = el;
    el.setAttribute('data-design-selected', '1');
    post({ type: 'design:selected', anchor: anchorOf(el) });
  }, true);

  document.addEventListener('mouseover', function (e) {
    if (mode !== 'select') return;
    if (hovered) hovered.removeAttribute('data-design-hover');
    hovered = e.target;
    if (hovered && hovered !== document.body) hovered.setAttribute('data-design-hover', '1');
  }, true);
  document.addEventListener('mouseout', function () {
    if (hovered) { hovered.removeAttribute('data-design-hover'); hovered = null; }
  }, true);

  // ── computed report ─────────────────────────────────────
  var REPORT_PROPS = ['width', 'height', 'display', 'fontSize', 'fontWeight', 'fontStyle', 'color',
    'backgroundColor', 'backgroundImage', 'borderRadius', 'paddingTop', 'paddingRight', 'paddingBottom',
    'paddingLeft', 'marginTop', 'marginRight', 'marginBottom', 'marginLeft', 'textAlign', 'textDecorationLine'];

  function computedOf(el) {
    var cs = getComputedStyle(el);
    var styles = {};
    REPORT_PROPS.forEach(function (p) { styles[p] = cs[p]; });
    var inlineW = el.style.width;
    var sizing = 'hug';
    if (inlineW && inlineW.indexOf('%') !== -1) sizing = 'fill';
    else if (inlineW) sizing = 'fixed';
    else if (cs.flexGrow && cs.flexGrow !== '0') sizing = 'fill';
    var r = el.getBoundingClientRect();
    return {
      designId: el.getAttribute('data-design-id') || '',
      rect: { x: Math.round(r.x), y: Math.round(r.y), width: Math.round(r.width), height: Math.round(r.height) },
      sizing: sizing,
      styles: styles,
      textContent: shortText(el)
    };
  }

  function byDesignId(id) {
    return document.querySelector('[data-design-id="' + id + '"]');
  }

  // ── serialize (self-cleaning) ───────────────────────────
  function serialize() {
    var clone = document.documentElement.cloneNode(true);
    clone.querySelectorAll('script[data-design-runtime],style[data-design-runtime]').forEach(function (n) { n.remove(); });
    clone.querySelectorAll('[data-design-selected]').forEach(function (n) { n.removeAttribute('data-design-selected'); });
    clone.querySelectorAll('[data-design-hover]').forEach(function (n) { n.removeAttribute('data-design-hover'); });
    clone.querySelectorAll('[data-design-hidden]').forEach(function (n) { n.removeAttribute('data-design-hidden'); });
    // restore text-bound originals so tweak values don't get baked into source
    Object.keys(textOriginals).forEach(function (id) {
      var el = clone.querySelector('[data-design-id="' + id + '"]');
      if (el) el.textContent = textOriginals[id];
    });
    // drop runtime-applied css vars + zoom + data-dp attrs from the root
    clone.style.removeProperty('zoom');
    appliedCssVars.forEach(function (v) { clone.style.removeProperty(v); });
    Array.prototype.slice.call(clone.attributes).forEach(function (attr) {
      if (attr.name.indexOf('data-dp-') === 0) clone.removeAttribute(attr.name);
    });
    return '<!doctype html>\n' + clone.outerHTML;
  }

  // ── checkpoint scan ─────────────────────────────────────
  function scan() {
    var de = document.documentElement;
    var overflowPx = Math.max(0, de.scrollWidth - de.clientWidth);
    var overflowEls = [];
    var smallText = [];
    var missingAlt = [];
    var all = document.body.querySelectorAll('*');
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE') continue;
      if (overflowEls.length < 10) {
        var by = el.scrollWidth - el.clientWidth;
        var r0 = el.getBoundingClientRect();
        var beyond = Math.round(r0.right - de.clientWidth);
        if (beyond > 2) overflowEls.push({ designId: el.getAttribute('data-design-id'), path: domPath(el), by: beyond });
        else if (by > 8 && getComputedStyle(el).overflowX === 'visible') overflowEls.push({ designId: el.getAttribute('data-design-id'), path: domPath(el), by: by });
      }
      if (smallText.length < 10 && el.children.length === 0) {
        var txt = (el.textContent || '').trim();
        if (txt) {
          var fs = parseFloat(getComputedStyle(el).fontSize);
          if (fs && fs < 12) smallText.push({ designId: el.getAttribute('data-design-id'), size: fs, sample: txt.slice(0, 40) });
        }
      }
      if (missingAlt.length < 10 && el.tagName === 'IMG' && !el.getAttribute('alt')) {
        missingAlt.push(el.getAttribute('data-design-id') || domPath(el));
      }
    }
    // Blank-page detection: measure the tallest visible top-level box and
    // list top-level children a CSS rule hid (class-collision bugs show here).
    var bodyVisibleHeight = 0;
    var hiddenTopLevel = [];
    var kids = document.body.children;
    for (var k = 0; k < kids.length; k++) {
      var kid = kids[k];
      if (kid.tagName === 'SCRIPT' || kid.tagName === 'STYLE') continue;
      var kcs = getComputedStyle(kid);
      if (kcs.display === 'none') {
        if (hiddenTopLevel.length < 5) hiddenTopLevel.push({ designId: kid.getAttribute('data-design-id'), path: domPath(kid) });
        continue;
      }
      var kr = kid.getBoundingClientRect();
      if (kr.height > bodyVisibleHeight) bodyVisibleHeight = Math.round(kr.height);
    }
    return {
      docTitle: document.title || '',
      elementCount: all.length,
      horizontalOverflowPx: overflowPx,
      overflowElements: overflowEls,
      smallText: smallText,
      missingAlt: missingAlt,
      consoleErrors: consoleErrors.slice(0, 10),
      bodyVisibleHeight: bodyVisibleHeight,
      hiddenTopLevel: hiddenTopLevel
    };
  }

  // ── host message handling ───────────────────────────────
  window.addEventListener('message', function (e) {
    var msg = e.data;
    if (!msg || typeof msg.type !== 'string') return;
    if (msg.type === 'design:apply-props') applyProps(msg.values || {});
    else if (msg.type === 'design:set-zoom') applyZoom(msg.zoom);
    else if (msg.type === 'design:set-mode') {
      mode = msg.mode === 'select' ? 'select' : 'browse';
      if (mode === 'browse') { clearSelection(); if (hovered) { hovered.removeAttribute('data-design-hover'); hovered = null; } }
    } else if (msg.type === 'design:clear-selection') clearSelection();
    else if (msg.type === 'design:apply-style') {
      var t1 = byDesignId(msg.designId);
      if (t1 && msg.styles) Object.keys(msg.styles).forEach(function (p) { t1.style.setProperty(p, msg.styles[p]); });
    } else if (msg.type === 'design:set-text') {
      var t2 = byDesignId(msg.designId);
      if (t2) t2.textContent = msg.text;
    } else if (msg.type === 'design:request-computed') {
      var t3 = byDesignId(msg.designId);
      if (t3) post({ type: 'design:computed', report: computedOf(t3) });
    } else if (msg.type === 'design:serialize') {
      post({ type: 'design:serialized', html: serialize() });
    } else if (msg.type === 'design:scan') {
      post({ type: 'design:scan-result', findings: scan() });
    }
  });

  // ── boot ────────────────────────────────────────────────
  var bootstrap = window.__DESIGN_BOOTSTRAP__ || {};
  applyZoom(bootstrap.zoom);
  if (schema.length) applyProps(bootstrap.values || {});
  post({ type: 'design:ready', props: schema, title: document.title || '' });
})();
`;
