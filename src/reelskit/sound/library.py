"""The names of the built-in sound effects. The list works without NumPy and SciPy, which ``recipes.py`` needs."""

from __future__ import annotations

EFFECTS = {
    "whoosh": "a scene change or a large element that flies past",
    "swipe": "a card, a photo or a menu that slides in",
    "rise": "the seconds before a reveal, so that its end meets the reveal",
    "hit": "the main reveal or a hard cut",
    "boom": "the opening shot or a slow, heavy reveal",
    "click": "a mouse click, a button or a switch",
    "tick": "a countdown, a counter or list items that appear one by one",
    "pop": "a small element that appears, such as a sticker or a badge",
    "typing": "text that is typed on the screen",
    "camera": "a photo, a screenshot or a frozen frame",
    "paper": "a page, a note or a document that turns or unfolds",
    "notification": "a message or an alert on a phone",
    "success": "a finished step, a check mark or a payment that went through",
    "error": "a mistake, a wrong answer or a crossed out text",
    "bell": "an important number, a price or a logo",
    "sparkle": "a clean, new or shining object",
    "clap": "a beat of the edit without music",
    "crash": "the first shot of a loud part",
    "zap": "a fast line, an arrow or a sudden change",
    "glitch": "a distorted picture or a broken text",
}
SWELLING = frozenset({"whoosh", "swipe", "rise"})
