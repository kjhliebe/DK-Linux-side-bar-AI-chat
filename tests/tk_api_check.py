# -*- coding: utf-8 -*-
"""실제 tkinter API 대조 검사 (화면·libtk 없이 동작).

ai_bar.py 가 위젯에 쓰는 속성/메서드가 **실제 tkinter 위젯에 있는지** 정적으로 검사한다.
1.2.0 의 `AttributeError: 'Button' object has no attribute 'packed'` 처럼
`tests/fake_tk.py` 에만 있는 이름을 앱 코드가 쓰면 실제 우분투 실행에서만 터졌다.
tkinter 모듈은 libtk 가 없으면 import 가 실패하지만, 순수 파이썬 소스 경로는
importlib.util.find_spec 으로 찾을 수 있어 AST 만으로 API 를 뽑아 쓸 수 있다.
"""

import ast
import importlib.util
from pathlib import Path

TK_MODULES = ("tkinter", "tkinter.ttk", "tkinter.font", "tkinter.filedialog",
              "tkinter.messagebox", "tkinter.simpledialog")

# 앱 코드에서 tk.<이름> 으로 부르는 위젯 클래스들
WIDGET_CTORS = {
    "Frame", "Label", "Button", "Text", "Entry", "Toplevel", "Tk", "Menu", "Canvas",
    "Listbox", "Checkbutton", "Scrollbar", "LabelFrame", "Menubutton", "PanedWindow",
    "Spinbox", "Radiobutton", "Message", "OptionMenu",
    # ttk
    "Combobox", "Notebook", "Treeview", "Progressbar", "Separator", "Style",
    # tkinter.font
    "Font", "families",
    # 변수
    "BooleanVar", "StringVar", "IntVar", "DoubleVar", "Variable",
}

# 위젯이 아닌 객체(변수 등)의 표준 메서드 — Variable 계열은 따로 본다
VAR_METHODS = {"get", "set", "trace_add", "trace_remove", "initialize"}


def _module_path(name: str):
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError, AttributeError):
        return None
    if spec is None or not spec.origin or not spec.origin.endswith(".py"):
        return None
    return Path(spec.origin)


def _class_api(path: Path) -> dict:
    """소스 파일에서 클래스별 (자기 + 상위 클래스) 속성 이름 집합을 만든다."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    own, bases = {}, {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        attrs, base_names = set(), []
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                attrs.add(item.name)
            elif isinstance(item, ast.Assign):
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        attrs.add(target.id)
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                attrs.add(item.target.id)
        for base in node.bases:
            if isinstance(base, ast.Name):
                base_names.append(base.id)
            elif isinstance(base, ast.Attribute):
                base_names.append(base.attr)
        own[node.name] = attrs
        bases[node.name] = base_names

    resolved = {}

    def resolve(name, seen=()):
        if name in resolved:
            return resolved[name]
        if name in seen:
            return set()
        api = set(own.get(name, set()))
        for base in bases.get(name, ()):
            api |= resolve(base, seen + (name,))
        # tkinter 클래스는 MRO 대신 알려진 위젯 믹스인을 모두 더한다
        for mixin in ("Widget", "Misc", "Pack", "Grid", "Place", "Wm", "XView", "YView"):
            if name not in ("Widget",):
                api |= own.get(mixin, set())
        resolved[name] = api
        return api

    return {name: resolve(name) for name in own}


def real_tkinter_api() -> dict:
    """{'tkinter': {클래스: 속성집합}, 'tkinter.ttk': {...}, ...} — 없으면 빈 dict."""
    api = {}
    for module in TK_MODULES:
        path = _module_path(module)
        if path is not None:
            api[module] = _class_api(path)
    return api


def _ctor_name(node) -> str:
    """`tk.Button(...)` / `ttk.Combobox(...)` 에서 'Button' / 'Combobox'."""
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute):
            return func.attr
        if isinstance(func, ast.Name):
            return func.id
    return ""


def widget_usage(source: str) -> list:
    """앱 소스에서 위젯 객체에 접근한 (객체이름, 속성, 줄번호) 목록.

    `self.edge_btn = btn` 처럼 지역 변수를 거쳐 대입한 경우도 따라간다.
    """
    tree = ast.parse(source)
    # 객체 이름 → 생성 클래스 (self.x, 지역 x 모두 같은 표에 둔다: 파일 안에서 이름이 겹치면
    # 마지막 대입을 따르지만, 이 앱은 이름을 재사용하지 않는다)
    kinds = {}
    for _ in range(3):  # 별칭 연쇄(self.a = b, self.c = self.a)를 몇 번 따라간다
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target, value = node.targets[0], node.value
            key = None
            if isinstance(target, ast.Attribute):
                key = target.attr
            elif isinstance(target, ast.Name):
                key = target.id
            if key is None:
                continue
            name = _ctor_name(value)
            if name in WIDGET_CTORS:
                kinds[key] = name
            elif isinstance(value, ast.Name) and value.id in kinds:
                kinds[key] = kinds[value.id]
            elif isinstance(value, ast.Attribute) and value.attr in kinds:
                kinds[key] = kinds[value.attr]
    usage = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        receiver = node.value
        key = None
        if isinstance(receiver, ast.Attribute):
            key = receiver.attr
        elif isinstance(receiver, ast.Name):
            key = receiver.id
        if key in kinds:
            usage.append((key, kinds[key], node.attr, node.lineno))
    return usage


def fake_only_attributes(source: str, api: dict) -> list:
    """실제 tkinter 위젯에 없는 속성/메서드 사용 목록 [(클래스, 속성, 줄)]."""
    if not api:
        return []
    known = set()
    for classes in api.values():
        for attrs in classes.values():
            known |= attrs
    problems = []
    for key, cls, attr, lineno in widget_usage(source):
        if cls in ("BooleanVar", "StringVar", "IntVar", "DoubleVar", "Variable"):
            if attr in VAR_METHODS or attr in known:
                continue
            problems.append((cls, attr, lineno))
            continue
        if attr in known:
            continue
        problems.append((cls, attr, lineno))
    return problems
