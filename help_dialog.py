"""
Okno pomocy / instrukcji obsługi aplikacji Sesyjka.
Zawiera opis wszystkich funkcjonalności programu.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any
import customtkinter as ctk  # type: ignore
import logging
from font_scaling import scale_font_size
from dialog_utils import apply_safe_geometry, create_ctk_toplevel

_log = logging.getLogger(__name__)

# ── Treść pomocy ──────────────────────────────────────────────────────────────
# Każdy element to (typ, tekst) gdzie typ to:
#   "h1"  — nagłówek sekcji głównej
#   "h2"  — nagłówek podsekcji
#   "p"   — akapit normalny
#   "li"  — punkt listy (z •)
#   "sep" — poziomy separator
_HELP_CONTENT: list[tuple[str, str]] = [
    ("h1", "Instrukcja obsługi Sesyjki"),
    ("p",  "Sesyjka to desktopowy menedżer baz danych dla graczy i mistrzów gry w "
           "systemy TTRPG. Umożliwia katalogowanie podręczników, suplementów, sesji, "
           "graczy i wydawców."),
    ("sep", ""),

    ("h1", "📖 Zakładka: Systemy RPG"),
    ("p",  "Główna biblioteka podręczników i suplementów RPG. Dane wyświetlane są w "
           "hierarchicznej tabeli: System → Podręczniki Główne → Suplementy."),
    ("h2", "Przyciski ribbonu"),
    ("li", "✚ Dodaj System — dodaje nowy wpis do katalogu systemów RPG (np. D&D, Warhammer). "
           "Jest to kategoria nadrzędna, do której przypisuje się podręczniki."),
    ("li", "✚ Dodaj PG/Suplement — dodaje podręcznik główny (PG) lub suplement do wybranego "
           "systemu. Wymaga wcześniejszego istnienia systemu."),
    ("li", "🗑 Usuń — usuwa zaznaczony wiersz (system, podręcznik lub suplement)."),
    ("li", "⚙ Migruj dane — dostępny tylko gdy istnieją stare dane wymagające migracji "
           "do nowej struktury hierarchicznej. Znika po zakończeniu migracji."),
    ("h2", "Pasek narzędziowy tabeli"),
    ("li", "Sortuj — wybierz kolumnę sortowania z listy (ID, Nazwa systemu, Wydawca, Język, "
           "Status, Posiadanie, Cena), następnie kliknij Rosnąco lub Malejąco."),
    ("li", "Filtruj — otwiera panel filtrów: Typ, Język, Status, Wydawca, Posiadanie (PDF/Fizyczny/VTT). "
           "Każdy filtr obsługuje multi-wybór za pomocą toggle-buttonów — kliknij kilka opcji, "
           "aby wyświetlić rekordy spełniające dowolną z nich. Przyciski zawijają się "
           "do nowych wierszy gdy opcji jest dużo."),
    ("li", "Rozwiń wszystko / Zwiń wszystko — przełącza widoczność podrzędnych wierszy "
           "w tabeli hierarchicznej."),
    ("li", "Szukaj — wyszukiwanie tekstowe w czasie rzeczywistym po nazwie systemu."),
    ("li", "Kolumny — umożliwia ukrycie/pokazanie wybranych kolumn tabeli oraz zmianę "
           "ich kolejności przyciskami \u2191/\u2193; ustawienie zapisywane w settings.json. "
           "W sekcji Opcje tabeli znajduje się checkbox \u201ePokaż przycisk edycji\u201d \u2014 "
           "po odznaczeniu ikona \u270f\ufe0f jest ukryta (edycja dostępna przez dwuklik)."),
    ("li", "Ukryj systemy — checkbox w pasku tabeli Systemy RPG; po włączeniu widoczne są "
           "tylko PG i suplementy (wiersze-systemy ukryte)."),
    ("h2", "Edycja rekordów"),
    ("li", "Kliknij ikonę ✏️ w wierszu lub dwukliknij wiersz, aby otworzyć dialog edycji."),
    ("li", "Kliknij nagłówek kolumny, aby posortować po danej kolumnie (przełącza rosnąco/malejąco)."),
    ("li", "Prawym przyciskiem myszy (PPM) na wierszu otwiera menu kontekstowe z opcjami edycji i usunięcia."),
    ("h2", "Pola rekordu PG / Suplementu"),    ("li", "Nazwa/Tytuł * — wymagana nazwa podręcznika lub suplementu."),
    ("li", "Typ — Podręcznik Główny lub Suplement (w tym Starter / Zestaw Startowy)."),
    ("li", "System główny — dla suplementów: opcjonalny wybór systemu-rodzica z kolekcji; "
           "pole obsługuje wpisywanie fragmentu nazwy, aby zawęzić listę propozycji."),
    ("li", "Wydawca — wybór z listy wydawców; można wpisać fragment nazwy, aby zawęzić "
           "listę (dodanie nowego przyciskiem ➕ Dodaj wydawcę)."),
    ("li", "Fizyczny / PDF / VTT — zaznaczenie formy posiadania."),
    ("li", "Cena Fizyczna / Cena PDF / Cena VTT — osobna cena dla każdej formy posiadania "
           "(wyświetlana dynamicznie po zaznaczeniu odpowiedniej formy)."),
    ("li", "Język — PL, ENG, DE, FR, ES, IT."),
    ("li", "Status — Posiadam, Chcę kupić, Przeczytane itp."),
    ("li", "Notatki — dowolny tekst."),
    ("li", "Rok wydania — opcjonalny rok pierwszego wydania podręcznika."),
    ("li", "ISBN — opcjonalny międzynarodowy numer książki."),
    ("sep", ""),
    ("p",  "Dziennik rozegranych sesji. Umożliwia rejestrację każdej sesji z pełnymi metadanymi."),
    ("h2", "Przyciski ribbonu"),
    ("li", "✚ Dodaj Sesję RPG — otwiera formularz nowej sesji."),
    ("li", "🗑 Usuń — usuwa zaznaczoną sesję."),
    ("h2", "Pola sesji"),
    ("li", "Data — picker kalendarza, domyślnie dzisiaj."),
    ("li", "System RPG — filtrowalne pole tekstowe: wpisz fragment nazwy, aby zawęzić "
           "listę propozycji, a następnie kliknij lub wybierz z listy. "
           "Przycisk ➕ obok pola otwiera formularz dodawania nowego systemu RPG "
           "bez zamykania formularza sesji — lista systemów odświeża się automatycznie."),
    ("li", "Typ sesji — wybierz \u201eKampania\u201d lub \u201eJednostrzał\u201d. "
           "Na tej podstawie Sesyjka porównuje oba typy w statystykach."),
    ("li", "Dla jednostrzału podaj tytuł przygody. Dla każdej sesji tej samej kampanii "
           "wpisz ten sam tytuł kampanii, nawet jeśli poszczególne przygody mają inne nazwy."),
    ("li", "Tryb gry — Online, Offline lub Na wydarzeniu. Przycisk przełączany w formularzu; "
           "pole widoczne w tabeli sesji jako osobna kolumna."),
    ("li", "Mistrz Gry — wybór gracza pełniącego funkcję MG. "
           "Checkbox \u201eGra GM-less\u201d (obok przycisku wybóru) pozwala oznaczyć sesję bez Mistrza Gry — "
           "w tabeli sesji wyświetlane jako N/A."),
    ("li", "Gracze — lista graczy uczestniczących w sesji (wielokrotny wybór). "
           "Można dodać nowego gracza bezpośrednio z formularza sesji."),
    ("li", "Notatki do sesji — dowolny tekst powi\u0105zany z dan\u0105 sesj\u0105. "
           "Dodawanie przez menu kontekstowe PPM (\u201eDodaj notatki do sesji\u201d). "
           "Kolumna \u201eNotatki\u201d w tabeli wskazuje \u201eTak\u201d gdy notatka istnieje lub \u201e\u2013\u201d gdy jej nie ma. "
           "Podgl\u0105d przez PPM (\u201eWy\u015bwietl notatki\u201d) lub skr\u00f3t Ctrl+N \u2014 "
           "w trybie podgl\u0105du dost\u0119pne przyciski Edytuj, Zapisz zmiany i Usu\u0144."),
    ("h2", "Filtrowanie i sortowanie"),
    ("li", "Pasek narzędziowy obsługuje filtrowanie po systemie, MG, roku, typie sesji i trybie gry. "
           "Filtry mają multi-wybór: klikaj kolejne opcje (toggle-buttony), aby zawęzić widok "
           "do wielu wartości jednocześnie. Brak zaznaczenia = pokaż wszystko."),
    ("li", "Sortowanie po dacie, systemie, MG."),
    ("sep", ""),

    ("h1", "👥 Zakładka: Gracze"),
    ("p",  "Baza danych graczy uczestniczących w sesjach."),
    ("li", "✚ Dodaj Gracza — formularz z pseudonimem, imieniem, płcią, social media "
           "oraz polem \u201eGrupa\u201d. Pole Grupa przyjmuje tagi rozdzielone przecinkami "
           "(np. \u201eDrużyna A, Kampania 2\u201d) — gracz może należeć do wielu grup jednocześnie."),
    ("li", "🗑 Usuń — usuwa gracza (uwaga: usunięcie gracza będącego MG sesji wymaga "
           "ręcznej korekty sesji)."),
    ("li", "Edycja — kliknij ikonę ✏️ lub dwukliknij wiersz."),
    ("li", "Kolumny — przycisk w górnym pasku zakładki Gracze; otwiera dialog z "
           "checkboxami widoczności kolumn i przyciskami \u2191/\u2193 do zmiany kolejności. "
           "W sekcji Opcje tabeli: checkbox \u201ePokaż przycisk edycji\u201d. Ustawienia zapisywane w settings.json."),
    ("li", "Szybkie zaznaczanie grupy w sesjach — przy dodawaniu i edycji sesji panel "
           "\u201eZaznacz grupę\u201d pozwala jednym kliknięciem zaznaczyć wszystkich graczy z wybranego tagu."),
    ("sep", ""),

    ("h1", "🏢 Zakładka: Wydawcy"),
    ("p",  "Katalog wydawców gier RPG powiązanych z podręcznikami w bazie."),
    ("li", "✚ Dodaj Wydawcę — nazwa (wymagana), strona internetowa, kraj."),
    ("li", "🗑 Usuń — usuwa wydawcę (nie usuwa powiązanych podręczników — tylko rozłącza relację)."),
    ("li", "Edycja — kliknij ikonę ✏️ lub dwukliknij wiersz."),
    ("sep", ""),

    ("h1", "📊 Zakładka: Statystyki"),
    ("h2", "Karty i widok zwykły"),
    ("p",  "Na każdej z trzech kart wybierz jedną z dziesięciu statystyk. Sesyjka zapamięta "
           "statystykę, tryb, okresy i miarę osobno dla każdej karty."),
    ("li", "Domyślnie widzisz sesje według lat, porównanie ról MG i gracza oraz sesje "
           "według systemu. Wykres sesji według lat pokazuje wszystkie lata jednocześnie."),
    ("li", "W pozostałych zestawieniach, w tym w porównaniu ról MG i gracza oraz liczbie "
           "sesji według systemu, wybierz rok lub \u201eWszystkie lata\u201d. Zmiana okresu "
           "lub sortowania w powiększeniu dotyczy tylko otwartego okna."),
    ("li", "Dane wczytują się w tle. Aby pobrać je ponownie, kliknij "
           "\u201eOdśwież statystyki\u201d."),
    ("h2", "Porównaj lata"),
    ("p",  "Na karcie lub w powiększeniu kliknij \u201ePorównaj lata\u201d. Wybierz "
           "dwa różne lata z zapisanymi sesjami. Niebieski oznacza rok bazowy, a "
           "pomarańczowy rok porównywany. Przycisk ⇄ zamienia je miejscami."),
    ("li", "Z listy miar wybierz, co chcesz porównać. Na przykład w statystyce miesięcznej "
           "możesz wybrać liczbę sesji lub średnią liczbę graczy. Miesiąc bez sesji "
           "ma wynik 0 sesji i nie ma średniej."),
    ("li", "Sesyjka odejmuje wynik bazowy od porównywanego. Zmiana z 8 do 12 sesji to "
           "+4 i +50%. W drugą stronę to −4 i −33,3%. Kreska oznacza brak danych lub "
           "niemożność obliczenia procentu przy zerowej wartości bazowej."),
    ("li", "Zmiana udziału z 30% do 40% to +10 punktów procentowych (p.p.). W statystyce "
           "\u201eSesje według lat\u201d udział liczony jest względem wszystkich sesji "
           "z rozpoznanym rokiem."),
    ("li", "W rankingach wybierz \u201eMiejsce w rankingu\u201d. Awans z 5. na 2. miejsce "
           "to ↑ 3. Wejście oznacza obecność tylko w roku porównywanym, a Poza tylko "
           "w bazowym. Przy porównaniu liczby sesji brak wystąpień w roku daje 0."),
    ("li", "Strzałki zmieniają stronę wykresu i tabeli razem. Wybór w powiększeniu nie "
           "zmienia karty. Kliknij \u201eWidok zwykły\u201d, aby wrócić do poprzedniego "
           "zestawienia."),
    ("h2", "Gracze i MG"),
    ("p",  "Te trzy zestawienia uwzględniają graczy i MG ze wszystkich sesji w wybranym "
           "okresie. Główny użytkownik jest pomijany. Jeśli go nie ustawisz, zobaczysz "
           "wszystkich uczestników. Osoba w obu rolach liczy się w sesji tylko raz."),
    ("li", "Gracze według płci — pierścień pokazuje liczbę różnych osób. Obok każdej "
           "grupy znajdziesz liczbę osób i procent całości."),
    ("li", "Liczba wspólnych sesji — kości pokazują, ile osób zagrało z Tobą tylko raz, "
           "a ile więcej razy. Udziały odnoszą się do wszystkich osób z wybranego okresu."),
    ("li", "Ranking graczy — przy każdej ksywce znajdziesz liczbę sesji oraz odsetek "
           "wszystkich sesji z udziałem tej osoby. Udział w 3 z 12 sesji daje 25%."),
    ("li", "Gracze z takim samym wynikiem dzielą miejsce (1, 2, 2, 3). Na podium "
           "zobaczysz ich ksywki. Kolory w tabeli wyróżniają pierwsze 10 miejsc."),
    ("h2", "Sesje"),
    ("li", "Sesje w miesiącu — słupki pokazują liczbę sesji, a linia średnią liczbę "
           "graczy zapisaną w sesjach, bez MG. Kreska oznacza miesiąc bez sesji."),
    ("li", "Jednostrzały vs Kampanie — każda oznaczona sesja liczy się osobno. "
           "Procenty odnoszą się do wszystkich sesji z okresu. Karta sygnalizuje "
           "brak oznaczenia lub oba oznaczenia naraz. W tym drugim przypadku sesja "
           "wchodzi do obu grup."),
    ("h2", "Przygody i kampanie"),
    ("p",  "Wybierz rok lub \u201eWszystkie lata\u201d. Każdy wiersz odpowiada jednemu "
           "systemowi RPG. Kolory wykresu i tabeli wskazują typ przygody."),
    ("li", "Na słupkach pierwsza liczba oznacza różne tytuły, a liczba w nawiasie "
           "oznacza sesje tego typu. Pomarańczowe 1 (1) i fioletowe 1 (4) to jeden "
           "jednostrzał na jednej sesji oraz jedna kampania na czterech sesjach."),
    ("li", "Sesyjka liczy tytuły jednostrzałów i kampanii osobno dla każdego systemu. "
           "Pomija różnice w wielkości liter i odstępach. Kampania z dwóch lat liczy się "
           "raz w każdym roku i raz w zestawieniu wszystkich lat."),
    ("li", "Sesje bez odpowiedniego tytułu wchodzą do liczby w nawiasie oraz do kolumny "
           "\u201eBez tytułu\u201d. Zapis 0 (2) oznacza dwie sesje bez znanego tytułu."),
    ("li", "W polu \u201eSortowanie\u201d wybierz liczbę sesji (domyślnie) lub liczbę "
           "przygód. Ta druga opcja sumuje różne jednostrzały i kampanie. Przy remisie "
           "decyduje liczba sesji, następnie nazwa systemu. Karta zapamiętuje wybór."),
    ("li", "Na karcie wykres pokazuje do pięciu pierwszych systemów. W powiększeniu "
           "wykres i tabela pokazują do dziesięciu systemów na stronie."),
    ("h2", "Najdłuższe kampanie"),
    ("p",  "Ranking porządkuje kampanie od największej liczby sesji. Wybierz rok, aby "
           "policzyć sesje tylko z tego roku, lub \u201eWszystkie lata\u201d, aby "
           "zsumować sesje z całej kampanii. Remisy dają wspólne miejsce (1, 2, 2, 3)."),
    ("li", "Ten sam tytuł w różnych systemach oznacza osobne kampanie. W obrębie systemu "
           "wielkość liter i dodatkowe odstępy nie mają znaczenia. Sesyjka pomija sesje "
           "bez tytułu kampanii i podaje ich liczbę nad wykresem."),
    ("li", "Wykres na karcie pokazuje do pięciu kampanii, a tabela cały ranking. "
           "Najedź na ucięty tytuł lub nazwę systemu, aby zobaczyć pełny tekst. "
           "W powiększeniu każda strona mieści do dziesięciu kampanii."),
    ("h2", "Powiększenie i strony"),
    ("li", "Kliknij \u201ePowiększ\u201d lub wykres. Okno możesz zmaksymalizować. "
           "W powiększonych tabelach strony zmieniasz strzałkami bez przewijania."),
    ("li", "W zwykłym widoku miesięcznym mieści się cały rok. Przy porównaniu lat każda "
           "strona pokazuje sześć miesięcy. W zwykłym zestawieniu ról na stronie widać "
           "do dziesięciu lat."),
    ("li", "Pierwsza strona rankingu graczy pokazuje miejsca 1–10. Przy licznych remisach "
           "dalsze ksywki znajdziesz na stronie z dopiskiem \u201e(cd.)\u201d."),
    ("sep", ""),

    ("h1", "🔧 Panel kontrolny (prawy górny róg)"),
    ("h2", "Skala czcionki"),
    ("p",  "Suwak 80%–120% skaluje czcionkę w całej aplikacji (tabele, dialogi, "
           "wykresy). Ustawienie jest zapamiętywane między uruchomieniami."),
    ("h2", "Tryb jasny / ciemny"),
    ("p",  "Przełącznik między jasnym (domyślnym) a ciemnym motywem interfejsu. "
           "Zmiana jest natychmiastowa i zapamiętywana."),
    ("sep", ""),

    ("h1", "💾 Bazy danych i pliki"),
    ("p",  "Aplikacja przechowuje dane w czterech plikach SQLite w katalogu:"),
    ("p",  "%LOCALAPPDATA%\\Sesyjka\\"),
    ("li", "systemy_rpg.db — podręczniki i systemy RPG."),
    ("li", "sesje_rpg.db — sesje i powiązania sesja–gracz."),
    ("li", "gracze.db — gracze."),
    ("li", "wydawcy.db — wydawcy."),
    ("p",  "Ustawienia (sortowanie, filtry, motyw, skala czcionki) są zapisywane w pliku "
           "settings.json w tym samym katalogu."),
    ("sep", ""),

    ("h1", "📤 Transfer danych"),
    ("p",  "Okno transferu danych umożliwia eksport i import wszystkich baz do/z pliku "
           "archiwum lub arkusza kalkulacyjnego. Dostępne z przycisku w ribbonie."),
    ("h2", "Eksport"),
    ("li", "ZIP — pakuje wszystkie 4 pliki .db do archiwum. Przydatny do backupu i "
           "przenoszenia całej bazy między komputerami."),
    ("li", "Excel (.xlsx) — eksportuje wszystkie bazy do jednego pliku .xlsx. Każda tabela "
           "SQLite to osobny arkusz (nazwa: Label — tabela). Wiersz nagłówkowy ma niebieskie tło "
           "i białą pogrubioną czcionkę. Szerokości kolumn są automatycznie dopasowane (maks. 50 znaków). "
           "Wymaga zainstalowanego pakietu openpyxl (dołączonego do exe)."),
    ("h2", "Import"),
    ("li", "Wybierz archiwum ZIP zawierające pliki .db. Aplikacja zastąpi bieżące bazy "
           "danymi z archiwum i automatycznie przeprowadzi migrację do aktualnego schematu."),
    ("li", "Przed importem wykonywana jest automatyczna kopia zapasowa bieżących danych."),
    ("sep", ""),

    ("h1", "👁️ Tryb gościa"),
    ("p",  "Tryb gościa umożliwia przeglądanie danych z innego archiwum ZIP bez "
           "nadpisywania własnej bazy. Dostępny z przycisku w ribbonie."),
    ("li", "W trybie gościa wszystkie operacje zapisu są zablokowane: ikona ✏️, "
           "podwójne kliknięcie, menu PPM oraz przyciski Dodaj/Usuń są nieaktywne lub "
           "pokazują komunikat ostrzegawczy."),
    ("li", "Ribbon wyświetla pomarańczowy pasek z informacją o aktywnym trybie gościa."),
    ("li", "Klikni\u0119cie \u201eWr\u00f3\u0107 do swoich danych\u201d przywraca w\u0142asn\u0105 baz\u0119 i wy\u0142\u0105cza tryb go\u015bcia. "
           "Statystyki od\u015bwie\u017caj\u0105 si\u0119 automatycznie przy klikni\u0119ciu zak\u0142adki."),
    ("sep", ""),

    ("h1", "⌨️ Skróty i wskazówki"),
    ("li", "Enter w polu wyszukiwania — odświeża widok filtrowany."),
    ("li", "Kliknięcie nagłówka kolumny — sortowanie rosnąco/malejąco (przełącza)."),
    ("li", "Przeciągnięcie krawędzi nagłówka kolumny — ręczna zmiana szerokości; ustawienie jest "
           "zapamiętywane między uruchomieniami (settings.json). Uchwyty resize (kursor ↔) "
           "są widoczne w pasku nazw kolumn tuż pod ribboną. Przeciągnij krawędź kolumny w tym "
           "pasku, aby zmienić szerokość."),
    ("li", "PPM na wierszu tabeli — menu kontekstowe (edycja, usuń, notatki do sesji)."),
    ("li", "Podwójne kliknięcie wiersza — szybka edycja rekordu."),
    ("li", "Ctrl+N (w zakładce Sesje RPG) — wyświetl notatki zaznaczonej sesji; "
           "je\u015bli sesja nie ma notatek, pojawia si\u0119 komunikat z podpowiedzi\u0105."),
    ("li", "Przycisk ➕ Dodaj wydawcę w formularzu PG — dodaje wydawcę bez zamykania "
           "głównego formularza i automatycznie go zaznacza."),
    ("sep", ""),

    ("h1", "ℹ️ Informacje techniczne"),
    ("li", "Platforma: Windows 10+."),
    ("li", "GUI: Python + CustomTkinter + tkinter/ttk."),
    ("li", "Tabele: CTkDataTable (własny widget) — sortowanie, hierarchia, tooltipy, ikony."),
    ("li", "Wykresy: matplotlib."),
    ("li", "Eksport Excel: openpyxl."),
    ("li", "Baza danych: SQLite (lokalna, bez serwera)."),
    ("li", "Autor: Marcin \"Zuraff\" Żurawicz."),
]


def show_help_dialog(parent: Any) -> None:
    """Wyświetla okno pomocy z instrukcją obsługi aplikacji."""
    _dark: bool = getattr(parent, 'dark_mode', False)
    ctk.set_appearance_mode("dark" if _dark else "light")

    dialog = create_ctk_toplevel(parent)
    dialog.title("Pomoc — instrukcja obsługi")
    dialog.resizable(True, True)
    dialog.transient(parent)
    apply_safe_geometry(dialog, parent, 700, 760)

    # ── Główna ramka ──────────────────────────────────────────────────────
    outer = ctk.CTkFrame(dialog)
    outer.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

    # Nagłówek (stały)
    header = ctk.CTkLabel(
        outer,
        text="📖  Pomoc — Sesyjka",
        font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(18), weight="bold"),
    )
    header.pack(pady=(12, 4))

    ttk.Separator(outer, orient="horizontal").pack(fill=tk.X, padx=10, pady=(0, 8))

    # ── Scrollowany obszar treści ─────────────────────────────────────────
    scroll = ctk.CTkScrollableFrame(outer)
    scroll.pack(fill=tk.BOTH, expand=True, padx=6, pady=(0, 8))

    _render_content(scroll, _dark)

    # ── Przycisk zamknięcia ───────────────────────────────────────────────
    close_btn = ctk.CTkButton(
        outer,
        text="Zamknij",
        command=dialog.destroy,
        width=110,
        height=32,
        font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(11)),
    )
    close_btn.pack(pady=(0, 10))


def _render_content(parent: Any, dark: bool) -> None:
    """Renderuje elementy treści pomocy w podanym kontenerze."""
    accent_color = "#c8943a" if dark else "#8b5e0a"
    h1_color     = "#f0e6d0" if dark else "#1a1410"
    h2_color     = "#c8943a" if dark else "#6b3a0a"
    p_color      = "#d4c8b0" if dark else "#2a2018"
    li_color     = "#b8a888" if dark else "#3a2e20"
    sep_color    = "#4a3828" if dark else "#c8b090"

    for kind, text in _HELP_CONTENT:
        if kind == "h1":
            lbl = ctk.CTkLabel(
                parent,
                text=text,
                font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(14), weight="bold"),
                text_color=h1_color,
                anchor="w",
                justify="left",
            )
            lbl.pack(fill=tk.X, padx=4, pady=(14, 2))

        elif kind == "h2":
            lbl = ctk.CTkLabel(
                parent,
                text=text,
                font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(11), weight="bold"),
                text_color=h2_color,
                anchor="w",
                justify="left",
            )
            lbl.pack(fill=tk.X, padx=12, pady=(8, 1))

        elif kind == "p":
            lbl = ctk.CTkLabel(
                parent,
                text=text,
                font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(11)),
                text_color=p_color,
                anchor="w",
                justify="left",
                wraplength=620,
            )
            lbl.pack(fill=tk.X, padx=12, pady=(3, 3))

        elif kind == "li":
            # Ramka z punktorim
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill=tk.X, padx=16, pady=(1, 1))

            ctk.CTkLabel(
                row,
                text="•",
                font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(11)),
                text_color=accent_color,
                width=16,
                anchor="nw",
            ).pack(side=tk.LEFT, anchor="nw", padx=(0, 4))

            ctk.CTkLabel(
                row,
                text=text,
                font=ctk.CTkFont(family="Segoe UI", size=scale_font_size(11)),
                text_color=li_color,
                anchor="w",
                justify="left",
                wraplength=590,
            ).pack(side=tk.LEFT, fill=tk.X, expand=True, anchor="nw")

        elif kind == "sep":
            frm = tk.Frame(parent, bg=sep_color, height=1)
            frm.pack(fill=tk.X, padx=4, pady=(8, 4))
