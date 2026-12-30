import ctypes
import io
import mimetypes
import os
import sys
import threading
import time
import tkinter as tk
from tkinter import simpledialog

from google import genai
from google.genai import types
import mss
from PIL import Image
from pydantic import BaseModel
from pynput import keyboard, mouse
from pypdf import PdfReader

# === MODEL & VISUAL SETTINGS ===
MODEL_NAME = "gemini-4-hydrogen"
HIGHLIGHT_MODE = "dot"       # "dot" = micro stealth dot, "bar" = thin side line, "tint" = soft box, "both" = box + bar
DOT_WIDTH = 1                # Dot width in pixels (1 px)
DOT_HEIGHT = 2               # Dot height in pixels (2 px)
DOT_POSITION = "left"        # "left" = right next to checkbox edge, "right" = inside right edge
DOT_OFFSET = 3               # Gap in pixels between checkbox edge and dot
HIGHLIGHT_COLOR = "#71717a"  # Low-contrast mid-gray (blends into both dark and light themes)
HIGHLIGHT_ALPHA = 0.35       # 0.25 = ghost-like, 0.35 = subtle, 0.55 = clearly visible
AUTO_CLEAR_ON_CLICK = True   # Hide dot when you click anywhere
AUTO_CLEAR_ON_SCROLL = True  # Hide dot when you scroll the page

# Physical Virtual-Key codes for the two keys right next to 'M' (layout-independent)
VK_SCAN_KEY = 0xBC  # ',' (comma) key
VK_QUIT_KEY = 0xBE  # '.' (period) key

if sys.platform == "win32":
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except OSError:
        pass


class AnswerBox(BaseModel):
    question_short: str
    correct_answer: str
    ymin: int
    xmin: int
    ymax: int
    xmax: int


class HighlightResponse(BaseModel):
    boxes: list[AnswerBox]


