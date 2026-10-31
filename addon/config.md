**Hover Glossary settings**

- `enabled`: show definitions at all. Also switchable from **Tools → Hover Glossary definitions**.
- `showOnQuestion`: mark terms on the front of the card too (`true`) or only once the answer is shown (`false`).
- `markEveryOccurrence`: underline every occurrence of a term on a card (`true`) or just the first (`false`, less clutter).
- `selectToDefine`: highlight any text on a card to get a **Define** button and write your own definition (`true`), or turn that button off (`false`).
- `autoLookup`: when you click **Define** on a new term, look it up online (the glossary's own abbreviations, Wikipedia, NLM MeSH, Wiktionary) and pre-fill the definition (`true`), or start with an empty box (`false`). Only the highlighted term and words from that card are sent, and only when you click Define.
- `hoverDelayMs`: how long the pointer rests on a term before the pop-up opens, in milliseconds.

Click a term to pin its pop-up, and click elsewhere or press Esc to close it. Use **edit** in a pop-up to reword a definition. Your edits are saved in this add-on's `user_files` folder and survive updates.

Highlight a term the glossary already knows (say, a later mention that isn't underlined) to see its definition. Highlight anything else and click **Define** to add your own term. The definition box fills in from an online lookup, using the card's other words to choose between meanings (PT next to INR is prothrombin time). Switch sources from the drop-down, open the source, or use **Search Google**, then edit and save. It gets underlined on every card from then on; use **edit** in its pop-up to change or delete it. Your terms are saved in `user_files/custom.json`.
