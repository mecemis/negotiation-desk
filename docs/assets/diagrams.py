"""Draws the diagrams of the README, light and dark. Run: uv run python docs/assets/diagrams.py"""

from html import escape
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).parent
FONT = "ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

# (fill, line) of each kind of part
THEMES = {
    "light": {
        "page": "#FBFAF7", "card": "#FFFFFF", "edge": "#D9D5CA", "text": "#1F2430", "soft": "#50576A",
        "arrow": "#4A5060", "ai": ("#F0EBFE", "#6D4BD3"), "code": ("#E1F4EF", "#1C8069"),
        "you": ("#FFF0D6", "#B96F06"), "supplier": ("#EEF1F6", "#5F6C84"),
    },
    "dark": {
        "page": "#12151C", "card": "#1B1F29", "edge": "#363C4A", "text": "#EDEFF4", "soft": "#B4BBC9",
        "arrow": "#9AA3B5", "ai": ("#2A2444", "#B09BF7"), "code": ("#15342E", "#62CDB4"),
        "you": ("#3D2C10", "#F2B04A"), "supplier": ("#262C38", "#A5B1C7"),
    },
}  # fmt: skip

# On a 24 x 24 grid, drawn with lines
ICONS = {
    "person": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7"/>',
    "decide": '<circle cx="9.5" cy="8" r="4"/><path d="M2 21c0-4.4 3.2-7 7.5-7 1.6 0 3 .3 4.2 1M15 19l2.5 2.5L22 16"/>',
    "robot": '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4M9.5 16.5h5M1.5 13v3M22.5 13v3"/>'
    '<circle cx="12" cy="3" r="1"/><path d="M9 12.5v.01M15 12.5v.01" stroke-width="2.6"/>',
    "shield": '<path d="M12 2.5l8 3v6c0 5-3.4 8.5-8 10-4.6-1.5-8-5-8-10v-6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
    "shop": '<path d="M4 10v10.5h16V10M3 10l2-6.5h14L21 10M10 20.5V15h4v5.5"/>'
    '<path d="M3 10a3 3 0 0 0 6 0 3 3 0 0 0 6 0 3 3 0 0 0 6 0z"/>',
    "box": '<path d="M12 2.5l8.5 4.5v10L12 21.5 3.5 17V7zM3.5 7l8.5 4.5L20.5 7M12 11.5v10M7.7 4.8l8.5 4.5"/>',
    "book": '<path d="M12 6c-2-1.6-5-2-9-2v14.5c4 0 7 .4 9 2 2-1.6 5-2 9-2V4c-4 0-7 .4-9 2zM12 6v14.5"/>',
    "loop": '<path d="M20 11a8 8 0 0 0-14.5-3.5L3 10M3 4.5V10h5.5M4 13a8 8 0 0 0 14.5 3.5L21 14M21 19.5V14h-5.5"/>',
    "pen": '<path d="M4 20l1-4.5L16.5 4l3.5 3.5L8.5 19zM14 6.5l3.5 3.5M13 20.5h8"/>',
    "search": '<circle cx="10.5" cy="10.5" r="7"/><path d="M16 16l5.5 5.5M10.5 7v4M10.5 14v.01"/>',
    "lock": '<rect x="4.5" y="10.5" width="15" height="10.5" rx="2.5"/><path d="M8 10.5V7a4 4 0 0 1 8 0v3.5M12 15v2"/>',
}  # fmt: skip


