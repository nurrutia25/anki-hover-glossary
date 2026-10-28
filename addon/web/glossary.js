// Hover Glossary: marks known terms in the rendered card and shows a plain-English
// definition on hover (tap/click pins it). Works on any note type because it only
// reads the drawn DOM; note fields are never touched.
//
// Onigiri safety:
//  - Marks are removed the moment Onigiri's inline edit starts (body.ba-editing),
//    so edited field HTML never contains glossary spans; re-marked after.
//  - Clicks on a term stop propagation, so Onigiri's click-to-reveal doesn't fire.
//  - The tooltip lives on <body>, outside #qa and outside every [data-ba-field].
(function () {
  if (window.HG) return;
  var DATA = window.HG_DATA || { e: [], k: {}, a: {}, n: 1 };
  var OPTS = window.HG_OPTS || {};
  var overrides = OPTS.overrides || {};
  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, A: 1, BUTTON: 1, TEXTAREA: 1, INPUT: 1, SELECT: 1,
                    CODE: 1, PRE: 1, SVG: 1, CANVAS: 1, AUDIO: 1, VIDEO: 1, RUBY: 1 };
  var WORD = /[A-Za-z0-9]+(?:['’\-][A-Za-z0-9]+)*/g;
  var tip, tipFor, showTimer, hideTimer, pinned = false, marking = false;

  function lookupPhrase(p) {
    var i = DATA.k[p];
    if (i === undefined && p.length > 4) {
      if (p.slice(-1) === "s") i = DATA.k[p.slice(0, -1)];
      if (i === undefined && p.slice(-2) === "es") i = DATA.k[p.slice(0, -2)];
    }
    return i;
  }

  function lookupAbbr(w) {
    var i = DATA.a[w];
    if (i === undefined && /[A-Z0-9]s$/.test(w)) i = DATA.a[w.slice(0, -1)];
    return i;
  }

  function matchesIn(text) {
    var toks = [], m;
    WORD.lastIndex = 0;
    while ((m = WORD.exec(text))) toks.push({ w: m[0], lw: m[0].toLowerCase().replace(/’/g, "'"), s: m.index, e: m.index + m[0].length });
    var out = [];
    for (var j = 0; j < toks.length; ) {
      var hit = null;
      for (var n = Math.min(DATA.n, toks.length - j); n >= 1 && !hit; n--) {
        var phrase = toks[j].lw;
        for (var q = 1; q < n; q++) phrase += " " + toks[j + q].lw;
        var i = lookupPhrase(phrase);
        if (i !== undefined) hit = { i: i, s: toks[j].s, e: toks[j + n - 1].e, n: n };
      }
      if (!hit) {
        var ai = lookupAbbr(toks[j].w);
        if (ai !== undefined) hit = { i: ai, s: toks[j].s, e: toks[j].e, n: 1, abbr: 1 };
      }
      if (hit) { out.push(hit); j += hit.n; } else j++;
    }
    return out;
  }

  function markAll() {
    if (marking || OPTS.enabled === false || document.body.classList.contains("ba-editing")) return;
    var root = document.getElementById("qa");
    if (!root || !DATA.e.length) return;
    var isQuestion = !root.querySelector("#answer") && !document.body.classList.contains("hg-answer");
    if (isQuestion && OPTS.question === false) return;
    marking = true;
    try {
      // Only text that is actually on screen. The AnKing template keeps a hidden copy of
      // the card text (and a hidden tag list); marking "first occurrence only" would
      // otherwise spend each term on the invisible copy.
      var shown = function (el) { return el.getClientRects().length > 0; };
      var seen = {};
      root.querySelectorAll(".hg-term").forEach(function (el) { if (shown(el)) seen[el.getAttribute("data-hg")] = 1; });

      // Collect visible text in runs that read as one line of prose: a run ends at a block
      // boundary, a <br>, or anything skipped. Within a run, matching ignores inline tags,
      // so "<b>Vitamin </b><span class=cloze>A</span>" still finds "Vitamin A".
      var blockCache = new Map();
      var blockOf = function (el) {
        for (; el && el !== root; el = el.parentNode) {
          var b = blockCache.get(el);
          if (b === undefined) { b = !/^inline/.test(getComputedStyle(el).display); blockCache.set(el, b); }
          if (b) return el;
        }
        return root;
      };
      var runs = [], cur = [], curBlock = null;
      var flush = function () { if (cur.length) runs.push(cur); cur = []; curBlock = null; };
      var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
        acceptNode: function (n) {
          if (n.nodeType === 3) return NodeFilter.FILTER_ACCEPT;
          if (SKIP_TAGS[n.tagName.toUpperCase()] || n.isContentEditable || n.classList.contains("hg-term") ||
              n.id === "hg-tip" || n.hasAttribute("data-hg-skip") || !shown(n)) { flush(); return NodeFilter.FILTER_REJECT; }
          if (n.tagName === "BR") flush();
          return NodeFilter.FILTER_SKIP;  // descend into it, but only text nodes come back
        },
      });
      var t;
      while ((t = walker.nextNode())) {
        var blk = blockOf(t.parentNode);
        if (blk !== curBlock) { flush(); curBlock = blk; }
        cur.push(t);
      }
      flush();

      runs.forEach(function (run) {
        var text = "", starts = [];
        run.forEach(function (node) { starts.push(text.length); text += node.nodeValue; });
        if (!/[A-Za-z]{3}/.test(text)) return;
        var hits = matchesIn(text).filter(function (h) {
          if (!OPTS.everyOccurrence && seen[h.i]) return false;
          seen[h.i] = 1;
          return true;
        });
        if (!hits.length) return;
        run.forEach(function (node, k) {
          var ns = starts[k], val = node.nodeValue, ne = ns + val.length;
          var parts = hits.filter(function (h) { return h.s < ne && h.e > ns; });
          if (!parts.length) return;
          var frag = document.createDocumentFragment(), pos = 0;
          parts.forEach(function (h) {
            var a = Math.max(h.s, ns) - ns, b = Math.min(h.e, ne) - ns;
            if (a > pos) frag.appendChild(document.createTextNode(val.slice(pos, a)));
            var sp = document.createElement("span");
            sp.className = "hg-term";
            sp.setAttribute("data-hg", h.i);
            sp.textContent = val.slice(a, b);
            frag.appendChild(sp);
            pos = b;
          });
          if (pos < val.length) frag.appendChild(document.createTextNode(val.slice(pos)));
          node.parentNode.replaceChild(frag, node);
        });
      });
    } finally {
      marking = false;
    }
  }

  function unmarkAll() {
    marking = true;
    try {
      hide(true);
      document.querySelectorAll(".hg-term").forEach(function (sp) {
        var p = sp.parentNode;
        p.replaceChild(document.createTextNode(sp.textContent), sp);
        p.normalize();
      });
    } finally {
      marking = false;
    }
  }

  function entry(i) {
    var e = DATA.e[i];
    var key = e[0];
    return { key: key, title: e[0], def: overrides[key] || e[1], abbr: e[2] || [], edited: !!overrides[key] };
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }

  function ensureTip() {
    if (tip) return tip;
    tip = document.createElement("div");
    tip.id = "hg-tip";
    tip.setAttribute("role", "tooltip");
    tip.addEventListener("mouseenter", function () { clearTimeout(hideTimer); });
    tip.addEventListener("mouseleave", function () { if (!pinned) hide(); });
    tip.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var a = ev.target.closest("[data-hg-edit]");
      if (!a || !tipFor) return;
      var e = entry(+tipFor.getAttribute("data-hg"));
      try { pycmd("hg:edit:" + JSON.stringify({ key: e.key, title: e.title, def: e.def })); } catch (_) {}
    });
    document.body.appendChild(tip);
    return tip;
  }

  function show(el) {
    var e = entry(+el.getAttribute("data-hg"));
    var t = ensureTip();
    tipFor = el;
    var shown = el.textContent.trim();
    var head = esc(e.title);
    if (shown.toLowerCase() !== e.title.toLowerCase() && e.abbr.indexOf(shown) !== -1) head = esc(shown) + " · " + head;
    var abbr = e.abbr.filter(function (a) { return a !== shown; });
    t.innerHTML =
      '<div class="hg-title">' + head + "</div>" +
      '<div class="hg-def">' + esc(e.def) + "</div>" +
      '<div class="hg-foot">' +
      (abbr.length ? '<span class="hg-abbr">' + esc(abbr.join(", ")) + "</span>" : "<span></span>") +
      '<span class="hg-edit" data-hg-edit>' + (e.edited ? "edited · " : "") + "edit</span></div>";
    t.style.display = "block";
    var r = el.getBoundingClientRect(), tw = t.offsetWidth, th = t.offsetHeight;
    var left = Math.max(8, Math.min(r.left + r.width / 2 - tw / 2, window.innerWidth - tw - 8));
    var top = r.bottom + 6;
    if (top + th > window.innerHeight - 8 && r.top - th - 6 > 8) top = r.top - th - 6;
    // Viewport coordinates. Onigiri offsets/transforms the page, so measure where the
    // tip actually landed and correct by the difference.
    t.style.left = left + "px";
    t.style.top = top + "px";
    var got = t.getBoundingClientRect();
    if (Math.abs(got.left - left) > 1 || Math.abs(got.top - top) > 1) {
      t.style.left = left + (left - got.left) + "px";
      t.style.top = top + (top - got.top) + "px";
    }
    t.classList.add("hg-open");
  }

  function hide(now) {
    clearTimeout(showTimer);
    clearTimeout(hideTimer);
    var go = function () { if (tip) { tip.classList.remove("hg-open"); tip.style.display = "none"; } pinned = false; tipFor = null; };
    if (now === true) go(); else hideTimer = setTimeout(go, 160);
  }

  document.addEventListener("mouseover", function (ev) {
    var el = ev.target.closest && ev.target.closest(".hg-term");
    if (!el || pinned) return;
    clearTimeout(hideTimer);
    clearTimeout(showTimer);
    showTimer = setTimeout(function () { show(el); }, OPTS.hoverDelayMs || 120);
  });
  document.addEventListener("mouseout", function (ev) {
    var el = ev.target.closest && ev.target.closest(".hg-term");
    if (el && !pinned) hide();
  });
  // Capture phase so a term click never reaches #qa's click-to-reveal handler.
  document.addEventListener("click", function (ev) {
    var el = ev.target.closest && ev.target.closest(".hg-term");
    if (el) {
      ev.stopPropagation();
      if (pinned && tipFor === el) { hide(true); return; }
      show(el);
      pinned = true;
    } else if (pinned && !(tip && tip.contains(ev.target))) {
      hide(true);
    }
    // A click can reveal hidden text (AnKing hint buttons, one-by-one); mark it once shown.
    if (!el) setTimeout(schedule, 60);
  }, true);
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") hide(true); });
  window.addEventListener("scroll", function () { hide(true); }, { capture: true, passive: true });

  // Re-mark whenever #qa is redrawn (new card, answer shown, Onigiri re-render).
  var pending;
  function schedule() {
    clearTimeout(pending);
    pending = setTimeout(markAll, 30);
  }
  // Onigiri keeps touching the card DOM (progress, FX, wrappers). Only a change to the
  // card's text counts as a new card/side; anything else must not close an open tip.
  var lastText = null;
  function watch() {
  new MutationObserver(function (recs) {
    if (marking) return;
    var qa = document.getElementById("qa");
    var relevant = recs.some(function (r) {
      if (qa && qa.contains(r.target)) return true;
      return Array.prototype.some.call(r.addedNodes, function (n) { return n.nodeType === 1 && (n.id === "qa" || (n.querySelector && n.querySelector("#qa"))); });
    });
    if (!relevant || !qa) return;
    // Compare letters only, so ticking timers don't count as a new card: the AnKing
    // template has one inside #qa that counts every second, then fills with "!!!".
    var text = qa.textContent.replace(/[^A-Za-z]+/g, "");
    if (text === lastText && qa.querySelector(".hg-term")) return;
    lastText = text;
    hide(true);
    schedule();
  }).observe(document.body, { childList: true, subtree: true });
  new MutationObserver(function () {
    if (document.body.classList.contains("ba-editing")) unmarkAll(); else schedule();
  }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
  schedule();
  }
  if (typeof onShownHook !== "undefined" && onShownHook.push) onShownHook.push(schedule);
  // Anki puts add-on scripts in <head>, before <body> exists.
  if (document.body) watch(); else document.addEventListener("DOMContentLoaded", watch);

  window.HG = {
    mark: markAll,
    unmark: unmarkAll,
    setEnabled: function (on) {
      OPTS.enabled = on;
      if (on) markAll(); else unmarkAll();
    },
    setOverride: function (key, text) {
      if (text) overrides[key] = text; else delete overrides[key];
      if (tipFor) show(tipFor);
    },
    _match: matchesIn,
  };
})();
