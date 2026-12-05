import tkinter as tk
r = tk.Tk(); r.title("Cover"); r.geometry("1400x900+0+0"); r.attributes("-topmost", True)
tk.Label(r, text="COVER WINDOW (Discord-like overlay)", font=("Segoe UI", 40), bg="red").pack(expand=True, fill="both")
r.after(8000, r.destroy); r.mainloop()