class Pen(NamedTuple):
    theme: dict[str, str | tuple[str, str]]

    def color(self, name: str) -> str:
        value = self.theme[name]
        return value if isinstance(value, str) else value[1]

    def fill(self, kind: str) -> str:
        value = self.theme[kind]
        return value if isinstance(value, str) else value[0]

    def text(self, x: float, y: float, words: str, size: int = 17, *, bold: bool = False,
             color: str = "soft", anchor: str = "start") -> str:  # fmt: skip
        return (
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{650 if bold else 400}" '
            f'fill="{self.color(color)}" text-anchor="{anchor}">{escape(words)}</text>'
        )

    def lines(self, x: float, y: float, *words: str, anchor: str = "start") -> str:
        return "".join(self.text(x, y + i * 23, line, anchor=anchor) for i, line in enumerate(words))

    def icon(self, name: str, x: float, y: float, kind: str, size: int = 40) -> str:
        return (
            f'<g transform="translate({x} {y}) scale({size / 24})" fill="none" stroke="{self.color(kind)}" '
            f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</g>'
        )

    def box(self, x: float, y: float, w: float, h: float, kind: str, fill: str | None = None) -> str:
        line = self.color("edge" if kind == "card" else kind)
        return (
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill or self.fill(kind)}" '
            f'stroke="{line}" stroke-width="1.6"/>'
        )

    def arrow(self, path: str, *, dashed: bool = False, both: bool = False) -> str:
        return (
            f'<path d="{path}" fill="none" stroke="{self.color("arrow")}" stroke-width="2.2" '
            f'stroke-linejoin="round" marker-end="url(#a)"'
            f"{' marker-start="url(#a)"' if both else ''}{' stroke-dasharray="6 5"' if dashed else ''}/>"
        )

    def number(self, x: float, y: float, n: int, kind: str) -> str:
        return (
            f'<circle cx="{x}" cy="{y}" r="15" fill="{self.color(kind)}"/>'
            f'<text x="{x}" y="{y + 6}" font-size="17" font-weight="700" fill="{self.color("page")}" '
            f'text-anchor="middle">{n}</text>'
        )

    def step(self, x: float, y: float, w: float, h: float, n: int, kind: str, icon: str, title: str,
             *words: str, fill: str | None = None) -> str:  # fmt: skip
        """A numbered card: icon, title, and a few words."""
        middle = x + w / 2
        return (
            self.box(x, y, w, h, kind, fill)
            + self.number(x, y, n, kind)
            + self.icon(icon, middle - 22, y + 20, kind, 44)
            + self.text(middle, y + 94, title, 20, bold=True, color="text", anchor="middle")
            + self.lines(middle, y + 122, *words, anchor="middle")
        )


def how_it_works(p: Pen) -> str:
    suppliers = ("Atlas Trade", "Nordic Supply", "Vertex Express", "Corvus Systems")
    rows = "".join(
        p.box(304, y, 134, 50, "ai")
        + p.icon("robot", 318, y + 10, "ai", 30)
        + p.text(360, y + 31, "Agent", bold=True, color="text")
        + p.arrow(f"M444 {y + 25}H478", both=True)
        + p.arrow(f"M592 {y + 25}H626", both=True)
        + p.box(632, y, 184, 50, "supplier")
        + p.icon("shop", 643, y + 11, "supplier", 28)
        + p.text(680, y + 31, name, 16, bold=True, color="text")
        for y, name in zip((112, 172, 232, 292), suppliers, strict=True)
    )
    return (
        p.step(34, 124, 206, 196, 1, "you", "person", "You ask", "“200 laptops,", "at most €200,000,", "in 3 weeks”")
        + p.arrow("M244 222H284")
        # The negotiation
        + p.box(290, 34, 540, 392, "card")
        + p.number(290, 34, 2, "ai")
        + p.text(560, 70, "Agents negotiate with all suppliers at once", 20, bold=True, color="text", anchor="middle")
        + p.text(560, 95, "one agent for each supplier, up to 6 rounds", anchor="middle")
        + rows
        + p.box(484, 112, 102, 230, "code")
        + p.icon("shield", 513, 136, "code", 44)
        + "".join(p.text(535, 214 + i * 23, w, bold=True, color="text", anchor="middle")
                  for i, w in enumerate(("Code", "checks", "every", "message")))
        + p.box(304, 358, 512, 52, "code")
        + p.icon("loop", 320, 369, "code", 30)
        + p.text(364, 390, "Code compares. The best offer pushes the others.", 16, bold=True, color="text")
        # The person
        + p.arrow("M834 130H874")
        + p.step(880, 40, 206, 176, 3, "you", "decide", "You decide", "Approve, or reject", "and say why")
        + p.arrow("M880 184H836", dashed=True)
        + p.text(857, 208, "no", 16, anchor="middle")
        + p.arrow("M983 220V256")
        + p.text(996, 244, "yes", 16)
        + p.step(880, 262, 206, 164, 4, "code", "box", "One order", "Never without", "your yes")
        # Memory
        + p.arrow("M560 430V466", both=True)
        + p.box(290, 472, 540, 84, "code")
        + p.icon("book", 312, 492, "code", 44)
        + p.text(376, 508, "Memory", 20, bold=True, color="text")
        + p.text(376, 535, "Contracts, call notes and lessons from earlier purchases")
        + legend(p, 602)
    )  # fmt: skip


def one_message(p: Pen) -> str:
    both = "url(#both)"
    return (
        p.step(34, 88, 214, 190, 1, "ai", "pen", "Agent writes", "An offer, a question,", "or “we take it”")
        + p.arrow("M252 183H304")
        + p.step(310, 88, 214, 190, 2, "code", "shield", "Code checks",
                 "Within your limits?", "Every number true?", "Nothing given away?")
        + p.arrow("M528 183H580")
        + p.step(586, 88, 214, 190, 3, "supplier", "shop", "Supplier answers", "A new offer", "and a message")
        + p.arrow("M804 183H856")
        + p.step(862, 88, 224, 190, 4, "code", "search", "Text is screened",
                 "Suspicious messages", "are held back", fill=both)
        + p.arrow("M417 84V48H141V82", dashed=True)
        + p.text(279, 36, "Problem: write it again, at most twice", 17, anchor="middle")
        + p.arrow("M974 282V322H141V284")
        + p.text(558, 312, "next round", 17, anchor="middle")
        + p.box(34, 352, 1052, 62, "you")
        + p.icon("lock", 54, 366, "you", 34)
        + p.text(104, 390, "The agent never learns your budget limit. It only sees a target price, "
                           "so it cannot give the limit away.", 18, bold=True, color="text")
    )  # fmt: skip


def legend(p: Pen, y: float) -> str:
    parts = (
        ("ai", "AI model", 290),
        ("code", "Plain code", 420),
        ("you", "You", 562),
        ("supplier", "Simulated supplier", 650),
    )
    return "".join(
        f'<rect x="{x}" y="{y - 13}" width="16" height="16" rx="4" fill="{p.fill(kind)}" '
        f'stroke="{p.color(kind)}" stroke-width="1.6"/>' + p.text(x + 24, y, name, 16)
        for kind, name, x in parts
    )  # fmt: skip


DIAGRAMS = {
    "how-it-works": (
        how_it_works, 626, "How Negotiation Desk works",
        "You say what you need. One AI agent for each supplier negotiates, all at the same time and for up to six "
        "rounds. Code checks every message and compares the offers. You approve or reject. Only then is one order "
        "placed. A memory of contracts, notes and lessons helps the agents.",
    ),
    "one-message": (
        one_message, 440, "What happens to a single message",
        "The agent writes a message. Code checks the limits, the numbers and that nothing is given away, and sends "
        "it back at most twice. The supplier answers. The text is screened, and suspicious messages are held back, before the agent "
        "reads it in the next round. The agent never learns the budget limit.",
    ),
}  # fmt: skip


def draw(name: str, theme: str) -> str:
    content, height, title, description = DIAGRAMS[name]
    pen = Pen(THEMES[theme])  # type: ignore[arg-type]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 {height}" width="1120" height="{height}" '
        f'role="img" aria-labelledby="t d" font-family="{FONT}">\n'
        f'<title id="t">{title}</title><desc id="d">{description}</desc>\n'
        '<defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" '
        f'orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{pen.color("arrow")}"/></marker>'
        f'<linearGradient id="both"><stop offset=".3" stop-color="{pen.fill("code")}"/>'
        f'<stop offset=".9" stop-color="{pen.fill("ai")}"/></linearGradient></defs>\n'
        f'<rect width="1120" height="{height}" rx="16" fill="{pen.color("page")}"/>\n'
        + content(pen).replace("><", ">\n<")
        + "\n</svg>\n"
    )


if __name__ == "__main__":
    for name in DIAGRAMS:
        for theme in THEMES:
            (HERE / f"{name}-{theme}.svg").write_text(draw(name, theme), encoding="utf-8")
