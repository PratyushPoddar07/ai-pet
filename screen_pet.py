import base64
import ctypes
import io
import json
import os
import re
import threading
import time
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
import urllib.request
import urllib.error
from PIL import ImageGrab

BG = "#171c2b"
FG = "#e8ecf7"
ACCENT = "#78e0c1"
PANEL_SURFACE = "#1f2738"
WINDOW_ALPHA = 0.9


def exclude_from_capture(window):
    """Windows 10 2004+ can omit our windows from screen captures."""
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetAncestor(window.winfo_id(), 2)
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x11))
    except (AttributeError, OSError):
        return False


def ask_model(key, model, question, image):
    image.thumbnail((1920, 1920))
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="JPEG", quality=85)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    payload = {
        "systemInstruction": {"parts": [{
            "text": (
                "Answer directly and concisely. Give only the answer by default; "
                "include explanations only when explicitly requested. Use the visible "
                "screen and question carefully. If the answer is uncertain or the "
                "image does not contain enough information, say so instead of guessing."
            )
        }]},
        "contents": [{"role": "user", "parts": [
            {"text": question},
            {"inline_data": {"mime_type": "image/jpeg", "data": encoded}}
        ]}],
        "generationConfig": {"maxOutputTokens": 2048}
    }
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent",
        data=json.dumps(payload).encode(),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"API error {exc.code}: " + exc.read().decode(errors="replace")[:400]) from exc
    parts = [part["text"] for candidate in data.get("candidates", [])
             for part in candidate.get("content", {}).get("parts", []) if "text" in part]
    return "\n".join(parts) or "The model returned no text."


def format_answer(text):
    text = re.sub(r"```[^\n]*\n?(.*?)```", lambda match: "\n" + match.group(1).strip() + "\n", text, flags=re.S)
    text = re.sub(r"\$\$(.*?)\$\$", lambda match: match.group(1), text, flags=re.S)
    text = re.sub(r"\\\[(.*?)\\\]|\\\((.*?)\\\)", lambda match: match.group(1) or match.group(2), text, flags=re.S)
    text = re.sub(r"\\text\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", text)
    text = text.replace(r"\%", "%").replace(r"\times", "x").replace(r"\,", " ")
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if re.fullmatch(r"[-*_]{3,}", line):
            continue
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            line = heading.group(1)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"\*\*(.*?)\*\*|__(.*?)__", lambda match: match.group(1) or match.group(2), line)
        line = line.replace("`", "")
        bullet = re.match(r"^(?:[-*+])\s+(.+)$", line)
        if bullet:
            line = "• " + bullet.group(1)
        lines.append(line)
    return "\n".join(lines).strip()



