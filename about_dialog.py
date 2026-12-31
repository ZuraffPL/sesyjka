import tkinter as tk
from tkinter import ttk
import webbrowser
from typing import Any
import customtkinter as ctk  # type: ignore
from font_scaling import scale_font_size
from dialog_utils import apply_safe_geometry, create_ctk_toplevel, apply_dark_titlebar  # type: ignore[attr-defined]
import logging

_log = logging.getLogger("about_dialog")


def show_about_dialog(parent: Any, app_name: str = "Sesyjka", app_version: str = "0.4.64") -> None:
    """
    Wyświetla okno dialogowe "O programie" z informacjami o aplikacji.

    Args:
        parent: Okno rodzicielskie
        app_name: Nazwa aplikacji
        app_version: Wersja aplikacji
    """
    _dark: bool = getattr(parent, 'dark_mode', False)  # type: ignore[arg-type]
    _log.debug("show_about_dialog: dark_mode=%s", _dark)

    # Ustaw tryb wyglądu CTk PRZED stworzeniem dialogu — widgety CTk biorą kolor
    # z ctk.get_appearance_mode() w momencie __init__, więc może być zły jeśli coś go zmieniło.
    _log.debug(
        "show_about_dialog: ctk.get_appearance_mode() przed stworzeniem = %s",
        ctk.get_appearance_mode(),
    )
    ctk.set_appearance_mode("dark" if _dark else "light")
    _log.debug(
        "show_about_dialog: ctk.get_appearance_mode() po set = %s", ctk.get_appearance_mode()
    )

    # Utwórz CTkToplevel bez problematycznego cyklu withdraw/update/deiconify
    dialog = create_ctk_toplevel(parent)
    _log.debug(
        "show_about_dialog: dialog utworzony: %s, fg_color z dialogu = %s",
        dialog,
        dialog.cget("fg_color"),
    )
    dialog.title("O programie")
    dialog.resizable(True, True)
    dialog.transient(parent)  # type: ignore

    # Bezpieczna geometria (obsługuje wysokie DPI)
    apply_safe_geometry(dialog, parent, 520, 720)

    # Główny frame
    main_frame = ctk.CTkFrame(dialog)
    main_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

    # Nazwa aplikacji (duży, pogrubiony font)
    title_label = ctk.CTkLabel(
        main_frame, text=app_name, font=('Segoe UI', scale_font_size(28), 'bold')
    )
    title_label.pack(pady=(10, 5))

    # Wersja
    version_label = ctk.CTkLabel(
        main_frame, text=f"Wersja {app_version}", font=('Segoe UI', scale_font_size(14))
    )
    version_label.pack(pady=(0, 15))

    # Separator
    separator = ttk.Separator(main_frame, orient='horizontal')
    separator.pack(fill=tk.X, pady=(0, 15))

    # Frame dla informacji
    info_frame = ctk.CTkFrame(main_frame)
    info_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 15))

    # Scrollable text widget dla opisu funkcjonalności
    text_frame = ctk.CTkFrame(info_frame, fg_color="transparent")
    text_frame.pack(fill=tk.BOTH, expand=True, padx=15, pady=15)

    # CTkTextbox dla tekstu
    text_widget = ctk.CTkTextbox(text_frame, wrap=tk.WORD, font=('Segoe UI', scale_font_size(11)))

    # Treść z opisem funkcjonalności
    # Pobierz info o skalowaniu do wyświetlenia w sekcji "O programie"
    # UWAGA: importujemy z __main__ (nie z "main"), bo main.py uruchomiony
    # jako python main.py jest w sys.modules jako "__main__". Import "from main import..."
    # wykonałby main.py od nowa, w tym ctk.set_appearance_mode("light") z linii 23.
    try:
        import sys as _sys

        _main_mod = _sys.modules.get("__main__")
        _dpi_scale = getattr(_main_mod, 'current_dpi_scale', 1.0)
        _screen_w = getattr(_main_mod, 'detected_screen_width', dialog.winfo_screenwidth())
        _screen_h = getattr(_main_mod, 'detected_screen_height', dialog.winfo_screenheight())
    except Exception:
        _dpi_scale = 1.0
        _screen_w = dialog.winfo_screenwidth()
        _screen_h = dialog.winfo_screenheight()

    content = f"""AUTOR I KONTAKT:
Autor: Marcin "Żuraff" Żurawicz
Kontakt: https://linktr.ee/zuraffpl
Wesprzyj mnie na Patronite: https://patronite.pl/zuraff

PODZIĘKOWANIA DLA TESTERÓW:
• Narmo
• GingerR13
• Tsar

TECHNOLOGIE:
• Język: Python 3.14.4
• GUI: CustomTkinter + tkinter/ttk
• Tabele: CTkDataTable (własny widget) — ikony, sortowanie (polski alfabet), hierarchia, tooltipy
• Kalendarz: tkcalendar — graficzny picker dat w dialogach sesji
• Ikony: Pillow (PIL) — tintowanie PNG dla trybu jasnego i ciemnego
• Wykresy matplotlib — kołowe, pierścieniowe, słupkowe i liniowe
• Baza danych: SQLite (4 oddzielne pliki .db)
• Eksport Excel: openpyxl — eksport baz do .xlsx (każda tabela = osobny arkusz)
• Budowanie EXE: PyInstaller

SKALOWANIE INTERFEJSU:
• Wykryta rozdzielczość: {_screen_w}x{_screen_h} pikseli
• Współczynnik skalowania: {_dpi_scale:.1f}x ({int(_dpi_scale * 100)}%)
• Bazowa rozdzielczość: 1920x1080 (Full HD)
ℹ️ Interfejs automatycznie dostosowuje się do rozdzielczości ekranu

FUNKCJONALNOŚCI:

SYSTEMY RPG:
• Hierarchiczny widok podręczników głównych i suplementów
• Dodawanie, edycja i usuwanie systemów RPG
• Multi-wybór typów suplementów (np. Bestiariusz + Przygoda)
• System statusów gry: Grane/Nie grane
• System statusów kolekcji: W kolekcji/Na sprzedaż/Sprzedane/Nieposiadane/Do kupienia
• Czerwone wyróżnienie pozycji na sprzedaż
• Szare wyróżnienie pozycji nieposiadanych
• Fioletowe wyróżnienie pozycji do kupienia
• Zaawansowane filtrowanie: Typ, Wydawca, Posiadanie, Język, Status
• Sortowanie z zachowaniem hierarchii
• Kolorowe wyróżnienia typów publikacji
• Menu kontekstowe z opcjami edycji
• Automatyczne dopasowanie szerokości okien
• Rok wydania i ISBN — pola widoczne i sortowalne w tabeli
• Typ Starter / Zestaw Startowy w katalogu suplementów
• Wyszukiwanie w polach Przypisz do systemu i Wydawca — wpisywanie fragmentu nazwy zawęża listę

SESJE RPG:
• Zarządzanie sesjami z datami i uczestnikami
• Oznaczenie sesji jako jednostrzału lub części kampanii na potrzeby statystyk
• Tryb gry: Online, Offline lub Na wydarzeniu — widoczny jako kolumna w tabeli
• Sesje GM-less — sesja bez Mistrza Gry (checkbox Gra GM-less, N/A w tabeli)
• Wybór graczy i Mistrza Gry przez dedykowane okna
• Panel Zaznacz grupę w dialogach wyboru graczy — szybki wielokrotny wybór po tagu
• Notatki do sesji — kolumna Notatki (Tak / –), dodawanie/edycja przez menu PPM lub skrót Ctrl+N
• Podgląd notatki z trybem edycji i opcją usunięcia (dialog Wyświetl notatki)
• Kolorowanie wierszy według miesięcy
• Kompleksowe filtrowanie: Rok, System, Typ sesji, Tryb gry, Mistrz Gry
• Sortowanie i filtrowanie danych
• Walidacja konfliktów (gracz nie może być jednocześnie MG)

GRACZE:
• Baza danych graczy z informacjami osobowymi
• Pole Grupa — tagi graczy (wiele kampanii po przecinku, np. Drużyna A, Kampania 2)
• Kolorowanie wierszy według płci
• Filtrowanie po: Płeć, Imię i nazwisko, Social media, Grupa
• Zarządzanie danymi kontaktowymi

WYDAWCY:
• Katalog wydawców gier RPG
• Filtrowanie po: Kraj, Strona (wpisane/puste)
• Zarządzanie informacjami o wydawcach

INTERFEJS UŻYTKOWNIKA:
• 🎨 CustomTkinter - nowoczesny, płaski design z zaokrąglonymi rogami
• Nowoczesna wstążka z kolorowymi przyciskami (✚ zielony, ✖ czerwony)
• Zakładki z ikonami emoji (🎲 Systemy, ⚔️ Sesje, 👥 Gracze, 🏢 Wydawcy, 📊 Statystyki)
• Natywny przełącznik (switch) dla trybu jasny/ciemny
• Animacje hover na przyciskach
• Spójny tryb ciemny w WSZYSTKICH oknach dialogowych
• Okna filtrowania wycentrowane na środku ekranu
• Liczniki aktywnych filtrów na przyciskach
• Informacje o programie (ℹ️) i Historia wersji (📋)
• Responsywny design dostosowujący się do zawartości
• Bezpieczna geometria dialogów - dopasowanie do rozdzielczości i skalowania DPI
• Globalne skalowanie fontów (80%-120%) - suwak w ribbonie
• Uchwyty resize kolumn — przeciąganie granicy między nagłówkami kolumn
• Wirtualizacja wierszy w tabelach — płynne działanie nawet przy 500+ rekordach

STATYSTYKI:
• Trzy niezależne karty z wyborem spośród dziesięciu statystyk
• Porównanie dwóch lat na wykresie i w tabeli w każdej statystyce
  – różnice liczbowe, zmiany procentowe, punkty procentowe i zmiany miejsc
• Zapamiętywanie kart, okresów i sposobu sortowania
• Sesje według lat oraz zestawienia dla roku lub wszystkich lat
  – liczba sesji w każdym systemie RPG i porównanie ról MG i gracza
  – liczba osób i podział według płci
  – sesje w każdym miesiącu i średnia liczba graczy na sesji
  – jedna wspólna sesja lub więcej
  – ranking graczy z udziałem procentowym i wyróżnieniem TOP 10
  – jednostrzały i sesje kampanii w liczbach i procentach
  – różne tytuły jednostrzałów i kampanii w każdym systemie RPG
  – ranking najdłuższych kampanii według liczby sesji
• Przygody i kampanie — liczba tytułów i sesje danego typu w nawiasach
  – sortowanie według liczby sesji lub przygód
  – kolorowa tabela z osobną kolumną dla sesji bez tytułu
  – do 10 systemów na stronie w powiększeniu
• Medale i ksywki na podium, wspólne miejsca przy remisach (1, 2, 2, 3)
• Powiększone tabele bez przewijania, w porównaniu miesięcy po pół roku na stronie
• Wykresy z motywami RPG w jasnym i ciemnym trybie
• Pobieranie danych w tle, odświeżanie automatyczne i ręczne

DODATKOWE FUNKCJE:
• Zaawansowane filtrowanie we wszystkich zakładkach
• Zachowanie filtrów po dodaniu nowych rekordów
• Możliwość resetowania filtrów jednym kliknięciem
• Automatyczne odświeżanie widoków i statystyk
• Walidacja danych wejściowych
• Backup automatyczny baz danych przy każdej aktualizacji struktury
• Eksport danych: ZIP (wszystkie bazy) lub Excel (.xlsx, każda tabela = osobny arkusz)
• Transfer danych (import/eksport) dla pracy na wielu komputerach
• Tryb gościa: przeglądanie danych bez możliwości edycji"""

    text_widget.insert('1.0', content)
    text_widget.configure(state='disabled')

    text_widget.pack(fill=tk.BOTH, expand=True)

    # Frame dla przycisków
    button_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
    button_frame.pack(fill=tk.X)

    # Link do strony autora
    def open_author_link():
        webbrowser.open("https://linktr.ee/zuraffpl")

    author_button = ctk.CTkButton(
        button_frame,
        text="Strona autora",
        font=('Segoe UI', scale_font_size(11)),
        width=120,
        fg_color="#1976D2",
        hover_color="#1565C0",
        command=open_author_link,
    )
    author_button.pack(side=tk.LEFT, pady=(10, 0))

    # Link do wsparcia
    def open_support_link():
        webbrowser.open("https://patronite.pl/zuraff")

    support_button = ctk.CTkButton(
        button_frame,
        text="💖 Wesprzyj mnie",
        font=('Segoe UI', scale_font_size(11)),
        width=140,
        fg_color="#C62828",
        hover_color="#B71C1C",
        command=open_support_link,
    )
    support_button.pack(side=tk.LEFT, pady=(10, 0), padx=(15, 0))

    # Przycisk zamknij
    close_button = ctk.CTkButton(
        button_frame,
        text="Zamknij",
        font=('Segoe UI', scale_font_size(11)),
        width=100,
        fg_color="#666666",
        hover_color="#555555",
        command=dialog.destroy,
    )
    close_button.pack(side=tk.RIGHT, pady=(10, 0))

    # Obsługa klawisza Escape
    dialog.bind('<Escape>', lambda e: dialog.destroy())  # type: ignore[misc]

    # Ustaw ciemny titlebar przez DWM API (bez withdraw/update) i focus po wyrenderowaniu
    _log.debug("show_about_dialog: rejestruję after(), _dark=%s", _dark)
    if _dark:
        dialog.after(50, lambda: apply_dark_titlebar(dialog))

    def _debug_after_render():
        if dialog.winfo_exists():
            bg = dialog.winfo_rgb(dialog.cget("background")) if dialog.winfo_exists() else "?"
            _log.debug(
                "show_about_dialog [after render]: dialog bg=%s, ctk_mode=%s, bg_rgb=%s",
                dialog.cget("background"),
                ctk.get_appearance_mode(),
                bg,
            )
            for child in dialog.winfo_children():
                try:
                    try:
                        child_bg = child.cget('fg_color')  # type: ignore[union-attr]
                    except Exception:
                        child_bg = '?'
                    _log.debug("  child %s: fg_color=%s", child, child_bg)
                except Exception:
                    pass

    dialog.after(200, _debug_after_render)
    dialog.after(100, lambda: close_button.focus_set() if close_button.winfo_exists() else None)

    # Zaczekaj aż okno zostanie zamknięte
    _log.debug("show_about_dialog: wait_window start")
    dialog.wait_window()
    _log.debug("show_about_dialog: wait_window koniec, przywracam tryb wyglądu")
    # Przywróć tryb wyglądu na wypadek gdyby coś go zmieniło podczas wyświetlania dialogu
    if hasattr(parent, 'dark_mode'):  # type: ignore[arg-type]
        _log.debug("show_about_dialog: set_appearance_mode -> %s", 'dark' if parent.dark_mode else 'light')  # type: ignore[arg-type]
        ctk.set_appearance_mode("dark" if parent.dark_mode else "light")  # type: ignore[arg-type]
