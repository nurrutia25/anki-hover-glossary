"""Render real cards from a COPY of an Anki collection into test pages for the glossary.

Each page is the card's own HTML and note-type CSS inside a reviewer-like #qa, with the
glossary script loaded, so tools/check_rendered.js (or a browser) can see what gets marked
on each note type. Needs the `anki` package (pip install anki) and a collection copy,
never the live collection.

Usage: python render_cards.py <collection-copy.anki2> <out_dir> "<note type>" ["<note type>" ...]
"""

import html
import json
import os
import sys

from anki.collection import Collection

col_path, out_dir, *types = sys.argv[1:]
os.makedirs(out_dir, exist_ok=True)
col = Collection(col_path)
index = []
try:
    for nt in types:
        nids = col.find_notes(f'"note:{nt}"')[:int(os.environ.get("N", 3))]
        for nid in nids:
            card = col.get_note(nid).cards()[0]
            for side in ("q", "a"):
                out = card.render_output()
                body = out.question_text if side == "q" else out.answer_text
                name = f"{len(index):03d}.html"
                page = f"""<!doctype html><html><head><meta charset="utf-8">
<style>{out.css}</style>
<link rel="stylesheet" href="/addon/web/glossary.css">
<script>window.HG_OPTS={{question:true,overrides:{{}}}};var onUpdateHook=[],onShownHook=[];function pycmd(){{}}</script>
<script src="/addon/web/glossary_data.js"></script><script src="/addon/web/glossary.js"></script>
</head><body class="card card{card.ord + 1} nightMode night_mode"><div id="qa">{body}</div></body></html>"""
                open(os.path.join(out_dir, name), "w", encoding="utf-8").write(page)
                index.append({"file": name, "type": nt, "side": side, "nid": nid})
finally:
    col.close(downgrade=False)
json.dump(index, open(os.path.join(out_dir, "index.json"), "w"), indent=1)
print(len(index), "pages ->", out_dir)