class ScreenPet:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Screen Pet")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", WINDOW_ALPHA)
        self.root.configure(bg=BG)
        self.root.geometry("76x76+%d+%d" % (max(0, self.root.winfo_screenwidth()-100), 100))
        self.key = os.environ.get("GEMINI_API_KEY", "")
        self.model = os.environ.get("SCREEN_PET_MODEL", "gemini-2.5-flash")
        self.panel = None
        self.latest = None
        self.scanning = True
        self.busy = False
        self.closed = False
        self.dragged = False
        self.pet = tk.Canvas(self.root, width=76, height=76, bg=BG, highlightthickness=0)
        self.pet.pack()
        self.pet.create_oval(5, 5, 71, 71, fill=ACCENT, outline="")
        self.pet.create_oval(17, 20, 59, 56, fill=BG, outline="")
        for x in (28, 47):
            self.pet.create_oval(x-3, 29, x+3, 38, fill=FG, outline="")
        self.pet.create_arc(32, 36, 45, 47, start=200, extent=140, style="arc", outline=ACCENT, width=2)
        self.pet.bind("<ButtonPress-1>", self.press)
        self.pet.bind("<B1-Motion>", self.move)
        self.pet.bind("<ButtonRelease-1>", self.release)
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="Ask Screen Pet", command=self.open_panel)
        menu.add_command(label="Set API key", command=self.set_key)
        self.scanvar = tk.BooleanVar(value=True)
        menu.add_checkbutton(label="Local screen refresh", variable=self.scanvar, command=self.toggle_scan)
        menu.add_command(label="Exit", command=self.close)
        self.pet.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self.root.update()
        self.excluded = exclude_from_capture(self.root)
        if not self.excluded:
            self.scanning = False
            self.scanvar.set(False)
        self.root.after(1000, self.refresh)
        self.root.after(300, self.open_panel)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def press(self, e):
        self.origin = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y())
        self.dragged = False

    def move(self, e):
        x, y, wx, wy = self.origin
        if abs(e.x_root-x)+abs(e.y_root-y) > 5:
            self.dragged = True
            self.root.geometry("+%d+%d" % (max(0, wx+e.x_root-x), max(0, wy+e.y_root-y)))

    def release(self, e):
        if not self.dragged:
            self.open_panel()

    def toggle_scan(self):
        self.scanning = self.scanvar.get()
        if self.scanning and not self.excluded:
            self.scanning = False
            self.scanvar.set(False)
            messagebox.showinfo("Screen Pet", "Automatic refresh requires Windows capture exclusion. Asking still works.", parent=self.root)
        if not self.scanning:
            self.latest = None

    def refresh(self):
        if self.closed:
            return
        if self.scanning and self.excluded:
            try:
                self.latest = ImageGrab.grab(all_screens=True)
            except Exception:
                self.latest = None
        self.root.after(5000, self.refresh)

    def set_key(self):
        key = simpledialog.askstring("Screen Pet", "Gemini API key (kept in memory for this session):", show="*", parent=self.panel or self.root)
        if key:
            self.key = key.strip()

    def open_panel(self):
        if self.panel and self.panel.winfo_exists():
            self.panel.deiconify()
            self.panel.lift()
            self.entry.focus_set()
            self.entry.focus_force()
            return
        p = self.panel = tk.Toplevel(self.root)
        p.title("Screen Pet")
        p.attributes("-topmost", True)
        p.attributes("-alpha", 1.0)
        p.attributes("-transparentcolor", BG)
        p.configure(bg=BG)
        p.geometry("420x520+%d+%d" % (max(0, self.root.winfo_x()-440), max(0, self.root.winfo_y())))
        p.protocol("WM_DELETE_WINDOW", self.hide_panel)
        header = tk.Frame(p, bg=PANEL_SURFACE)
        header.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(header, text="Screen Pet", bg=PANEL_SURFACE, fg=ACCENT, font=("Segoe UI", 17, "bold")).pack(anchor="w")
        tk.Label(header, text="Ask about what is on your screen", bg=PANEL_SURFACE, fg=FG, font=("Segoe UI", 10)).pack(anchor="w")
        chat_area = tk.Frame(p, bg=PANEL_SURFACE)
        chat_area.pack(fill="both", expand=True, padx=16, pady=12)
        self.chat_scrollbar = ttk.Scrollbar(chat_area, orient="vertical")
        self.chat_scrollbar.pack(side="right", fill="y")
        self.chat_canvas = tk.Canvas(
            chat_area, bg=PANEL_SURFACE, highlightthickness=0, yscrollcommand=self.chat_scrollbar.set
        )
        self.chat_canvas.pack(side="left", fill="both", expand=True)
        self.chat_scrollbar.configure(command=self.chat_canvas.yview)
        self.chat_content = tk.Frame(self.chat_canvas, bg=PANEL_SURFACE)
        self.chat_window = self.chat_canvas.create_window(
            (0, 0), window=self.chat_content, anchor="nw"
        )
        self.chat_content.bind(
            "<Configure>",
            lambda e: self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))
        )
        self.chat_canvas.bind(
            "<Configure>",
            lambda e: self.chat_canvas.itemconfigure(self.chat_window, width=e.width)
        )
        for widget in (chat_area, self.chat_scrollbar, self.chat_canvas, self.chat_content):
            widget.bind("<MouseWheel>", self.scroll_chat)
        self.add_message(
            "Ready",
            "Ask a question about your screen. A fresh screenshot is captured when you ask.",
            "info"
        )
        controls = tk.Frame(p, bg=PANEL_SURFACE)
        controls.pack(fill="x", padx=16, pady=(4, 12))
        self.entry = ttk.Entry(controls, font=("Segoe UI", 11))
        self.entry.pack(fill="x")
        self.entry.configure(takefocus=True)
        self.entry.bind("<Button-1>", lambda e: self.entry.focus_force())
        self.entry.bind("<Return>", lambda e: self.submit())
        row = tk.Frame(controls, bg=PANEL_SURFACE)
        row.pack(fill="x", pady=(4, 0))
        ttk.Button(row, text="Ask", command=self.submit).pack(side="left")
        ttk.Button(row, text="API key", command=self.set_key).pack(side="left", padx=6)
        ttk.Button(row, text="Hide", command=self.hide_panel).pack(side="right")
        p.bind("<KeyPress>", self.route_panel_key)
        p.update()
        self.entry.focus_set()
        self.entry.focus_force()
        p.after(50, lambda: self.entry.focus_force() if self.entry.winfo_exists() else None)

    def route_panel_key(self, event):
        if event.widget is self.entry:
            return
        if event.keysym == "Return":
            self.submit()
        elif event.keysym == "BackSpace":
            pos = self.entry.index("insert")
            if pos > 0:
                self.entry.delete(pos - 1)
        elif event.char and event.char.isprintable():
            self.entry.focus_force()
            self.entry.insert("insert", event.char)

    def hide_panel(self):
        if self.panel:
            self.panel.destroy()
            self.panel = None

    def bind_chat_scroll(self, widget):
        widget.bind("<MouseWheel>", self.scroll_chat)
        for child in widget.winfo_children():
            self.bind_chat_scroll(child)

    def scroll_chat(self, event):
        if event.delta:
            steps = int(-event.delta / 120)
            self.chat_canvas.yview_scroll(steps or (-1 if event.delta > 0 else 1), "units")
        return "break"

    def copy_answer(self, text, button):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(format_answer(text))
        except tk.TclError as exc:
            messagebox.showerror("Screen Pet", "Could not copy the answer: " + str(exc), parent=self.panel or self.root)
            return
        button.configure(text="Copied!")
        self.root.after(1200, lambda: button.configure(text="Copy") if button.winfo_exists() else None)

    def add_message(self, heading, text, kind):
        if not self.panel or not self.panel.winfo_exists():
            return
        colors = {
            "user": ("#20384b", "#8bd5ff"),
            "assistant": ("#233b35", ACCENT),
            "error": ("#482d32", "#ff9b9b"),
            "status": ("#292f42", "#b7c5e8"),
            "info": ("#222a3d", ACCENT),
        }
        background, accent = colors[kind]
        card = tk.Frame(
            self.chat_content, bg=background, padx=12, pady=10,
            highlightthickness=1, highlightbackground=accent
        )
        card.pack(fill="x", pady=(0, 10))
        heading_row = tk.Frame(card, bg=background)
        heading_row.pack(fill="x", pady=(0, 5))
        title = tk.Label(
            heading_row, text=heading.upper(), bg=background, fg=accent,
            font=("Segoe UI", 9, "bold"), anchor="w"
        )
        title.pack(side="left")
        if kind == "assistant":
            copy_button = tk.Button(
                heading_row, text="Copy", bg=background, fg=accent,
                activebackground=background, activeforeground=FG,
                relief="flat", borderwidth=0, cursor="hand2",
                font=("Segoe UI", 9, "bold")
            )
            copy_button.configure(
                command=lambda value=text, control=copy_button: self.copy_answer(value, control)
            )
            copy_button.pack(side="right")
        body = tk.Label(
            card, text=format_answer(text), bg=background, fg=FG,
            font=("Segoe UI", 10), justify="left", anchor="w"
        )
        body.pack(fill="x")
        card.bind(
            "<Configure>",
            lambda event, label=body: label.configure(wraplength=max(160, event.width - 28))
        )
        self.bind_chat_scroll(card)
        self.root.after_idle(lambda: self.chat_canvas.yview_moveto(1.0))

    def submit(self):
        if self.busy:
            return
        q = self.entry.get().strip()
        if not q:
            return
        if not self.key:
            self.set_key()
            if not self.key:
                return
        self.entry.delete(0, "end")
        self.busy = True
        self.add_message("You", q, "user")
        self.add_message("Working", "Reading the current screen…", "status")
        # Hide our windows before capturing, including on systems without capture exclusion.
        self.panel.withdraw()
        self.root.withdraw()
        self.root.after(250, lambda: self.capture_and_ask(q))

    def capture_and_ask(self, q):
        try:
            image = ImageGrab.grab(all_screens=True)
        except Exception as exc:
            self.busy = False
            self.restore()
            self.add_message("Capture failed", str(exc), "error")
            return
        self.restore()
        key, model = self.key, self.model
        def work():
            try:
                result = ask_model(key, model, q, image)
            except Exception as exc:
                result = "Error: " + str(exc)
            self.root.after(0, lambda: self.finish(result))
        threading.Thread(target=work, daemon=True).start()

    def restore(self):
        self.root.deiconify()
        if self.panel:
            self.panel.deiconify()
            self.panel.lift()

    def finish(self, result):
        self.busy = False
        kind = "error" if result.startswith("Error:") else "assistant"
        self.add_message("Screen Pet", result, kind)

    def close(self):
        self.closed = True
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ScreenPet().run()
