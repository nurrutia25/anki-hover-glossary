"""Suggested definitions for a highlighted term (highlight → Define).

Runs off the main thread and only when the user clicks Define. Sources, best first:
  glossary   - for an abbreviation, a built-in entry whose initials spell it (HFI →
               Hereditary fructose intolerance); offline
  wikipedia  - search, then the lead of the best-fitting article
  mesh       - NLM MeSH scope note (via NCBI E-utilities)
  wiktionary - dictionary sense, for jargon Wikipedia has no page for

The card's own text ("ctx") breaks ties between meanings: PT next to INR and PTT picks
prothrombin time, not physical therapy. Uses only the standard library.
"""

import html
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "HoverGlossary/1.2 (Anki add-on; https://github.com/nurrutia25/anki-hover-glossary)"
TIMEOUT = 6
MAX_WORDS = 60
SMALL = {"of", "and", "the", "in", "to", "a", "an", "for", "with", "on", "by", "or"}
WORD = re.compile(r"[a-z0-9]+")


try:  # Anki bundles requests + certifi; a bare urllib can lack root certificates on macOS
    import requests
except ImportError:
    requests = None


def _get(url):
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if requests:
        r = requests.get(url, headers=headers, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def is_abbr(term):
    return " " not in term and sum(c.isupper() for c in term) >= 2


def _content_words(title):
    parts = re.split(r"[\s\-/]+", re.sub(r"\(.*?\)", "", title).lower())
    return [re.sub(r"[^a-z0-9]", "", w) for w in parts if w and w not in SMALL and re.sub(r"[^a-z0-9]", "", w)]


def _spells(a, words):
    """Every word supplies its first letter; extra letters may come from inside a word, in
    order: PDH = Pyruvate DeHydrogenase, OAA = OxaloAcetic Acid, HFI = Hereditary Fructose
    Intolerance."""
    if not words or not a:
        return not words and not a
    w = words[0]
    if w[0] != a[0]:
        return False

    def rest(ai, wi):
        if _spells(a[ai:], words[1:]):
            return True
        j = w.find(a[ai], wi) if ai < len(a) else -1
        while j != -1:
            if rest(ai + 1, j + 1):
                return True
            j = w.find(a[ai], j + 1)
        return False

    return rest(1, 1)


# Trailing words an abbreviation usually leaves out (FCU = flexor carpi ulnaris muscle).
TRAILING = {"muscle", "muscles", "nerve", "artery", "vein", "ligament", "gland", "bone", "test",
            "enzyme", "protein", "complex", "gene", "receptor", "cells", "cell"}


def _fits_abbr(abbr, title):
    a = re.sub(r"[^A-Za-z0-9]", "", abbr[:-1] if abbr.endswith("s") and abbr[:-1].isupper() else abbr).lower()
    words = _content_words(title)
    if len(words) < 2:  # one word could spell almost any short abbreviation
        return False
    if _spells(a, words):
        return True
    return len(words) > 2 and words[-1] in TRAILING and _spells(a, words[:-1])


TOKEN = re.compile(r"[A-Za-z0-9]+")


def _words(s):
    """Content words, lowercased: 4+ letters, or a short abbreviation in capitals (INR, PTT)."""
    return {t.lower() for t in TOKEN.findall(s) if len(t) >= 4 or (len(t) >= 2 and t.isupper())}


def _ctx_score(text, ctx_words):
    return len(_words(text) & ctx_words)


def _clean(text):
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    # Pronunciations and other bracketed asides in a lead sentence.
    text = re.sub(r"\s*\((?:[^()]*(?:/|listen|pronounced|from Greek|from Latin|Greek|Latin)[^()]*)\)", "", text)
    # Etymology asides in another script: ", from the Greek ἀνά 'up' ...,"
    text = re.sub(r",[^,.]*[\u0370-\u03ff\u1f00-\u1fff][^,.]*,", ",", text)
    text = re.sub(r"\s+", " ", text).strip()
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", text)
    out = []
    for s in sentences:
        if out and len(" ".join(out + [s]).split()) > MAX_WORDS:
            break
        out.append(s)
    text = " ".join(out)
    words = text.split()
    if len(words) > MAX_WORDS + 15:
        text = " ".join(words[:MAX_WORDS]).rstrip(",;:") + "…"
    return text


def from_glossary(term, ctx_words, entries):
    if not is_abbr(term):
        return []
    hits = [e for e in entries if _fits_abbr(term, e[0])]
    scored = sorted(((_ctx_score(e[0] + " " + e[1], ctx_words), e) for e in hits), key=lambda x: -x[0])
    if len(hits) > 1:
        # Several expansions (PT): only the one(s) the card clearly points to.
        top = scored[0][0] if scored else 0
        best = [e for s, e in scored if s == top]
        hits = best if top >= 2 or (top == 1 and len(best) == 1) else []
    return [{"source": "Glossary", "title": e[0], "text": f"{e[0]}. {e[1]}", "url": ""} for e in hits[:3]]


def _wiki_search(query):
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query,
                                "srlimit": 10, "format": "json", "srprop": "snippet"})
    return _get("https://en.wikipedia.org/w/api.php?" + q)["query"]["search"]


