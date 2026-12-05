# -*- coding: utf-8 -*-
"""헤드리스 환경용 아주 작은 tkinter 대역(stub).

GUI 코드(AIBarApp, SettingsDialog)를 실제 화면 없이 그대로 실행해 보기 위한 것이다.
위젯은 값을 저장하고 호출을 받아주기만 하며, 없는 메서드는 AttributeError 를 낸다
(오타나 잘못된 Tk 호출을 테스트가 잡아내도록 하기 위해).
"""

from types import SimpleNamespace


class TclError(Exception):
    pass


class Variable:
    _default = None

    def __init__(self, master=None, value=None, name=None):
        self._value = self._default if value is None else value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value

    def trace_add(self, *args, **kwargs):
        return "trace"


class StringVar(Variable):
    _default = ""


class BooleanVar(Variable):
    _default = False


class IntVar(Variable):
    _default = 0


class DoubleVar(Variable):
    _default = 0.0


class Widget:
    def __init__(self, master=None, **kw):
        self.master = master
        self.options = dict(kw)
        self.children = []
        self._manager = ""      # "pack" | "grid" | "place" | "" (배치 안 됨)
        self.destroyed = False
        self.popped = None
        self._after = []
        self._binds = {}
        self._protocols = {}
        self._geometry = ""
        self._title = ""
        self._over = False
        self._alpha = 1.0
        self._viewable = True
        self._attrs = {}
        self.place_info = {}
        self.focus_calls = 0     # focus_set() 호출 횟수(테스트 확인용)
        self.focus_forced = 0    # focus_force() 호출 횟수(테스트 확인용)
        if master is not None and hasattr(master, "children"):
            master.children.append(self)

    # --- geometry -----------------------------------------------------
    # 실제 tkinter 위젯에는 `.packed` 같은 속성이 없다. 배치 여부는 winfo_manager()
    # (또는 winfo_ismapped())로만 확인한다 — fake 에만 있는 속성을 앱 코드가 쓰면
    # 실제 우분투에서는 AttributeError 가 나기 때문이다(1.2.0 의 ▶ 버그).
    def pack(self, **kw):
        self._manager = "pack"
        return self

    def pack_forget(self):
        self._manager = ""

    def pack_propagate(self, flag):
        return None

    def grid(self, **kw):
        self._manager = "grid"
        return self

    def grid_forget(self):
        self._manager = ""

    def place(self, **kw):
        self._manager = "place"
        self.place_info = dict(kw)
        return self

    def place_forget(self):
        self._manager = ""
        self.place_info = {}

    def winfo_manager(self):
        return self._manager

    def lift(self):
        return None

    def withdraw(self):
        self._viewable = False

    def deiconify(self):
        self._viewable = True

    def winfo_viewable(self):
        return self._viewable

    # --- config -------------------------------------------------------
    def configure(self, **kw):
        for key, value in kw.items():
            self.options[key] = value
        if "text" in kw:
            self.options["text"] = kw["text"]
        return None

    config = configure

    def cget(self, key):
        return self.options.get(key, "")

    def __getitem__(self, key):
        return self.options.get(key, "")

    def __setitem__(self, key, value):
        self.options[key] = value

    def keys(self):
        return list(self.options)

    # --- events -------------------------------------------------------
    def bind(self, sequence=None, func=None, add=None):
        if sequence is None:
            return ""
        if func is None:
            self._binds.pop(sequence, None)
            return ""
        if add == "+":
            existing = self._binds.get(sequence)
            if existing is None:
                self._binds[sequence] = [func]
            elif isinstance(existing, list):
                existing.append(func)
            else:
                self._binds[sequence] = [existing, func]
        else:
            self._binds[sequence] = func
        return ""

    def unbind(self, sequence=None):
        self._binds.pop(sequence, None)

    def event_generate(self, sequence, **kw):
        handlers = self._binds.get(sequence)
        if not handlers:
            return
        if not isinstance(handlers, list):
            handlers = [handlers]
        for callback in list(handlers):
            callback(SimpleNamespace(**kw))

    def after(self, ms, func=None, *args):
        self._after.append((ms, func, args))
        return f"after#{len(self._after)}"

    def after_cancel(self, token):
        return None

    def protocol(self, name, func=None):
        self._protocols[name] = func

    def invoke(self):
        callback = self.options.get("command")
        if callback:
            return callback()
        return None

    # --- misc ---------------------------------------------------------
    def winfo_children(self):
        return list(self.children)

    def winfo_rootx(self):
        return 0

    def winfo_rooty(self):
        return 1084

    def winfo_x(self):
        return 1540

    def winfo_y(self):
        return 0

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def winfo_width(self):
        return 380

    def winfo_height(self):
        return 1080

    def winfo_ismapped(self):
        return bool(self._manager) and self._viewable

    def focus_set(self):
        self.focus_calls += 1
        return None

    def focus_force(self):
        self.focus_forced += 1
        return None

    def focus_get(self):
        return self

    def update_idletasks(self):
        return None

    def update(self):
        return None

    def title(self, text=None):
        if text is not None:
            self._title = text
        return self._title

    def geometry(self, spec=None):
        if spec is not None:
            self._geometry = spec
        return self._geometry

    def overrideredirect(self, flag=None):
        if flag is not None:
            self._over = bool(flag)
        return self._over

    def attributes(self, *args):
        if len(args) == 2:
            key, value = args
            if key == "-alpha":
                self._alpha = float(value)
                return self._alpha
            self._attrs[key] = value
            return value
        if len(args) == 1:
            key = args[0]
            if key == "-alpha":
                return self._alpha
            return self._attrs.get(key, 0)
        return 0

    def tk_popup(self, x, y, entry=""):
        self.popped = (x, y)

    def grab_set(self):
        return None

    def clipboard_clear(self, **kw):
        return None

    def clipboard_append(self, text, **kw):
        return None

    def see(self, index):
        return None

    def yview(self, *args):
        return None

    def tag_configure(self, *args, **kw):
        return None

    def tag_add(self, *args, **kw):
        return None

    def tag_remove(self, *args, **kw):
        return None

    def destroy(self):
        for child in list(self.children):
            child.destroy()
        self.children = []
        self.destroyed = True
        if self.master is not None and hasattr(self.master, "children"):
            try:
                self.master.children.remove(self)
            except ValueError:
                pass

    def mainloop(self):
        return None

    def quit(self):
        return None


