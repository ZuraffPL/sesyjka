"""ctk_table.py – Reużywalny widget tabeli danych dla aplikacji Sesyjka.

Zastępuje tksheet.Sheet w modułach wydawcy, gracze, sesje_rpg, systemy_rpg.
Wspiera:
  • Przycisk szybkiej edycji ✎ po kolumnie ID
  • Kolorowanie wierszy (bg i fg) przez row_color_fn
  • Kolumny-linki (niebieski tekst)
  • Centrowanie wybranych kolumn
  • Callback sortowania po kliknięciu nagłówka
  • Callback kliknięcia w komórkę
  • Callback prawego przycisku myszy
  • Zaznaczanie wierszy lewym kliknięciem (get_selected())
  • Tryb ciemny
"""

from __future__ import annotations

import tkinter as tk
import tkinter.ttk as _ttk
import customtkinter as ctk  # type: ignore
import logging as _logging
import time as _time
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Set, Tuple

_log = _logging.getLogger(__name__)


# Podłącz do istniejącego handlera sesyjka_debug.log gdy tylko jest dostępny
def _attach_file_handler() -> None:
    try:
        from database_manager import get_app_data_dir  # type: ignore

        if not _log.handlers:
            _log.setLevel(_logging.DEBUG)
            fh = _logging.FileHandler(
                str(get_app_data_dir() / "sesyjka_debug.log"), encoding="utf-8"
            )
            fh.setFormatter(
                _logging.Formatter(
                    "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S",
                )
            )
            _log.addHandler(fh)
    except Exception:
        _log.debug(
            "ctk_table: nie można podłączyć handlera pliku (database_manager nied.)", exc_info=True
        )


_attach_file_handler()

_PILImage: Any = None
_PILImageTk: Any = None
try:
    from PIL import Image as _PILImage  # type: ignore
    from PIL import ImageTk as _PILImageTk  # type: ignore

    _pil_ok = True
except ImportError:  # pragma: no cover
    _pil_ok = False

import sys as _sys
from collections import OrderedDict
from font_scaling import scale_font_size

# ── ikona przycisku edycji (dwa warianty: jasny/ciemny) ──────────────────────────
_edit_photo_light: Optional[Any] = None
_edit_photo_dark: Optional[Any] = None


def _get_icon_path() -> Optional[Path]:
    """
    Szuka pliku edit.png w kolejności:
    1. AppData/Local/Sesyjka/Icons/  (skopiowane przez ensure_app_icons na starcie)
    2. sys._MEIPASS/Icons/           (PyInstaller one-file, jeszcze przed skopiowaniem)
    3. folder obok pliku             (tryb deweloperski)
    """
    try:
        from database_manager import get_app_data_dir

        p = get_app_data_dir() / 'Icons' / 'edit.png'
        if p.exists():
            return p
    except Exception:
        _log.debug("ctk_table: get_app_data_dir niedostępne przy szukaniu ikony", exc_info=True)
    if hasattr(_sys, '_MEIPASS'):
        p2 = Path(getattr(_sys, '_MEIPASS')) / 'Icons' / 'edit.png'
        if p2.exists():
            return p2
    p3 = Path(__file__).parent / 'Icons' / 'edit.png'
    if p3.exists():
        return p3
    return None


def _get_edit_photo(dark: bool = False) -> Optional[Any]:
    """Zwraca ImageTk.PhotoImage z Icons/edit.png, pokolorowaną pod tryb."""
    global _edit_photo_light, _edit_photo_dark
    cached = _edit_photo_dark if dark else _edit_photo_light
    if cached is not None:
        return cached
    if not _pil_ok:
        return None
    icon_path = _get_icon_path()
    if icon_path is None:
        return None
    try:
        img = (
            _PILImage.open(icon_path)
            .convert("RGBA")
            .resize(  # type: ignore
                (16, 16), _PILImage.Resampling.LANCZOS  # type: ignore
            )
        )
        tint = (0x7B, 0xAA, 0xFF) if dark else (0x15, 0x58, 0xD6)
        r, g, b = tint
        pixels = img.load()  # type: ignore
        for y in range(img.height):  # type: ignore
            for x in range(img.width):  # type: ignore
                _, _, _, a = pixels[x, y]  # type: ignore
                if a > 10:
                    pixels[x, y] = (r, g, b, a)  # type: ignore
        photo = _PILImageTk.PhotoImage(img)  # type: ignore
        if dark:
            _edit_photo_dark = photo
        else:
            _edit_photo_light = photo
        return photo
    except Exception:  # pragma: no cover
        return None


# ─── palety kolorów ────────────────────────────────────────────────────────
class ColumnColors(NamedTuple):
    """Kolory nagłówka, tekstu i dwóch naprzemiennych teł niepustych wartości."""

    header: str
    foreground: str
    background: str
    alternate: str


_L: dict[str, str] = {
    "bg": "#ffffff",
    "alt": "#f5f5f5",
    "hover": "#e8f0fe",
    "sel": "#c2d9ff",
    "hdr_bg": "#e2e5ea",
    "hdr_fg": "#111111",
    "hdr_hover": "#d0d4db",
    "row_fg": "#1a1a1a",
    "edit_bg": "#e8f0fe",
    "edit_hover": "#b8d0f8",
    "edit_fg": "#1558d6",
    "link_fg": "#1a0dab",
}
_D: dict[str, str] = {
    "bg": "#1e1f22",
    "alt": "#252628",
    "hover": "#2a3a52",
    "sel": "#1e3a6e",
    "hdr_bg": "#2b2d32",
    "hdr_fg": "#d8d8d8",
    "hdr_hover": "#3a3c42",
    "row_fg": "#d8d8d8",
    "edit_bg": "#2a3a52",
    "edit_hover": "#1a3a5e",
    "edit_fg": "#7baaff",
    "link_fg": "#7baaff",
}

_EDIT_W = 36  # szerokość kolumny przycisku edycji (px)
_ROW_NUM_W = 36  # szerokość kolumny numeru wiersza Lp. (px)
_ROW_H = 28  # wysokość wiersza danych (px)
_HDR_H = 30  # wysokość nagłówka (px)
_VIRT_BUFFER = 8  # liczba dodatkowych wierszy renderowanych poza viewportem
_POOL_MAX = 300  # maks. liczba nieaktywnych ramek trzymanych w puli (LRU)