def _keep_on_topic(scored, ctx_words):
    """Drop hits sharing no words with the card when another hit does (HFI → not Planck)."""
    if ctx_words and any(s > 0 for s, _ in scored):
        return [x for s, x in scored if s > 0]
    return [x for _, x in scored]


def _wiki_summary(title):
    s = _get("https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_")))
    return None if s.get("type") == "disambiguation" or not s.get("extract") else s


def from_wikipedia(term, ctx_words, ctx_order=(), med_words=frozenset()):
    queries = [term]
    if is_abbr(term) and ctx_order:
        # A bare "PT" search is mostly Portugal and physical therapy; pair it with the card's
        # words, one at a time (Wikipedia needs every word of a query to match).
        queries += [f"{term} {w}" for w in ctx_order[:3]]
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches = list(pool.map(lambda q: _safe(_wiki_search, q) or [], queries))
    results, seen = [], set()
    for batch in batches:
        for r in batch:
            if r["title"] not in seen:
                seen.add(r["title"])
                results.append(r)
    tl = term.lower()
    stem = tl[:6] if len(tl) >= 8 and " " not in tl else None  # anaplerosis → "Anaplerotic reactions"
    cands = []
    for rank, r in enumerate(results):
        title, snip = r["title"], html.unescape(re.sub(r"<[^>]+>", "", r.get("snippet", "")))
        if "disambiguation" in title.lower():
            continue
        if is_abbr(term):
            tier = 0 if _fits_abbr(term, title) else 1 if f"({term})" in snip else None
        else:
            tt = title.lower()
            tier = (0 if tl in tt or tt in tl or (stem and stem in tt)
                    else 1 if tl in snip.lower() else None)
        if tier is not None:
            cands.append((tier, rank, title))
    cands = sorted(cands)[:5]
    if not cands:
        return []
    # Rank on each article's lead, not the search snippet: words shared with the card count
    # most, then medical vocabulary (so HFI with no context isn't a handball federation).
    with ThreadPoolExecutor(max_workers=5) as pool:
        sums = list(pool.map(lambda c: _safe(_wiki_summary, c[2]), cands))
    scored = []
    for (tier, rank, _), s in zip(cands, sums):
        if not s:
            continue
        lead = s["title"] + " " + s["extract"]
        ctx = _ctx_score(lead, ctx_words)
        med = min(len(_words(lead) & med_words), 6)
        scored.append({"tier": tier, "ctx": ctx, "med": med, "key": (-(3 * ctx + med + (3 if tier == 0 else 0)), rank), "s": s})
    if any(x["ctx"] for x in scored):
        scored = [x for x in scored if x["ctx"]]
    if any(x["med"] >= 2 for x in scored):
        scored = [x for x in scored if x["med"] >= 2]
    scored.sort(key=lambda x: x["key"])
    # A runner-up only when its title fits too (not an article that merely mentions the term).
    scored = scored[:1] + [x for x in scored[1:2] if x["tier"] == 0]
    out = []
    for x in scored:
        s = x["s"]
        text = _clean(s["extract"])
        if is_abbr(term) and _named(s["title"], text):
            text = f"{s['title']}. {text}"
        out.append({"source": "Wikipedia", "title": s["title"], "text": text,
                    "url": s.get("content_urls", {}).get("desktop", {}).get("page", "")})
    return out


