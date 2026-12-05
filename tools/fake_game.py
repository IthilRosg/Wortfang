"""Synthetic 'game' window for testing capture and OCR without Heartopia.

Shows a Heartopia-like dialogue box. Text is typed letter by letter, then held,
then the next line is shown. Run: python tools/fake_game.py [--title T] [--cps 25] [--hold 3.0]
"""
import argparse
import tkinter as tk

LINES = [
    ("Elsasani", "Ach, egal! Während ich Obst pflücke, düse ich einfach in der Gegend herum und halte Ausschau, was da so wild los ist!"),
    ("Elsasani", "Ähm, nein, ich meine, ich beseitige alle Gefahren!"),
    ("Mira", "Heute ist das Wetter wunderschön. Hast du Lust, mit mir am See zu angeln?"),
    ("Mira", "Ich habe gestern einen riesigen Fisch gefangen, aber er ist mir leider entwischt."),
    ("Elsasani", "Keine Sorge, wir finden bestimmt noch einen Schatz im Garten!"),
]

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--title", default="FakeHeartopia")
    p.add_argument("--cps", type=float, default=25)
    p.add_argument("--hold", type=float, default=3.0)
    p.add_argument("--size", default="1280x720")
    p.add_argument("--font", default="Segoe UI")
    a = p.parse_args()
    w, h = map(int, a.size.split("x"))
    root = tk.Tk()
    root.title(a.title)
    root.geometry(f"{w}x{h}+60+60")
    c = tk.Canvas(root, width=w, height=h, highlightthickness=0, bg="#9bd4a2")
    c.pack()
    c.create_rectangle(0, 0, w, int(h * .55), fill="#8fd0ee", width=0)
    c.create_oval(w * .45, h * .35, w * .75, h * .75, fill="#5faa6a", width=0)
    bx0, by0, bx1, by1 = w * .17, h * .70, w * .83, h * .94
    c.create_rectangle(bx0 + 4, by0 + 4, bx1 + 4, by1 + 4, fill="#7a8f6a", width=0)
    c.create_rectangle(bx0, by0, bx1, by1, fill="#f6efd6", outline="#b9ad84", width=3)
    c.create_rectangle(bx0 + 14, by0 - 20, bx0 + 190, by0 + 12, fill="#f6efd6", outline="#b9ad84", width=2)
    name = c.create_text(bx0 + 26, by0 - 4, anchor="w", text="", fill="#5a4a2a", font=(a.font, 15, "bold"))
    body = c.create_text(bx0 + 28, by0 + 24, anchor="nw", text="", fill="#3a3322",
                         font=(a.font, int(h * .027)), width=(bx1 - bx0) - 56)
    state = {"i": 0, "n": 0}

    def tick():
        who, text = LINES[state["i"] % len(LINES)]
        state["n"] += 1
        c.itemconfigure(name, text=who)
        c.itemconfigure(body, text=text[: state["n"]])
        if state["n"] >= len(text):
            state["i"] += 1
            state["n"] = 0
            root.after(int(a.hold * 1000), clear)
        else:
            root.after(int(1000 / a.cps), tick)

    def clear():
        c.itemconfigure(body, text="")
        c.itemconfigure(name, text="")
        root.after(700, tick)

    root.after(500, tick)
    root.mainloop()

if __name__ == "__main__":
    main()