class ScreenHighlighterOverlay:

    def __init__(self):
        self.is_busy = False
        self.doc_files = []
        self.doc_texts = []
        self.highlight_windows: list[tk.Toplevel] = []
        self._status_clear_job = None

        self.root = tk.Tk()
        self.root.withdraw()

        api_key = self._load_or_ask_api_key()
        if not api_key:
            self.root.destroy()
            sys.exit(0)

        self.client = self._create_client(api_key)

        self.screen_w = self.root.winfo_screenwidth()
        self.screen_h = self.root.winfo_screenheight()

        # Root window is ONLY a tiny floating status pill (never covers the screen)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.55)
        self.root.configure(bg="#18181b")

        self.status_label = tk.Label(
            self.root,
            text="",
            bg="#18181b",
            fg="#a1a1aa",
            font=("Segoe UI", 8),
            padx=8,
            pady=3,
        )
        self.status_label.pack()

        self.root.update_idletasks()
        self._apply_win32_overlay_flags(self.root)
        self.root.withdraw()

        self._register_listeners()
        self._show_status("AI 2.0: Initializing...", auto_hide_ms=0)
        self._auto_load_local_files()

    def _create_client(self, api_key: str) -> genai.Client:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=45000),
        )

    def _get_app_dir(self) -> str:
        if getattr(sys, "frozen", False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))

    def _get_key_path(self) -> str:
        return os.path.join(self._get_app_dir(), "api_key.txt")

    def _load_or_ask_api_key(self) -> str | None:
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if env_key and env_key.isascii():
            return env_key

        key_path = self._get_key_path()
        if os.path.exists(key_path):
            with open(key_path, encoding="utf-8", errors="ignore") as f:
                saved_key = f.read().strip()
                if saved_key and saved_key.isascii():
                    return saved_key

        while True:
            key = simpledialog.askstring(
                "AI Overlay 2.0 Setup",
                "Paste your GEMINI_API_KEY (ASCII characters only):",
                show="*",
                parent=self.root,
            )
            if key is None:
                return None
            clean_key = key.strip()
            if clean_key and clean_key.isascii():
                with open(key_path, "w", encoding="utf-8") as f:
                    f.write(clean_key)
                return clean_key

    def _apply_win32_overlay_flags(self, window: tk.Tk | tk.Toplevel):
        """Make window click-through, non-focus-stealing, and hidden from screen capture."""
        if sys.platform != "win32":
            return
        try:
            user32 = ctypes.windll.user32
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_NOACTIVATE = 0x08000000
            WDA_EXCLUDEFROMCAPTURE = 0x00000011

            hwnd = user32.GetParent(window.winfo_id()) or window.winfo_id()
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                style
                | WS_EX_LAYERED
                | WS_EX_TRANSPARENT
                | WS_EX_TOOLWINDOW
                | WS_EX_NOACTIVATE,
            )
            user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
        except OSError:
            pass

    def _register_listeners(self):
        modifier_keys = {
            keyboard.Key.ctrl,
            keyboard.Key.ctrl_l,
            keyboard.Key.ctrl_r,
            keyboard.Key.alt,
            keyboard.Key.alt_l,
            keyboard.Key.alt_r,
            keyboard.Key.alt_gr,
            keyboard.Key.cmd,
            keyboard.Key.cmd_l,
            keyboard.Key.cmd_r,
        }
        pressed_modifiers = set()

        def on_press(key):
            if key in modifier_keys:
                pressed_modifiers.add(key)
                return

            if pressed_modifiers:
                return

            vk = getattr(key, "vk", None)
            if vk == VK_SCAN_KEY:
                self._trigger_scan()
            elif vk == VK_QUIT_KEY:
                self._quit_app()

        def on_release(key):
            pressed_modifiers.discard(key)

        kb_listener = keyboard.Listener(
            on_press=on_press, on_release=on_release
        )
        kb_listener.daemon = True
        kb_listener.start()

        mouse_listener = mouse.Listener(
            on_click=self._on_mouse_click,
            on_scroll=self._on_mouse_scroll,
        )
        mouse_listener.daemon = True
        mouse_listener.start()

    def _on_mouse_click(self, _x, _y, _button, pressed):
        if pressed and AUTO_CLEAR_ON_CLICK and self.highlight_windows:
            self._clear_highlights()

    def _on_mouse_scroll(self, _x, _y, _dx, _dy):
        if AUTO_CLEAR_ON_SCROLL and self.highlight_windows:
            self._clear_highlights()

    def _quit_app(self):
        print("[AI 2.0] Exiting...")

        def shutdown():
            self._destroy_highlight_windows()
            try:
                self.root.quit()
                self.root.destroy()
            except tk.TclError:
                pass
            os._exit(0)

        self.root.after(0, shutdown)

    def _show_status(
        self, text: str, auto_hide_ms: int = 2000, monitor: dict | None = None
    ):
        def update():
            if self._status_clear_job is not None:
                self.root.after_cancel(self._status_clear_job)
                self._status_clear_job = None

            if not text:
                self.root.withdraw()
                return

            self.status_label.config(text=text)
            self.root.update_idletasks()
            pill_w = self.status_label.winfo_reqwidth()
            pill_h = self.status_label.winfo_reqheight()

            if monitor:
                x_pos = monitor["left"] + monitor["width"] - pill_w - 18
                y_pos = monitor["top"] + 14
            else:
                x_pos = max(0, self.screen_w - pill_w - 18)
                y_pos = 14

            self.root.geometry(f"{pill_w}x{pill_h}+{x_pos}+{y_pos}")
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self._apply_win32_overlay_flags(self.root)

            if auto_hide_ms > 0:
                self._status_clear_job = self.root.after(
                    auto_hide_ms, self.root.withdraw
                )

        self.root.after(0, update)

    def _destroy_highlight_windows(self):
        for win in self.highlight_windows:
            try:
                win.destroy()
            except tk.TclError:
                pass
        self.highlight_windows.clear()

    def _clear_highlights(self):
        self.root.after(0, self._destroy_highlight_windows)

    def _spawn_overlay_rect(
        self, x: int, y: int, w: int, h: int, alpha: float
    ):
        if w <= 0 or h <= 0:
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", alpha)
        win.configure(bg=HIGHLIGHT_COLOR)
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.update_idletasks()
        self._apply_win32_overlay_flags(win)
        self.highlight_windows.append(win)

    def _draw_highlights(self, boxes: list[AnswerBox], monitor: dict):
        def draw():
            self._destroy_highlight_windows()
            mon_left = monitor["left"]
            mon_top = monitor["top"]
            mon_w = monitor["width"]
            mon_h = monitor["height"]

            for box in boxes:
                raw_x1 = mon_left + max(0, int((box.xmin / 1000.0) * mon_w))
                raw_y1 = mon_top + max(0, int((box.ymin / 1000.0) * mon_h))
                raw_x2 = mon_left + min(
                    mon_w, int((box.xmax / 1000.0) * mon_w)
                )
                raw_y2 = mon_top + min(
                    mon_h, int((box.ymax / 1000.0) * mon_h)
                )

                if raw_x2 <= raw_x1 or raw_y2 <= raw_y1:
                    continue

                if HIGHLIGHT_MODE == "dot":
                    mid_y = raw_y1 + max(
                        0, ((raw_y2 - raw_y1) - DOT_HEIGHT) // 2
                    )
                    if DOT_POSITION == "right":
                        dot_x = max(mon_left, raw_x2 - DOT_OFFSET - DOT_WIDTH)
                    else:
                        dot_x = max(mon_left, raw_x1 - DOT_OFFSET - DOT_WIDTH)
                    self._spawn_overlay_rect(
                        dot_x, mid_y, DOT_WIDTH, DOT_HEIGHT, HIGHLIGHT_ALPHA
                    )
                    continue

                pad_x, pad_y = 6, 3
                x1 = max(mon_left, raw_x1 - pad_x)
                y1 = max(mon_top, raw_y1 - pad_y)
                x2 = min(mon_left + mon_w, raw_x2 + pad_x)
                y2 = min(mon_top + mon_h, raw_y2 + pad_y)
                w = x2 - x1
                h = y2 - y1

                if HIGHLIGHT_MODE in ("tint", "both"):
                    self._spawn_overlay_rect(x1, y1, w, h, HIGHLIGHT_ALPHA)

                if HIGHLIGHT_MODE in ("bar", "both"):
                    bar_x = max(mon_left, x1 - 5)
                    bar_alpha = min(0.85, HIGHLIGHT_ALPHA + 0.45)
                    self._spawn_overlay_rect(bar_x, y1, 3, h, bar_alpha)

        self.root.after(0, draw)

    def _get_active_monitor(self, sct) -> dict:
        """Pick the monitor where the mouse cursor is currently located."""
        try:
            mx, my = mouse.Controller().position
            for mon in sct.monitors[1:]:
                if (
                    mon["left"] <= mx < mon["left"] + mon["width"]
                    and mon["top"] <= my < mon["top"] + mon["height"]
                ):
                    return mon
        except Exception:  # noqa: BLE001
            pass
        return sct.monitors[1]

    def _auto_load_local_files(self):
        app_dir = self._get_app_dir()
        supported_ext = (".pdf", ".txt", ".md", ".csv")
        local_files = [
            os.path.join(app_dir, name)
            for name in sorted(os.listdir(app_dir))
            if name.lower().endswith(supported_ext)
        ]
        if not local_files:
            print("[AI 2.0] Ready (no local reference files).")
            self._show_status("AI 2.0: Ready", auto_hide_ms=2000)
            return

        self.is_busy = True

        def worker():
            try:
                texts = []
                uploaded_scans = []
                for idx, path in enumerate(local_files, start=1):
                    ext = os.path.splitext(path)[1].lower()
                    if ext == ".pdf":
                        reader = PdfReader(path)
                        extracted = "\n".join(
                            page.extract_text() or "" for page in reader.pages
                        ).strip()
                    else:
                        with open(
                            path, encoding="utf-8", errors="ignore"
                        ) as f:
                            extracted = f.read().strip()

                    if len(extracted) > 100:
                        texts.append(
                            f"=== Document {idx}: {os.path.basename(path)} ===\n{extracted}"
                        )
                    else:
                        mime_type = (
                            mimetypes.guess_type(path)[0] or "application/pdf"
                        )
                        with open(path, "rb") as f:
                            uploaded = self.client.files.upload(
                                file=f,
                                config={
                                    "mime_type": mime_type,
                                    "display_name": f"scan_doc_{idx}",
                                },
                            )
                            uploaded_scans.append(uploaded)

                self.doc_texts = texts
                self.doc_files = uploaded_scans
                total = len(texts) + len(uploaded_scans)
                print(f"[AI 2.0] Ready with {total} document(s).")
                self._show_status(
                    f"AI 2.0: Ready ({total} doc(s))", auto_hide_ms=2000
                )
            except Exception as exc:  # noqa: BLE001
                print(f"[AI 2.0] File error: {exc}")
                self._show_status(f"File error: {exc}", auto_hide_ms=4000)
            finally:
                self.is_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def _trigger_scan(self):
        if self.is_busy:
            return
        self.is_busy = True
        print("[AI 2.0] Hotkey pressed -> Scanning active monitor...")
        self._clear_highlights()
        threading.Thread(target=self._capture_and_locate, daemon=True).start()

    def _capture_and_locate(self):
        active_mon = None
        try:
            mss_factory = getattr(mss, "MSS", mss.mss)
            with mss_factory() as sct:
                active_mon = self._get_active_monitor(sct)
                print(
                    f"[AI 2.0] Capturing monitor at ({active_mon['left']}, {active_mon['top']}) "
                    f"{active_mon['width']}x{active_mon['height']}"
                )
                self._show_status(
                    "Scanning...", auto_hide_ms=0, monitor=active_mon
                )
                raw = sct.grab(active_mon)
                img = Image.frombytes(
                    "RGB", raw.size, raw.bgra, "raw", "BGRX"
                )

            max_width = 1600
            if img.width > max_width:
                ratio = max_width / img.width
                img = img.resize(
                    (max_width, int(img.height * ratio)),
                    Image.Resampling.LANCZOS,
                )

            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=85)
            jpeg_bytes = buffer.getvalue()

            has_materials = bool(self.doc_texts or self.doc_files)
            ref_note = (
                "Check the attached reference documents first; if a question is not in the documents, "
                "solve it using your own knowledge. "
                if has_materials
                else ""
            )
            prompt = (
                "Look carefully at this screenshot and find ALL quiz/test questions visible on the page. "
                f"{ref_note}"
                "For EVERY visible question:\n"
                "1. Extract a short summary of the question (`question_short`).\n"
                "2. Determine the exact correct option text (`correct_answer`).\n"
                "3. Return the bounding box coordinates [ymin, xmin, ymax, xmax] (normalized 0 to 1000) "
                "covering the full row/box of that correct answer option (including its checkbox/radio button and text).\n"
                "Do not highlight the question header or wrong options."
            )

            contents = [
                *self.doc_files,
                types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                prompt,
            ]
            if self.doc_texts:
                contents.insert(0, "\n\n".join(self.doc_texts))

            response = None
            last_exc = None
            for attempt in range(2):
                try:
                    print(
                        f"[AI 2.0] Querying {MODEL_NAME} (attempt {attempt + 1})..."
                    )
                    if attempt > 0:
                        self._show_status(
                            "Retrying...",
                            auto_hide_ms=0,
                            monitor=active_mon,
                        )
                    response = self.client.models.generate_content(
                        model=MODEL_NAME,
                        contents=contents,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=HighlightResponse,
                            temperature=0.1,
                        ),
                    )
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    err_str = str(exc)
                    print(f"[AI 2.0] API error: {err_str}")
                    if any(
                        code in err_str
                        for code in (
                            "503",
                            "504",
                            "429",
                            "DEADLINE_EXCEEDED",
                            "timed out",
                        )
                    ):
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    raise

            if response is None:
                raise last_exc or RuntimeError("No response from model.")

            raw_json = response.text or "{}"
            parsed = HighlightResponse.model_validate_json(raw_json)
            for b in parsed.boxes:
                print(
                    f"[AI 2.0] -> {b.question_short} | Answer: {b.correct_answer} "
                    f"| Box: [{b.ymin}, {b.xmin}, {b.ymax}, {b.xmax}]"
                )

            self._draw_highlights(parsed.boxes, active_mon)

            if parsed.boxes:
                self._show_status(
                    f"Done ({len(parsed.boxes)})",
                    auto_hide_ms=1500,
                    monitor=active_mon,
                )
            else:
                self._show_status(
                    "No answers found", auto_hide_ms=2000, monitor=active_mon
                )

        except Exception as exc:  # noqa: BLE001
            print(f"[AI 2.0] Error: {exc}")
            self._show_status(
                f"Error: {exc}", auto_hide_ms=4000, monitor=active_mon
            )
        finally:
            self.is_busy = False

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = ScreenHighlighterOverlay()
    app.run()