# ─── tooltip ───────────────────────────────────────────────────────────────
class _Tooltip:
    """Prosta dymkowa podpowiedź wyświetlana po najechaniu kursorem."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self._w = widget
        self._text = text
        self._win: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _: Any = None) -> None:
        if self._win:
            return
        x = self._w.winfo_rootx() + 4
        y = self._w.winfo_rooty() - 28
        self._win = tk.Toplevel(self._w)
        self._win.wm_overrideredirect(True)
        label = tk.Label(
            self._win,
            text=self._text,
            bg="#ffffc0",
            fg="#222",
            font=("Segoe UI", scale_font_size(9)),
            relief="solid",
            bd=1,
            padx=6,
            pady=2,
        )
        if isinstance(self._w, tk.Label):
            owner = self._w.winfo_toplevel()
            label.configure(wraplength=min(520, owner.winfo_width() - 24), justify=tk.LEFT)
            right = owner.winfo_rootx() + owner.winfo_width()
            x = min(x, right - label.winfo_reqwidth() - 4)
            y = self._w.winfo_rooty() - label.winfo_reqheight() - 4
        self._win.wm_geometry(f"+{x}+{y}")
        label.pack()

    def _hide(self, _: Any = None) -> None:
        if self._win:
            self._win.destroy()
            self._win = None


# ─── główna klasa tabeli ───────────────────────────────────────────────────
class CTkDataTable(tk.Frame):
    """Scrollowalna tabela danych z przyciskiem szybkiej edycji ✎ po kolumnie ID.

    Parametry
    ---------
    parent
        Kontener nadrzędny.
    headers : list[str]
        Nagłówki kolumn danych.
    col_widths : list[int]
        Szerokości kolumn danych w pikselach.
    data : list[list[Any]]
        Wiersze danych do wyświetlenia.
    edit_callback : Callable[[int, list], None] | None
        Wywoływana po kliknięciu ✎: (row_idx, row_data). None oznacza tylko odczyt.
    id_col : int
        Indeks kolumny ID – ✎ pojawia się zaraz po niej. Domyślnie 0.
    row_color_fn : Callable[[int, list], tuple | str | None] | None
        Opcjonalna funkcja zwracająca:
          - (bg_str, fg_str)  – kolor tła i tekstu,
          - bg_str            – tylko kolor tła,
          - None              – brak nadpisania.
    link_cols : list[int]
        Kolumny renderowane jako linki (niebieski tekst).
    center_cols : list[int]
        Kolumny z centrowaniem tekstu.
    tooltip_cols : list[int]
        Kolumny z podpowiedzią, gdy tekst nie mieści się w komórce.
    dark_mode : bool
        Czy używać palety ciemnej.
    sort_callback : Callable[[int], None] | None
        Wywoływana (col_idx) po kliknięciu nagłówka kolumny.
    cell_click_callback : Callable[[int, int, list], None] | None
        Wywoływana (row_idx, col_idx, row_data) przy lewym kliku na komórkę.
    right_click_callback : Callable[[int, list, event], None] | None
        Wywoływana (row_idx, row_data, event) przy prawym kliku.
    show_row_numbers : bool
        Jeśli True, wyświetla kolumnę "Lp." przed pierwszą kolumną danych.
    scrollable : bool
        False dopasowuje wysokość do wierszy strony raportu i wyłącza przewijanie.
    column_colors : dict[int, ColumnColors] | None
        Palety dla wybranych kolumn. Puste komórki i zera zachowują neutralne tło.
    col_order : list[int] | None
        Opcjonalna permutacja kolumn do wyświetlenia. Jeśli podana, kolumny są
        renderowane w kolejności col_order[0], col_order[1], … (wartości to
        oryginalne indeksy w ``headers``/``data``). Jeśli None, kolejność
        odpowiada kolejności w ``headers``. Callbacki zawsze otrzymują dane
        w oryginalnej kolejności.
    """

    # ── konstruktor ────────────────────────────────────────────────────────
    def __init__(
        self,
        parent: Any,
        *,
        headers: List[str],
        col_widths: List[int],
        data: List[List[Any]],
        edit_callback: Optional[Callable[[int, List[Any]], None]],
        id_col: int = 0,
        row_color_fn: Optional[Callable[[int, List[Any]], Any]] = None,
        link_cols: Optional[List[int]] = None,
        center_cols: Optional[List[int]] = None,
        tooltip_cols: Optional[List[int]] = None,
        dark_mode: bool = False,
        sort_callback: Optional[Callable[[int], None]] = None,
        cell_click_callback: Optional[Callable[[int, int, List[Any]], None]] = None,
        right_click_callback: Optional[Callable[[int, List[Any], Any], None]] = None,
        show_row_numbers: bool = False,
        hidden_cols: Optional[List[int]] = None,
        resize_callback: Optional[Callable[[List[int]], None]] = None,
        col_order: Optional[List[int]] = None,
        show_edit_button: bool = True,
        scrollable: bool = True,
        column_colors: Optional[Dict[int, ColumnColors]] = None,
        **kw: Any,
    ) -> None:
        t = _D if dark_mode else _L
        super().__init__(parent, bg=t["bg"], **kw)

        self.headers = headers
        self.col_widths = list(col_widths)
        self._data: List[List[Any]] = list(data)
        self._edit_cb = edit_callback
        self._id_col = id_col
        self._color_fn = row_color_fn
        self._link_cols = set(link_cols or [])
        self._center_cols = set(center_cols or [])
        self._tooltip_cols = set(tooltip_cols or [])
        self._sort_cb = sort_callback
        self._cell_cb = cell_click_callback
        self._rc_cb = right_click_callback
        self._show_row_num = show_row_numbers
        self._scrollable = scrollable
        self._column_colors = column_colors or {}
        self._show_edit_btn = show_edit_button and edit_callback is not None
        self._hidden_cols: Set[int] = set(hidden_cols or [])
        self._col_order: List[int] = list(col_order) if col_order is not None else list(range(len(headers)))
        self._theme = t
        # ── Wirtualizacja wierszy ────────────────────────────────────────
        # Renderowane są WYŁĄCZNIE wiersze widoczne w viewport (+ bufor) –
        # niezależnie od całkowitej liczby rekordów w tabeli. Bez tego 500+
        # rekordów (a z hierarchią suplementów nawet 1000+) tworzy tysiące
        # żywych widgetów Tk jednocześnie, co powoduje wielosekundowe
        # zamrożenia UI i wizualne artefakty (patrz /memories/repo/ctk_table_perf_bug.md).
        self._active_frames: Dict[int, tk.Frame] = {}  # indeks wiersza → aktualnie wyrenderowana ramka
        self._active_items: Dict[int, int] = {}  # indeks wiersza → id itemu na data_canvas
        self._row_pool: "OrderedDict[Any, tk.Frame]" = OrderedDict()  # ID → nieaktywna ramka (LRU)
        self._selected_idx: Optional[int] = None
        self._selected_data: Optional[List[Any]] = None

        # ── Stan przeciągania zmiany szerokości kolumn ──────────────────
        self._resize_cb = resize_callback
        self._drag_col: Optional[int] = None
        self._drag_start_x_root: int = 0
        self._drag_start_w: int = 0
        # Referencje do widgetów nagłówka (ustawiane przez _build_header)
        self._header_frame: Optional[tk.Frame] = None
        self._col_hdr_labels: Dict[int, Optional[tk.Label]] = {}
        self._col_resize_handles: Dict[int, Optional[tk.Label]] = {}
        self._header_edit_label: Optional[tk.Label] = None
        self._header_lp_label: Optional[tk.Label] = None
        self._header_filler: Optional[tk.Label] = None

        # Canvas-based scroll (poziomy + pionowy)
        self._hdr_canvas: Optional[tk.Canvas] = None
        self._data_canvas: Optional[tk.Canvas] = None
        self._scroll_companions: List[tk.Canvas] = []  # canvasy scrollowane razem z tabelą

        self._build_header()
        self._build_data_area()
        self._reflow()

    # ── nagłówek ───────────────────────────────────────────────────────────
    def _build_header(self) -> None:
        t = self._theme
        hdr_canvas = tk.Canvas(self, bg=t["hdr_bg"], height=_HDR_H, highlightthickness=0)
        hdr_canvas.pack(fill=tk.X, side=tk.TOP)
        self._hdr_canvas = hdr_canvas
        hdr_canvas.bind("<Configure>", lambda _e: self._update_header_layout())
        hf = tk.Frame(hdr_canvas, bg=t["hdr_bg"])
        hdr_canvas.create_window((0, 0), window=hf, anchor="nw", height=_HDR_H, tags="hdr_win")
        hf.pack_propagate(False)
        self._header_frame = hf
        self._col_hdr_labels = {}
        self._col_resize_handles = {}
        self._header_edit_label = None
        self._header_lp_label = None
        self._header_filler = None

        x = 0
        if self._show_row_num:
            lp_lbl = tk.Label(
                hf,
                text="Lp.",
                bg=t["hdr_bg"],
                fg=t["hdr_fg"],
                font=("Segoe UI", scale_font_size(10), "bold"),
                anchor="center",
                relief="flat",
            )
            lp_lbl.place(x=x, y=0, width=_ROW_NUM_W, height=_HDR_H)
            self._header_lp_label = lp_lbl
            x += _ROW_NUM_W

        for i in self._col_order:
            h = self.headers[i]
            w = self.col_widths[i]
            if i in self._hidden_cols:
                self._col_hdr_labels[i] = None
                self._col_resize_handles[i] = None
                if i == self._id_col and self._show_edit_btn:
                    edit_lbl = tk.Label(hf, text="", bg=t["hdr_bg"])
                    edit_lbl.place(x=x, y=0, width=_EDIT_W, height=_HDR_H)
                    self._header_edit_label = edit_lbl
                    x += _EDIT_W
                continue
            palette = self._column_colors.get(i)
            header_bg = palette.header if palette else t["hdr_bg"]
            centered = (palette is not None or not self._scrollable) and i in self._center_cols
            lbl = tk.Label(
                hf,
                text=h,
                bg=header_bg,
                fg="white" if palette else t["hdr_fg"],
                font=("Segoe UI", scale_font_size(10), "bold"),
                anchor="center" if centered else "w",
                padx=4,
                relief="flat",
            )
            lbl.place(x=x, y=0, width=w, height=_HDR_H)
            self._col_hdr_labels[i] = lbl

            if self._sort_cb is not None:
                ci = i  # oryginalny indeks kolumny przekazywany do callbacku
                lbl.bind("<Button-1>", lambda _e, c=ci: self._sort_cb(c))  # type: ignore
                lbl.bind("<Enter>", lambda _e, lb=lbl: lb.configure(bg=t["hdr_hover"]))
                lbl.bind("<Leave>", lambda _e, lb=lbl, bg=header_bg: lb.configure(bg=bg))
                lbl.config(cursor="hand2")

            x += w

            if not self._scrollable:
                continue

            # Uchwyt do zmiany szerokości kolumny (przezroczysty, zmienia kursor)
            ci2 = i
            handle = tk.Label(hf, text="", bg=header_bg, cursor="sb_h_double_arrow")
            handle.place(x=x - 3, y=0, width=6, height=_HDR_H)
            handle.lift()
            handle.bind("<ButtonPress-1>", lambda _e, c=ci2: self._on_resize_press(_e, c))
            handle.bind("<B1-Motion>", self._on_resize_motion)
            handle.bind("<ButtonRelease-1>", self._on_resize_release)
            self._col_resize_handles[i] = handle

            if i == self._id_col and self._show_edit_btn:
                # Wąska pusta kolumna ✎ w nagłówku
                edit_lbl = tk.Label(hf, text="", bg=t["hdr_bg"])
                edit_lbl.place(x=x, y=0, width=_EDIT_W, height=_HDR_H)
                self._header_edit_label = edit_lbl
                x += _EDIT_W

        # Wypełnienie prawej części nagłówka za ostatnią kolumną
        filler = tk.Label(hf, text="", bg=t["hdr_bg"])
        filler.place(x=x, y=0, relwidth=1, width=-x, height=_HDR_H)
        self._header_filler = filler

    # ── layout nagłówka in-place ───────────────────────────────────────────
    def _update_header_layout(self) -> None:
        """Aktualizuje pozycje etykiet i uchwytów nagłówka bez niszczenia widgetów."""
        x = 0
        if self._show_row_num and self._header_lp_label is not None:
            self._header_lp_label.place_configure(x=x)
            x += _ROW_NUM_W
        for i in self._col_order:
            w = self.col_widths[i]
            if i in self._hidden_cols:
                if i == self._id_col and self._show_edit_btn and self._header_edit_label is not None:
                    self._header_edit_label.place_configure(x=x)
                    x += _EDIT_W
                continue
            lbl = self._col_hdr_labels.get(i)
            if lbl is not None:
                lbl.place_configure(x=x, width=w)
            x += w
            handle = self._col_resize_handles.get(i)
            if handle is not None:
                handle.place_configure(x=x - 3)
            if i == self._id_col and self._show_edit_btn and self._header_edit_label is not None:
                self._header_edit_label.place_configure(x=x)
                x += _EDIT_W
        if self._header_filler is not None:
            self._header_filler.place_configure(x=x, width=-x)
        # Sync header canvas scrollregion with content width
        if self._hdr_canvas is not None:
            total_w = self._get_content_width()
            cw = self._hdr_canvas.winfo_width() or 1
            self._hdr_canvas.configure(scrollregion=(0, 0, max(total_w, cw), _HDR_H))
            self._hdr_canvas.itemconfigure("hdr_win", width=max(total_w, cw))

    # ── canvas z poziomym i pionowym scrollem ─────────────────────────────
    def _build_data_area(self) -> None:
        """Tworzy obszar danych z opcjonalnymi paskami przewijania."""
        t = self._theme
        container = tk.Frame(self, bg=t["bg"])
        container.pack(fill=tk.BOTH, expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)

        self._data_canvas = tk.Canvas(container, bg=t["bg"], highlightthickness=0)
        self._data_canvas.grid(row=0, column=0, sticky="nsew")
        self._data_canvas.bind("<Configure>", self._on_canvas_configure)
        if not self._scrollable:
            self._data_canvas.configure(width=self._get_content_width())
            return

        yscroll = _ttk.Scrollbar(container, orient="vertical", command=self._yview)
        yscroll.grid(row=0, column=1, sticky="ns")

        xscroll = _ttk.Scrollbar(container, orient="horizontal", command=self._xview_both)
        xscroll.grid(row=1, column=0, sticky="ew")

        self._data_canvas.configure(
            yscrollcommand=yscroll.set,
            xscrollcommand=xscroll.set,
        )

        # Kółko myszy: bind_all aktywny gdy mysz w obszarze danych
        self.bind("<Enter>", lambda _e: self._data_canvas.bind_all(  # type: ignore[union-attr]
            "<MouseWheel>", self._on_mousewheel
        ))
        self.bind("<Leave>", lambda _e: self._data_canvas.unbind_all(  # type: ignore[union-attr]
            "<MouseWheel>"
        ))

    def _yview(self, *args: Any) -> None:
        """Wrapper wokół yview canvasu danych – po przewinięciu przelicza widoczne wiersze."""
        if self._data_canvas is not None:
            self._data_canvas.yview(*args)
        self._reflow()

    def _xview_both(self, *args: Any) -> None:
        """Przewija oba kanwasy (nagłówek i dane) synchronicznie w poziomie."""
        if self._data_canvas is not None:
            self._data_canvas.xview(*args)
        if self._hdr_canvas is not None:
            self._hdr_canvas.xview(*args)
        for companion in self._scroll_companions:
            try:
                companion.xview(*args)
            except Exception:
                pass

    def _update_scrollregion(self) -> None:
        """Ustawia scrollregion na podstawie CAŁKOWITEJ liczby wierszy danych
        (nie zależy od tego, ile ramek jest aktualnie wyrenderowanych)."""
        if self._data_canvas is None:
            return
        total_w = self._get_content_width()
        cw = self._data_canvas.winfo_width() or 1
        total_h = max(len(self._data) * _ROW_H, 1)
        if not self._scrollable:
            self._data_canvas.configure(height=total_h)
        self._data_canvas.configure(scrollregion=(0, 0, max(total_w, cw), total_h))

    def _on_canvas_configure(self, event: Any) -> None:
        """Po zmianie rozmiaru canvasu: aktualizuje scrollregion i przelicza
        widoczny zakres wierszy (wirtualizacja)."""
        self._update_scrollregion()
        self._reflow()

    def _get_content_width(self) -> int:
        """Zwraca sumę szerokości wszystkich widocznych kolumn (px)."""
        x = _ROW_NUM_W if self._show_row_num else 0
        for i in self._col_order:
            if i in self._hidden_cols:
                if i == self._id_col and self._show_edit_btn:
                    x += _EDIT_W
                continue
            x += self.col_widths[i]
            if i == self._id_col and self._show_edit_btn:
                x += _EDIT_W
        return x

    def _on_mousewheel(self, event: Any) -> None:
        """Przewija kanwas danych kółkiem myszy (Windows: event.delta)."""
        if self._data_canvas is not None:
            self._data_canvas.yview_scroll(-int(event.delta / 120), "units")
            self._reflow()

    # ── zmiana szerokości kolumn (przeciąganie) ────────────────────────────
    def _on_resize_press(self, event: Any, col_idx: int) -> None:
        """Rozpoczyna przeciąganie uchwytu zmiany szerokości kolumny."""
        self._drag_col = col_idx
        self._drag_start_x_root = event.x_root
        self._drag_start_w = self.col_widths[col_idx]

    def _on_resize_motion(self, event: Any) -> None:
        """Obsługuje ruch myszy podczas przeciągania – aktualizuje nagłówek i wiersze live."""
        if self._drag_col is None:
            return
        delta = event.x_root - self._drag_start_x_root
        new_w = max(30, self._drag_start_w + delta)
        self.col_widths[self._drag_col] = new_w
        self._update_header_layout()
        self._update_rows_layout()

    def _on_resize_release(self, event: Any) -> None:
        """Kończy przeciąganie – przebudowuje wiersze i wywołuje callback."""
        if self._drag_col is None:
            return
        self._drag_col = None
        self._force_rebuild_rows()
        self._update_scrollregion()
        if self._resize_cb is not None:
            self._resize_cb(list(self.col_widths))

    def _update_rows_layout(self) -> None:
        """Aktualizuje pozycje widgetów w każdym wierszu na podstawie col_widths.

        Wykonuje tylko place_configure() – bez niszczenia widgetów.
        Wywoływane na każde zdarzenie ruchu myszy podczas zmiany szerokości.
        Dotyczy tylko aktualnie WIDOCZNYCH ramek (wirtualizacja) – to wystarczy,
        bo tylko one są renderowane na ekranie w danym momencie.
        """
        for rf in self._active_frames.values():
            x = 0
            if self._show_row_num:
                x += _ROW_NUM_W
            col_map: Optional[Dict[int, tk.Label]] = getattr(rf, '_col_label_map', None)
            edit_btn: Optional[tk.Button] = getattr(rf, '_edit_btn_ref', None)
            filler: Optional[tk.Label] = getattr(rf, '_filler_ref', None)
            if col_map is None:
                continue
            for i in self._col_order:
                w = self.col_widths[i]
                if i in self._hidden_cols:
                    if i == self._id_col:
                        if edit_btn is not None:
                            edit_btn.place_configure(x=x + 2)
                        x += _EDIT_W
                    continue
                lbl = col_map.get(i)
                if lbl is not None:
                    lbl.place_configure(x=x, width=w)
                x += w
                if i == self._id_col:
                    if edit_btn is not None:
                        edit_btn.place_configure(x=x + 2)
                    x += _EDIT_W
            if filler is not None:
                filler.place_configure(x=x, width=-x)

    def _force_rebuild_rows(self) -> None:
        """Wymusza pełną przebudowę widocznych wierszy (po zmianie szerokości kolumn)."""
        for idx in list(self._active_frames.keys()):
            self._deactivate_row(idx, destroy=True)
        for rf in self._row_pool.values():
            rf.destroy()
        self._row_pool.clear()
        self._reflow()

    # ── wiersze ────────────────────────────────────────────────────────────
    def _pool_key(self, row: Optional[List[Any]]) -> Optional[Any]:
        """Klucz puli ramek: wartość z kolumny id_col lub None."""
        if row is None:
            return None
        if self._id_col < len(row) and row[self._id_col] is not None:
            return row[self._id_col]
        return None

    def _fire_edit_cb(self, ri: int, rd: List[Any]) -> None:
        """Wywołuje callback edycji tylko poza trybem gościa."""
        if self._edit_cb is None:
            return
        try:
            from database_manager import is_guest_mode
            if is_guest_mode():
                import tkinter.messagebox as _mb
                _mb.showwarning(
                    "Tryb gościa",
                    "W trybie gościa edycja danych jest wyłączona.\n"
                    "Wróć do własnych danych, aby dokonać zmian.",
                    parent=self,
                )
                return
        except Exception:
            pass
        self._edit_cb(ri, rd)

    def _deactivate_row(self, idx: int, *, destroy: bool = False) -> None:
        """Usuwa wiersz idx z widoku (item na data_canvas).

        Ramkę albo niszczy (destroy=True, np. przy zmianie szerokości kolumn),
        albo odkłada do puli LRU do ponownego użycia (domyślnie – standardowe
        wyjście wiersza poza viewport przy scrollu).
        """
        item_id = self._active_items.pop(idx, None)
        if item_id is not None and self._data_canvas is not None:
            self._data_canvas.delete(item_id)
        rf = self._active_frames.pop(idx, None)
        if rf is None:
            return
        if destroy:
            rf.destroy()
            return
        key = self._pool_key(getattr(rf, '_cached_row', None))
        if key is None:
            rf.destroy()
            return
        self._row_pool[key] = rf
        self._row_pool.move_to_end(key)
        self._evict_pool_if_needed()

    def _evict_pool_if_needed(self) -> None:
        """Ogranicza rozmiar puli ramek (LRU) – zapobiega nieograniczonemu
        wzrostowi liczby żywych widgetów przy przewijaniu bardzo długich tabel."""
        while len(self._row_pool) > _POOL_MAX:
            _old_key, old_frame = self._row_pool.popitem(last=False)
            old_frame.destroy()

    def _get_or_create_frame(self, i: int, row: List[Any]) -> tk.Frame:
        """Zwraca ramkę dla wiersza i – z puli (reużyta) lub nowo utworzoną."""
        key = self._pool_key(row)
        rf: Optional[tk.Frame] = self._row_pool.pop(key, None) if key is not None else None
        is_sel = i == self._selected_idx

        if rf is not None:
            cached: Optional[List[Any]] = getattr(rf, '_cached_row', None)
            cached_sel = getattr(rf, '_cached_sel', None)
            if cached is not None and cached == row and cached_sel == is_sel:
                # Idealne trafienie: dane i stan selekcji bez zmian – tylko Lp.
                if self._show_row_num:
                    new_lp = str(i + 1)
                    if getattr(rf, '_cached_lp', None) != new_lp:
                        lbl: Optional[tk.Label] = getattr(rf, '_row_num_lbl', None)
                        if lbl is not None:
                            lbl.configure(text=new_lp)
                        rf._cached_lp = new_lp  # type: ignore[attr-defined]
                return rf
            # Reuse ramki, ale odśwież zawartość (zniszcz stare dzieci)
            for ch in rf.winfo_children():
                ch.destroy()
            def_bg, _ = self._resolve_colors(i, row)
            rf.configure(bg=def_bg)
        else:
            def_bg, _ = self._resolve_colors(i, row)
            rf = tk.Frame(self._data_canvas, bg=def_bg, height=_ROW_H)
            rf.pack_propagate(False)

        self._populate_row(rf, i, row)
        rf._cached_row = list(row)  # type: ignore[attr-defined]
        rf._cached_sel = is_sel  # type: ignore[attr-defined]
        return rf

    def _visible_range(self) -> Tuple[int, int]:
        """Zwraca (first, last) – zakres indeksów wierszy do wyrenderowania,
        z buforem _VIRT_BUFFER ponad faktyczny viewport."""
        total = len(self._data)
        if total == 0 or self._data_canvas is None:
            return (0, 0)
        canvas_h = self._data_canvas.winfo_height()
        if canvas_h <= 1:
            canvas_h = 600  # rozsądny fallback, zanim canvas dostanie realny rozmiar
        y0 = self._data_canvas.canvasy(0)
        y1 = y0 + canvas_h
        first = max(0, int(y0 // _ROW_H) - _VIRT_BUFFER)
        last = min(total, int(y1 // _ROW_H) + 1 + _VIRT_BUFFER)
        return (first, last)

    def _reflow(self) -> None:
        """Renderuje WYŁĄCZNIE wiersze widoczne w viewport (+ bufor) – wirtualizacja.

        Koszt jest O(liczba widocznych wierszy), niezależnie od całkowitego
        rozmiaru tabeli — dzięki temu 500+ rekordów (nawet z rozwiniętą
        hierarchią suplementów) nie powoduje zamrożeń UI ani zaległości w
        kolejce zdarzeń Tk (patrz /memories/repo/ctk_table_perf_bug.md).
        """
        _t0 = _time.perf_counter()
        if self._data_canvas is None:
            return
        self._update_scrollregion()
        first, last = self._visible_range()

        # Usuń z widoku wiersze, które wypadły poza aktualny zakres
        for idx in list(self._active_frames.keys()):
            if idx < first or idx >= last:
                self._deactivate_row(idx)

        total_w = self._get_content_width()
        cw = self._data_canvas.winfo_width() or 1
        item_w = max(total_w, cw)

        added = 0
        for i in range(first, last):
            if i in self._active_frames:
                continue
            row = self._data[i]
            rf = self._get_or_create_frame(i, row)
            item_id = self._data_canvas.create_window(
                0, i * _ROW_H, window=rf, anchor="nw", width=item_w, height=_ROW_H
            )
            self._active_frames[i] = rf
            self._active_items[i] = item_id
            added += 1

        # Resetuj selekcję jeśli wypadła poza zakres danych
        if self._selected_idx is not None and self._selected_idx >= len(self._data):
            self._selected_idx = None
            self._selected_data = None

        _t1 = _time.perf_counter()
        _log.debug(
            "CTkDataTable._reflow: total=%d widoczne=[%d,%d) nowe=%d aktywne=%d "
            "pula=%d elapsed=%.1fms",
            len(self._data), first, last, added, len(self._active_frames),
            len(self._row_pool), (_t1 - _t0) * 1000,
        )

    def _refresh_row(self, i: int, row: List[Any]) -> None:
        """Aktualizuje istniejącą (widoczną) ramkę wiersza in-place, jeśli
        wiersz i jest aktualnie renderowany. Wiersze poza viewportem odświeżą
        się automatycznie przy najbliższym _reflow(), gdy wjadą w widok.
        """
        rf = self._active_frames.get(i)
        if rf is None:
            return
        is_sel = i == self._selected_idx
        # ── szybka ścieżka: dane i selekcja bez zmian → nic nie rób ──────
        cached: Optional[List[Any]] = getattr(rf, '_cached_row', None)
        if cached is not None and cached == row and getattr(rf, '_cached_sel', None) == is_sel:
            if self._show_row_num:
                new_lp = str(i + 1)
                if getattr(rf, '_cached_lp', None) != new_lp:
                    lbl = getattr(rf, '_row_num_lbl', None)
                    if lbl is not None:
                        lbl.configure(text=new_lp)
                    rf._cached_lp = new_lp  # type: ignore[attr-defined]
            return
        rf._cached_row = list(row)  # type: ignore[attr-defined]
        rf._cached_sel = is_sel  # type: ignore[attr-defined]
        # Zniszcz tylko dzieci (Label/Button) – Frame zostaje
        for ch in rf.winfo_children():
            ch.destroy()
        def_bg, _ = self._resolve_colors(i, row)
        rf.configure(bg=def_bg)
        self._populate_row(rf, i, row)

    def _resolve_colors(self, i: int, row: List[Any]) -> Tuple[str, Optional[str]]:
        """Zwraca (bg, fg_override_or_None) dla wiersza."""
        t = self._theme
        def_bg = t["alt"] if i % 2 else t["bg"]
        fg_ov: Optional[str] = None

        if self._color_fn:
            result: Any = self._color_fn(i, row)
            if result is not None:
                if isinstance(result, (list, tuple)) and len(result) >= 2:  # type: ignore[arg-type]
                    if result[0]:  # type: ignore[index]
                        def_bg = str(result[0])  # type: ignore[index]
                    fg_ov = str(result[1]) if result[1] else None  # type: ignore[index]
                elif isinstance(result, str):
                    def_bg = result

        if i == self._selected_idx:
            # Selekcja zawsze wygrywa z kolorem niestandardowym (spójne z
            # dotychczasowym zachowaniem _on_click / _repaint).
            def_bg = t["sel"]

        return def_bg, fg_ov

    def _populate_row(self, rf: tk.Frame, i: int, row: List[Any]) -> None:
        """Tworzy dzieci (Label/Button) wewnątrz ramki rf dla wiersza i."""
        t = self._theme
        def_bg, fg_ov = self._resolve_colors(i, row)

        # ── hover / selekcja ───────────────────────────────────────────
        def _repaint(f: tk.Frame, color: str, restore: bool = False) -> None:
            f.configure(bg=color)
            for ch in f.winfo_children():
                if isinstance(ch, tk.Label):
                    ch.configure(bg=getattr(ch, "_cell_bg", color) if restore else color)

        def _on_enter(_e: Any, f: tk.Frame = rf, idx: int = i) -> None:
            if self._selected_idx != idx:
                _repaint(f, t["hover"])

        def _on_leave(_e: Any, f: tk.Frame = rf, orig: str = def_bg, idx: int = i) -> None:
            if self._selected_idx != idx:
                _repaint(f, orig, restore=True)

        def _on_click(
            _e: Any,
            row_i: int = i,
            row_d: List[Any] = list(row),
            f: tk.Frame = rf,
            orig: str = def_bg,
        ) -> None:
            # Odznacz poprzedni wiersz (jeśli aktualnie widoczny) – kolejność
            # ma znaczenie: najpierw ustaw nowy _selected_idx, dopiero potem
            # policz kolor starego wiersza, aby _resolve_colors poprawnie
            # uznał go za odznaczony.
            old_idx = self._selected_idx
            self._selected_idx = row_i
            self._selected_data = row_d
            if old_idx is not None and old_idx != row_i:
                old_f = self._active_frames.get(old_idx)
                if old_f is not None and old_idx < len(self._data):
                    old_bg, _ = self._resolve_colors(old_idx, self._data[old_idx])
                    _repaint(old_f, old_bg, restore=True)
            _repaint(f, t["sel"])

        rf.bind("<Enter>", _on_enter)
        rf.bind("<Leave>", _on_leave)
        rf.bind("<Button-1>", _on_click)
        ri_dbl, rd_dbl = i, list(row)
        rf.bind(
            "<Double-Button-1>",
            lambda _e, ri=ri_dbl, rd=rd_dbl: self._fire_edit_cb(ri, rd),
        )

        if self._rc_cb is not None:
            ri, rd = i, list(row)
            rf.bind(
                "<Button-3>",
                lambda _e, ri_=ri, rd_=rd: self._rc_cb(ri_, rd_, _e),  # type: ignore
            )

        # ── komórki ────────────────────────────────────────────────────
        x = 0
        cell_labels: List[tk.Label] = []
        col_label_map: Dict[int, tk.Label] = {}
        edit_btn_ref: Optional[tk.Button] = None
        if self._show_row_num:
            num_lbl = tk.Label(
                rf,
                text=str(i + 1),
                bg=def_bg,
                fg=t["hdr_fg"],
                font=("Segoe UI", scale_font_size(9)),
                anchor="center",
            )
            num_lbl.place(x=x, y=0, width=_ROW_NUM_W, height=_ROW_H)
            num_lbl.bind("<Enter>", _on_enter)
            num_lbl.bind("<Leave>", _on_leave)
            num_lbl.bind("<Button-1>", _on_click)
            ri_dbl2, rd_dbl2 = i, list(row)
            num_lbl.bind(
                "<Double-Button-1>",
                lambda _e, ri=ri_dbl2, rd=rd_dbl2: self._fire_edit_cb(ri, rd),
            )
            rf._row_num_lbl = num_lbl  # type: ignore[attr-defined]
            rf._cached_lp = str(i + 1)  # type: ignore[attr-defined]
            if self._rc_cb is not None:
                ri_, rd_ = i, list(row)
                num_lbl.bind(
                    "<Button-3>",
                    lambda _e, ri=ri_, rd=rd_: self._rc_cb(ri, rd, _e),  # type: ignore
                )
            x += _ROW_NUM_W

        for j in self._col_order:
            val = row[j] if j < len(row) else ""
            w = self.col_widths[j]
            if j in self._hidden_cols:
                if j == self._id_col and self._show_edit_btn:
                    # Przycisk edycji nawet gdy kolumna ID ukryta – wstawiamy przycisk bez kolumny
                    ri_, rd_ = i, list(row)
                    is_dark = t is _D
                    icon = _get_edit_photo(dark=is_dark)
                    btn = tk.Button(
                        rf,
                        image=icon if icon else "",  # type: ignore
                        text="" if icon else "✎",
                        compound="center",
                        bg=t["edit_bg"],
                        fg=t["edit_fg"],
                        activebackground=t["edit_hover"],
                        activeforeground=t["edit_fg"],
                        font=("Segoe UI", scale_font_size(11)),
                        relief="flat",
                        bd=0,
                        cursor="hand2",
                        command=lambda ri=ri_, rd=rd_: self._fire_edit_cb(ri, rd),
                    )
                    if icon:
                        btn._icon_ref = icon  # type: ignore
                    btn.place(x=x + 2, y=2, width=_EDIT_W - 4, height=_ROW_H - 4)
                    edit_btn_ref = btn
                    _Tooltip(btn, "Edytuj")
                    btn.bind("<Enter>", _on_enter, add="+")
                    btn.bind("<Leave>", _on_leave, add="+")
                    if self._rc_cb is not None:
                        btn.bind(
                            "<Button-3>",
                            lambda _e, ri=ri_, rd=rd_: self._rc_cb(ri, rd, _e),  # type: ignore
                        )
                    x += _EDIT_W
                continue

            text = str(val) if val is not None else ""
            anchor = "center" if j in self._center_cols else "w"
            padx = 0 if j in self._center_cols else 4

            if j in self._link_cols and text:
                fg = t["link_fg"]
            elif fg_ov:
                fg = fg_ov
            else:
                fg = t["row_fg"]

            palette = self._column_colors.get(j)
            if palette and not val:
                palette = None
            cell_bg = def_bg
            cell_font = ("Segoe UI", scale_font_size(10))
            if palette:
                cell_bg = palette.alternate if i % 2 else palette.background
                fg = palette.foreground
            lbl = tk.Label(
                rf,
                text=text,
                bg=def_bg if i == self._selected_idx else cell_bg,
                fg=fg,
                font=(*cell_font, "bold") if palette and j in self._center_cols else cell_font,
                anchor=anchor,
                padx=padx,
            )
            if palette:
                lbl._cell_bg = cell_bg  # type: ignore[attr-defined]
            cell_labels.append(lbl)
            col_label_map[j] = lbl
            lbl.place(x=x, y=0, width=w, height=_ROW_H)
            lbl.bind("<Enter>", _on_enter)
            lbl.bind("<Leave>", _on_leave)
            if j in self._tooltip_cols and lbl.winfo_reqwidth() > w:
                _Tooltip(lbl, text)
            lbl.bind("<Button-1>", _on_click)
            ri_dbl3, rd_dbl3 = i, list(row)
            lbl.bind(
                "<Double-Button-1>",
                lambda _e, ri=ri_dbl3, rd=rd_dbl3: self._fire_edit_cb(ri, rd),
            )

            # Dodatkowy callback kliknięcia w komórkę
            if self._cell_cb is not None:
                ci_, ri_, rd_ = j, i, list(row)
                lbl.bind(
                    "<Button-1>",
                    lambda _e, ci=ci_, ri=ri_, rd=rd_: (
                        _on_click(_e, ri, rd, rf, def_bg),
                        self._cell_cb(ri, ci, rd),  # type: ignore
                    ),
                    add="+",
                )

            if self._rc_cb is not None:
                ri_, rd_ = i, list(row)
                lbl.bind(
                    "<Button-3>",
                    lambda _e, ri=ri_, rd=rd_: self._rc_cb(ri, rd, _e),  # type: ignore
                )

            x += w

            # ── przycisk ✎ po kolumnie id_col ─────────────────────────
            if j == self._id_col and self._show_edit_btn:
                ri_, rd_ = i, list(row)
                is_dark = t is _D
                icon = _get_edit_photo(dark=is_dark)
                btn = tk.Button(
                    rf,
                    image=icon if icon else "",  # type: ignore
                    text="" if icon else "✎",
                    compound="center",
                    bg=t["edit_bg"],
                    fg=t["edit_fg"],
                    activebackground=t["edit_hover"],
                    activeforeground=t["edit_fg"],
                    font=("Segoe UI", scale_font_size(11)),
                    relief="flat",
                    bd=0,
                    cursor="hand2",
                    command=lambda ri=ri_, rd=rd_: self._fire_edit_cb(ri, rd),
                )
                if icon:
                    btn._icon_ref = icon  # zapobiegaj GC  # type: ignore
                btn.place(x=x + 2, y=2, width=_EDIT_W - 4, height=_ROW_H - 4)
                edit_btn_ref = btn
                _Tooltip(btn, "Edytuj")
                btn.bind("<Enter>", _on_enter, add="+")
                btn.bind("<Leave>", _on_leave, add="+")

                if self._rc_cb is not None:
                    btn.bind(
                        "<Button-3>",
                        lambda _e, ri=ri_, rd=rd_: self._rc_cb(ri, rd, _e),  # type: ignore
                    )

                x += _EDIT_W

        # Wypełnienie prawej części wiersza za ostatnią kolumną
        rf._cell_labels = cell_labels  # type: ignore[attr-defined]
        rf._col_label_map = col_label_map  # type: ignore[attr-defined]
        rf._edit_btn_ref = edit_btn_ref  # type: ignore[attr-defined]
        filler = tk.Label(rf, text="", bg=def_bg)
        filler.place(x=x, y=0, relwidth=1, width=-x, height=_ROW_H)
        rf._filler_ref = filler  # type: ignore[attr-defined]
        filler.bind("<Enter>", _on_enter)
        filler.bind("<Leave>", _on_leave)
        filler.bind("<Button-1>", _on_click)
        if self._rc_cb is not None:
            ri_, rd_ = i, list(row)
            filler.bind(
                "<Button-3>",
                lambda _e, ri=ri_, rd=rd_: self._rc_cb(ri, rd, _e),  # type: ignore
            )

    # ── publiczne API ──────────────────────────────────────────────────────
    @staticmethod
    def rows_that_fit(height: int) -> int:
        """Zwraca liczbę pełnych wierszy mieszczących się pod nagłówkiem bez przewijania."""
        return max(0, (height - _HDR_H) // _ROW_H)

    def set_data(self, data: List[List[Any]]) -> None:
        """Odświeża dane tabeli i przelicza widoczny fragment (wirtualizacja)."""
        self._data = list(data)
        for idx in list(self._active_frames.keys()):
            self._deactivate_row(idx)
        self._reflow()

    def toggle_expand(
        self,
        parent_id: Any,
        expand: bool,
        child_rows: Optional[List[List[Any]]] = None,
        is_child_fn: Optional[Callable[[List[Any]], bool]] = None,
    ) -> None:
        """Rozwija/zwija wiersze potomne (mutuje self._data), po czym przelicza
        tylko widoczny fragment tabeli.

        Dzięki wirtualizacji koszt jest O(liczba widocznych wierszy),
        niezależnie od całkowitego rozmiaru tabeli i liczby dzieci.

        is_child_fn: opcjonalny predykat identyfikujący wiersze-dzieci przy collapse.
        Domyślnie (None) używa starego kryterium symbol == "   →".
        """
        _t0 = _time.perf_counter()
        # Znajdź indeks wiersza nadrzędnego po id_col
        parent_idx: Optional[int] = None
        for idx, row in enumerate(self._data):
            if self._id_col < len(row) and str(row[self._id_col]) == str(parent_id):
                parent_idx = idx
                break
        if parent_idx is None:
            _log.debug("toggle_expand: parent_id=%s not found", parent_id)
            return

        new_symbol = "[-]" if expand else "[+]"
        row_copy = list(self._data[parent_idx])
        if row_copy:
            row_copy[0] = new_symbol
        self._data[parent_idx] = row_copy

        n_children = 0
        if expand:
            if not child_rows:
                _log.debug("toggle_expand: expand=True but no child_rows")
            else:
                ins = parent_idx + 1
                self._data[ins:ins] = [list(r) for r in child_rows]
                n_children = len(child_rows)
        else:
            end = parent_idx + 1
            while end < len(self._data):
                cd = self._data[end]
                if is_child_fn is not None:
                    if is_child_fn(cd):
                        end += 1
                    else:
                        break
                elif len(cd) > 0 and str(cd[0]) == "   \u2192":
                    end += 1
                else:
                    break
            n_children = end - parent_idx - 1
            del self._data[parent_idx + 1 : end]

        # Liczba wierszy poniżej parent_idx mogła się zmienić (przesunięcie
        # indeksów) – zwolnij wszystkie aktywne ramki do puli (tanie, bo
        # ograniczone do viewportu) i przelicz widoczny fragment na nowo.
        # Ramki trafiają do puli po kluczu ID, więc te same rekordy zostaną
        # odzyskane bez ponownego tworzenia widgetów, jeśli nadal są widoczne.
        for idx in list(self._active_frames.keys()):
            self._deactivate_row(idx)
        self._reflow()

        _t1 = _time.perf_counter()
        _log.debug(
            "toggle_expand: parent_id=%s  expand=%s  children=%d  elapsed=%.1f ms",
            parent_id, expand, n_children, (_t1 - _t0) * 1000,
        )

    def set_data_patch(self, data: List[List[Any]], id_col: Optional[int] = None) -> None:
        """Szybka aktualizacja: patchuje tylko zmienione wiersze (bez zmiany
        liczby/kolejności), albo przelicza widoczny fragment od nowa.

        Porównuje nowe dane z bieżącymi po kluczu (id_col lub cały wiersz).
        """
        ic = id_col if id_col is not None else self._id_col
        new_data = list(data)

        # Buduj mapę ID → indeks w starych danych (używając wybranej kolumny lub całego wiersza)
        def _key(row: List[Any]) -> Any:
            if ic < len(row):
                return (ic, row[ic])
            return tuple(row)

        old_keys = [_key(r) for r in self._data]
        new_keys = [_key(r) for r in new_data]

        if old_keys == new_keys:
            # Tylko zmiany wartości w istniejących wierszach – odśwież jedynie
            # aktualnie widoczne ramki; reszta doczyta się leniwie z _reflow().
            self._data = new_data
            for i in list(self._active_frames.keys()):
                self._refresh_row(i, new_data[i])
            return

        # Liczba wierszy lub kolejność się zmieniły – pełne przeliczenie widoku.
        self._data = new_data
        for idx in list(self._active_frames.keys()):
            self._deactivate_row(idx)
        self._reflow()

    def get_selected(self) -> Optional[Tuple[int, List[Any]]]:
        """Zwraca (row_idx, row_data) ostatnio klikniętego wiersza lub None."""
        if self._selected_idx is None or self._selected_data is None:
            return None
        return (self._selected_idx, list(self._selected_data))
