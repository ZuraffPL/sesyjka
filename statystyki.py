import logging
import sqlite3
import threading
import tkinter as tk
import tkinter.font as tkfont
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from math import cos, pi, sin
from tkinter import ttk  # type: ignore
from typing import Any, Callable, Dict, List, Optional, Set

import matplotlib

matplotlib.use('TkAgg')  # Backend dla tkinter
import matplotlib.pyplot as plt  # type: ignore
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg  # type: ignore
from matplotlib.figure import Figure  # type: ignore
from matplotlib.patches import Circle, Ellipse, Polygon, Rectangle, Wedge
from matplotlib.ticker import MaxNLocator
from database_manager import get_db_path
from font_scaling import get_font_scale_factor, scale_font_size
from ctk_table import CTkDataTable
from dialog_utils import (
    apply_safe_geometry, create_ctk_toplevel, enable_maximize_button, pl_sort_key,
)


_log = logging.getLogger(__name__)
type _TableRows = list[list[Any]]

_REPORT_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="statystyki")
_ALL_YEARS = "Wszystkie lata"
_MONTHS = (
    "Styczeń", "Luty", "Marzec", "Kwiecień", "Maj", "Czerwiec",
    "Lipiec", "Sierpień", "Wrzesień", "Październik", "Listopad", "Grudzień",
)
_CARD_NAMES = {
    "years": "Sesje według lat",
    "roles": "Mistrz Gry i Gracz",
    "systems": "Sesje według systemu",
    "gender": "Gracze według płci",
    "months": "Sesje w miesiącu",
    "frequency": "Liczba wspólnych sesji",
    "ranking": "Ranking graczy",
    "session_types": "Jednostrzały vs Kampanie",
}
_DEFAULT_CARDS = ("years", "roles", "systems")
_FIXED_REPORTS = ("months", "ranking", "roles", "session_types")
_REPORT_COLORS = {
    "gender": ("#5837A2", "#7853CB"),
    "months": ("#07596B", "#0B8787"),
    "frequency": ("#27468C", "#3869BE"),
    "ranking": ("#63346B", "#A34A70"),
    "session_types": ("#38417E", "#6260BB"),
}
_CATEGORY_COLORS = {
    "Kobieta": "#E56186",
    "Mężczyzna": "#527BE5",
    "Niebinarna": "#1CB39A",
    "Inne": "#F1A939",
}
active_cards = [{"stat": key, "period": ""} for key in _DEFAULT_CARDS]


def restore_cards(saved: object) -> None:
    """Przywraca trzy niezależne karty, również ze starszego pliku ustawień."""
    for index, default in enumerate(_DEFAULT_CARDS):
        card = saved[index] if isinstance(saved, list) and index < len(saved) else None
        if not isinstance(card, dict):
            card = {}
        key = card.get("stat")
        period = card.get("period")
        active_cards[index] = {
            "stat": key if isinstance(key, str) and key in _CARD_NAMES else default,
            "period": period if isinstance(period, str) else "",
        }


@dataclass
class _Rank:
    """Jedno miejsce w rankingu, wspólne dla osób z taką samą liczbą sesji."""

    place: int
    names: list[str]
    played: int
    share: float


@dataclass
class _PlayerReport:
    """Wyniki jednego okresu. Gracz ma jeden wpis niezależnie od pełnionych ról."""

    sessions: int
    average: float
    months: list[tuple[str, int, float | None]]
    genders: dict[str, int]
    frequency: dict[str, int]
    ranking: list[_Rank]
    session_types: dict[str, int]
    unmarked: int
    double_marked: int
    has_main_user: bool


def _session_month(value: str) -> tuple[str, int]:
    """Rozpoznaje daty bieżące i historyczne. Brak daty nie wyklucza sesji z całości."""
    try:
        fmt = "%d.%m.%Y" if "." in value else "%Y-%m-%d"
        date = datetime.strptime(value, fmt)
        return str(date.year), date.month
    except ValueError:
        return "", 0


def _build_player_reports(
    players: dict[int, tuple[str, str]],
    main_users: set[int],
    sessions: Iterable[sqlite3.Row],
    participants: dict[int, set[int]],
) -> dict[str, _PlayerReport]:
    """Liczy wyniki dla lat i całej bazy po ID, bez sumowania unikalnych osób z lat."""
    appearances: dict[str, Counter[int]] = defaultdict(Counter)
    types: dict[str, Counter[tuple[bool, bool]]] = defaultdict(Counter)
    sessions_by_month: Counter[tuple[str, int]] = Counter()
    players_by_month: Counter[tuple[str, int]] = Counter()
    for session in sessions:
        month = _session_month(session["data_sesji"] or "")
        sessions_by_month[month] += 1
        players_by_month[month] += session["liczba_graczy"]
        people = participants.get(session["id"], set()) - main_users
        gm = session["mg_id"]
        if gm is not None and gm not in main_users:
            people.add(gm)
        flags = (session["jednostrzal"] == 1, session["kampania"] == 1)
        for period in (_ALL_YEARS, month[0]):
            if period:
                appearances[period].update(people)
                types[period][flags] += 1

    years = sorted({year for year, _ in sessions_by_month if year}, reverse=True)
    reports: dict[str, _PlayerReport] = {}
    for period in [*years, _ALL_YEARS]:
        months: list[tuple[str, int, float | None]] = []
        total_sessions = total_players = 0
        period_years = reversed(years) if period == _ALL_YEARS else [period]
        for year in period_years:
            for number, name in enumerate(_MONTHS, 1):
                count = sessions_by_month[year, number]
                size = players_by_month[year, number]
                label = f"{name} {year}" if period == _ALL_YEARS else name
                months.append((label, count, size / count if count else None))
                total_sessions += count
                total_players += size
        if period == _ALL_YEARS and ("", 0) in sessions_by_month:
            count = sessions_by_month["", 0]
            size = players_by_month["", 0]
            months.append(("Brak daty", count, size / count))
            total_sessions += count
            total_players += size

        counts = appearances[period]
        genders: Counter[str] = Counter()
        by_score: dict[int, list[str]] = defaultdict(list)
        for pid, played in counts.items():
            nick, gender = players.get(pid, (f"Gracz ID {pid}", "Brak danych"))
            genders[gender] += 1
            by_score[played].append(nick)
        ranking = [
            _Rank(
                place=place, names=sorted(by_score[score], key=pl_sort_key),
                played=score, share=100 * score / total_sessions,
            )
            for place, score in enumerate(sorted(by_score, reverse=True), 1)
        ]
        once = sum(count == 1 for count in counts.values())
        marked = types[period]
        both = marked[True, True]
        reports[period] = _PlayerReport(
            sessions=total_sessions,
            average=total_players / total_sessions if total_sessions else 0,
            months=months,
            genders=dict(genders.most_common()),
            frequency={"1 sesja": once, "Więcej niż 1 sesja": len(counts) - once},
            ranking=ranking,
            session_types={
                "Jednostrzały": marked[True, False] + both,
                "Kampanie": marked[False, True] + both,
            },
            unmarked=marked[False, False],
            double_marked=both,
            has_main_user=bool(main_users),
        )
    return reports


def _load_player_reports() -> dict[str, _PlayerReport]:
    """Pobiera dane zbiorczo z aktywnych baz. Nie łączy plików SQLite."""
    with closing(sqlite3.connect(get_db_path("gracze.db"))) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        rows = conn.execute("SELECT id, nick, plec, glowny_uzytkownik FROM gracze").fetchall()
        players = {
            row["id"]: (row["nick"], (row["plec"] or "").strip() or "Brak danych")
            for row in rows
        }
        main_users = {row["id"] for row in rows if row["glowny_uzytkownik"]}

    with closing(sqlite3.connect(get_db_path("sesje_rpg.db"))) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        participants: dict[int, set[int]] = defaultdict(set)
        for row in conn.execute("SELECT sesja_id, gracz_id FROM sesje_gracze"):
            participants[row["sesja_id"]].add(row["gracz_id"])
        sessions = conn.execute(
            "SELECT id, data_sesji, liczba_graczy, mg_id, jednostrzal, kampania FROM sesje_rpg"
        ).fetchall()
    return _build_player_reports(players, main_users, sessions, participants)


def _decimal(value: float, precision: int = 1) -> str:
    """Formatuje liczbę z polskim separatorem dziesiętnym."""
    return f"{value:.{precision}f}".replace(".", ",")


def _report_banner(
    parent: tk.Frame, key: str, report: _PlayerReport, expanded: bool,
) -> None:
    """Rysuje podsumowanie i dwudziestościan w kolorze raportu."""
    base, accent = _REPORT_COLORS[key]
    number = tkfont.Font(
        family="Segoe UI", size=scale_font_size(23 if expanded else 18), weight="bold",
    )
    caption = tkfont.Font(family="Segoe UI", size=scale_font_size(11 if expanded else 9))
    height = number.metrics("linespace") + caption.metrics("linespace") + 18
    banner = tk.Canvas(parent, width=1, height=height, bg=base, highlightthickness=0)
    banner.pack(fill=tk.X, padx=16, pady=(0, 7))
    if key == "months":
        average = _decimal(report.average, 2) if report.sessions else "—"
        metrics = (("Sesje", report.sessions), ("Śr. graczy", average))
    elif key == "session_types":
        metrics = (("Wszystkie sesje", report.sessions),)
    else:
        metrics = (("Osoby", sum(report.frequency.values())), ("Sesje", report.sessions))

    def _draw(event: Any) -> None:
        """Dopasowuje położenie liczb do dostępnej szerokości."""
        w, h = event.width, event.height
        banner.delete("all")
        banner.create_polygon(
            0, 0, w * 0.30, 0, w * 0.20, h, 0, h, fill=accent, outline="",
        )
        banner.create_polygon(w, h, w * 0.83, h, w, 0, fill=accent, outline="")
        for x, y, radius in ((0.91, 0.40, 4), (0.95, 0.64, 6), (0.88, 0.72, 2)):
            cx, cy = x * w, y * h
            banner.create_polygon(
                cx - radius, cy, cx, cy - radius * 1.5, cx + radius, cy,
                cx, cy + radius * 1.5, fill="#FFFFFF", outline="",
            )

        r = min(h * 0.38, w * 0.086)
        x, y = min(w * 0.14, h * 0.77), h / 2
        outer = [
            (x + r * sin(i * pi / 3), y - r * cos(i * pi / 3)) for i in range(6)
        ]
        inner = [
            (x + 0.73 * (a - x), y + 0.73 * (b - y)) for a, b in outer[::2]
        ]
        banner.create_polygon(outer, fill=base, outline="white", width=2)
        for i, point in enumerate(inner):
            for j in (2 * i - 1, 2 * i, 2 * i + 1):
                banner.create_line(point, outer[j], fill="#E4E6FF")
        banner.create_polygon(inner, fill=accent, outline="white", width=1.5)
        banner.create_text(x, y, text="20", fill="white", font=(
            "Segoe UI", scale_font_size(11 if expanded else 8), "bold",
        ))

        if len(metrics) == 2:
            banner.create_line(0.52 * w, 13, 0.52 * w, h - 13, fill="#C6CBEA")
        for (label, value), pos in zip(metrics, (0.34, 0.70) if len(metrics) == 2 else (0.5,)):
            banner.create_text(w * pos, h * 0.36, text=value, font=number, fill="white")
            banner.create_text(w * pos, h * 0.76, text=label, font=caption, fill="white")

    banner.bind("<Configure>", _draw)


