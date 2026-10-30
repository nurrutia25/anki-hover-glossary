"""Hover Glossary: plain-English pop-up definitions for medical terms on any card.

Terms are marked in the reviewer webview by web/glossary.js after the card is
drawn, so note fields are never changed (safe with AnkiHub/AnKing updates,
AnkiCollab, and Onigiri's edit-in-reviewer, which the script steps out of).

Data: web/glossary_data.js (built by tools/build_data.py) plus the user's own
edits in user_files/overrides.json and their own terms (highlight text → Define)
in user_files/custom.json, both of which survive add-on updates.
"""

import json
import os

from aqt import gui_hooks, mw
from aqt.qt import QAction, QDialog, QDialogButtonBox, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout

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


def _edit_custom(web, term, current):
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
        _edit_custom(web, payload["term"], payload.get("def", ""))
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
