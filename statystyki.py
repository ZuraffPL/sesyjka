import logging
import sqlite3
import threading
import tkinter as tk
import tkinter.font as tkfont
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime
from math import cos, pi, sin
from tkinter import ttk  # type: ignore
from typing import Any, Callable, Dict, List, Literal, Optional, Set

import matplotlib

matplotlib.use('TkAgg')  # Backend dla tkinter
import matplotlib.pyplot as plt  # type: ignore
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg  # type: ignore
from matplotlib.figure import Figure  # type: ignore
from matplotlib.patches import Circle, Ellipse, Polygon, Rectangle, Wedge
from matplotlib.ticker import MaxNLocator
from database_manager import get_db_path
from font_scaling import get_font_scale_factor, scale_font_size
from ctk_table import CTkDataTable, ColumnColors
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
    "titles": "Przygody i kampanie",
    "campaigns": "Najdłuższe kampanie",
}
_DEFAULT_CARDS = ("years", "roles", "systems")
_TITLE_SORTS = {"sessions": "Liczba sesji", "adventures": "Liczba przygód"}
_COMPARISON_METRICS = {
    "years": {"sessions": "Liczba sesji", "share": "Udział w całości"},
    "roles": {"sessions": "Liczba sesji", "share": "Udział w rolach"},
    "systems": {"sessions": "Liczba sesji", "share": "Udział w sesjach"},
    "gender": {"people": "Liczba osób", "share": "Udział wśród osób"},
    "months": {"sessions": "Liczba sesji", "average": "Średnia graczy na sesję"},
    "frequency": {"people": "Liczba osób", "share": "Udział wśród osób"},
    "ranking": {
        "sessions": "Liczba sesji", "place": "Miejsce w rankingu", "share": "Udział w sesjach",
    },
    "session_types": {"sessions": "Liczba sesji", "share": "Udział w sesjach"},
    "titles": {
        "adventures": "Różne przygody łącznie",
        "one_shots": "Różne jednostrzały",
        "campaigns": "Różne kampanie",
        "sessions": "Wszystkie sesje",
        "one_shot_sessions": "Sesje jednostrzałowe",
        "campaign_sessions": "Sesje kampanii",
        "untitled": "Sesje bez tytułu",
    },
    "campaigns": {"sessions": "Liczba sesji", "place": "Miejsce w rankingu"},
}
_COMPARISON_HEADERS = {
    "years": "Wynik", "roles": "Rola", "systems": "System", "gender": "Płeć",
    "months": "Miesiąc", "frequency": "Sesje", "ranking": "Gracz",
    "session_types": "Typ sesji", "titles": "System", "campaigns": "Kampania · system",
}
_FIXED_REPORTS = ("months", "ranking", "roles", "session_types", "titles", "campaigns")
_REPORT_COLORS = {
    "gender": ("#5837A2", "#7853CB"),
    "months": ("#07596B", "#0B8787"),
    "frequency": ("#27468C", "#3869BE"),
    "ranking": ("#63346B", "#A34A70"),
    "session_types": ("#38417E", "#6260BB"),
    "titles": ("#374478", "#5665AA"),
    "campaigns": ("#255455", "#307C79"),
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
        if card.get("title_sort") == "adventures":
            active_cards[index]["title_sort"] = "adventures"
        if card.get("view") == "compare":
            active_cards[index]["view"] = "compare"
        for option in ("base_year", "target_year", "metric"):
            if isinstance(card.get(option), str):
                active_cards[index][option] = card[option]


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
    roles: dict[str, int]
    people: dict[int, tuple[str, int]]


def _session_month(value: str) -> tuple[str, int]:
    """Rozpoznaje daty bieżące i historyczne. Brak daty nie wyklucza sesji z całości."""
    try:
        fmt = "%d.%m.%Y" if "." in value else "%Y-%m-%d"
        date = datetime.strptime(value, fmt)
        return str(date.year), date.month
    except ValueError:
        return "", 0


@dataclass
class _Campaign:
    """Jedna kampania w konkretnym systemie i okresie."""

    title: str
    system: str
    sessions: int = 0
    place: int = 0


@dataclass
class _SystemTitles:
    """Różne tytuły w jednym systemie i okresie, niezależnie od liczby spotkań."""

    name: str
    system_id: int
    sessions: int = 0
    one_shot_sessions: int = 0
    campaign_sessions: int = 0
    one_shots: set[str] = field(default_factory=set)
    campaigns: dict[str, _Campaign] = field(default_factory=dict)
    untitled: int = 0

    @property
    def adventures(self) -> int:
        """Łączna liczba różnych jednostrzałów i kampanii z tytułem."""
        return len(self.one_shots) + len(self.campaigns)


@dataclass
class _TitleReport:
    """Dwa zestawienia z tego samego odczytu sesji za wybrany okres."""

    systems: list[_SystemTitles]
    ranking: list[_Campaign]
    ranked_sessions: int
    missing_titles: int


def _rank_campaigns(systems: list[_SystemTitles]) -> list[_Campaign]:
    """Porządkuje kampanie według liczby sesji i nadaje wspólne miejsca przy remisach."""
    ranking = sorted(
        (c for system in systems for c in system.campaigns.values()),
        key=lambda c: (-c.sessions, pl_sort_key(c.title), pl_sort_key(c.system)),
    )
    place = previous = 0
    for campaign in ranking:
        if campaign.sessions != previous:
            place += 1
            previous = campaign.sessions
        campaign.place = place
    return ranking


def _build_title_reports(
    systems: dict[int, str], sessions: Iterable[sqlite3.Row],
) -> dict[str, _TitleReport]:
    """Zlicza tytuły osobno dla każdego roku oraz w całej bazie, bez sumowania lat."""
    by_period: dict[str, dict[int, _SystemTitles]] = defaultdict(dict)
    name_counts = Counter(systems.values())
    for session in sessions:
        sid = session["system_id"]
        year, _ = _session_month(session["data_sesji"] or "")
        # Tytuł odcinka kampanii nie jest tytułem jednostrzału.
        one_shot = session["jednostrzal"] == 1
        campaign = session["kampania"] == 1
        adventure = " ".join((session["tytul_przygody"] or "").split()).casefold()
        title = " ".join((session["tytul_kampanii"] or "").split())
        series = title.casefold()
        for period in (_ALL_YEARS, year):
            if not period:
                continue
            results = by_period[period]
            if sid not in results:
                name = systems.get(sid, f"System ID {sid}")
                if name_counts[name] > 1:
                    name = f"{name} (ID {sid})"
                results[sid] = _SystemTitles(name, sid)
            system = results[sid]
            system.sessions += 1
            system.one_shot_sessions += int(one_shot)
            system.campaign_sessions += int(campaign)
            if one_shot and adventure:
                system.one_shots.add(adventure)
            if campaign and series:
                if series not in system.campaigns:
                    system.campaigns[series] = _Campaign(title, system.name)
                system.campaigns[series].sessions += 1
            if (one_shot and not adventure) or (campaign and not series):
                system.untitled += 1

    years = sorted((p for p in by_period if p != _ALL_YEARS), reverse=True)
    reports: dict[str, _TitleReport] = {}
    for period in [*years, _ALL_YEARS]:
        ordered = sorted(
            by_period[period].values(), key=lambda s: (-s.sessions, pl_sort_key(s.name)),
        )
        ranking = _rank_campaigns(ordered)
        ranked = sum(c.sessions for c in ranking)
        reports[period] = _TitleReport(
            systems=ordered, ranking=ranking, ranked_sessions=ranked,
            missing_titles=sum(s.campaign_sessions for s in ordered) - ranked,
        )
    return reports


def _load_title_reports() -> dict[str, _TitleReport]:
    """Odczytuje dane w tle po wybraniu zestawienia tytułów lub rankingu kampanii."""
    with closing(sqlite3.connect(get_db_path("systemy_rpg.db"))) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        systems = {row["id"]: row["nazwa"] for row in conn.execute(
            "SELECT id, nazwa FROM systemy_gry"
        )}
    with closing(sqlite3.connect(get_db_path("sesje_rpg.db"))) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        sessions = conn.execute(
            "SELECT system_id, data_sesji, jednostrzal, kampania, "
            "tytul_przygody, tytul_kampanii FROM sesje_rpg"
        )
        return _build_title_reports(systems, sessions)


def _build_player_reports(
    players: dict[int, tuple[str, str]],
    main_users: set[int],
    sessions: Iterable[sqlite3.Row],
    participants: dict[int, set[int]],
) -> dict[str, _PlayerReport]:
    """Liczy wyniki dla lat i całej bazy po ID, bez sumowania unikalnych osób z lat."""
    appearances: dict[str, Counter[int]] = defaultdict(Counter)
    types: dict[str, Counter[tuple[bool, bool]]] = defaultdict(Counter)
    roles: dict[str, Counter[str]] = defaultdict(Counter)
    main_id = min(main_users, default=None)
    sessions_by_month: Counter[tuple[str, int]] = Counter()
    players_by_month: Counter[tuple[str, int]] = Counter()
    for session in sessions:
        month = _session_month(session["data_sesji"] or "")
        sessions_by_month[month] += 1
        players_by_month[month] += session["liczba_graczy"]
        players_in_session = participants.get(session["id"], set())
        people = players_in_session - main_users
        gm = session["mg_id"]
        if gm is not None and gm not in main_users:
            people.add(gm)
        flags = (session["jednostrzal"] == 1, session["kampania"] == 1)
        for period in (_ALL_YEARS, month[0]):
            if period:
                appearances[period].update(people)
                types[period][flags] += 1
                if main_id is not None:
                    roles[period]["Mistrz Gry"] += int(gm == main_id)
                    roles[period]["Gracz"] += int(main_id in players_in_session)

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
        people_by_id: dict[int, tuple[str, int]] = {}
        for pid, played in counts.items():
            nick, gender = players.get(pid, (f"Gracz ID {pid}", "Brak danych"))
            people_by_id[pid] = (nick, played)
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
            roles=dict(roles[period]),
            people=people_by_id,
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


@dataclass(frozen=True)
class _ComparisonRow:
    """Wartości w obu latach. Brak średniej lub miejsca różni się od zera."""

    name: str
    base: float | None
    target: float | None


def _share(count: int, total: int) -> float | None:
    """Zwraca udział procentowy tylko dla niepustej grupy."""
    return 100 * count / total if total else None


def _compare_players(
    key: str, metric: str, base: _PlayerReport, target: _PlayerReport, all_sessions: int,
) -> list[_ComparisonRow]:
    """Zestawia te same miesiące, grupy lub osoby z dwóch lat, łącząc graczy po ID."""
    if key == "years":
        if metric == "share":
            return [_ComparisonRow(
                "Sesje", _share(base.sessions, all_sessions),
                _share(target.sessions, all_sessions),
            )]
        return [_ComparisonRow("Sesje", base.sessions, target.sessions)]
    if key == "months":
        return [
            _ComparisonRow(a[0], a[2], b[2]) if metric == "average"
            else _ComparisonRow(a[0], a[1], b[1])
            for a, b in zip(base.months, target.months)
        ]
    if key == "ranking":
        names = {pid: nick for pid, (nick, _) in (base.people | target.people).items()}
        duplicates = Counter(names.values())

        def _values(report: _PlayerReport) -> dict[int, float]:
            """Odwzorowuje miejsce z uwzględnieniem remisów lub wynik każdego gracza."""
            ranks = {rank.played: rank for rank in report.ranking}
            values: dict[int, float] = {}
            for pid, (_, count) in report.people.items():
                rank = ranks[count]
                values[pid] = {"place": rank.place, "share": rank.share, "sessions": count}[metric]
            return values

        first, second = _values(base), _values(target)
        missing = None if metric == "place" else 0
        return [
            _ComparisonRow(
                f"{nick} (ID {pid})" if duplicates[nick] > 1 else nick,
                first.get(pid, missing), second.get(pid, missing),
            )
            for pid, nick in names.items()
        ]

    if key == "roles":
        first_counts, second_counts = base.roles, target.roles
    elif key == "gender":
        first_counts, second_counts = base.genders, target.genders
    elif key == "frequency":
        first_counts, second_counts = base.frequency, target.frequency
    else:
        first_counts, second_counts = base.session_types.copy(), target.session_types.copy()
        if base.unmarked or target.unmarked:
            first_counts["Bez oznaczenia"] = base.unmarked
            second_counts["Bez oznaczenia"] = target.unmarked
        if base.double_marked or target.double_marked:
            first_counts["Oba oznaczenia"] = base.double_marked
            second_counts["Oba oznaczenia"] = target.double_marked

    # Sesja z oboma oznaczeniami wchodzi do obu typów, ale tylko raz do mianownika.
    total_a = base.sessions if key == "session_types" else sum(first_counts.values())
    total_b = target.sessions if key == "session_types" else sum(second_counts.values())
    rows: list[_ComparisonRow] = []
    for name in first_counts | second_counts:
        a, b = first_counts.get(name, 0), second_counts.get(name, 0)
        if key == "frequency" and name == "Więcej niż 1 sesja":
            name = "2 sesje i więcej"
        if metric == "share":
            rows.append(_ComparisonRow(name, _share(a, total_a), _share(b, total_b)))
        else:
            rows.append(_ComparisonRow(name, a, b))
    return rows


def _compare_titles(
    key: str, metric: str, base: _TitleReport, target: _TitleReport,
) -> list[_ComparisonRow]:
    """Łączy systemy po ID, a kampanie po ID systemu i znormalizowanym tytule."""
    if key == "campaigns":
        def _campaigns(report: _TitleReport) -> dict[tuple[int, str], _Campaign]:
            """Zachowuje osobne kampanie o tym samym tytule w różnych systemach."""
            return {
                (s.system_id, title): campaign
                for s in report.systems for title, campaign in s.campaigns.items()
            }

        def _result(campaign: _Campaign | None) -> int | None:
            """Nie przypisuje miejsca kampanii nieobecnej w danym roku."""
            if metric == "place":
                return campaign.place if campaign else None
            return campaign.sessions if campaign else 0

        first, second = _campaigns(base), _campaigns(target)
        return [
            _ComparisonRow(
                f"{c.title} · {c.system}", _result(first.get(pair)), _result(second.get(pair)),
            )
            for pair, c in (first | second).items()
        ]

    def _value(system: _SystemTitles | None, total: int) -> float | None:
        """Rozróżnia liczbę tytułów, liczbę sesji i udział systemu we wszystkich sesjach."""
        if metric == "share":
            return _share(system.sessions if system else 0, total)
        if system is None:
            return 0
        return {
            "sessions": system.sessions,
            "one_shot_sessions": system.one_shot_sessions,
            "campaign_sessions": system.campaign_sessions,
            "one_shots": len(system.one_shots),
            "campaigns": len(system.campaigns),
            "adventures": system.adventures,
            "untitled": system.untitled,
        }[metric]

    left = {s.system_id: s for s in base.systems}
    right = {s.system_id: s for s in target.systems}
    total_a = sum(s.sessions for s in base.systems)
    total_b = sum(s.sessions for s in target.systems)
    return [
        _ComparisonRow(s.name, _value(left.get(sid), total_a), _value(right.get(sid), total_b))
        for sid, s in (left | right).items()
    ]


def _compare_years(
    key: str, metric: str, base: _PlayerReport | _TitleReport,
    target: _PlayerReport | _TitleReport, all_sessions: int,
) -> list[_ComparisonRow]:
    """Zachowuje kolejność miesięcy i kategorii, pozostałe wyniki porządkuje według celu."""
    if isinstance(base, _TitleReport) and isinstance(target, _TitleReport):
        rows = _compare_titles(key, metric, base, target)
    elif isinstance(base, _PlayerReport) and isinstance(target, _PlayerReport):
        rows = _compare_players(key, metric, base, target, all_sessions)
    else:
        raise ValueError("Wybrano różne rodzaje raportu.")
    if key in ("ranking", "campaigns", "systems", "titles", "gender"):
        def _order(value: float | None) -> float:
            """Najlepszy wynik najpierw, brak miejsca na końcu."""
            if value is None:
                return float("inf")
            return value if metric == "place" else -value

        rows.sort(key=lambda r: (_order(r.target), _order(r.base), pl_sort_key(r.name)))
    if key in ("gender", "frequency") and metric == "people" and rows:
        rows.append(_ComparisonRow(
            "Razem", sum(r.base or 0 for r in rows), sum(r.target or 0 for r in rows),
        ))
    return rows


def _comparison_cells(row: _ComparisonRow, metric: str) -> list[str]:
    """Formatuje różnicę, zmianę względną, punkty procentowe lub zmianę miejsca."""
    a, b = row.base, row.target
    digits = 2 if metric == "average" else 1 if metric == "share" else 0

    def _format(value: float | None) -> str:
        """Pokazuje brak pomiaru jako kreskę."""
        if value is None:
            return "—"
        return _decimal(value, digits) + ("%" if metric == "share" else "")

    def _signed(value: float, precision: int) -> str:
        """Dodaje znak wzrostu i usuwa ujemne zero po zaokrągleniu."""
        rounded = round(value, precision) or 0
        return ("+" if rounded > 0 else "") + _decimal(rounded, precision)

    cells = [row.name, _format(a), _format(b)]
    if metric == "place":
        if a is None:
            change = "Wejście"
        elif b is None:
            change = "Poza"
        else:
            change = f"↑ {a - b:.0f}" if a > b else f"↓ {b - a:.0f}" if a < b else "0"
        return [*cells, change]
    if a is None or b is None:
        return [*cells, "—"] if metric == "share" else [*cells, "—", "—"]
    difference = _signed(b - a, digits)
    if metric == "share":
        return [*cells, difference + " p.p."]
    relative = _signed(100 * (b - a) / a, 1) + "%" if a else "—"
    return [*cells, difference, relative]


def _report_banner(
    parent: tk.Frame, key: str, report: _PlayerReport | _TitleReport, expanded: bool,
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
    if isinstance(report, _TitleReport):
        if key == "campaigns":
            metrics = (("Kampanie", len(report.ranking)), ("Sesje", report.ranked_sessions))
        else:
            metrics = (
                ("Jednostrzały", sum(len(s.one_shots) for s in report.systems)),
                ("Kampanie", sum(len(s.campaigns) for s in report.systems)),
            )
    elif key == "months":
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


def _rank_color(place: int, dark_mode: bool) -> str | None:
    """Wyróżnia medale i miejsca 4–10 w rankingach graczy oraz kampanii."""
    medals = (
        ("#574422", "#394659", "#56382C") if dark_mode
        else ("#FFF0C6", "#E1E9F6", "#FFE2D1")
    )
    top_ten = ("#382C46", "#41324F") if dark_mode else ("#F3EDFD", "#EDE4FA")
    if place <= 3:
        return medals[place - 1]
    return top_ten[place % 2] if place <= 10 else None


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

    best_month = max((n for month, n, _ in report.months if month != "Brak daty"), default=0)

    def _highlight(_index: int, row: list[Any]) -> str | None:
        """Wyróżnia medale, miejsca 4–10 lub najaktywniejszy miesiąc."""
        if ranking:
            return _rank_color(row[0], dark_mode)
        if row[0] != "Brak daty" and row[1] == best_month:
            return "#164742" if dark_mode else "#D7F5EF"
        return None

    layout = "ranking" if ranking else "default"
    _draw_table(parent, headers, rows, dark_mode, expanded, layout, _highlight)


def _draw_table(
    parent: tk.Frame,
    headers: list[str],
    rows: _TableRows,
    dark_mode: bool,
    expanded: bool,
    layout: Literal["default", "ranking", "campaigns", "comparison"] = "default",
    highlight: Callable[[int, list[Any]], str | None] | None = None,
    column_colors: dict[int, ColumnColors] | None = None,
) -> None:
    """Rozmieszcza kolumnę nazw i kolumny liczbowe w tabeli tylko do odczytu."""
    font = tkfont.Font(family="Segoe UI", size=scale_font_size(10), weight="bold")
    widths = [font.measure(header) + (10 if layout == "comparison" else 16) for header in headers]
    if layout == "ranking":
        widths[-1] = max(widths[-1], font.measure("100,0%") + 16)
    name_index = 1 if layout in ("ranking", "campaigns") else 0
    numeric = [0, 3] if layout == "campaigns" else [
        i for i in range(len(headers)) if i != name_index
    ]
    host = parent
    if layout == "comparison":
        for i in numeric:
            widths[i] = max(widths[i], max(font.measure(row[i]) for row in rows) + 10)
    elif not expanded:
        host = tk.Frame(parent, bg=parent.cget("bg"), height=213)
        host.pack(fill=tk.BOTH, expand=True, padx=16, pady=(6, 16))
        host.pack_propagate(False)
    id_col = len(headers)
    table = CTkDataTable(
        host, headers=[*headers, "ID"], col_widths=[*widths, 0],
        data=[[*row, i] for i, row in enumerate(rows)],
        edit_callback=None, id_col=id_col, hidden_cols=[id_col],
        center_cols=numeric, dark_mode=dark_mode, row_color_fn=highlight,
        tooltip_cols={"campaigns": [1, 2], "comparison": [0]}.get(layout),
        scrollable=not expanded and layout != "comparison", column_colors=column_colors,
    )
    if layout == "comparison":
        table.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=(4, 8))
    elif expanded:
        table.pack(side=tk.BOTTOM, fill=tk.X, padx=16, pady=(6, 12))
    else:
        table.pack(fill=tk.BOTH, expand=True)

    def _fit_columns(event: Any) -> None:
        """Rozdziela wolne miejsce bez obcinania wartości i nagłówków liczbowych."""
        if layout == "comparison":
            new = widths.copy()
            space = max(0, event.width - sum(new[1:]))
            extra = max(0, space - widths[0])
            padding = min(90, max(0, extra - 84) // (2 * len(numeric)))
            for i in numeric:
                new[i] += padding
            new[0] = max(1, space - padding * len(numeric))
        elif layout == "campaigns":
            new = widths.copy()
            extra = max(0, event.width - sum(new))
            new[2] += extra // 3
            new[1] += extra - extra // 3
        elif layout == "ranking" and expanded:
            new = _rank_columns(event.width)
        else:
            new = widths.copy()
            value = min(event.width // (2 * (len(headers) - name_index - 1)), 200)
            for i in range(name_index + 1, len(headers)):
                new[i] = max(new[i], value)
            new[name_index] += max(0, event.width - sum(new))
        if table.col_widths[:-1] != new:
            table.col_widths[:-1] = new
            table._update_header_layout()
            table._force_rebuild_rows()

    if table._data_canvas is not None:
        table._data_canvas.bind("<Configure>", _fit_columns, add="+")


def _draw_title_chart(
    parent: tk.Frame, systems: list[_SystemTitles], fg: str, expanded: bool, dark_mode: bool,
) -> None:
    """Porównuje liczby różnych tytułów, zachowując kolejność systemów z tabeli."""
    bg = parent.cget("bg")
    figure = Figure(figsize=(5, 2.25), dpi=100, facecolor=bg)
    axis = figure.add_axes((0.36, 0.02, 0.62, 0.79), facecolor=bg)
    colors = ("#FFB15B", "#A69BFF") if dark_mode else ("#D86B24", "#7154CB")
    amounts = [len(s.one_shots) for s in systems]
    campaigns = [len(s.campaigns) for s in systems]
    positions = range(len(systems))
    maximum = max((s.adventures for s in systems), default=0) or 1
    axis.set_xlim(0, maximum)
    axis.set_ylim(len(systems) - 0.5, -0.5)
    axis.set_axis_off()
    height = 0.68
    track = "#424857" if dark_mode else "#EBEEF6"
    tracks = axis.barh(positions, maximum, height, color=track)
    singles = axis.barh(positions, amounts, height, color=colors[0], label="Jednostrzały")
    series = axis.barh(
        positions, campaigns, height, left=amounts, color=colors[1], label="Kampanie",
    )
    bar_fg = "#1F2231" if dark_mode else "white"
    values = []
    for i, system in enumerate(systems):
        row = []
        for bar, sessions in (
            (singles[i], system.one_shot_sessions),
            (series[i], system.campaign_sessions),
        ):
            if not sessions:
                continue
            count = int(bar.get_width())
            value = axis.text(
                bar.get_x() + count / 2, i, f"{count} ({sessions})", ha="center", va="center",
                fontweight="bold", color=bar_fg,
            )
            row.append((bar, value))
        values.append(row)

    labels = [
        axis.text(
            -0.03 * maximum, i, system.name, color=fg, ha="right", va="center",
            parse_math=False,
        )
        for i, system in enumerate(systems)
    ]
    legend = figure.legend(
        loc="upper center", ncols=2, frameon=False, labelcolor=fg,
        fontsize=scale_font_size(11 if expanded else 9),
    )
    canvas = _show_plot(parent, figure, stretch=expanded)

    def _fit_labels(event: Any) -> None:
        """Dopasowuje nazwy na wykresie, zachowując pełne brzmienie w tabeli."""
        renderer = canvas.get_renderer()
        top = min(0.35, (legend.get_window_extent(renderer).height + 10) / event.height)
        # W niskim oknie kolory serii objaśniają też nagłówki tabeli.
        show_legend = not expanded or event.height * (0.98 - top) >= 13 * len(systems)
        legend.set_visible(show_legend)
        if not show_legend:
            top = 0.02
        left = 0.32 if expanded else 0.39
        axis.set_position((left, 0.02, 0.98 - left, 0.98 - top))
        line_height = event.height * (0.98 - top) / len(systems)
        bar_height = min(height, (44 if expanded else 32) / line_height)
        for bars in (tracks, singles, series):
            for i, bar in enumerate(bars):
                bar.set_y(i - bar_height / 2)
                bar.set_height(bar_height)
        unit = event.width * (0.98 - left) / maximum
        for system, row in zip(systems, values):
            widths = []
            for bar, value in row:
                value.set_fontsize(min(scale_font_size(11), max(8, line_height * 0.35)))
                pixels = unit * bar.get_width()
                width = value.get_window_extent(renderer).width
                if pixels < width + 8:
                    value.set_fontsize(max(8, value.get_fontsize() * (pixels - 9) / width))
                widths.append(value.get_window_extent(renderer).width + 8)
            # Krótkie segmenty opisujemy razem, w ramkach w kolorach obu typów.
            boxed = any(w > unit * bar.get_width() for w, (bar, _) in zip(widths, row))
            x = min(system.adventures * unit + 4, maximum * unit - sum(widths))
            for width, (bar, value) in zip(widths, row):
                center = bar.get_x() + bar.get_width() / 2
                value.set_x((x + width / 2) / unit if boxed else center)
                value.set_color(fg if boxed else bar_fg)
                value.set_bbox({
                    "boxstyle": "round,pad=0.1" if line_height >= 15 else "square,pad=0",
                    "facecolor": bg, "edgecolor": bar.get_facecolor(),
                } if boxed else None)
                x += width
        size = min(scale_font_size(11 if expanded else 9), max(8, line_height * 0.55))
        for label, system in zip(labels, systems):
            label.set_fontsize(size)
            end = len(system.name)
            label.set_text(system.name)
            while end > 0 and label.get_window_extent(renderer).x0 < 2:
                end -= 1
                label.set_text(system.name[:end].rstrip() + "…")

    canvas.mpl_connect("resize_event", _fit_labels)


def _fit_plot_label(label: Any, text: str, renderer: Any, limit: float) -> None:
    """Skraca podpis wykresu do szerokości w pikselach, zachowując pełną nazwę w tabeli."""
    label.set_text(text)
    if label.get_window_extent(renderer).width <= limit:
        return
    low, high = 0, len(text)
    while high - low > 1:
        mid = (low + high) // 2
        label.set_text(text[:mid] + "…")
        if label.get_window_extent(renderer).width > limit:
            high = mid
        else:
            low = mid
    label.set_text(text[:low].rstrip() + "…")


def _draw_year_comparison(
    parent: tk.Frame, key: str, metric: str, years: tuple[str, str],
    rows: list[_ComparisonRow], maximum: float, colors: tuple[ColumnColors, ColumnColors],
    fg: str, expanded: bool, dark_mode: bool,
) -> None:
    """Rysuje dwie serie w kolorach lat i podaje dokładne wartości w tabeli pod wykresem."""
    name = _COMPARISON_HEADERS[key]
    if key == "campaigns" and not expanded:
        name = "Kampania"
    headers = [name, *years, "Ruch" if metric == "place" else "Zmiana"]
    if metric not in ("place", "share"):
        headers.append("Zmiana %")
    cells = [_comparison_cells(row, metric) for row in rows]
    _draw_table(
        parent, headers, cells, dark_mode, expanded, "comparison",
        column_colors={1: colors[0], 2: colors[1]},
    )
    figure = Figure(figsize=(5, 2.25), dpi=100, facecolor=parent.cget("bg"))
    if key == "years":
        # Jedna suma roczna na serię. Podpisy roczników mieszczą się pod słupkami.
        axis = figure.add_axes((0.08, 0.15, 0.84, 0.82), facecolor=parent.cget("bg"))
        axis.spines[:].set_visible(False)
        axis.set_yticks([])
        axis.set_xticks([0, 1], years)
        axis.tick_params(length=0, colors=fg, labelsize=scale_font_size(14 if expanded else 10))
        axis.set_xlim(-0.65, 1.65)
        axis.set_ylim(0, maximum * 1.24)
        axis.axhline(0, color=fg, alpha=0.4)
        for i, count in enumerate((rows[0].base, rows[0].target)):
            height = count or 0
            axis.bar(i, height, width=0.55, color=colors[i].foreground)
            axis.text(
                i, height + 0.035 * maximum, cells[0][i + 1], color=fg,
                ha="center", va="bottom", fontweight="bold",
                fontsize=scale_font_size(20 if expanded else 13),
            )
        _show_plot(parent, figure, stretch=True)
        return

    axis = figure.add_axes((0.4, 0.02, 0.58, 0.96))
    axis.set_axis_off()
    axis.set_ylim(len(rows) - 0.5, -0.5)
    axis.set_xlim(0, maximum)
    names = []
    scores = []
    for i, row in enumerate(rows):
        names.append(axis.text(
            -0.04 * maximum, i, row.name, ha="right", va="center", color=fg, parse_math=False,
        ))
        for j, value in enumerate((row.base, row.target)):
            y = i + (-0.18 if j == 0 else 0.18)
            color = colors[j].foreground
            length = value or 0
            if metric == "place" and value is not None:
                # Pierwsze miejsce ma najdłuższy słupek, etykieta podaje faktyczne miejsce.
                length = maximum + 1 - value
            axis.barh(y, length, height=0.28, color=color)
            scores.append(axis.text(
                length + maximum * 0.025, y, cells[i][j + 1], color=fg, va="center",
            ))
    canvas = _show_plot(parent, figure, stretch=True)

    def _fit(event: Any) -> None:
        """Mieści nazwy i wyniki na wspólnej skali, również w niskim oknie."""
        renderer = canvas.get_renderer()
        height = min(145, event.height * 0.96 / len(rows))
        span = height * len(rows) / event.height
        size = min(scale_font_size(12 if expanded else 10), max(8, height * 0.22))
        for score in scores:
            score.set_fontsize(size)
            score.set_visible(height >= 38)
        reserve = max(score.get_window_extent(renderer).width for score in scores) + 10
        left = 0.40
        width = max(0.1, 0.97 - left - reserve / event.width)
        axis.set_position((left, (1 - span) / 2, width, span))
        for label, row in zip(names, rows):
            label.set_fontsize(size)
            _fit_plot_label(label, row.name, renderer, (left - width * 0.04) * event.width - 4)

    canvas.mpl_connect("resize_event", _fit)


def _draw_campaign_chart(
    parent: tk.Frame, campaigns: list[_Campaign], maximum: int, fg: str,
    expanded: bool, dark_mode: bool,
) -> None:
    """Porównuje kampanie w kolejności z tabeli, ze wspólną skalą dla wszystkich stron."""
    bg = parent.cget("bg")
    figure = Figure(figsize=(5, 2.25), dpi=100, facecolor=bg)
    axis = figure.add_axes((0.02, 0.02, 0.96, 0.96), xlim=(0, 1))
    axis.set_ylim(len(campaigns) - 0.5, -0.5)
    axis.set_axis_off()
    track = "#414959" if dark_mode else "#E6EBF1"
    accent = "#58CCC0" if dark_mode else "#23746E"
    medals = ("#E9B646", "#9EACC4", "#D98A57")
    colors = [medals[c.place - 1] if c.place <= 3 else accent for c in campaigns]
    positions = range(len(campaigns))
    tracks = axis.barh(positions, 1, color=track)
    bars = axis.barh(positions, [c.sessions / maximum for c in campaigns], color=colors)
    labels = []
    for campaign in campaigns:
        name = f"{campaign.place}. {campaign.title}  ·  {campaign.system}"
        label = figure.text(0.02, 0, name, va="center", color=fg, parse_math=False)
        score = figure.text(
            0.98, 0, str(campaign.sessions), va="center", ha="right",
            color=fg, fontweight="bold",
        )
        labels.append((name, label, score))
    canvas = _show_plot(parent, figure, stretch=expanded)

    def _fit_labels(event: Any) -> None:
        """W niskim oknie umieszcza podpisy obok słupków i rezerwuje miejsce na wynik."""
        renderer = canvas.get_renderer()
        height = min(80, event.height * 0.96 / len(campaigns))
        span = height * len(campaigns) / event.height
        compact = height < 26
        left, width = (0.54, 0.38) if compact else (0.02, 0.96)
        axis.set_position((left, (1 - span) / 2, width, span))
        for series in (tracks, bars):
            for i, bar in enumerate(series):
                bar.set_y(i + (-0.17 if compact else 0.215))
                bar.set_height(0.34 if compact else 0.15)
        size = min(scale_font_size(12 if expanded else 10), max(8, height * 0.35))
        for i, (name, label, score) in enumerate(labels):
            y = (1 + span) / 2 - (i + (0.5 if compact else 0.38)) * span / len(campaigns)
            label.set_y(y)
            score.set_y(y)
            label.set_fontsize(size)
            score.set_fontsize(size)
            limit = event.width * 0.5 if compact else (
                event.width * 0.96 - score.get_window_extent(renderer).width - 10
            )
            _fit_plot_label(label, name, renderer, limit)

    canvas.mpl_connect("resize_event", _fit_labels)


def _render_campaign_ranking(
    parent: tk.Frame, report: _TitleReport, expanded: bool, dark_mode: bool,
    fg: str, page: int,
) -> None:
    """Pokazuje ranking kampanii z miejscami wspólnymi dla równych wyników."""
    _report_banner(parent, "campaigns", report, expanded)
    note = "Liczba sesji w wybranym okresie"
    if not report.ranking:
        note = "Brak kampanii z tytułem w tym okresie"
    if report.missing_titles:
        note += ("   ·   " if expanded else "\n") + (
            f"Pominięte sesje bez tytułu kampanii: {report.missing_titles}"
        )
    tk.Label(
        parent, text=note, bg=parent.cget("bg"), fg="#CBD2E0" if dark_mode else "#53617A",
        font=("Segoe UI", scale_font_size(12 if expanded else 10)),
    ).pack(pady=(0, 4))
    if not report.ranking:
        return

    shown = report.ranking[page * 10:page * 10 + 10] if expanded else report.ranking
    headers = ["Miejsce", "Tytuł kampanii", "System RPG", "Sesje"]
    rows = [[c.place, c.title, c.system, c.sessions] for c in shown]

    def _table() -> None:
        """Wyróżnia tę samą pozycję we wszystkich wierszach remisu."""
        _draw_table(
            parent, headers, rows, dark_mode, expanded, "campaigns",
            lambda _index, row: _rank_color(row[0], dark_mode),
        )

    if expanded:
        _table()
    _draw_campaign_chart(
        parent, shown if expanded else shown[:5], report.ranking[0].sessions,
        fg, expanded, dark_mode,
    )
    if not expanded:
        _table()


def _render_title_report(
    parent: tk.Frame, report: _TitleReport, expanded: bool, dark_mode: bool,
    fg: str, page: int,
) -> None:
    """Podsumowuje cały okres, a w powiększeniu pokazuje po dziesięć systemów."""
    _report_banner(parent, "titles", report, expanded)
    systems = report.systems
    missing = sum(s.untitled for s in systems)
    note = "Różne tytuły (sesje danego typu)"
    if missing:
        note += ("   ·   " if expanded else "\n") + f"Sesje bez tytułu: {missing}"
    tk.Label(
        parent, text=note if systems else "Brak sesji w tym okresie",
        bg=parent.cget("bg"), fg="#CBD2E0" if dark_mode else "#53617A",
        font=("Segoe UI", scale_font_size(12 if expanded else 10)),
    ).pack(pady=(0, 4))
    if not systems:
        return

    shown = systems[page * 10:page * 10 + 10] if expanded else systems
    headers = (
        ["System RPG", "Sesje", "Jednostrzały", "Kampanie", "Bez tytułu"]
        if expanded else ["System", "Sesje", "Jedn.", "Kamp.", "Bez tyt."]
    )
    rows = [
        [s.name, s.sessions, len(s.one_shots), len(s.campaigns), s.untitled] for s in shown
    ]
    # Nagłówki i wartości nawiązują do banera oraz obu serii na wykresie.
    if dark_mode:
        colors = {
            0: ColumnColors("#374478", "#E1E7FF", "#2B3143", "#31384C"),
            1: ColumnColors("#12647B", "#8FE4F2", "#193B49", "#204555"),
            2: ColumnColors("#AC501A", "#FFBD7C", "#493123", "#533929"),
            3: ColumnColors("#6046AE", "#CFC2FF", "#392F53", "#41365F"),
            4: ColumnColors("#77405B", "#FFABC6", "#452B39", "#503244"),
        }
    else:
        colors = {
            0: ColumnColors("#374478", "#233356", "#F5F7FE", "#EAEFFC"),
            1: ColumnColors("#11687F", "#07556A", "#E0F5FA", "#D2EDF5"),
            2: ColumnColors("#B65012", "#903A08", "#FFEDDA", "#FFE2C4"),
            3: ColumnColors("#6448BA", "#54329E", "#EEE8FF", "#E5DCFF"),
            4: ColumnColors("#844462", "#893055", "#FFE7EF", "#FFDBE8"),
        }
    if expanded:
        _draw_table(parent, headers, rows, dark_mode, True, column_colors=colors)
    chart = shown if expanded else shown[:5]
    if any(s.one_shot_sessions or s.campaign_sessions for s in chart):
        _draw_title_chart(parent, chart, fg, expanded, dark_mode)
    else:
        tk.Label(
            parent, text="Brak tytułów do porównania", bg=parent.cget("bg"), fg=fg,
            font=("Segoe UI", scale_font_size(12)),
        ).pack(pady=32, expand=expanded)
    if not expanded:
        _draw_table(parent, headers, rows, dark_mode, False, column_colors=colors)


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
    title_reports: Future[dict[str, _TitleReport]] | None = None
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

    def _view_switch(
        parent: tk.Frame, state: dict[str, str], refresh: Callable[[], None],
    ) -> None:
        """Zmienia tryb wyłącznie bieżącej karty lub bieżącego okna szczegółów."""
        bar = tk.Frame(parent, bg=frame_bg)
        bar.pack(pady=(5, 0))
        buttons: dict[str, tk.Button] = {}

        def _choose(mode: str) -> None:
            """Zachowuje poprzednio wybrane lata przy powrocie do zwykłego widoku."""
            if mode != state.get("view", "single"):
                state["view"] = mode
                _paint()
                refresh()

        def _paint() -> None:
            """Wyróżnia aktywny tryb."""
            for mode, button in buttons.items():
                active = state.get("view", "single") == mode
                button.configure(
                    fg="white" if active else fg_color,
                    bg="#255991" if active else ("#43495B" if dark_mode else "#E7ECF5"),
                )

        for mode, caption in (("single", "Widok zwykły"), ("compare", "Porównaj lata")):
            button = tk.Button(
                bar, text=caption, font=("Segoe UI", scale_font_size(10), "bold"),
                relief="flat", cursor="hand2", command=lambda m=mode: _choose(m),
                padx=10, pady=1, activebackground="#3673AD", activeforeground="white",
            )
            button.pack(side=tk.LEFT)
            buttons[mode] = button
        _paint()

    def _open_stat_detail_dialog(
        state: dict[str, str], builder: Callable[[tk.Frame, bool, dict[str, str]], None],
    ) -> None:
        """Powiększa bieżący widok. Zmiany w oknie dotyczą tylko kopii ustawień karty."""
        root = tab.winfo_toplevel()
        dialog = create_ctk_toplevel(root)
        dialog.title(_CARD_NAMES[state["stat"]])
        dialog.resizable(True, True)  # odblokowuje też przycisk maksymalizacji
        dialog.transient(root)
        width, height = apply_safe_geometry(dialog, root, 1100, 860)
        dialog.after(50, lambda: enable_maximize_button(dialog))

        outer = tk.Frame(dialog, bg=frame_bg)
        outer.pack(fill=tk.BOTH, expand=True)
        body = tk.Frame(outer, bg=bg_color)

        def _refresh() -> None:
            """Dobiera sposób prezentacji do aktualnego trybu okna."""
            for child in body.winfo_children():
                child.destroy()
            paged = state.get("view") == "compare" or state["stat"] in _FIXED_REPORTS
            if paged:
                dialog.minsize(min(width, 840), min(height, 750))
                content = tk.Frame(body, bg=frame_bg)
                content.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
            else:
                dialog.minsize(1, 1)
                content = _scrollable_detail(body)
            builder(content, True, state)

        _view_switch(outer, state, _refresh)
        body.pack(fill=tk.BOTH, expand=True)
        _refresh()

    def _scrollable_detail(parent: tk.Frame) -> tk.Frame:
        """Przygotowuje przewijany obszar dla standardowych wykresów bez stron."""
        dialog_bg = tk.Frame(parent, bg=bg_color)
        dialog_bg.pack(fill=tk.BOTH, expand=True)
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
        dialog_bg.bind("<Destroy>", _unbind_detail_wheel)
        return detail_content

    def _build_year_pie_module(
        parent: tk.Frame, expanded: bool, open_detail: Callable[[], None],
    ) -> None:
        """Buduje statystykę 'Sesje wg roku' — używane dla karty i powiększonego okna."""
        title_font = 18 if expanded else 14
        body_font = 14 if expanded else 12
        small_font = 13 if expanded else 11

        def _open_dialog(_e: Any = None) -> None:
            open_detail()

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
                # Pełny okres uwzględnia też sesje bez rozpoznanego roku.
                mg_by_year[_ALL_YEARS] = len(mg_sessions)
                player_by_year[_ALL_YEARS] = len(player_sessions)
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

            total_mg_all = mg_by_year[_ALL_YEARS]
            total_player_all = player_by_year[_ALL_YEARS]
            if not total_mg_all and not total_player_all:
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
                text="Okres",
                font=('Segoe UI', scale_font_size(small_font + 1)),
                bg=frame_bg,
                fg=fg_color,
            )
            year_label_select.pack(side=tk.LEFT, padx=(0, 10))

            sorted_years_user: List[str] = sorted(all_years, reverse=True)
            periods = [*sorted_years_user, _ALL_YEARS]
            year = card["period"]
            year_var_user = tk.StringVar(value=year if year in periods else periods[0])
            year_combo_user = ttk.Combobox(
                year_selector_frame,
                style=combo_style,
                textvariable=year_var_user,
                values=periods,
                state='readonly',
                width=16,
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
                """Pokazuje proporcje ról w wybranym roku lub w całym okresie."""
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
            if expanded and sorted_years_user:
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
            elif sorted_years_user:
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
            text="Okres",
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

            if not all_dates:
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

            periods = [*sorted(available_years, reverse=True), _ALL_YEARS]
            year = card["period"]
            year_var = tk.StringVar(value=year if year in periods else periods[0])
            year_combo = ttk.Combobox(
                year_selector_frame,
                style=combo_style,
                textvariable=year_var,
                values=periods,
                state="readonly",
                width=16,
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
                """Pokazuje sesje według systemów dla wybranego okresu."""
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
                            _conn_s.execute("PRAGMA foreign_keys = ON")
                            query = "SELECT system_id, COUNT(*) AS n FROM sesje_rpg"
                            params: tuple[str, ...] = ()
                            if selected_year != _ALL_YEARS:
                                query += " WHERE data_sesji LIKE ?"
                                params = (f"%{selected_year}%",)
                            system_id_counts = {
                                row["system_id"]: row["n"]
                                for row in _conn_s.execute(query + " GROUP BY system_id", params)
                                if row["system_id"]
                            }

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

                            system_counts_map: Counter[str] = Counter()
                            for sid, count in system_id_counts.items():
                                system_counts_map[names_map.get(sid, f"System ID {sid}")] += count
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
                    if year_var.get() != selected_year:
                        return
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
                            f"Systemy RPG — {_ALL_YEARS.lower()}"
                            if selected_year == _ALL_YEARS
                            else f"Sesje według systemów w {selected_year}",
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
                            text="Brak sesji w wybranym okresie",
                            font=('Segoe UI', scale_font_size(body_font)),
                            bg=frame_bg,
                            fg=fg_color,
                        )
                        no_data_system_label.pack(pady=30)

                    if not expanded:
                        for child in chart_system_frame.winfo_children():
                            _bind_click_recursive(child, _open_dialog)

                def _show_error(msg: str) -> None:
                    if year_var.get() != selected_year:
                        return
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

    def _build_comparison(
        parent: tk.Frame, expanded: bool, card: dict[str, str],
        data: dict[str, _PlayerReport] | dict[str, _TitleReport],
        open_detail: Callable[[], None],
    ) -> None:
        """Porównuje dwa niezależnie wybrane lata w karcie lub w jej powiększeniu."""
        key = card["stat"]
        years = [year for year in data if year != _ALL_YEARS]
        font = ("Segoe UI", scale_font_size(12 if expanded else 10))
        total = data[_ALL_YEARS]
        if key == "roles" and isinstance(total, _PlayerReport) and not total.has_main_user:
            message = "Wskaż głównego użytkownika w zakładce Gracze."
        elif len(years) < 2:
            message = "Do porównania potrzebne są sesje z co najmniej dwóch różnych lat."
        else:
            message = ""
        if message:
            tk.Label(
                parent, text=message, bg=frame_bg, fg=fg_color, font=font, wraplength=280,
            ).pack(pady=32)
            return

        if dark_mode:
            colors = (
                ColumnColors("#1D548F", "#8EC5FF", "#203854", "#253F5E"),
                ColumnColors("#994A14", "#FFB977", "#483224", "#523A28"),
            )
        else:
            colors = (
                ColumnColors("#185795", "#195997", "#E6F1FF", "#D9EAFF"),
                ColumnColors("#A54B12", "#A74C13", "#FFF0E1", "#FFE6CD"),
            )
        target = card.get("target_year", card["period"])
        if target not in years:
            target = years[0]
        base = card.get("base_year", "")
        if base not in years or base == target:
            base = next((y for y in years if int(y) < int(target)), years[-2])
        options = _COMPARISON_METRICS[key]
        metric = card.get("metric", "")
        if metric not in options:
            metric = next(iter(options))
        controls = tk.Frame(parent, bg=frame_bg)
        controls.pack(pady=(8, 5))

        def _year_box(column: int, caption: str, year: str, color: str) -> ttk.Combobox:
            """Oznacza listę takim samym kolorem jak serię i kolumnę z danego roku."""
            tk.Label(
                controls, text=caption, bg=frame_bg, fg=color, font=(*font, "bold"),
            ).grid(row=0, column=column, pady=(0, 3))
            box = ttk.Combobox(
                controls, state="readonly", values=years, width=8, font=font, style=combo_style,
            )
            box.set(year)
            box.grid(row=1, column=column, sticky="ew")
            return box

        first = _year_box(0, "Rok bazowy", base, colors[0].foreground)
        second = _year_box(2, "Porównywany", target, colors[1].foreground)
        measure = ttk.Combobox(
            controls, state="readonly", values=list(options.values()),
            width=23, font=font, style=combo_style,
        )
        measure.set(options[metric])
        if expanded:
            tk.Label(
                controls, text="Miara", bg=frame_bg, fg=fg_color, font=(*font, "bold"),
            ).grid(row=0, column=3, padx=(24, 0), pady=(0, 3))
            measure.grid(row=1, column=3, padx=(24, 0))
        else:
            measure.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))
        content = tk.Frame(parent, bg=frame_bg)
        content.pack(fill=tk.BOTH, expand=True)
        all_sessions = sum(
            report.sessions for year, report in data.items()
            if year != _ALL_YEARS and isinstance(report, _PlayerReport)
        )

        def _update(event: Any = None) -> None:
            """Przy wyborze drugiego z widocznych lat zamienia je miejscami."""
            if first.get() == second.get():
                if event is not None and event.widget == first:
                    second.set(card["base_year"])
                else:
                    first.set(card["target_year"])
            a, b = first.get(), second.get()
            selected = list(options)[measure.current()]
            card.update(base_year=a, target_year=b, metric=selected)
            for child in content.winfo_children():
                child.destroy()
            host = tk.Frame(content, bg=frame_bg)
            host.pack(fill=tk.BOTH, expand=True)
            task = _REPORT_WORKER.submit(
                _compare_years, key, selected, data[a], data[b], all_sessions,
            )

            def _display() -> None:
                """Pomija nieaktualne wyniki po zmianie lat, miary lub statystyki."""
                if not host.winfo_exists():
                    return
                if not task.done():
                    tab.after(30, _display)
                    return
                try:
                    rows = task.result()
                except Exception:
                    _log.exception("Nie udało się porównać lat dla statystyki %s", key)
                    tk.Label(
                        host, text="Błąd porównania lat", font=font, bg=frame_bg, fg=fg_color,
                    ).pack(pady=20)
                    return
                if not rows:
                    text = "Brak danych w obu latach"
                elif selected == "place":
                    text = "Dłuższy słupek oznacza lepsze miejsce.\n↑ awans   ·   ↓ spadek"
                elif selected == "share":
                    text = "Różnica w punktach procentowych"
                else:
                    text = f"Zmiana względem roku {a}"
                    if any(not r.base or r.target is None for r in rows):
                        text += "\nKreska oznacza brak podstawy do obliczeń."
                tk.Label(
                    host, text=text, font=font, bg=frame_bg, fg=fg_color,
                    wraplength=700 if expanded else 300,
                ).pack(pady=(3, 5))
                if not rows:
                    return

                page_size = 6 if key == "months" else (10 if expanded else 5)
                maximum = max(max(r.base or 0, r.target or 0) for r in rows) or 1
                pager = tk.Frame(host, bg=frame_bg)
                pager.pack(side=tk.BOTTOM, pady=(2, 8))
                chart = tk.Frame(host, bg=frame_bg)
                chart.pack(fill=tk.BOTH, expand=True)

                def _page(index: int) -> None:
                    """Pokazuje te same pozycje obu lat na wykresie i w tabeli."""
                    for child in chart.winfo_children():
                        child.destroy()
                    start = index * page_size
                    _draw_year_comparison(
                        chart, key, selected, (a, b), rows[start:start + page_size],
                        maximum, colors, fg_color, expanded, dark_mode,
                    )
                    if not expanded:
                        for child in chart.winfo_children():
                            _bind_click_recursive(child, lambda _e: open_detail())

                labels = [
                    f"{i + 1}–{min(i + page_size, len(rows))} z {len(rows)}"
                    for i in range(0, len(rows), page_size)
                ] if len(rows) > page_size else []
                _page_selector(pager, labels, _page, fg_color, colors[0].header)

            _display()

        def _swap() -> None:
            """Odwraca kierunek porównania wraz z podstawą procentów."""
            a, b = first.get(), second.get()
            first.set(b)
            second.set(a)
            _update()

        tk.Button(
            controls, text="⇄", command=_swap, font=(*font, "bold"), cursor="hand2",
            relief="flat", fg=fg_color, bg=bg_color, padx=8, pady=0,
        ).grid(row=1, column=1, padx=10)
        for box in (first, second, measure):
            box.bind("<<ComboboxSelected>>", _update)
        _update()

    def _build_report_module(
        parent: tk.Frame,
        expanded: bool,
        card: dict[str, str],
        open_detail: Callable[[], None],
    ) -> None:
        """Współdzieli odczyt danych między nowymi kartami do odświeżenia zakładki."""
        nonlocal reports, title_reports
        key = card["stat"]
        comparing = card.get("view") == "compare"
        if key in ("titles", "campaigns", "systems"):
            if title_reports is None:
                title_reports = _REPORT_WORKER.submit(_load_title_reports)
            future = title_reports
        else:
            if reports is None:
                reports = _REPORT_WORKER.submit(_load_player_reports)
            future = reports
        paged = expanded and key in _FIXED_REPORTS
        if expanded and not paged and not comparing:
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
                _log.exception("Nie udało się obliczyć statystyki %s", key)
                loading.configure(text=f"Błąd odczytu danych:\n{exc}", wraplength=300)
                return

            loading.destroy()
            if comparing:
                _build_comparison(parent, expanded, card, data, open_detail)
                return
            controls = tk.Frame(parent, bg=frame_bg)
            controls.pack(pady=(14, 8), padx=16, fill=tk.X if paged else tk.NONE)
            if paged:
                title = tk.Label(
                    controls, text=_CARD_NAMES[key], bg=frame_bg, fg=fg_color,
                    font=("Segoe UI", scale_font_size(17), "bold"),
                )
                title.pack(side=tk.LEFT, padx=(0, 30))
            pager = tk.Frame(controls, bg=frame_bg)
            if paged:
                pager.pack(side=tk.RIGHT)
            font = ("Segoe UI", scale_font_size(13 if expanded else 11))
            separate_filters = expanded and key in ("titles", "campaigns")
            filters = tk.Frame(parent, bg=frame_bg) if separate_filters else controls
            period_label = tk.Label(filters, text="Okres", bg=frame_bg, fg=fg_color, font=font)
            periods = list(data)
            combo = ttk.Combobox(
                filters, values=periods, state="readonly", width=16, font=font, style=combo_style,
            )
            combo.set(card["period"] if card["period"] in data else periods[0])
            sort_box = None
            if key == "titles":
                sort_label = tk.Label(
                    filters, text="Sortowanie", bg=frame_bg, fg=fg_color, font=font,
                )
                sort_box = ttk.Combobox(
                    filters, values=list(_TITLE_SORTS.values()), state="readonly",
                    width=16, font=font, style=combo_style,
                )
                sort_box.set(_TITLE_SORTS[card.get("title_sort", "sessions")])
                if expanded:
                    period_label.pack(side=tk.LEFT, padx=(0, 8))
                    combo.pack(side=tk.LEFT)
                    sort_label.pack(side=tk.LEFT, padx=(18, 8))
                    sort_box.pack(side=tk.LEFT)
                else:
                    filters.pack_configure(padx=0, pady=8)
                    period_label.grid(row=0, column=0, sticky="w")
                    sort_label.grid(row=0, column=1, sticky="w", padx=(10, 0))
                    combo.grid(row=1, column=0)
                    sort_box.grid(row=1, column=1, padx=(10, 0))
            else:
                period_label.pack(side=tk.LEFT, padx=(0, 10))
                combo.pack(side=tk.LEFT)
            content = tk.Frame(parent, bg=frame_bg)
            content.pack(fill=tk.BOTH, expand=True)
            if separate_filters:
                def _layout_filters(_event: Any) -> None:
                    """Przenosi filtry pod tytuł, gdy brakuje miejsca obok strzałek."""
                    needed = title.winfo_reqwidth() + filters.winfo_reqwidth() + 46
                    if needed + pager.winfo_reqwidth() <= controls.winfo_width():
                        filters.pack(in_=controls, side=tk.LEFT, pady=0)
                    else:
                        filters.pack(in_=parent, before=content, side=tk.TOP, pady=(0, 6))

                controls.bind("<Configure>", _layout_filters)
                pager.bind("<Configure>", _layout_filters)
            rank_page = 0
            first_layout = True

            def _show(
                report: _PlayerReport | _TitleReport,
                rows: _TableRows | None = None,
                page: int = 0,
            ) -> None:
                """Rysuje tylko bieżącą stronę, razem z jej podsumowaniem."""
                for child in content.winfo_children():
                    child.destroy()
                if isinstance(report, _TitleReport):
                    render = (
                        _render_campaign_ranking if key == "campaigns" else _render_title_report
                    )
                    render(content, report, expanded, dark_mode, fg_color, page)
                else:
                    _render_player_report(
                        content, report, key, expanded, dark_mode, fg_color, rows,
                    )
                if not expanded:
                    for child in content.winfo_children():
                        _bind_click_recursive(child, lambda _e: open_detail())

            def _update_period(_event: Any = None) -> None:
                """Zmienia okres lub sortowanie na tej karcie i wraca na pierwszą stronę."""
                nonlocal rank_page, first_layout
                period = combo.get()
                if _event is not None:
                    card["period"] = period
                    rank_page = 0
                report = data[period]
                if isinstance(report, _TitleReport) and sort_box is not None:
                    order = list(_TITLE_SORTS)[sort_box.current()]
                    card["title_sort"] = order
                    if order == "adventures":
                        # Przy remisie zachowaj kolejność według liczby sesji i nazwy.
                        ordered = sorted(report.systems, key=lambda s: s.adventures, reverse=True)
                        report = replace(report, systems=ordered)
                if not paged:
                    _show(report)
                    return
                accent = _REPORT_COLORS[key][0]
                if isinstance(report, _TitleReport):
                    total = len(report.ranking if key == "campaigns" else report.systems)
                    labels = [
                        f"{start + 1}–{min(start + 10, total)} z {total}"
                        for start in range(0, total, 10)
                    ]
                    _page_selector(
                        pager, labels, lambda i: _show(report, page=i), fg_color, accent,
                    )
                elif key == "months" and period == _ALL_YEARS and report.sessions:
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
            if sort_box is not None:
                sort_box.bind("<<ComboboxSelected>>", _update_period)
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

        def _build(parent: tk.Frame, expanded: bool, state: dict[str, str]) -> None:
            """Używa tego samego widoku dla karty i okna szczegółów."""
            key = state["stat"]
            if state.get("view") == "compare":
                _build_report_module(parent, expanded, state, _open)
            elif key == "years":
                _build_year_pie_module(parent, expanded, _open)
            elif key == "roles":
                _build_user_stats_module(parent, expanded, state, _open)
            elif key == "systems":
                _build_system_sessions_module(parent, expanded, state, _open)
            else:
                _build_report_module(parent, expanded, state, _open)

        def _open() -> None:
            """Otwiera szczegóły bieżącej statystyki z wybranym okresem."""
            _open_stat_detail_dialog(card.copy(), _build)

        expand_button = tk.Button(
            controls, text="Powiększ", command=_open, relief="flat", cursor="hand2",
            fg="white", activeforeground="white",
            font=("Segoe UI", scale_font_size(10)), padx=10, pady=3,
        )
        expand_button.pack(side=tk.RIGHT, padx=(8, 0))
        selector.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Separator(slot).pack(fill=tk.X, padx=12)
        body = tk.Frame(slot, bg=frame_bg)

        def _select(_event: Any = None) -> None:
            """Wymienia tylko zawartość wskazanej karty."""
            key = list(_CARD_NAMES)[selector.current()]
            if key != card["stat"]:
                card.pop("metric", None)
            card["stat"] = key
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
            _build(parent, False, card)

        _view_switch(slot, card, _select)
        body.pack(fill=tk.BOTH, expand=True)
        selector.bind("<<ComboboxSelected>>", _select)
        _select()

    for index, card in enumerate(active_cards):
        _mount_slot(index, card)
    main_canvas.bind("<Configure>", _layout_cards)