def _show_plot(parent: tk.Frame, figure: Figure, stretch: bool = False) -> FigureCanvasTkAgg:
    """Osadza wykres dopasowany do szerokości karty lub okna szczegółów."""
    canvas = FigureCanvasTkAgg(figure, master=parent)
    canvas.get_tk_widget().configure(bg=parent.cget("bg"))
    canvas.get_tk_widget().pack(fill=tk.BOTH if stretch else tk.X, expand=stretch, padx=12)
    return canvas


def _draw_gender(
    parent: tk.Frame,
    counts: dict[str, int],
    fg: str,
    expanded: bool,
    dark_mode: bool,
) -> None:
    """Rysuje pierścień z podziałką i legendę z dokładnymi udziałami."""
    bg = parent.cget("bg")
    total = sum(counts.values())
    colors = [_CATEGORY_COLORS.get(name, "#94A1B5") for name in counts]
    track = "#4B505D" if dark_mode else "#E6EBF4"
    size = (350 if expanded else 235) * get_font_scale_factor()
    figure = Figure(figsize=(4, size / 100), dpi=100, facecolor=bg)
    axis = figure.add_axes((0, 0, 1, 1))
    axis.pie(
        list(counts.values()), startangle=90, counterclock=False, colors=colors,
        wedgeprops={"width": 0.32, "edgecolor": bg, "linewidth": 2},
    )
    for i in range(60):
        angle = i * pi / 30
        length = 1.15 if i % 5 == 0 else 1.10
        axis.plot(
            [1.06 * cos(angle), length * cos(angle)],
            [1.06 * sin(angle), length * sin(angle)], color=track, linewidth=1.5,
        )
    axis.add_patch(Circle((0, 0), 0.60, color=track, fill=False, linewidth=1))
    axis.text(
        0, 0.08, str(total), ha="center", va="center", color=fg,
        fontsize=scale_font_size(32 if expanded else 23), fontweight="bold",
    )
    axis.text(
        0, -0.22, "Gracze i MG", ha="center", va="center", color=fg,
        fontsize=scale_font_size(13 if expanded else 9),
    )
    _show_plot(parent, figure)

    legend = tk.Frame(parent, bg=bg)
    legend.pack(fill=tk.X, padx=32 if expanded else 20, pady=10)
    legend.columnconfigure(1, weight=1)
    font = ("Segoe UI", scale_font_size(14 if expanded else 11))
    for i, (name, count) in enumerate(counts.items()):
        tk.Label(legend, text=name, font=font, bg=bg, fg=fg).grid(
            row=i, column=0, sticky="w", pady=4,
        )
        bar = tk.Frame(legend, bg=track, height=scale_font_size(8))
        bar.grid(row=i, column=1, padx=14, sticky="ew")
        tk.Frame(bar, bg=colors[i]).place(relwidth=count / total, relheight=1)
        tk.Label(legend, text=count, font=font, bg=bg, fg=fg).grid(
            row=i, column=2, sticky="e", padx=(0, 14),
        )
        tk.Label(
            legend, text=_decimal(100 * count / total) + "%",
            font=(*font, "bold"), bg=bg, fg=fg,
        ).grid(row=i, column=3, sticky="e")


def _draw_die(
    axis: Any, x: float, y: float, size: float, faces: tuple[str, str, str], top: int,
) -> None:
    """Rysuje kostkę k6 w rzucie izometrycznym razem z oczkami na trzech ściankach."""
    dots = {
        1: [(0, 0)],
        2: [(-1, -1), (1, 1)],
        3: [(-1, -1), (0, 0), (1, 1)],
        4: [(-1, -1), (1, 1), (-1, 1), (1, -1)],
    }
    # Środek ścianki i dwa wektory wzdłuż jej krawędzi.
    planes = (
        ((-0.5, -0.75), (1, -0.5), (0, 1), 2),
        ((0.5, -0.75), (1, 0.5), (0, 1), 3 if top == 1 else 1),
        ((0, 0), (1, -0.5), (1, 0.5), top),
    )
    for i, ((cx, cy), u, v, value) in enumerate(planes):
        def _point(a: float, b: float) -> tuple[float, float]:
            """Przekształca pozycję na ściance na współrzędne wykresu."""
            return (
                x + size * (cx + u[0] * a + v[0] * b),
                y + size * (cy + u[1] * a + v[1] * b),
            )

        corners = [_point(a * 0.5, b * 0.5) for a, b in ((-1, -1), (-1, 1), (1, 1), (1, -1))]
        axis.add_patch(Polygon(corners, color=faces[i], linewidth=2, joinstyle="round"))
        for a, b in dots[value]:
            axis.add_patch(Ellipse(
                _point(a * 0.25, b * 0.25), size * 0.22, size * 0.14,
                angle=(55, -55, 0)[i], color="white",
            ))


def _draw_frequency(
    parent: tk.Frame, counts: dict[str, int], fg: str, expanded: bool, dark_mode: bool,
) -> None:
    """Porównuje jedną i wiele wspólnych sesji za pomocą kości i paska udziałów."""
    total = sum(counts.values())
    bg = parent.cget("bg")
    palettes = (
        ("#255FC5", "#18458F", "#508AEE"),
        ("#E36F27", "#AE461B", "#FA9A47"),
    )
    figure = Figure(figsize=(5, 4.7 if expanded else 3.35), dpi=100, facecolor=bg)
    axis = figure.add_axes((0, 0, 1, 1), xlim=(0, 360), ylim=(0, 296), aspect="equal")
    axis.set_axis_off()
    shades = ("#303F59", "#493A33") if dark_mode else ("#EDF4FF", "#FFF2E7")
    for i, ((label, count), palette) in enumerate(zip(counts.items(), palettes)):
        x = 89 + i * 182
        axis.add_patch(Rectangle((x - 85, 39), 170, 246, color=shades[i]))
        axis.add_patch(Ellipse((x, 173), 104, 13, color=palette[1], alpha=0.16))
        if i == 0:
            _draw_die(axis, x, 234, 40, palette, 1)
        else:
            _draw_die(axis, x + 23, 240, 32, palette, 4)
            _draw_die(axis, x - 24, 219, 31, palette, 1)
        axis.text(
            x, 145, label, ha="center", va="center", color=fg,
            fontsize=scale_font_size(14 if expanded else 10), fontweight="bold",
        )
        color = ("#8BB8FF", "#FFB376")[i] if dark_mode else palette[1]
        axis.text(
            x, 104, _decimal(count * 100 / total) + "%", ha="center", va="center",
            color=color, fontsize=scale_font_size(23 if expanded else 18), fontweight="bold",
        )
        axis.text(
            x, 66, f"Osoby: {count}", ha="center", va="center",
            fontsize=scale_font_size(14 if expanded else 11), color=fg,
        )
    start = 4.0
    for count, palette in zip(counts.values(), palettes):
        width = 352 * count / total
        axis.add_patch(Rectangle((start, 10), width, 13, facecolor=palette[2], edgecolor=bg))
        start += width
    _show_plot(parent, figure)


def _draw_session_types(
    parent: tk.Frame, report: _PlayerReport, fg: str, expanded: bool, dark_mode: bool,
) -> None:
    """Porównuje oznaczenia sesji na dwóch niezależnych wskaźnikach z motywami RPG."""
    bg = parent.cget("bg")
    figure = Figure(figsize=(5, 4.7 if expanded else 3.35), dpi=100, facecolor=bg)
    axis = figure.add_axes((0, 0, 1, 1), xlim=(0, 360), ylim=(0, 268), aspect="equal")
    axis.set_axis_off()
    colors = ("#FFB15B", "#A69BFF") if dark_mode else ("#C35A18", "#6752C6")
    track = "#424857" if dark_mode else "#E7EAF3"
    for i, (name, count) in enumerate(report.session_types.items()):
        x, y = 90 + 180 * i, 166
        share = count / report.sessions
        color = colors[i]
        axis.add_patch(Circle((x, y), 61, color=color, alpha=0.09))
        axis.add_patch(Wedge((x, y), 73, 0, 360, width=9, color=track))
        if count:
            axis.add_patch(Wedge((x, y), 73, 90 - 360 * share, 90, width=9, color=color))
        if i == 0:
            # Cel ze strzałą.
            for radius in (32, 21, 10):
                axis.add_patch(Circle(
                    (x - 5, y - 5), radius, fill=radius == 10, color=color, linewidth=2.5,
                ))
            axis.plot([x - 5, x + 31], [y - 5, y + 31], color=bg, linewidth=7)
            axis.plot([x - 5, x + 31], [y - 5, y + 31], color=color, linewidth=3)
            axis.add_patch(Polygon([
                (x + 18, y + 18), (x + 18, y + 30), (x + 32, y + 44),
                (x + 32, y + 32), (x + 44, y + 32), (x + 30, y + 18),
            ], color=color))
        else:
            # Górska wyprawa z proporcem na szczycie.
            axis.plot([x - 9, x - 9], [y + 21, y + 45], color=color, linewidth=2)
            axis.add_patch(Polygon([
                (x - 9, y + 45), (x + 17, y + 39), (x - 9, y + 32),
            ], color=color))
            for dx, peak in ((-9, 23), (15, 8)):
                axis.add_patch(Polygon([
                    (x + dx - 32, y - 29), (x + dx, y + peak), (x + dx + 32, y - 29),
                ], facecolor=color, edgecolor=bg, linewidth=2))
                axis.add_patch(Polygon([
                    (x + dx - 9, y + peak - 15), (x + dx, y + peak),
                    (x + dx + 9, y + peak - 15), (x + dx, y + peak - 11),
                ], color=bg))
        axis.text(
            x, 66, name, ha="center", va="center", color=fg, fontweight="bold",
            fontsize=scale_font_size(15 if expanded else 11),
        )
        axis.text(
            x, 30, f"{count}  ·  {_decimal(100 * share)}%", ha="center", va="center",
            color=color, fontweight="bold", fontsize=scale_font_size(17 if expanded else 12),
        )
    _show_plot(parent, figure, stretch=expanded)


