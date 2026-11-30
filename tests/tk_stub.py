"""tkinter 桩：让 GUI 构建流程能在无显示环境（CI / Linux 沙盒）里冒烟测试。

只实现 app.py 实际用到的 API 表面；未知属性会抛 AttributeError，
因此能捕获 widget 变量名拼错、方法调用顺序错等低级错误。
"""

from __future__ import annotations

import sys
import types


class Var:
    def __init__(self, value=None):
        self._v = value

    def set(self, v):
        self._v = v

    def get(self):
        return self._v

    def trace_add(self, *_a, **_kw):
        pass


class StringVar(Var):
    pass


class IntVar(Var):
    def __init__(self, value=0):
        super().__init__(value)


class BooleanVar(Var):
    def __init__(self, value=False):
        super().__init__(value)


class Widget:
    def __init__(self, *args, **kw):
        self.args = args
        self.kw = dict(kw)
        self._mapped = False

    # tkinter 通用 API
    def configure(self, **kw):
        self.kw.update(kw)
        return self.kw

    config = configure

    def cget(self, key):
        return self.kw.get(key)

    def __getitem__(self, key):
        return self.kw.get(key)

    def __setitem__(self, key, value):
        self.kw[key] = value

    def grid(self, **kw):
        self._mapped = True

    def pack(self, **kw):
        self._mapped = True

    def place(self, **kw):
        self._mapped = True

    def grid_forget(self):
        self._mapped = False

    def grid_remove(self):
        self._mapped = False

    def pack_forget(self):
        self._mapped = False

    def columnconfigure(self, *_a, **_kw):
        pass

    def rowconfigure(self, *_a, **_kw):
        pass

    def grid_propagate(self, *_a, **_kw):
        pass

    def pack_propagate(self, *_a, **_kw):
        pass

    def focus_set(self):
        pass

    def insert(self, *_a, **_kw):
        pass

    def delete(self, *_a, **_kw):
        pass

    def destroy(self):
        pass

    def winfo_exists(self):
        return True

    def bind(self, *_a, **_kw):
        pass

    def winfo_ismapped(self):
        return self._mapped

    def winfo_id(self):
        return 0

    def update_idletasks(self):
        pass

    def option_add(self, *_a, **_kw):
        pass

    def set(self, *_a, **_kw):
        pass

    def get(self):
        return (0.0, 1.0)

    def winfo_rootx(self):
        return 0

    def winfo_rooty(self):
        return 0

    def winfo_width(self):
        return 1020

    def winfo_height(self):
        return 760

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def winfo_reqheight(self):
        return 720

    def winfo_reqwidth(self):
        return 640

    def winfo_children(self):
        return list(getattr(self, "_children", []))

    def after(self, *_a, **_kw):
        return "t"

    def invoke(self):
        cmd = self.kw.get("command")
        if cmd:
            cmd()


class Toplevel(Widget):
    def __init__(self, master=None, *a, **kw):
        super().__init__(*a, **kw)
        self.master = master
        self._alive = True
        self._title = ""
        self._geometry = ""
        self._protocol = {}

    def title(self, t=""):
        self._title = t

    def geometry(self, g=""):
        self._geometry = g

    def minsize(self, *_a):
        pass

    def transient(self, *_a):
        pass

    def grab_set(self):
        pass

    def grab_release(self):
        pass

    def lift(self):
        pass

    def withdraw(self):
        pass

    def deiconify(self):
        pass

    def focus_force(self):
        pass

    def protocol(self, name, func=None):
        self._protocol[name] = func

    def destroy(self):
        if not self._alive:
            return
        self._alive = False
        cb = self._protocol.pop("WM_DELETE_WINDOW", None)
        if cb:
            cb()

    def winfo_exists(self):
        return self._alive


class PhotoImage:
    """桩：自绘复选框位图用。"""

    def __init__(self, *a, **kw):
        pass

    def put(self, *a, **kw):
        pass


class Entry(Widget):
    """tk.Entry / ttk.Entry 桩：记录文本，get() 返回实际内容。"""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._text = ""
        self._var = kw.get("textvariable")

    def insert(self, _index, text):
        self._text = text
        if self._var is not None:
            self._var.set(text)

    def delete(self, *_a):
        self._text = ""
        if self._var is not None:
            self._var.set("")

    def get(self):
        if self._var is not None:
            return self._var.get()
        return self._text


class Checkbutton(Widget):
    """tk.Checkbutton 桩。"""

    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self.kw = kw

    def select(self):
        pass

    def deselect(self):
        pass

    def toggle(self):
        pass


class Canvas(Widget):
    """够用的 Canvas 桩：画布类自绘控件（RoundButton / RoundPanel）也能构建。"""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._items = {}
        self._item_opts = {}
        self._seq = 0

    def _new_id(self):
        self._seq += 1
        return self._seq

    def create_window(self, x, y=None, window=None, anchor="nw"):
        iid = self._new_id()
        self._items[iid] = window
        return iid

    def create_rectangle(self, *a, **kw):
        iid = self._new_id()
        self._items[iid] = ("rect", a, kw)
        return iid

    def create_image(self, *a, **kw):
        iid = self._new_id()
        self._items[iid] = ("image", a, kw)
        return iid

    def create_text(self, *a, **kw):
        iid = self._new_id()
        self._items[iid] = ("text", a, kw)
        return iid

    def coords(self, iid, *a):
        item = self._items.get(iid)
        if isinstance(item, tuple) and len(item) == 3:
            self._items[iid] = (item[0], a, item[2])
        return ()

    def delete(self, *_a):
        pass

    def itemconfigure(self, iid, **kw):
        # 记录而不是丢弃：圆角卡片的"是否锁死内嵌 body 高度"是布局契约，
        # 桩里没有真实几何，只能靠断言这里下发的参数来防回归。
        self._item_opts.setdefault(iid, {}).update(kw)
        return None

    def bbox(self, *_a):
        return (0, 0, 640, 720)

    def yview(self, *_a):
        return None

    def yview_scroll(self, *_a):
        return None

    def yview_moveto(self, *_a):
        return None

    def canvasy(self, *_a):
        return 0


