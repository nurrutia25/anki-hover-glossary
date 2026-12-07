"""Hover Glossary: plain-English pop-up definitions for medical terms on any card.

Terms are marked in the reviewer webview by web/glossary.js after the card is
drawn, so note fields are never changed (safe with AnkiHub/AnKing updates,
AnkiCollab, and Onigiri's edit-in-reviewer, which the script steps out of).

Data: web/glossary_data.js (built by tools/build_data.py) plus the user's own
edits in user_files/overrides.json and their own terms (highlight text → Define)
in user_files/custom.json, both of which survive add-on updates. Define on a new term
looks it up online (lookup.py) and pre-fills the definition.
"""

import html
import json
import os
from urllib.parse import quote

from aqt import gui_hooks, mw
from aqt.qt import (QAction, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                    QPlainTextEdit, QPushButton, QVBoxLayout)
from aqt.utils import openLink

from . import lookup

ADDON_DIR = os.path.dirname(__file__)
ADDON_PKG = mw.addonManager.addonFromModule(__name__)
OVERRIDES = os.path.join(ADDON_DIR, "user_files", "overrides.json")
CUSTOM = os.path.join(ADDON_DIR, "user_files", "custom.json")

mw.addonManager.setWebExports(__name__, r"web/.*\.(js|css)")


def _config():
    return mw.addonManager.getConfig(__name__) or {}


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def _is_review_surface(context):
    from aqt.reviewer import Reviewer

    if isinstance(context, Reviewer):
        return True
    try:
        from aqt.browser.previewer import Previewer

        return isinstance(context, Previewer)
    except ImportError:
        return False


def on_webview_will_set_content(web_content, context):
    if not _is_review_surface(context):
        return
    cfg = _config()
    base = f"/_addons/{ADDON_PKG}/web"
    opts = {
        "enabled": cfg.get("enabled", True),
        "question": cfg.get("showOnQuestion", True),
        "everyOccurrence": cfg.get("markEveryOccurrence", False),
        "hoverDelayMs": cfg.get("hoverDelayMs", 120),
        "selectToDefine": cfg.get("selectToDefine", True),
        "overrides": _load_json(OVERRIDES),
        "custom": _load_json(CUSTOM),
    }
    web_content.css.append(f"{base}/glossary.css")
    web_content.head += f"<script>window.HG_OPTS = {json.dumps(opts)};</script>"
    web_content.js.append(f"{base}/glossary_data.js")
    web_content.js.append(f"{base}/glossary.js")


def _edit_definition(web, key, title, current):
    dlg = QDialog(mw)
    dlg.setWindowTitle(f"Edit definition: {title}")
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel("Plain-English definition (leave empty to restore the default):"))
    box = QPlainTextEdit(current)
    box.setMinimumSize(460, 140)
    lay.addWidget(box)
    btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    btns.accepted.connect(dlg.accept)
    btns.rejected.connect(dlg.reject)
    lay.addWidget(btns)
    if not dlg.exec():
        return
    text = box.toPlainText().strip()
    data = _load_json(OVERRIDES)
    if text:
        data[key] = text
    else:
        data.pop(key, None)
    _save_json(OVERRIDES, data)
    web.eval(f"window.HG && HG.setOverride({json.dumps(key)}, {json.dumps(text or None)});")


_entries = None


def _builtin_entries():
    global _entries
    if _entries is None:
        try:
            _entries = lookup.load_entries(os.path.join(ADDON_DIR, "web", "glossary_data.js"))
        except (OSError, ValueError, IndexError):
            _entries = []
    return _entries