def _draw_months(
    parent: tk.Frame, report: _PlayerReport, fg: str, expanded: bool, dark_mode: bool,
) -> None:
    """Pokazuje sesje na lewej osi i średnią graczy na prawej, bez łączenia luk."""
    months = [row for row in report.months if row[0] != "Brak daty"]
    if not months:
        return
    bg = parent.cget("bg")
    bar_color = "#27BCAE" if dark_mode else "#138F8B"
    line_color = "#FFB275" if dark_mode else "#CB521D"
    # Krótszy opis pozostawia miejsce na wykres do wysokości tabeli rankingu.
    note = tkfont.Font(family="Segoe UI", size=scale_font_size(12 if expanded else 10))
    height = (290 if expanded else 190) + note.metrics("linespace")
    figure = Figure(figsize=(5, height / 100), dpi=100, facecolor=bg)
    bars = figure.add_axes((0.095, 0.18, 0.81, 0.60), facecolor=bg)
    line = bars.twinx()
    x = range(len(months))
    counts = [count for _, count, _ in months]
    averages = [avg if avg is not None else float("nan") for _, _, avg in months]
    bars.bar(x, counts, width=0.68, color=bar_color, label="Sesje")
    line.plot(
        x, averages, color=line_color, marker="o", markeredgecolor=bg,
        markersize=6 if len(months) <= 24 else 3.5, linewidth=1.8, label="Śr. graczy",
    )
    bars.set_xlim(-0.65, len(months) - 0.35)
    bars.set_ylim(0, max(1, max(counts) * 1.12))
    line.set_ylim(0, max(1, max(avg or 0 for _, _, avg in months) * 1.12))
    bars.set_axisbelow(True)
    bars.grid(axis="y", alpha=0.18, color=fg, linestyle="--")
    font_size = scale_font_size(11 if expanded else 8)
    for axis, color in ((bars, bar_color), (line, line_color)):
        axis.spines[:].set_visible(False)
        axis.yaxis.set_major_locator(MaxNLocator(nbins=4, integer=True, min_n_ticks=1))
        axis.tick_params(axis="y", length=0, labelsize=font_size, colors=color)
    bars.tick_params(axis="x", length=0, pad=6, labelsize=font_size, colors=fg)
    if len(months) == 12:
        bars.set_xticks(list(x), [month[:3] for month in _MONTHS])
    else:
        years = [name.split()[-1] for name, _, _ in months[::12]]
        step = 1 + (len(years) - 1) // (12 if expanded else 6)
        positions = range(0, len(years), step)
        bars.set_xticks([i * 12 + 5.5 for i in positions], years[::step])
        for i in positions[1:]:
            bars.axvline(i * 12 - 0.5, color=fg, alpha=0.18, linewidth=0.8)
    legend = figure.legend(
        loc="upper center", ncols=2, frameon=False, labelcolor=fg,
        fontsize=scale_font_size(12 if expanded else 9),
    )
    canvas = _show_plot(parent, figure, stretch=expanded)
    if expanded:
        def _fit_axes(event: Any) -> None:
            """Zostawia miejsce na legendę i miesiące również nad pełną tabelą."""
            height = max(1, event.height)
            compact = height < 180
            size = scale_font_size(9) if compact else font_size
            for label in legend.get_texts():
                label.set_fontsize(scale_font_size(9 if compact else 12))
            pad = min(0.30, (size * 1.6 + 12) / height)
            top = min(0.36, (size * 2 + 22) / height)
            bars.set_position((0.08, pad, 0.84, 1 - top - pad))
            for axis in (bars, line):
                axis.tick_params(labelsize=size)
                axis.yaxis.set_major_locator(MaxNLocator(
                    nbins=2 if compact else 4, integer=True, min_n_ticks=1,
                ))

        canvas.mpl_connect("resize_event", _fit_axes)


def _draw_podium(parent: tk.Frame, report: _PlayerReport, fg: str, expanded: bool) -> None:
    """Rysuje po jednym medalu dla każdego z trzech najwyższych wyników."""
    bg = parent.cget("bg")
    figure = Figure(figsize=(5, 2.9 if expanded else 1.90), dpi=100, facecolor=bg)
    axis = figure.add_axes((0, 0, 1, 1), xlim=(0, 360), ylim=(0, 165), aspect="equal")
    axis.set_axis_off()
    metals = (("#FFD46A", "#96520A"), ("#D6E4F6", "#475B77"), ("#F2A472", "#873C21"))
    top = report.ranking[:3]
    centers = {1: [180], 2: [119, 241], 3: [180, 59, 301]}[len(top)]
    labels: list[tuple[Any, Any, Any, _Rank, int]] = []
    for x, rank in zip(centers, top):
        place = rank.place - 1
        bright, deep = metals[place]
        h = 75 - 10 * place
        axis.add_patch(Rectangle((x - 57, 7), 114, h, facecolor=bright, alpha=0.22))
        axis.add_patch(Rectangle((x - 57, 7), 114, 3, facecolor=bright))
        y = h + 34
        for sign in (-1, 1):
            axis.add_patch(Polygon([
                (x + sign * 4, y - 10), (x + sign * 7, y - 34),
                (x + sign * 14, y - 28), (x + sign * 22, y - 30),
                (x + sign * 16, y - 7),
            ], color=deep))
        axis.add_patch(Circle((x, y), 23, facecolor=bright, edgecolor=deep, linewidth=2))
        axis.add_patch(Circle((x, y), 18.5, fill=False, edgecolor=deep, linewidth=0.9))
        medal = axis.text(
            x, y, str(rank.place), ha="center", va="center", color=deep,
            fontsize=scale_font_size(21 if expanded else 15), fontweight="bold",
        )
        if place == 0:
            axis.add_patch(Polygon([
                (x - 12, y + 28), (x - 16, y + 40), (x - 6, y + 35),
                (x, y + 45), (x + 6, y + 35), (x + 16, y + 40), (x + 12, y + 28),
            ], facecolor=bright, edgecolor=deep))
        label = axis.text(
            x, h - 12, "", ha="center", va="center", color=fg, parse_math=False,
            fontsize=scale_font_size(13 if expanded else 9), fontweight="bold",
        )
        score = axis.text(
            x, h - 34, f"Sesje: {rank.played}", ha="center", va="center", color=fg,
            fontsize=scale_font_size(11 if expanded else 9),
        )
        labels.append((label, medal, score, rank, h))
    canvas = _show_plot(parent, figure, stretch=expanded)

    def _fit_names(event: Any) -> None:
        """Mieści ksywki osób ex aequo w kilku wierszach nad liczbą sesji."""
        scale = min(event.width / 360, event.height / 165)
        limit = 104 * scale
        renderer = canvas.get_renderer()
        for label, medal, score, rank, h in labels:
            if expanded:
                medal.set_fontsize(min(scale_font_size(21), 15 * scale))
                label.set_fontsize(min(scale_font_size(13), 11 * scale))
                score.set_fontsize(min(scale_font_size(11), 10 * scale))
            font = label.get_fontproperties()

            def _measure(text: str) -> float:
                """Mierzy tekst przy bieżącym rozmiarze czcionki na podium."""
                return renderer.get_text_width_height_descent(text, font, False)[0]

            if len(rank.names) > 1:
                score_height = score.get_window_extent(renderer).height / scale
                size = min(scale_font_size(13 if expanded else 9), 11 * scale)
                label.set_linespacing(1.12)
                while True:
                    label.set_fontsize(size)
                    # Najpierw spróbuj zachować każdą ksywkę w całości.
                    if size > scale_font_size(8) and any(_measure(n) > limit for n in rank.names):
                        size -= 0.5
                        continue
                    lines = _rank_lines(rank.names, _measure, limit, " · ")
                    label.set_text("\n".join(lines))
                    text_height = label.get_window_extent(renderer).height / scale
                    if text_height + score_height <= h - 19 or size <= 1:
                        break
                    size -= 0.5
                gap = (h - 13 - text_height - score_height) / 3
                label.set_y(h - gap - text_height / 2)
                score.set_y(13 + gap + score_height / 2)
                continue
            nick = rank.names[0]
            end = min(len(nick), 40)
            while True:
                name = nick[:end] + ("…" if end < len(nick) else "")
                if end == 0 or _measure(name) <= limit:
                    break
                end -= 1
            label.set_text(name)

    canvas.mpl_connect("resize_event", _fit_names)


def _page_selector(
    parent: tk.Frame, labels: list[str], show: Callable[[int], None], fg: str, accent: str,
    initial: int = 0,
) -> None:
    """Przełącza całe strony bez przewijania i wyświetla pierwszą z nich."""
    for child in parent.winfo_children():
        child.destroy()
    if len(labels) <= 1:
        if labels:
            tk.Label(
                parent, text=labels[0], bg=parent.cget("bg"), fg=fg,
                font=("Segoe UI", scale_font_size(11), "bold"),
            ).pack()
        show(0)
        return
    page = 0

    def _select(index: int) -> None:
        """Synchronizuje podpis i dostępność strzałek z zawartością strony."""
        nonlocal page
        page = index
        prev.configure(state=tk.NORMAL if index else tk.DISABLED)
        nxt.configure(state=tk.NORMAL if index + 1 < len(labels) else tk.DISABLED)
        caption.configure(text=f"{labels[index]}   ·   {index + 1}/{len(labels)}")
        show(index)

    def _button(text: str, step: int) -> tk.Button:
        """Tworzy przycisk zmiany strony."""
        return tk.Button(
            parent, text=text, command=lambda: _select(page + step),
            bg=accent, fg="white", activebackground=accent, activeforeground="white",
            relief="flat", cursor="hand2", font=("Segoe UI", scale_font_size(11), "bold"),
            padx=10, pady=1,
        )

    prev = _button("←", -1)
    nxt = _button("→", 1)
    caption = tk.Label(
        parent, bg=parent.cget("bg"), fg=fg,
        font=("Segoe UI", scale_font_size(11), "bold"),
    )
    prev.pack(side=tk.LEFT)
    caption.pack(side=tk.LEFT, padx=6)
    nxt.pack(side=tk.LEFT)
    _select(min(initial, len(labels) - 1))


def _rank_columns(width: int) -> list[int]:
    """Wykorzystuje całą wolną szerokość powiększonej tabeli na ksywki ex aequo."""
    place = scale_font_size(90)
    value = scale_font_size(125)
    return [place, max(1, width - place - 2 * value), value, value]


def _rank_lines(
    names: list[str], measure: Callable[[str], float], width: float, separator: str = "  ·  ",
) -> list[str]:
    """Rozkłada ksywki w kolumnie, dzieląc samą ksywkę tylko gdy jest szersza od niej."""
    lines: list[str] = []
    for nick in names:
        if lines and measure(lines[-1] + separator + nick) <= width:
            lines[-1] += separator + nick
            continue
        if measure(nick) <= width:
            lines.append(nick)
            continue
        line = ""
        for char in nick:
            if line and measure(line + char) > width:
                lines.append(line)
                line = ""
            line += char
        lines.append(line)
    return lines