class Tk(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._after = []
        self._idle = []

    def title(self, *_a):
        pass

    def geometry(self, *_a):
        pass

    def minsize(self, *_a):
        pass

    def columnconfigure(self, *_a, **_kw):
        pass

    def rowconfigure(self, *_a, **_kw):
        pass

    def protocol(self, *_a, **_kw):
        pass

    def option_add(self, *_a, **_kw):
        pass

    def set(self, *_a, **_kw):
        pass

    def get(self):
        return (0.0, 1.0)

    def winfo_rootx(self):
        return 0

    def winfo_rooty(self):
        return 0

    def winfo_width(self):
        return 1020

    def winfo_height(self):
        return 760

    def winfo_screenwidth(self):
        return 1920

    def winfo_screenheight(self):
        return 1080

    def winfo_reqheight(self):
        return 720

    def winfo_reqwidth(self):
        return 640

    def winfo_children(self):
        return list(getattr(self, "_children", []))

    def after(self, _ms, cb=None, *_a):
        self._after.append(cb)  # 不真正循环，避免无限递归
        return "t"

    def after_idle(self, cb=None, *_a):
        self._idle.append(cb)  # 由 _run_idle 手动触发，模拟"空闲时执行"
        return "i"

    def _run_idle(self):
        """把排队的空闲回调跑一遍（真实 Tk 由事件循环触发）。"""
        while self._idle:
            cb = self._idle.pop(0)
            if cb is not None:
                cb()

    def mainloop(self, *_a):
        pass

    def update_idletasks(self):
        pass

    def clipboard_clear(self):
        pass

    def clipboard_append(self, *_a):
        pass

    def destroy(self):
        pass


class Text(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.see_calls = 0

    def insert(self, *_a, **_kw):
        pass

    def see(self, *_a):
        self.see_calls += 1

    def get(self, *_a):
        return ""

    def delete(self, *_a):
        pass

    def yview(self, *_a):
        return None

    def yview_moveto(self, *_a):
        pass

    def xview(self, *_a):
        return None


class ScrolledText(Text):
    pass


class Scrollbar(Widget):
    """ttk.Scrollbar 桩：只需支持 set/grid/configure。"""

    def set(self, *_a):
        pass


class Style:
    def __init__(self, root=None):
        self.root = root

    def theme_names(self):
        return ("clam", "default")

    def theme_use(self, name):
        pass

    def configure(self, *_a, **_kw):
        pass

    def map(self, *_a, **_kw):
        pass


def _dialog(*_a, **_kw):
    return None


class _NoWindow:
    pass


def install() -> None:
    """把桩装进 sys.modules，必须在 import app 之前调用。"""
    tk = types.ModuleType("tkinter")
    tk.Tk = Tk
    tk.Toplevel = Toplevel
    tk.Canvas = Canvas
    tk.Checkbutton = Checkbutton
    tk.PhotoImage = PhotoImage
    tk.Frame = Widget
    tk.Label = Widget
    tk.Message = Widget
    tk.Button = Widget
    tk.Entry = Entry
    tk.Text = Text
    tk.StringVar = StringVar
    tk.IntVar = IntVar
    tk.BooleanVar = BooleanVar
    tk.TclError = RuntimeError
    tk.Misc = Widget
    tk.constants = types.SimpleNamespace()

    ttk = types.ModuleType("tkinter.ttk")
    for name in ("Frame", "Label", "Button", "Entry", "Combobox", "Checkbutton",
                 "Radiobutton", "LabelFrame", "Progressbar", "Separator", "Notebook",
                 "Treeview"):
        setattr(ttk, name, Widget)
    ttk.Scrollbar = Scrollbar
    ttk.Entry = Entry
    ttk.Style = Style

    scrolled = types.ModuleType("tkinter.scrolledtext")
    scrolled.ScrolledText = ScrolledText

    for mod_name, answers in (
        ("tkinter.filedialog", {"askdirectory": None, "askopenfilename": None,
                                "askopenfilenames": (), "asksaveasfilename": None}),
        ("tkinter.messagebox", {"askyesno": True, "askokcancel": True, "showerror": None,
                                "showinfo": None, "showwarning": None}),
        ("tkinter.simpledialog", {"askstring": None}),
    ):
        m = types.ModuleType(mod_name)
        for fn, val in answers.items():
            setattr(m, fn, (lambda v=val, *_a, **_kw: v))
        sys.modules[mod_name] = m

    sys.modules["tkinter"] = tk
    sys.modules["tkinter.ttk"] = ttk
    sys.modules["tkinter.scrolledtext"] = scrolled
    tk.ttk = ttk