def _add_lookup(dlg, lay, box, term, ctx):
    """Look the term up in the background and fill the definition box with the best match.

    The user can switch between sources or edit the text before saving."""
    row = QHBoxLayout()
    status = QLabel("Looking up definitions…")
    status.setWordWrap(True)
    status.setOpenExternalLinks(True)
    row.addWidget(status, 1)
    pick = QComboBox()
    pick.setVisible(False)
    row.addWidget(pick)
    claude = getattr(mw, "claude_explain", None)  # set by the Claude Explain add-on when it's installed
    if claude and not getattr(claude, "available", lambda: True)():
        claude = None  # installed, but no API key: Claude can't answer in the background
    if claude:
        status.setText("Asking Claude…")
        google = QPushButton("Ask Claude again")
    else:
        google = QPushButton("Search Google")
        google.clicked.connect(lambda: openLink("https://www.google.com/search?q=" + quote(f"{term} medical definition")))
    google.setAutoDefault(False)
    row.addWidget(google)
    lay.insertLayout(lay.indexOf(box), row)
    state = {"open": True, "filled": "", "found": [], "claude": None, "online": None}
    dlg.finished.connect(lambda _: state.update(open=False))

    def show(i):
        if i < 0 or i >= len(state["found"]):
            return
        s = state["found"][i]
        text = box.toPlainText().strip()
        if not text or text == state["filled"]:  # never overwrite what the user typed
            box.setPlainText(s["text"])
            state["filled"] = s["text"]
        link = f' · <a href="{html.escape(s["url"])}">open</a>' if s.get("url") else ""
        status.setText(f"From {html.escape(s['source'])}: {html.escape(s['title'])}{link}. Edit before saving.")

    def refresh():
        """Claude's definition (when there is one) comes first; online sources follow."""
        found = ([state["claude"]] if state["claude"] else []) + (state["online"] or [])
        state["found"] = found
        try:
            pick.currentIndexChanged.disconnect()
        except (TypeError, RuntimeError):
            pass
        pick.clear()
        for s in found:
            pick.addItem(f"{s['source']}: {s['title']}")
        pick.setVisible(len(found) > 1)
        pick.currentIndexChanged.connect(show)
        if found:
            show(0)

    def done(fut):
        if not state["open"]:
            return
        try:
            state["online"] = fut.result()
        except Exception:
            state["online"] = []
        if state["online"] or state["claude"]:
            refresh()
        elif not claude:
            status.setText("No definition found online. Write your own, or search Google.")

    def ask_claude():
        google.setEnabled(False)
        status.setText("Asking Claude…")

        def got(text, err):
            if not state["open"]:
                return
            google.setEnabled(True)
            if text:
                state["claude"] = {"source": "Claude", "title": term, "text": text}
                refresh()
            elif state["online"]:
                refresh()
                status.setText(f"Claude couldn't answer ({html.escape(err or 'no reply')}). Showing online sources.")
            else:
                status.setText(f"Claude couldn't answer ({html.escape(err or 'no reply')}). Write your own.")

        claude.define(term, ctx, got)

    if claude:
        google.clicked.connect(ask_claude)
        ask_claude()

    entries = _builtin_entries()
    mw.taskman.run_in_background(lambda: lookup.lookup(term, ctx, entries), done)


def _edit_custom(web, term, current, ctx=""):
    dlg = QDialog(mw)
    dlg.setWindowTitle("Your definition" if current else "Define a term")
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel("Term (underlined wherever it appears on your cards):"))
    term_box = QLineEdit(term)
    lay.addWidget(term_box)
    lay.addWidget(QLabel("Definition" + (" (leave empty to delete this term):" if current else ":")))
    box = QPlainTextEdit(current)
    box.setMinimumSize(460, 140)
    lay.addWidget(box)
    if not current and _config().get("autoLookup", True):
        _add_lookup(dlg, lay, box, term, ctx)
    btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    btns.accepted.connect(dlg.accept)
    btns.rejected.connect(dlg.reject)
    lay.addWidget(btns)
    box.setFocus()
    if not dlg.exec():
        return
    new_term = " ".join(term_box.text().split()) or term
    text = box.toPlainText().strip()
    data = _load_json(CUSTOM)
    data.pop(term, None)
    if text:
        data[new_term] = text
    _save_json(CUSTOM, data)
    web.eval(f"window.HG && HG.setCustom({json.dumps(new_term)}, {json.dumps(text or None)}, {json.dumps(term)});")


def on_js_message(handled, message, context):
    if not isinstance(message, str) or not message.startswith(("hg:edit:", "hg:custom:")):
        return handled
    kind, _, raw = message[3:].partition(":")
    payload = json.loads(raw)
    web = getattr(context, "web", None) or getattr(context, "_web", None) or mw.reviewer.web
    if kind == "edit":
        _edit_definition(web, payload["key"], payload["title"], payload.get("def", ""))
    else:
        _edit_custom(web, payload["term"], payload.get("def", ""), payload.get("ctx", ""))
    return (True, None)


def _toggle(checked):
    cfg = _config()
    cfg["enabled"] = bool(checked)
    mw.addonManager.writeConfig(__name__, cfg)
    if mw.reviewer and mw.reviewer.web:
        mw.reviewer.web.eval(f"window.HG && HG.setEnabled({json.dumps(bool(checked))});")


def _add_menu():
    action = QAction("Hover Glossary definitions", mw)
    action.setCheckable(True)
    action.setChecked(_config().get("enabled", True))
    action.toggled.connect(_toggle)
    mw.form.menuTools.addAction(action)


_add_menu()
gui_hooks.webview_will_set_content.append(on_webview_will_set_content)
gui_hooks.webview_did_receive_js_message.append(on_js_message)