def _ranking_pages(report: _PlayerReport, width: int, capacity: int) -> list[_TableRows]:
    """Grupuje po dziesięć miejsc. Długie listy remisów łamie pomiędzy ksywkami."""
    font = tkfont.Font(family="Segoe UI", size=scale_font_size(10))
    limit = max(1, _rank_columns(width)[1] - 16)
    pages: list[_TableRows] = []
    for start in range(0, len(report.ranking), 10):
        groups = []
        for rank in report.ranking[start:start + 10]:
            lines = _rank_lines(rank.names, font.measure, limit)
            groups.append([
                [rank.place, line, rank.played, _decimal(rank.share) + "%"] for line in lines
            ])

        # W skrajnym przypadku zachowaj na stronie co najmniej jeden wiersz
        # każdego miejsca. Pozostałe ksywki trafią na kolejne strony tego samego zakresu.
        while groups:
            rows = []
            for index, group in enumerate(groups):
                available = max(1, capacity - len(rows) - (len(groups) - index - 1))
                rows.extend(group[:available])
                del group[:available]
            pages.append(rows)
            groups = [group for group in groups if group]
    return pages


def _rank_page_labels(pages: list[_TableRows]) -> list[str]:
    """Odróżnia kolejny zakres miejsc od dalszej części bardzo licznego remisu."""
    labels = []
    previous = 0
    for page in pages:
        first, last = page[0][0], page[-1][0]
        label = f"Miejsce {first}" if first == last else f"Miejsca {first}–{last}"
        if first <= previous:
            label += " (cd.)"
        elif first == 1:
            label = "TOP 10"
        labels.append(label)
        previous = last
    return labels