class Frame(Widget):
    pass


class Label(Widget):
    @property
    def text(self):
        return self.options.get("text", "")


class Button(Widget):
    def __init__(self, master=None, **kw):
        kw.setdefault("state", "normal")  # 실제 tkinter.Button 의 기본 state
        super().__init__(master, **kw)

    def invoke(self):
        if self.options.get("state") == "disabled":
            return None
        callback = self.options.get("command")
        return callback() if callback else None


class Checkbutton(Widget):
    def invoke(self):
        var = self.options.get("variable")
        if var is not None:
            var.set(not var.get())
        callback = self.options.get("command")
        return callback() if callback else None


class Entry(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self._var = kw.get("textvariable")

    def get(self):
        return self._var.get() if self._var is not None else ""

    def insert(self, index, text):
        if self._var is not None:
            self._var.set(self._var.get() + text)

    def delete(self, first, last=None):
        if self._var is not None:
            self._var.set("")


class Text(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.buffer = ""
        self.windows = []
        self.tags_used = []

    def insert(self, index, text, tags=None):
        if index in ("end", "insert"):
            self.buffer += text
        else:
            self.buffer += text
        self.tags_used.append((text, tags))
        return None

    def delete(self, first, last=None):
        if first == "1.0" and last in ("end", None):
            self.buffer = ""

    def get(self, first, last=None):
        if first == "sel.first":
            raise TclError("no selection")
        return self.buffer

    def window_create(self, index, **kw):
        self.windows.append(kw.get("window"))
        return len(self.windows)


class Scrollbar(Widget):
    def set(self, *args):
        return None


class Canvas(Widget):
    """그림 위젯 대역 — 그린 항목(선·사각형)을 목록으로 보관만 한다."""

    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.items = []

    def _add(self, kind, coords, kw):
        self.items.append({"type": kind, "coords": tuple(coords), **kw})
        return len(self.items)

    def create_line(self, *coords, **kw):
        return self._add("line", coords, kw)

    def create_rectangle(self, *coords, **kw):
        return self._add("rectangle", coords, kw)

    def create_polygon(self, *coords, **kw):
        return self._add("polygon", coords, kw)

    def create_oval(self, *coords, **kw):
        return self._add("oval", coords, kw)

    def create_text(self, *coords, **kw):
        return self._add("text", coords, kw)

    def itemconfigure(self, item, **kw):
        for entry in self.items:
            if entry is item:
                entry.update(kw)

    def delete(self, *args):
        if not args or args[0] == "all":
            self.items = []
            return None
        tag = args[0]
        self.items = [item for item in self.items if item.get("tags") != tag]
        return None


class Menu(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.entries = []

    def add_command(self, label="", command=None, **kw):
        self.entries.append({"label": label, "command": command, **kw})

    def add_separator(self, **kw):
        self.entries.append({"label": "---", "command": None})

    def add_checkbutton(self, label="", command=None, **kw):
        self.entries.append({"label": label, "command": command, **kw})

    def add_cascade(self, label="", menu=None, **kw):
        self.entries.append({"label": label, "command": None, "menu": menu})

    def labels(self):
        return [entry["label"] for entry in self.entries]

    def index(self, index):
        if index == "end":
            return len(self.entries) - 1
        return index

    def delete(self, first, last=None):
        if first == 0 and last in ("end", None):
            self.entries = []

    def invoke_label(self, label):
        for entry in self.entries:
            if entry["label"] == label:
                if entry.get("command"):
                    return entry["command"]()
                return None
        raise KeyError(label)

    def tk_popup(self, x, y, entry=""):
        self.popped = (x, y)


class Toplevel(Widget):
    pass


class Tk(Widget):
    def __init__(self, *args, **kw):
        super().__init__(None, **kw)
        self.master = None


class Combobox(Widget):
    def __init__(self, master=None, textvariable=None, values=None, **kw):
        super().__init__(master, **kw)
        self._var = textvariable
        self._values = list(values or [])

    def configure(self, **kw):
        if "values" in kw:
            self._values = list(kw.pop("values"))
        return super().configure(**kw)

    config = configure

    def cget(self, key):
        if key == "values":
            return tuple(self._values)
        return super().cget(key)

    def get_values(self):
        return list(self._values)

    def set(self, value):
        if self._var is not None:
            self._var.set(value)

    def get(self):
        return self._var.get() if self._var is not None else ""

    def current(self, index=None):
        if index is None:
            try:
                return self._values.index(self.get())
            except ValueError:
                return -1
        if 0 <= index < len(self._values):
            self.set(self._values[index])


# --- module-level names the app uses -------------------------------------
LabelFrame = Frame
Listbox = Widget
messagebox = SimpleNamespace(showerror=lambda *a, **k: None,
                             showinfo=lambda *a, **k: None,
                             showwarning=lambda *a, **k: None,
                             askyesno=lambda *a, **k: True)
ttk = SimpleNamespace(Combobox=Combobox, Scrollbar=Scrollbar, Frame=Frame,
                     Label=Label, Button=Button, Style=lambda *a, **k: SimpleNamespace())
font = SimpleNamespace(families=lambda *a, **k: [],
                       Font=lambda *a, **k: SimpleNamespace(actual=lambda *a: {}))
filedialog = SimpleNamespace(next_path=None)


def askopenfilename(**kw):
    return filedialog.next_path