def _named(title, text):
    """True when the text doesn't already name the expansion near its start."""
    core = re.sub(r"\s*\(.*?\)|\s+(muscle|nerve|artery)$", "", title).lower()
    return core not in text[:80].lower()


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:
        return None


def from_mesh(term, ctx_words):
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    ids = _get(base + "esearch.fcgi?" + urllib.parse.urlencode(
        {"db": "mesh", "term": term, "retmode": "json", "retmax": 5}))["esearchresult"]["idlist"]
    if not ids:
        return []
    res = _get(base + "esummary.fcgi?" + urllib.parse.urlencode(
        {"db": "mesh", "id": ",".join(ids), "retmode": "json"}))["result"]
    tl = term.lower()
    for uid in res.get("uids", []):
        r = res[uid]
        names = r.get("ds_meshterms") or []
        note = (r.get("ds_scopenote") or "").strip()
        if not names or not note:
            continue
        if is_abbr(term):
            fits = any(n == term or _fits_abbr(term, n) for n in names)
        else:
            fits = any(tl == n.lower() or tl in n.lower() for n in names)
        if fits:
            title = names[0]
            if "," in title:  # "Spherocytosis, Hereditary" → "Hereditary spherocytosis"
                head, _, tail = title.partition(", ")
                title = f"{tail} {head.lower()}" if " " not in tail else title
            text = _clean(note)
            if is_abbr(term):
                text = f"{title}. {text}"
            return [{"source": "MeSH (NLM)", "title": title, "text": text,
                     "url": f"https://meshb.nlm.nih.gov/record/ui?name={urllib.parse.quote(names[0])}"}]
    return []


def from_wiktionary(term, ctx_words):
    if is_abbr(term):
        return []
    data = _get("https://en.wiktionary.org/api/rest_v1/page/definition/" + urllib.parse.quote(term.replace(" ", "_")))
    for sense in data.get("en", []):
        for d in sense.get("definitions", []):
            text = _clean(d.get("definition", ""))
            if text:
                return [{"source": "Wiktionary", "title": term, "text": text[0].upper() + text[1:],
                         "url": "https://en.wiktionary.org/wiki/" + urllib.parse.quote(term.replace(" ", "_"))}]
    return []


_MED = {}


def _med_words(entries):
    """Words from the built-in glossary's terms: a cheap 'is this medical?' test."""
    key = id(entries)
    if key not in _MED:
        _MED.clear()
        _MED[key] = {w for e in entries for w in _words(e[0]) if len(w) >= 5}
    return _MED[key]


def lookup(term, ctx="", entries=()):
    """List of {"source", "title", "text", "url"}, best first. Never raises."""
    term = " ".join(term.split())
    ctx_words = _words(ctx) - _words(term)
    med_words = _med_words(entries)
    caps = {t.lower() for t in TOKEN.findall(ctx) if 2 <= len(t) <= 6 and t.isupper()}
    # Card words worth pairing with an abbreviation in a search: other abbreviations and
    # medical vocabulary first.
    ctx_order = sorted(ctx_words, key=lambda w: (w not in caps and w not in med_words, -len(w), w))
    out = []
    try:
        out += from_glossary(term, ctx_words, entries)
    except Exception:
        pass
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(from_wikipedia, term, ctx_words, ctx_order, med_words),
                pool.submit(from_mesh, term, ctx_words), pool.submit(from_wiktionary, term, ctx_words)]
        for job in jobs:
            try:
                out += job.result(timeout=TIMEOUT * 2)
            except Exception:
                pass
    seen, uniq = set(), []
    for s in out:
        k = s["text"][:80].lower()
        if s["text"] and k not in seen:
            seen.add(k)
            uniq.append(s)
    return uniq


def load_entries(data_js):
    """Built-in entries [term, def, abbrs] from web/glossary_data.js."""
    with open(data_js, encoding="utf-8") as f:
        return json.loads(f.read().split("=", 1)[1].strip().rstrip(";"))["e"]


if __name__ == "__main__":
    import os
    import sys

    entries = load_entries(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "glossary_data.js"))
    for r in lookup(sys.argv[1], " ".join(sys.argv[2:]), entries):
        print(f"[{r['source']}] {r['title']}\n  {r['text']}\n")