def _draw_report_table(
    parent: tk.Frame,
    report: _PlayerReport,
    ranking: bool,
    dark_mode: bool,
    expanded: bool,
    page_rows: _TableRows | None = None,
) -> None:
    """Pokazuje pełną stronę w powiększeniu lub przewijaną listę na małej karcie."""
    rows: _TableRows
    if ranking:
        headers = ["Miejsce", "Ksywka", "Sesje", "% udział"]
        rows = page_rows if page_rows is not None else [
            [rank.place, nick, rank.played, _decimal(rank.share) + "%"]
            for rank in report.ranking for nick in rank.names
        ]
    else:
        headers = ["Miesiąc", "Sesje", "Śr. graczy"]
        rows = [
            [month, count, _decimal(avg, 2) if avg is not None else "—"]
            for month, count, avg in report.months
        ]

    medals = (
        ("#574422", "#394659", "#56382C") if dark_mode
        else ("#FFF0C6", "#E1E9F6", "#FFE2D1")
    )
    top_ten = ("#382C46", "#41324F") if dark_mode else ("#F3EDFD", "#EDE4FA")
    best_month = max((n for month, n, _ in report.months if month != "Brak daty"), default=0)

    def _highlight(_index: int, row: list[Any]) -> str | None:
        """Wyróżnia medale, miejsca 4–10 lub najaktywniejszy miesiąc."""
        if ranking:
            place = row[0]
            if place <= 3:
                return medals[place - 1]
            return top_ten[place % 2] if place <= 10 else None
        if row[0] != "Brak daty" and row[1] == best_month:
            return "#164742" if dark_mode else "#D7F5EF"
        return None

    font = tkfont.Font(family="Segoe UI", size=scale_font_size(10), weight="bold")
    widths = [font.measure(header) + 16 for header in headers]
    widths[-1] = max(widths[-1], font.measure("100,0%") + 16)
    host = parent
    if not expanded:
        host = tk.Frame(parent, bg=parent.cget("bg"), height=213)
        host.pack(fill=tk.BOTH, expand=True, padx=16, pady=(6, 16))
        host.pack_propagate(False)
    id_col = len(headers)
    table = CTkDataTable(
        host, headers=[*headers, "ID"], col_widths=[*widths, 0],
        data=[[*row, i] for i, row in enumerate(rows)],
        edit_callback=None, id_col=id_col, hidden_cols=[id_col],
        center_cols=[0, 2, 3] if ranking else [1, 2],
        dark_mode=dark_mode, row_color_fn=_highlight, scrollable=not expanded,
    )
    if expanded:
        table.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(6, 12))
    else:
        table.pack(fill=tk.BOTH, expand=True)

    def _fit_columns(event: Any) -> None:
        """Rozdziela wolne miejsce bez obcinania wartości i nagłówków liczbowych."""
        if ranking and expanded:
            new = _rank_columns(event.width)
        else:
            new = widths.copy()
            value = min(event.width // 4, 200)
            new[-2] = max(new[-2], value)
            new[-1] = max(new[-1], value)
            new[-3] = max(new[-3], event.width - sum(new) + new[-3])
        if table.col_widths[:-1] != new:
            table.col_widths[:-1] = new
            table._update_header_layout()
            table._force_rebuild_rows()

    if table._data_canvas is not None:
        table._data_canvas.bind("<Configure>", _fit_columns, add="+")


def _render_player_report(
    parent: tk.Frame,
    report: _PlayerReport,
    key: str,
    expanded: bool,
    dark_mode: bool,
    fg: str,
    page_rows: _TableRows | None = None,
) -> None:
    """Prezentuje statystykę w karcie lub w jej powiększeniu."""
    bg = parent.cget("bg")
    _report_banner(parent, key, report, expanded)
    needs_players = key in ("gender", "frequency", "ranking")
    if not report.sessions or (needs_players and not report.ranking):
        text = "Brak sesji w tym okresie" if not report.sessions else "Brak innych uczestników"
        tk.Label(
            parent, text=text, bg=bg, fg=fg, font=("Segoe UI", scale_font_size(12)),
        ).pack(pady=32)
        return

    if key == "months":
        note = "Średnia liczba graczy na sesję, bez MG"
    elif key == "session_types":
        note = "Udział we wszystkich sesjach z wybranego okresu"
        if report.unmarked:
            note += f"\nBez oznaczenia: {report.unmarked}"
        if report.double_marked:
            note += f"\nOba oznaczenia: {report.double_marked} (liczone w obu grupach)"
    else:
        note = "Gracze i MG bez głównego użytkownika" if report.has_main_user else (
            "Wszyscy gracze i MG (brak głównego użytkownika)"
        )
        if key == "ranking":
            note += ("   ·   " if expanded else "\n") + "Udział w sesjach z wybranego okresu"

    tk.Label(
        parent, text=note, bg=bg, fg="#CBD2E0" if dark_mode else "#53617A",
        wraplength=0 if expanded else 320,
        font=("Segoe UI", scale_font_size(12 if expanded else 10)),
    ).pack(pady=(0, 4))

    if key == "gender":
        _draw_gender(parent, report.genders, fg, expanded, dark_mode)
    elif key == "frequency":
        _draw_frequency(parent, report.frequency, fg, expanded, dark_mode)
    elif key == "session_types":
        _draw_session_types(parent, report, fg, expanded, dark_mode)
    else:
        if expanded:
            _draw_report_table(parent, report, key == "ranking", dark_mode, True, page_rows)
        if key == "ranking":
            _draw_podium(parent, report, fg, expanded)
        else:
            _draw_months(parent, report, fg, expanded, dark_mode)
        if not expanded:
            _draw_report_table(parent, report, key == "ranking", dark_mode, False)


def _bind_click_recursive(
    widget: Any,
    handler: Callable[[Any], None],
    exclude: Optional[Set[Any]] = None,
) -> None:
    """Podpina LPM (rekurencyjnie) na widget i jego potomkach.

    Pomija listy wyboru i tabele (mają własną obsługę kliknięć) oraz
    widgety podane w `exclude` wraz z ich poddrzewem (używane dla fragmentów
    UI przebudowywanych dynamicznie, np. wykresu po zmianie roku).
    """
    if isinstance(widget, (ttk.Combobox, CTkDataTable)):
        return
    if exclude and widget in exclude:
        return
    try:
        widget.bind("<Button-1>", handler, add="+")
        widget.configure(cursor="hand2")
    except tk.TclError:
        pass
    for child in widget.winfo_children():  # type: ignore
        _bind_click_recursive(child, handler, exclude)


def fill_statystyki_tab(tab: Any, dark_mode: bool = False) -> None:
    """
    Wypełnia zakładkę Statystyki.

    Args:
        tab: Zakładka do wypełnienia
        dark_mode: Czy używać trybu ciemnego
    """
    # Wyczyść zakładkę
    for widget in tab.winfo_children():  # type: ignore
        widget.destroy()  # type: ignore

    # Kolory w zależności od trybu
    if dark_mode:
        bg_color = '#23272e'
        fg_color = '#f3f6fa'
        frame_bg = '#31343a'
    else:
        bg_color = '#f3f6fa'
        fg_color = '#23272e'
        frame_bg = '#ffffff'

    combo_style = "Statistics.TCombobox"
    style = ttk.Style(tab)
    style.map(
        combo_style,
        fieldbackground=[("readonly", frame_bg)],
        foreground=[("readonly", fg_color)],
        selectbackground=[("readonly", frame_bg)],
        selectforeground=[("readonly", fg_color)],
    )

    # Główny frame
    main_frame = tk.Frame(tab, bg=bg_color)  # type: ignore
    main_frame.pack(fill=tk.BOTH, expand=True)

    # Tytuł i przycisk odświeżania
    header_frame = tk.Frame(main_frame, bg=bg_color)  # type: ignore
    header_frame.pack(pady=(20, 20))

    title_label = tk.Label(
        header_frame,
        text="Statystyki i Raporty",
        font=('Segoe UI', scale_font_size(24), 'bold'),
        bg=bg_color,
        fg=fg_color,
    )
    title_label.pack(side=tk.LEFT, padx=(0, 20))

    # Przycisk odświeżania
    refresh_button = tk.Button(
        header_frame,
        text="🔄 Odśwież statystyki",
        font=('Segoe UI', scale_font_size(11), 'bold'),
        bg='#2E7D32' if not dark_mode else '#1B5E20',
        fg='white',
        activebackground='#1B5E20' if not dark_mode else '#2E7D32',
        activeforeground='white',
        relief='raised',
        cursor='hand2',
        padx=15,
        pady=8,
        command=lambda: fill_statystyki_tab(tab, dark_mode),  # type: ignore
    )
    refresh_button.pack(side=tk.LEFT)

    # Canvas z scrollbarem dla całej zawartości
    canvas_frame = tk.Frame(main_frame, bg=bg_color)  # type: ignore
    canvas_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 20))

    main_canvas = tk.Canvas(canvas_frame, bg=bg_color, highlightthickness=0)  # type: ignore
    main_scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=main_canvas.yview)  # type: ignore
    scrollable_main = tk.Frame(main_canvas, bg=bg_color)  # type: ignore

    scrollable_main.bind(
        "<Configure>", lambda e: main_canvas.configure(scrollregion=main_canvas.bbox("all"))
    )

    main_window = main_canvas.create_window((0, 0), window=scrollable_main, anchor="nw")
    main_canvas.configure(yscrollcommand=main_scrollbar.set)

    main_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
    main_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

    # Przewijanie kółkiem myszy w dowolnym miejscu zakładki (nie tylko nad paskiem bocznym).
    # Bindowanie/odbindowanie globalne przy wejściu/wyjściu kursora nad obszarem canvas_frame,
    # aby nie przechwytywać scrolla z innych zakładek/okien.
    def _on_mousewheel(event: Any) -> None:
        if main_canvas.winfo_exists():
            main_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _bind_mousewheel(_event: Any = None) -> None:
        canvas_frame.bind_all("<MouseWheel>", _on_mousewheel)

    def _unbind_mousewheel(_event: Any = None) -> None:
        canvas_frame.unbind_all("<MouseWheel>")

    canvas_frame.bind("<Enter>", _bind_mousewheel)
    canvas_frame.bind("<Leave>", _unbind_mousewheel)

    # Kontener dla siatki statystyk (3 kolumny)
    grid_container = tk.Frame(scrollable_main, bg=bg_color)  # type: ignore
    grid_container.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

    slots: list[tk.Frame] = []
    reports: Future[dict[str, _PlayerReport]] | None = None
    min_width = tkfont.Font(family="Segoe UI", size=scale_font_size(11)).measure("0" * 42)

    def _layout_cards(event: Any) -> None:
        """Rozkłada trzy karty w dostępnej szerokości, także po zmianie DPI."""
        main_canvas.itemconfigure(main_window, width=event.width)
        columns = min(3, max(1, (event.width - 20) // (min_width + 20)))
        for i, slot in enumerate(slots):
            grid_container.columnconfigure(
                i, weight=int(i < columns), uniform="cards" if i < columns else "",
            )
            grid_container.rowconfigure(i, minsize=580 if i * columns < len(slots) else 0)
            slot.grid(row=i // columns, column=i % columns, sticky="nsew", padx=8, pady=8)

    def _post_to_card(target: tk.Widget, callback: Callable[[], None]) -> None:
        """Pomija wynik, gdy w trakcie odczytu użytkownik wymienił kartę."""
        tab.after(0, lambda: callback() if target.winfo_exists() else None)

    def _open_stat_detail_dialog(
        title: str, builder: Callable[[tk.Frame, bool], None], paged: bool = False,
    ) -> None:
        """Otwiera powiększone okno pojedynczej statystyki (pełny wykres, bez przycięć)."""
        root = tab.winfo_toplevel()
        dialog = create_ctk_toplevel(root)
        dialog.title(title)
        dialog.resizable(True, True)  # odblokowuje też przycisk maksymalizacji
        dialog.transient(root)
        width, height = apply_safe_geometry(dialog, root, 1100 if paged else 1000, 820)
        dialog.after(50, lambda: enable_maximize_button(dialog))

        dialog_bg = tk.Frame(dialog, bg=bg_color)  # type: ignore
        dialog_bg.pack(fill=tk.BOTH, expand=True)

        if paged:
            dialog.minsize(min(width, 840), min(height, 710))
            detail_content = tk.Frame(dialog_bg, bg=frame_bg)
            detail_content.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
            builder(detail_content, True)
            return

        detail_canvas = tk.Canvas(dialog_bg, bg=bg_color, highlightthickness=0)  # type: ignore
        detail_scrollbar = ttk.Scrollbar(dialog_bg, orient="vertical", command=detail_canvas.yview)  # type: ignore
        detail_content = tk.Frame(detail_canvas, bg=frame_bg, relief='solid', borderwidth=1)  # type: ignore

        detail_content.bind(
            "<Configure>", lambda e: detail_canvas.configure(scrollregion=detail_canvas.bbox("all"))
        )
        window = detail_canvas.create_window((0, 0), window=detail_content, anchor="nw")
        detail_canvas.bind(
            "<Configure>", lambda e: detail_canvas.itemconfigure(window, width=e.width)
        )
        detail_canvas.configure(yscrollcommand=detail_scrollbar.set)
        detail_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=10)
        detail_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        def _on_detail_wheel(event: Any) -> None:
            if detail_canvas.winfo_exists():
                detail_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def _bind_detail_wheel(_e: Any = None) -> None:
            detail_canvas.bind_all("<MouseWheel>", _on_detail_wheel)

        def _unbind_detail_wheel(_e: Any = None) -> None:
            detail_canvas.unbind_all("<MouseWheel>")

        dialog_bg.bind("<Enter>", _bind_detail_wheel)
        dialog_bg.bind("<Leave>", _unbind_detail_wheel)
        dialog.protocol("WM_DELETE_WINDOW", lambda: (_unbind_detail_wheel(), dialog.destroy()))

        builder(detail_content, True)

    def _build_year_pie_module(parent: tk.Frame, expanded: bool = False) -> None:
        """Buduje statystykę 'Sesje wg roku' — używane dla karty i powiększonego okna."""
        title_font = 18 if expanded else 14
        body_font = 14 if expanded else 12
        small_font = 13 if expanded else 11

        def _open_dialog(_e: Any = None) -> None:
            _open_stat_detail_dialog(
                "📊 Liczba sesji RPG przeprowadzonych w poszczególnych latach",
                _build_year_pie_module,
            )

        stats_title = tk.Label(
            parent,
            text="📊 Liczba sesji RPG przeprowadzonych w poszczególnych latach",
            font=('Segoe UI', scale_font_size(title_font), 'bold'),
            bg=frame_bg,
            fg=fg_color,
            wraplength=0 if expanded else 240,
            justify='center',
        )
        stats_title.pack(pady=(15, 10))

        stats_loading_label = tk.Label(
            parent,
            text="⏳ Ładowanie danych...",
            font=('Segoe UI', scale_font_size(body_font)),
            bg=frame_bg,
            fg=fg_color,
        )
        stats_loading_label.pack(pady=30)

        def _fetch_year_stats() -> None:
            """Pobiera i agreguje dane sesji po roku w wątku tła."""
            try:
                with sqlite3.connect(get_db_path("sesje_rpg.db")) as conn:
                    c = conn.cursor()
                    c.execute("SELECT data_sesji FROM sesje_rpg")
                    rows = c.fetchall()

                year_counts: Dict[str, int] = defaultdict(int)
                for row in rows:
                    date_str = row[0]
                    if '.' in date_str:
                        parts = date_str.split('.')
                        if len(parts) == 3:
                            year_counts[parts[2]] += 1
                    elif '-' in date_str:
                        parts = date_str.split('-')
                        if len(parts) == 3:
                            year_counts[parts[0]] += 1

                sorted_years: List[str] = sorted(year_counts.keys(), reverse=True)
                _post_to_card(parent, lambda: _render_year_stats(sorted_years, year_counts))
            except Exception as exc:
                _post_to_card(parent, lambda e=exc: _show_year_stats_error(str(e)))

        def _render_year_stats(sorted_years: List[str], year_counts: Dict[str, int]) -> None:
            """Buduje wykres kołowy sesji po roku w wątku głównym."""
            stats_loading_label.destroy()
            if sorted_years:
                chart_frame = tk.Frame(parent, bg=frame_bg)  # type: ignore
                chart_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=(10, 15))

                total_sessions = sum(year_counts.values())

                colors = [
                    '#FF6384', '#36A2EB', '#FFCE56', '#4BC0C0',
                    '#9966FF', '#FF9F40', '#C9CBCF', '#FF9F40',
                ]

                years_data = list(sorted_years)
                counts_data = [year_counts[y] for y in years_data]

                legend_frame = tk.Frame(chart_frame, bg=frame_bg)  # type: ignore
                legend_frame.pack(fill=tk.X, pady=(5, 0))

                legend_inner = tk.Frame(legend_frame, bg=frame_bg)  # type: ignore
                legend_inner.pack(anchor='center')

                box_size = 24 if expanded else 20
                for idx, year in enumerate(years_data):
                    count = year_counts[year]
                    percentage = (count / total_sessions * 100) if total_sessions > 0 else 0
                    color = colors[idx % len(colors)]

                    legend_item = tk.Frame(legend_inner, bg=frame_bg)  # type: ignore
                    legend_item.pack(fill=tk.X, pady=3)

                    color_box = tk.Canvas(legend_item, width=box_size, height=box_size, bg=frame_bg, highlightthickness=0)  # type: ignore
                    color_box.create_rectangle(2, 2, box_size - 2, box_size - 2, fill=color, outline='white')
                    color_box.pack(side=tk.LEFT, padx=(0, 8))

                    legend_text = tk.Label(
                        legend_item,
                        text=f"{year}: {count} sesji ({percentage:.1f}%)",
                        font=('Segoe UI', scale_font_size(small_font)),
                        bg=frame_bg,
                        fg=fg_color,
                        anchor='w',
                    )
                    legend_text.pack(side=tk.LEFT)

                fig_size = (8.5, 7.0) if expanded else (4.2, 3.5)
                fig = Figure(figsize=fig_size, dpi=100)
                fig.patch.set_facecolor(frame_bg)
                ax = fig.add_subplot(111)
                ax.set_facecolor(frame_bg)

                wedges, texts, autotexts = ax.pie(  # type: ignore
                    counts_data,
                    labels=years_data,
                    colors=colors[: len(years_data)],
                    autopct=lambda pct: f'{pct:.1f}%' if pct > 5 else '',
                    startangle=90,
                    explode=[0.02] * len(years_data),
                    shadow=True,
                    textprops={'fontsize': scale_font_size(small_font), 'color': fg_color},
                )

                for autotext in autotexts:
                    autotext.set_color('white')
                    autotext.set_fontweight('bold')

                ax.set_title(
                    'Sesje RPG według roku',
                    fontsize=scale_font_size(small_font),
                    fontweight='bold',
                    color=fg_color,
                    pad=5,
                )

                canvas_widget = FigureCanvasTkAgg(fig, chart_frame)
                canvas_widget.draw()
                canvas_widget.get_tk_widget().pack(pady=(5, 0))

                summary_label = tk.Label(
                    parent,
                    text=f"Łącznie: {total_sessions} sesji w {len(sorted_years)} latach",
                    font=('Segoe UI', scale_font_size(body_font), 'bold'),
                    bg=frame_bg,
                    fg=fg_color,
                )
                summary_label.pack(pady=(5, 15))
            else:
                no_data_label = tk.Label(
                    parent,
                    text="Brak danych do wyświetlenia",
                    font=('Segoe UI', scale_font_size(body_font)),
                    bg=frame_bg,
                    fg=fg_color,
                )
                no_data_label.pack(pady=30)

            if not expanded:
                _bind_click_recursive(parent, _open_dialog)

        def _show_year_stats_error(msg: str) -> None:
            stats_loading_label.destroy()
            error_label = tk.Label(
                parent,
                text=f"Błąd podczas pobierania danych:\n{msg}",
                font=('Segoe UI', scale_font_size(body_font)),
                bg=frame_bg,
                fg='#CC0000',
            )
            error_label.pack(pady=30)
            if not expanded:
                _bind_click_recursive(parent, _open_dialog)

        threading.Thread(target=_fetch_year_stats, daemon=True).start()

    def _build_user_stats_module(
        parent: tk.Frame,
        expanded: bool,
        card: dict[str, str],
        open_detail: Callable[[], None],
    ) -> None:
        """Buduje statystykę 'MG vs Gracz' — używane dla karty i powiększonego okna."""
        title_font = 18 if expanded else 14
        body_font = 14 if expanded else 12
        small_font = 13 if expanded else 10

        def _open_dialog(_e: Any = None) -> None:
            open_detail()

        user_stats_title = tk.Label(
            parent,
            text="👤 Główny użytkownik: Mistrz Gry vs Gracz",
            wraplength=0 if expanded else min_width - 12,
            font=('Segoe UI', scale_font_size(title_font), 'bold'),
            bg=frame_bg,
            fg=fg_color,
        )
        user_stats_title.pack(pady=(15, 10))

        user_stats_loading_label = tk.Label(
            parent,
            text="⏳ Ładowanie danych...",
            font=('Segoe UI', scale_font_size(body_font)),
            bg=frame_bg,
            fg=fg_color,
        )
        user_stats_loading_label.pack(pady=30)

        def _parse_year(date_str: str) -> Optional[str]:
            """Wyciąga rok z daty w formacie DD.MM.YYYY lub YYYY-MM-DD."""
            if '.' in date_str:
                parts = date_str.split('.')
                if len(parts) == 3:
                    return parts[2]
            elif '-' in date_str:
                parts = date_str.split('-')
                if len(parts) == 3:
                    return parts[0]
            return None

        def _fetch_user_stats() -> None:
            """Pobiera dane głównego użytkownika (MG vs Gracz) w wątku tła."""
            try:
                with sqlite3.connect(get_db_path("gracze.db")) as conn_gracze:
                    c_gracze = conn_gracze.cursor()
                    c_gracze.execute("SELECT id, nick FROM gracze WHERE glowny_uzytkownik = 1")
                    main_user = c_gracze.fetchone()

                if not main_user:
                    _post_to_card(parent, _render_no_main_user)
                    return

                main_user_id, main_user_nick = main_user[0], main_user[1]

                with sqlite3.connect(get_db_path("sesje_rpg.db")) as conn_sesje:
                    c_sesje = conn_sesje.cursor()

                    c_sesje.execute(
                        "SELECT data_sesji FROM sesje_rpg WHERE mg_id = ?", (main_user_id,)
                    )
                    mg_sessions = c_sesje.fetchall()

                    c_sesje.execute(
                        """
                        SELECT s.data_sesji
                        FROM sesje_rpg s
                        JOIN sesje_gracze sg ON s.id = sg.sesja_id
                        WHERE sg.gracz_id = ?
                        """,
                        (main_user_id,),
                    )
                    player_sessions = c_sesje.fetchall()

                mg_by_year: Dict[str, int] = defaultdict(int)
                for row in mg_sessions:
                    year = _parse_year(row[0])
                    if year:
                        mg_by_year[year] += 1

                player_by_year: Dict[str, int] = defaultdict(int)
                for row in player_sessions:
                    year = _parse_year(row[0])
                    if year:
                        player_by_year[year] += 1

                all_years: Set[str] = set(mg_by_year.keys()) | set(player_by_year.keys())
                _post_to_card(
                    parent,
                    lambda: _render_user_stats(main_user_nick, mg_by_year, player_by_year, all_years),
                )
            except Exception as exc:
                _post_to_card(parent, lambda e=exc: _show_user_stats_error(str(e)))

        def _render_no_main_user() -> None:
            user_stats_loading_label.destroy()
            no_user_label = tk.Label(
                parent,
                text="Nie znaleziono głównego użytkownika",
                font=('Segoe UI', scale_font_size(body_font)),
                bg=frame_bg,
                fg=fg_color,
            )
            no_user_label.pack(pady=30)
            if not expanded:
                _bind_click_recursive(parent, _open_dialog)

        def _render_user_stats(
            main_user_nick: str,
            mg_by_year: Dict[str, int],
            player_by_year: Dict[str, int],
            all_years: Set[str],
        ) -> None:
            """Buduje UI (nick, wykres, lista lat) w wątku głównym."""
            user_stats_loading_label.destroy()

            if not all_years:
                no_sessions_label = tk.Label(
                    parent,
                    text=f"Główny użytkownik '{main_user_nick}' nie ma jeszcze żadnych sesji",
                    font=('Segoe UI', scale_font_size(body_font)),
                    bg=frame_bg,
                    fg=fg_color,
                )
                no_sessions_label.pack(pady=30)
                if not expanded:
                    _bind_click_recursive(parent, _open_dialog)
                return

            nick_label = tk.Label(
                parent,
                text=f"Nick: {main_user_nick}",
                font=('Segoe UI', scale_font_size(body_font), 'italic'),
                bg=frame_bg,
                fg=fg_color,
            )
            nick_label.pack(pady=(0, 10))

            year_selector_frame = tk.Frame(parent, bg=frame_bg)  # type: ignore
            year_selector_frame.pack(pady=(0, 10))

            year_label_select = tk.Label(
                year_selector_frame,
                text="Wybierz rok:",
                font=('Segoe UI', scale_font_size(small_font + 1)),
                bg=frame_bg,
                fg=fg_color,
            )
            year_label_select.pack(side=tk.LEFT, padx=(0, 10))

            sorted_years_user: List[str] = sorted(all_years, reverse=True)
            year = card["period"]
            year_var_user = tk.StringVar(value=year if year in all_years else sorted_years_user[0])
            year_combo_user = ttk.Combobox(
                year_selector_frame,
                style=combo_style,
                textvariable=year_var_user,
                values=sorted_years_user,  # type: ignore
                state='readonly',
                width=10,
                font=('Segoe UI', scale_font_size(small_font)),
            )
            year_combo_user.pack(side=tk.LEFT)

            body = parent
            if expanded:
                body = tk.Frame(parent, bg=frame_bg)
                body.pack(fill=tk.BOTH, expand=True)
            content_frame = tk.Frame(body, bg=frame_bg)
            content_frame.pack(
                side=tk.LEFT if expanded else tk.TOP, fill=tk.BOTH, expand=True,
                padx=20, pady=(0, 10),
            )

            def update_user_chart(*args: object) -> None:
                """Aktualizuje wykres po zmianie roku"""
                for widget in content_frame.winfo_children():
                    widget.destroy()

                selected_year = year_var_user.get()
                if args:
                    card["period"] = selected_year
                year_mg = mg_by_year.get(selected_year, 0)
                year_player = player_by_year.get(selected_year, 0)

                if year_mg > 0 or year_player > 0:
                    fig_size = (7.0, 6.0) if expanded else (3.5, 3)
                    fig2 = Figure(figsize=fig_size, dpi=100)
                    fig2.patch.set_facecolor(frame_bg)
                    ax2 = fig2.add_subplot(111)
                    ax2.set_facecolor(frame_bg)

                    mg_color = '#2196F3' if not dark_mode else '#64B5F6'
                    player_color = '#4CAF50' if not dark_mode else '#81C784'

                    sizes = [year_mg, year_player]
                    labels = ['MG', 'Gracz']
                    colors_pie = [mg_color, player_color]
                    explode = (0.05, 0.05)

                    wedges, texts, autotexts = ax2.pie(  # type: ignore
                        sizes,
                        labels=labels,
                        colors=colors_pie,
                        autopct=lambda pct: f'{pct:.1f}%' if pct > 0 else '',
                        startangle=90,
                        explode=explode,
                        shadow=True,
                        textprops={'fontsize': scale_font_size(small_font), 'color': fg_color},
                    )

                    for autotext in autotexts:
                        autotext.set_color('white')
                        autotext.set_fontweight('bold')

                    ax2.set_title(
                        'MG vs Gracz',
                        fontsize=scale_font_size(small_font + 1),
                        fontweight='bold',
                        color=fg_color,
                        pad=5,
                    )

                    canvas_widget2 = FigureCanvasTkAgg(fig2, content_frame)
                    canvas_widget2.draw()
                    if expanded:
                        canvas_widget2.get_tk_widget().configure(width=1, height=1)
                        canvas_widget2.get_tk_widget().pack(fill=tk.BOTH, expand=True)
                    else:
                        canvas_widget2.get_tk_widget().pack()
                else:
                    no_data_label = tk.Label(
                        content_frame,
                        text=f"Brak sesji w roku {selected_year}",
                        font=('Segoe UI', scale_font_size(small_font + 1)),
                        bg=frame_bg,
                        fg=fg_color,
                    )
                    no_data_label.pack(pady=20)

                if not expanded:
                    for child in content_frame.winfo_children():
                        _bind_click_recursive(child, _open_dialog)

            year_combo_user.bind('<<ComboboxSelected>>', update_user_chart)
            update_user_chart()

            user_results_frame = tk.Frame(body, bg=frame_bg)
            if expanded:
                user_results_frame.pack(side=tk.RIGHT, padx=24)
                pager = tk.Frame(user_results_frame, bg=frame_bg)
                pager.pack(pady=(0, 12))
                years = [
                    sorted_years_user[i:i + 10] for i in range(0, len(sorted_years_user), 10)
                ]
                labels = [
                    f"{page[0]}–{page[-1]}" if len(page) > 1 else page[0] for page in years
                ]
                table_host = tk.Frame(user_results_frame, bg=frame_bg)
                table_host.pack()

                def _show_years(index: int) -> None:
                    """Pokazuje do dziesięciu lat obok wykresu ról."""
                    for child in table_host.winfo_children():
                        child.destroy()
                    rows = []
                    for year in years[index]:
                        mg = mg_by_year[year]
                        player = player_by_year[year]
                        total = mg + player
                        rows.append([
                            year, f"{mg} ({_decimal(100 * mg / total)}%)",
                            f"{player} ({_decimal(100 * player / total)}%)",
                        ])
                    CTkDataTable(
                        table_host, headers=["Rok", "MG", "Gracz"],
                        col_widths=[80, 160, 160], data=rows, edit_callback=None,
                        center_cols=[0, 1, 2], dark_mode=dark_mode, scrollable=False,
                    ).pack()

                _page_selector(pager, labels, _show_years, fg_color, "#1565C0")
            else:
                user_results_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=(0, 15))

                user_canvas = tk.Canvas(
                    user_results_frame, bg=frame_bg, highlightthickness=0, height=150,
                )
                user_scrollbar = ttk.Scrollbar(
                    user_results_frame, orient="vertical", command=user_canvas.yview,
                )
                user_scrollable_frame = tk.Frame(user_canvas, bg=frame_bg)

                user_scrollable_frame.bind(
                    "<Configure>",
                    lambda e: user_canvas.configure(scrollregion=user_canvas.bbox("all")),
                )

                user_canvas.create_window((0, 0), window=user_scrollable_frame, anchor="nw")
                user_canvas.configure(yscrollcommand=user_scrollbar.set)

                user_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
                user_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

                for year in sorted_years_user:
                    mg_count = mg_by_year[year]
                    player_count = player_by_year[year]
                    year_total = mg_count + player_count
                    mg_pct = (mg_count / year_total * 100) if year_total > 0 else 0
                    player_pct = (player_count / year_total * 100) if year_total > 0 else 0

                    year_frame = tk.Frame(user_scrollable_frame, bg=frame_bg)
                    year_frame.pack(fill=tk.X, pady=2, padx=5)

                    year_label = tk.Label(
                        year_frame,
                        text=f"{year}:",
                        font=('Segoe UI', scale_font_size(small_font + 1), 'bold'),
                        bg=frame_bg,
                        fg=fg_color,
                        width=6,
                        anchor='w',
                    )
                    year_label.pack(side=tk.LEFT, padx=(0, 5))

                    mg_label = tk.Label(
                        year_frame,
                        text=f"🎲 MG: {mg_count} ({mg_pct:.1f}%)",
                        font=('Segoe UI', scale_font_size(small_font)),
                        bg=frame_bg,
                        fg='#2196F3' if not dark_mode else '#64B5F6',
                        width=16,
                        anchor='w',
                    )
                    mg_label.pack(side=tk.LEFT, padx=(0, 5))

                    player_label = tk.Label(
                        year_frame,
                        text=f"👥 Gracz: {player_count} ({player_pct:.1f}%)",
                        font=('Segoe UI', scale_font_size(small_font)),
                        bg=frame_bg,
                        fg='#4CAF50' if not dark_mode else '#81C784',
                        width=18,
                        anchor='w',
                    )
                    player_label.pack(side=tk.LEFT)

            total_mg_all = sum(mg_by_year.values())
            total_player_all = sum(player_by_year.values())
            summary_user_label = tk.Label(
                parent,
                text=(
                    f"Łącznie: {total_mg_all} sesji jako MG,"
                    f" {total_player_all} sesji jako Gracz"
                ),
                wraplength=0 if expanded else min_width - 12,
                font=('Segoe UI', scale_font_size(body_font), 'bold'),
                bg=frame_bg,
                fg=fg_color,
            )
            summary_user_label.pack(pady=(5, 15))

            if not expanded:
                _bind_click_recursive(parent, _open_dialog, exclude={content_frame})

        def _show_user_stats_error(msg: str) -> None:
            user_stats_loading_label.destroy()
            user_error_label = tk.Label(
                parent,
                text=f"Błąd podczas pobierania danych:\n{msg}",
                font=('Segoe UI', scale_font_size(body_font)),
                bg=frame_bg,
                fg='#CC0000',
            )
            user_error_label.pack(pady=30)
            if not expanded:
                _bind_click_recursive(parent, _open_dialog)

        threading.Thread(target=_fetch_user_stats, daemon=True).start()

    def _build_system_sessions_module(
        parent: tk.Frame,
        expanded: bool,
        card: dict[str, str],
        open_detail: Callable[[], None],
    ) -> None:
        """Buduje statystykę 'Systemy RPG: ilość sesji' — dla karty i powiększonego okna."""
        title_font = 18 if expanded else 14
        body_font = 14 if expanded else 11
        small_font = 13 if expanded else 10

        def _open_dialog(_e: Any = None) -> None:
            open_detail()

        system_sessions_title = tk.Label(
            parent,
            text="🎮 Systemy RPG: Ilość sesji",
            font=('Segoe UI', scale_font_size(title_font), 'bold'),
            bg=frame_bg,
            fg=fg_color,
        )
        system_sessions_title.pack(pady=(15, 10))

        year_selector_frame = tk.Frame(parent, bg=frame_bg)  # type: ignore
        year_selector_frame.pack(pady=(0, 10))

        year_label = tk.Label(
            year_selector_frame,
            text="Wybierz rok:",
            font=('Segoe UI', scale_font_size(small_font + 1)),
            bg=frame_bg,
            fg=fg_color,
        )
        year_label.pack(side=tk.LEFT, padx=(0, 10))

        try:
            with sqlite3.connect(get_db_path("sesje_rpg.db")) as conn_years:
                c_years = conn_years.cursor()
                c_years.execute(
                    "SELECT DISTINCT data_sesji FROM sesje_rpg ORDER BY data_sesji DESC"
                )
                all_dates = c_years.fetchall()

            available_years: Set[str] = set()
            for row in all_dates:
                date_str = row[0]
                if '.' in date_str:
                    parts = date_str.split('.')
                    if len(parts) == 3:
                        available_years.add(parts[2])
                elif '-' in date_str:
                    parts = date_str.split('-')
                    if len(parts) == 3:
                        available_years.add(parts[0])

            sorted_years_list = sorted(available_years, reverse=True)

            if not sorted_years_list:
                no_years_label = tk.Label(
                    parent,
                    text="Brak danych o sesjach",
                    font=('Segoe UI', scale_font_size(body_font)),
                    bg=frame_bg,
                    fg=fg_color,
                )
                no_years_label.pack(pady=30)
                if not expanded:
                    _bind_click_recursive(parent, _open_dialog)
                return

            year = card["period"]
            year_var = tk.StringVar(
                value=year if year in available_years else sorted_years_list[0]
            )
            year_combo = ttk.Combobox(
                year_selector_frame,
                style=combo_style,
                textvariable=year_var,
                values=sorted_years_list,
                state="readonly",
                width=10,
                font=('Segoe UI', scale_font_size(small_font)),
            )
            year_combo.pack(side=tk.LEFT)

            chart_system_frame = tk.Frame(parent, bg=frame_bg)  # type: ignore
            if not expanded:
                chart_system_frame.pack_propagate(False)  # nie pozwól canvas rozciągać ramki
            chart_system_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=(10, 15))

            if not expanded:
                _bind_click_recursive(parent, _open_dialog)

            def update_system_chart(*args: object) -> None:
                """Aktualizuje wykres po zmianie roku"""
                for widget in chart_system_frame.winfo_children():
                    widget.destroy()

                selected_year = year_var.get()
                if args:
                    card["period"] = selected_year

                def _fetch() -> None:
                    """Pobiera dane SQL w wątku tła, naprawia N+1 query."""
                    try:
                        with sqlite3.connect(get_db_path("sesje_rpg.db")) as _conn_s:
                            _conn_s.row_factory = sqlite3.Row
                            _c_s = _conn_s.cursor()
                            _c_s.execute(
                                "SELECT system_id FROM sesje_rpg WHERE data_sesji LIKE ?",
                                (f"%{selected_year}%",),
                            )
                            sessions_data = _c_s.fetchall()

                        system_id_counts: Dict[int, int] = defaultdict(int)
                        for row in sessions_data:
                            if row[0]:
                                system_id_counts[row[0]] += 1

                        sorted_result: Optional[List] = None
                        if system_id_counts:
                            ids_ph = ",".join("?" * len(system_id_counts))
                            with sqlite3.connect(get_db_path("systemy_rpg.db")) as _conn_sys:
                                _conn_sys.row_factory = sqlite3.Row
                                _c_sys = _conn_sys.cursor()
                                _c_sys.execute(
                                    f"SELECT id, nazwa FROM systemy_gry"
                                    f" WHERE id IN ({ids_ph})",
                                    list(system_id_counts.keys()),
                                )
                                names_map = {row[0]: row[1] for row in _c_sys.fetchall()}

                            system_counts_map = {
                                names_map.get(sid, f"System ID {sid}"): cnt
                                for sid, cnt in system_id_counts.items()
                            }
                            sorted_result = sorted(
                                system_counts_map.items(),
                                key=lambda x: x[1],
                                reverse=True,
                            )

                        _post_to_card(chart_system_frame, lambda: _render(sorted_result))
                    except Exception as exc:
                        _post_to_card(chart_system_frame, lambda e=exc: _show_error(str(e)))

                def _render(sorted_systems: Optional[List]) -> None:
                    """Buduje wykres w wątku głównym."""
                    for widget in chart_system_frame.winfo_children():
                        widget.destroy()
                    chart_system_frame.update_idletasks()
                    if sorted_systems:
                        systems = [s[0] for s in reversed(sorted_systems)]
                        counts = [s[1] for s in reversed(sorted_systems)]
                        colors_bar = [
                            '#FF6384', '#36A2EB', '#FFCE56', '#4BC0C0',
                            '#9966FF', '#FF9F40', '#C9CBCF', '#8B5CF6',
                        ]
                        bar_colors = [
                            colors_bar[i % len(colors_bar)] for i in range(len(systems))
                        ]

                        if expanded:
                            # Wysokość figury skalowana do liczby systemów zamiast
                            # dopasowania do stałej ramki — bez przycinania/nakładania
                            # etykiet przy dużej liczbie zagregowanych danych.
                            _fig_w = 9.0
                            _fig_h = max(4.0, 0.45 * len(systems) + 1.5)
                        else:
                            _avail_w = max(chart_system_frame.winfo_width(), 400)
                            _avail_h = max(chart_system_frame.winfo_height(), 300)
                            _dpi = 100
                            _fig_w = _avail_w / _dpi
                            _fig_h = max(2.5, (_avail_h - 40) / _dpi)

                        fig3 = Figure(figsize=(_fig_w, _fig_h), dpi=100)
                        fig3.patch.set_facecolor(frame_bg)
                        ax3 = fig3.add_subplot(111)
                        ax3.set_facecolor(frame_bg)
                        y_pos = range(len(systems))
                        bars = ax3.barh(
                            y_pos, counts, color=bar_colors, edgecolor='white', linewidth=1.5
                        )
                        ax3.set_yticks(y_pos)
                        ax3.set_yticklabels(
                            systems, fontsize=scale_font_size(small_font - 1), color=fg_color
                        )
                        ax3.set_xlabel(
                            'Ilość sesji',
                            fontsize=scale_font_size(small_font),
                            color=fg_color,
                            fontweight='bold',
                        )
                        # Tytuł przez suptitle — zawsze wyśrodkowany względem figury,
                        # nie względem osi (oś jest przesunięta w lewo przez długie etykiety Y)
                        fig3.suptitle(
                            f'Sesje według systemów w {selected_year}',
                            fontsize=scale_font_size(small_font + 1),
                            fontweight='bold',
                            color=fg_color,
                            x=0.5,
                            y=0.98,
                        )
                        ax3.tick_params(axis='x', colors=fg_color)
                        ax3.tick_params(axis='y', colors=fg_color)
                        ax3.spines['bottom'].set_color(fg_color)
                        ax3.spines['left'].set_color(fg_color)
                        ax3.spines['top'].set_visible(False)
                        ax3.spines['right'].set_visible(False)
                        for _i, (bar, count) in enumerate(zip(bars, counts)):
                            width = bar.get_width()
                            ax3.text(
                                width + 0.1,
                                bar.get_y() + bar.get_height() / 2,
                                str(count),
                                ha='left',
                                va='center',
                                fontweight='bold',
                                fontsize=scale_font_size(small_font - 1),
                                color=fg_color,
                            )
                        # rect zostawia miejsce u góry dla suptitle
                        fig3.tight_layout(rect=(0, 0, 1, 0.93))
                        total_system_sessions = sum(counts)
                        summary_system_label = tk.Label(
                            chart_system_frame,
                            text=(
                                f"Łącznie: {total_system_sessions} sesji"
                                f" w {len(systems)} systemach"
                            ),
                            font=('Segoe UI', scale_font_size(body_font), 'bold'),
                            bg=frame_bg,
                            fg=fg_color,
                        )
                        summary_system_label.pack(side=tk.BOTTOM, pady=(5, 10))
                        canvas_widget3 = FigureCanvasTkAgg(fig3, chart_system_frame)
                        canvas_widget3.draw()
                        if expanded:
                            # Bez fill/expand — figura ma naturalny rozmiar, nadmiar
                            # przewija zewnętrzny scroll okna szczegółów.
                            canvas_widget3.get_tk_widget().pack(pady=(0, 10))
                        else:
                            canvas_widget3.get_tk_widget().pack(fill=tk.BOTH, expand=True)
                    else:
                        no_data_system_label = tk.Label(
                            chart_system_frame,
                            text=f"Brak sesji w roku {selected_year}",
                            font=('Segoe UI', scale_font_size(body_font)),
                            bg=frame_bg,
                            fg=fg_color,
                        )
                        no_data_system_label.pack(pady=30)

                    if not expanded:
                        for child in chart_system_frame.winfo_children():
                            _bind_click_recursive(child, _open_dialog)

                def _show_error(msg: str) -> None:
                    for widget in chart_system_frame.winfo_children():
                        widget.destroy()
                    error_system_label = tk.Label(
                        chart_system_frame,
                        text=f"Błąd: {msg}",
                        font=('Segoe UI', scale_font_size(small_font)),
                        bg=frame_bg,
                        fg='#CC0000',
                    )
                    error_system_label.pack(pady=30)
                    if not expanded:
                        for child in chart_system_frame.winfo_children():
                            _bind_click_recursive(child, _open_dialog)

                threading.Thread(target=_fetch, daemon=True).start()

            year_var.trace_add('write', update_system_chart)
            update_system_chart()  # Inicjalne wywołanie

        except Exception as e:
            system_error_label = tk.Label(
                parent,
                text=f"Błąd podczas pobierania danych:\n{str(e)}",
                font=('Segoe UI', scale_font_size(body_font)),
                bg=frame_bg,
                fg='#CC0000',
            )
            system_error_label.pack(pady=30)
            if not expanded:
                _bind_click_recursive(parent, _open_dialog)

    def _build_player_module(
        parent: tk.Frame,
        expanded: bool,
        card: dict[str, str],
        open_detail: Callable[[], None],
    ) -> None:
        """Współdzieli odczyt danych między nowymi kartami do odświeżenia zakładki."""
        nonlocal reports
        if reports is None:
            reports = _REPORT_WORKER.submit(_load_player_reports)
        future = reports
        key = card["stat"]
        paged = expanded and key in _FIXED_REPORTS
        if expanded and not paged:
            tk.Label(
                parent, text=_CARD_NAMES[key], bg=frame_bg, fg=fg_color,
                font=("Segoe UI", scale_font_size(18), "bold"),
            ).pack(pady=(15, 5))
        loading = tk.Label(
            parent, text="Ładowanie danych…", bg=frame_bg, fg=fg_color,
            font=("Segoe UI", scale_font_size(11)),
        )
        loading.pack(pady=25)

        def _show_results() -> None:
            """Odbiera wynik w wątku Tk, o ile dana karta wciąż jest otwarta."""
            if not parent.winfo_exists():
                return
            if not future.done():
                tab.after(40, _show_results)
                return
            try:
                data = future.result()
            except Exception as exc:
                _log.exception("Nie udało się obliczyć statystyk graczy")
                loading.configure(text=f"Błąd odczytu danych:\n{exc}", wraplength=300)
                return

            loading.destroy()
            controls = tk.Frame(parent, bg=frame_bg)
            controls.pack(pady=(14, 8), padx=16, fill=tk.X if paged else tk.NONE)
            if paged:
                tk.Label(
                    controls, text=_CARD_NAMES[key], bg=frame_bg, fg=fg_color,
                    font=("Segoe UI", scale_font_size(17), "bold"),
                ).pack(side=tk.LEFT, padx=(0, 30))
            pager = tk.Frame(controls, bg=frame_bg)
            if paged:
                pager.pack(side=tk.RIGHT)
            font = ("Segoe UI", scale_font_size(13 if expanded else 11))
            tk.Label(controls, text="Okres", bg=frame_bg, fg=fg_color, font=font).pack(
                side=tk.LEFT, padx=(0, 10),
            )
            periods = list(data)
            combo = ttk.Combobox(
                controls, values=periods, state="readonly", width=16, font=font, style=combo_style,
            )
            combo.set(card["period"] if card["period"] in data else periods[0])
            combo.pack(side=tk.LEFT)
            content = tk.Frame(parent, bg=frame_bg)
            content.pack(fill=tk.BOTH, expand=True)
            rank_page = 0
            first_layout = True

            def _show(report: _PlayerReport, rows: _TableRows | None = None) -> None:
                """Rysuje tylko bieżącą stronę, razem z jej podsumowaniem."""
                for child in content.winfo_children():
                    child.destroy()
                _render_player_report(
                    content, report, key, expanded, dark_mode, fg_color, rows,
                )
                if not expanded:
                    for child in content.winfo_children():
                        _bind_click_recursive(child, lambda _e: open_detail())

            def _update_period(_event: Any = None) -> None:
                """Zmienia okres na tej karcie bez ponownego odpytywania bazy."""
                nonlocal rank_page, first_layout
                period = combo.get()
                if _event is not None:
                    card["period"] = period
                    rank_page = 0
                report = data[period]
                if not paged:
                    _show(report)
                    return
                accent = _REPORT_COLORS[key][0]
                if key == "months" and period == _ALL_YEARS and report.sessions:
                    labels = sorted(year for year in data if year != _ALL_YEARS)
                    years = [data[year] for year in labels]
                    if report.months[-1][0] == "Brak daty":
                        missing = report.months[-1]
                        labels.append(missing[0])
                        years.append(replace(
                            report, sessions=missing[1], average=missing[2] or 0, months=[missing],
                        ))
                    _page_selector(pager, labels, lambda i: _show(years[i]), fg_color, accent)
                elif key == "ranking" and report.ranking:
                    # Pozostaw miejsce na baner, opis i podium. W wyższym oknie
                    # przydziel dodatkowe wiersze osobom na tych samych miejscach.
                    capacity = CTkDataTable.rows_that_fit(content.winfo_height() - 310)
                    pages = _ranking_pages(report, content.winfo_width() - 32, max(12, capacity))
                    if first_layout and len(pages) > 1 and pages[1][0][0] <= 10:
                        # Tylko przy otwieraniu. Późniejsze zmiany rozmiaru należą do użytkownika.
                        apply_safe_geometry(
                            content.winfo_toplevel(), tab.winfo_toplevel(), 1600, 960,
                        )
                    first_layout = False
                    labels = _rank_page_labels(pages)

                    def _show_ranks(index: int) -> None:
                        """Zachowuje bieżącą stronę przy zmianie rozmiaru okna."""
                        nonlocal rank_page
                        rank_page = index
                        _show(report, pages[index])

                    _page_selector(
                        pager, labels, _show_ranks, fg_color, accent, rank_page,
                    )
                else:
                    _page_selector(pager, [], lambda i: _show(report), fg_color, accent)

            combo.bind("<<ComboboxSelected>>", _update_period)
            if paged and key == "ranking":
                pending: str | None = None

                def _resize(_event: Any) -> None:
                    """Ponownie łamie długie listy ksywek po zmianie rozmiaru okna."""
                    nonlocal pending
                    if pending is not None:
                        content.after_cancel(pending)
                    pending = content.after(100, _update_period)

                content.bind("<Configure>", _resize)
            else:
                _update_period()

        _show_results()

    def _mount_slot(index: int, card: dict[str, str]) -> None:
        """Tworzy niezależny wybór statystyki i obszar zawartości jednej karty."""
        slot = tk.Frame(grid_container, bg=frame_bg, relief="solid", borderwidth=1)
        slots.append(slot)
        slot.grid(row=0, column=index, sticky="nsew", padx=8, pady=8)
        controls = tk.Frame(slot, bg=frame_bg)
        controls.pack(fill=tk.X, padx=12, pady=(12, 8))
        selector = ttk.Combobox(
            controls, state="readonly", values=list(_CARD_NAMES.values()), width=18,
            font=("Segoe UI", scale_font_size(11), "bold"), style=combo_style,
        )
        selector.set(_CARD_NAMES[card["stat"]])

        def _build(parent: tk.Frame, expanded: bool = False) -> None:
            """Używa tego samego widoku dla karty i okna szczegółów."""
            state = card.copy() if expanded else card
            key = state["stat"]
            if key == "years":
                _build_year_pie_module(parent, expanded)
            elif key == "roles":
                _build_user_stats_module(parent, expanded, state, _open)
            elif key == "systems":
                _build_system_sessions_module(parent, expanded, state, _open)
            else:
                _build_player_module(parent, expanded, state, _open)

        def _open() -> None:
            """Otwiera szczegóły bieżącej statystyki z wybranym okresem."""
            key = card["stat"]
            _open_stat_detail_dialog(
                _CARD_NAMES[key], _build, paged=key in _FIXED_REPORTS,
            )

        expand_button = tk.Button(
            controls, text="Powiększ", command=_open, relief="flat", cursor="hand2",
            fg="white", activeforeground="white",
            font=("Segoe UI", scale_font_size(10)), padx=10, pady=3,
        )
        expand_button.pack(side=tk.RIGHT, padx=(8, 0))
        selector.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Separator(slot).pack(fill=tk.X, padx=12)
        body = tk.Frame(slot, bg=frame_bg)
        body.pack(fill=tk.BOTH, expand=True)

        def _select(_event: Any = None) -> None:
            """Wymienia tylko zawartość wskazanej karty."""
            card["stat"] = list(_CARD_NAMES)[selector.current()]
            colors = _REPORT_COLORS.get(card["stat"])
            if colors:
                slot.configure(
                    borderwidth=0, highlightthickness=1,
                    highlightbackground="#525967" if dark_mode else "#CBD4E4",
                )
                expand_button.configure(bg=colors[0], activebackground=colors[1])
            else:
                slot.configure(borderwidth=1, highlightthickness=0)
                expand_button.configure(
                    bg="#205E9E" if dark_mode else "#1565C0", activebackground="#134C88",
                )
            for child in body.winfo_children():
                child.destroy()
            parent = tk.Frame(body, bg=frame_bg)
            parent.pack(fill=tk.BOTH, expand=True)
            _build(parent)

        selector.bind("<<ComboboxSelected>>", _select)
        _select()

    for index, card in enumerate(active_cards):
        _mount_slot(index, card)
    main_canvas.bind("<Configure>", _layout_cards)
