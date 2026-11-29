# VE/AFR Auto-Tune Dyno Logger — design doc (rusEFI, Rotax V990 / Aprilia_RusEfi)

## Intencja i dlaczego
Mariusz tunuje silnik Rotax V990 (V-twin) na sterowniku rusEFI na hamowni. Chce
samodzielny program, który **sam loguje dane z ECU na żywo** (bez konieczności
trzymania otwartego TunerStudio podczas przejazdu dyno) i na podstawie
zebranych danych generuje gotową, poprawioną mapę VE (plik .msq) do wgrania.

## Cele
- Standalone narzędzie (Python), które łączy się bezpośrednio z ECU rusEFI
  przez port szeregowy (USB) i loguje telemetrię live podczas sesji na
  hamowni, bez potrzeby uruchomionego TunerStudio.
- Konfigurowalna częstotliwość logowania (domyślnie 20 Hz) kanałów: RPM, MAP
  (kPa), TPS, lambda, CLT, IAT, VBatt, znacznik czasu.
- Po sesji — przeliczenie tabeli VE (16x16, RPM x Load kPa) na podstawie
  zebranych danych oraz aktualnego `CurrentTune.msq` jako bazy.
- Wyjście: nowy plik `.msq` z podmienioną tabelą VE + raport pokrycia/zmian
  per komórka (CSV lub tekst), do ręcznego wgrania przez TunerStudio.

## Nie-cele
- Brak zamkniętej pętli real-time (korekta w locie podczas jazdy) — tylko
  post-processing po zakończonej sesji.
- Brak automatycznego wgrywania zmienionej mapy do ECU.
- Brak własnego GUI na start — interfejs CLI wystarczy.
- Brak integracji z oprogramowaniem samej hamowni (API dyno) — pracujemy
  wyłącznie na danych z ECU.

## Anty-cele
- Program nie może wymagać uruchomionego TunerStudio w tle — to kluczowe
  wymaganie ("sam loguje").
- Odpytywanie ECU nie może kolidować z inną komunikacją na tej samej
  magistrali (np. jednoczesne połączenie TunerStudio + nasz program).

## Co już wiemy (z plików projektu w Aprilia_RusEfi)
- Sygnatura firmware: `rusEFI master.2026.11.06.mre_f4.425490096`.
- Protokół TunerStudio/rusEFI (z `projectCfg/mainController.ini`):
  - `queryCommand = "S"`, `versionInfo = "V"`.
  - Odczyt live-channels: `ochGetCommand = "O%2o%2c"` (komenda 'O' + 2-bajtowy
    offset + 2-bajtowy count), `ochBlockSize = 2248` bajtów.
  - Pola istotne dla auto-tune (offset w bloku, typ, skala):
    `RPMValue` (offset 4, U16, ×1), `TPSValue` (offset 22, S16, ×0.01),
    `MAPValue` (offset 30, U16, ×0.03333 kPa), `lambdaValue` (offset 34, U16,
    ×1e-4 — rusEFI już oddaje gotową wartość lambda, nie surowe napięcie
    sondy Innovate), `coolant`/CLT (offset 14, S16, ×0.01 °C), `intake`/IAT
    (offset 16, S16, ×0.01 °C), `VBatt` (offset 36, U16, ×0.001 V).
  - Dokładne ramkowanie pakietów (prefiks długości + CRC) jest standardowe
    dla rodziny MegaSquirt/rusEFI, ale nie jest w 100% potwierdzone samym
    plikiem .ini — wymaga weryfikacji przy pierwszym teście komunikacji.
- Tabele w `CurrentTune.msq`: `veTable` 16×16 (`veRpmBins` × `veLoadBins`,
  kPa), osobna `lambdaTable` 16×16 (target AFR/lambda, też RPM×kPa).
- Sonda: Innovate, wideband, podłączona przez CAN1 — ale `lambdaValue` w
  strumieniu live jest już przeliczony przez firmware, więc nie musimy
  dekodować surowego sygnału CAN sondy.
- Foldery `DataLogs`/`TuneView` w projekcie są obecnie puste — nie ma jeszcze
  przykładowego logu z hamowni do testów.

## Rozważane podejścia
1. **Własna implementacja protokołu szeregowego (rekomendowane)** — Python +
   pyserial, program sam otwiera port COM i rozmawia z ECU komendami
   'S'/'V'/'O', parsując blok OutputChannels wg definicji z ini. W pełni
   standalone, zero zależności od TunerStudio w trakcie sesji.
   Trade-off: trzeba samodzielnie potwierdzić dokładne ramkowanie pakietów
   (długość/CRC) — ryzyko kilku iteracji przy pierwszym podłączeniu do ECU.
2. **TunerStudio loguje, program tylko przetwarza plik .msl/.csv** — prostsze
   i pewniejsze technicznie, ale wymaga uruchomionego TunerStudio podczas
   przejazdu — sprzeczne z wymaganiem "sam loguje".
3. **Pośrednictwo przez rusEFI Console (Java)** — uruchomienie konsoli w tle
   i parsowanie jej logów. Dodatkowa zależność od Javy/konsoli, mniej
   kontroli nad formatem i częstotliwością.

**Wybrane: podejście 1**, zgodnie z wyraźnym wymaganiem samodzielnego
logowania.

## Decyzje projektowe (wybory budującego, do akceptacji)
- Język/biblioteki: Python 3, `pyserial` do komunikacji, `lxml`/`ElementTree`
  do odczytu i zapisu `.msq` (to XML), opcjonalnie `pandas` do agregacji
  logu.
- Format logu pośredniego: CSV z timestampem + wszystkimi logowanymi
  kanałami (czytelne do podglądu/debugowania).
- Domyślna częstotliwość logowania: 20 Hz, konfigurowalna z CLI.
- Algorytm korekty VE: dla każdego punktu danych — interpolacja bilinearna
  do 4 najbliższych komórek siatki VE, ważenie wkładu odwrotnie
  proporcjonalne do odległości, agregacja błędu
  `korekta = stara_VE × (lambda_zmierzona / lambda_target)`.
- Próg pokrycia komórki: min. 3 próbki (konfigurowalny); komórki poniżej
  progu zostają niezmienione i oznaczone w raporcie jako "brak danych".
- Wygładzanie: tylko gdy korekta komórki odstaje >15% od sąsiadów przy
  niskim pokryciu.
- Plik wyjściowy: kopia `CurrentTune.msq` z podmienioną `veTable` + osobny
  raport (CSV/tekst) pokrycia i wielkości korekty per komórka.
- **Filtr stanu ustalonego:** próbka liczy się do binowania tylko gdy
  |dRPM/dt| i |dTPS/dt| mieszczą się w konfigurowalnych progach (domyślnie
  np. <50 RPM/s, <2%/s) w krótkim oknie czasu — odrzuca próbki złapane
  w trakcie zmiany biegu/gazu.
- **Kompensacja opóźnienia lambdy:** konfigurowalny parametr przesunięcia
  czasowego kanału `lambdaValue` względem pozostałych (sonda + CAN +
  przeliczenie w firmware wprowadzają pewne opóźnienie); domyślnie 0,
  do skalibrowania przy pierwszych testach.
- **Closed-loop fuel correction:** założenie robocze — podczas sesji
  tuningowych na hamowni closed-loop ma być wyłączony (standardowa
  praktyka przy VE tuningu), bo inaczej zmierzona lambda odzwierciedla
  już częściową korektę ECU i formuła `korekta = stara_VE × (lambda/target)`
  zafałszuje wynik. Narzędzie sprawdzi dostępne flagi stanu w bloku
  OutputChannels i wypisze ostrzeżenie w raporcie, jeśli wygląda na to, że
  closed-loop był aktywny podczas logowania.

## Odpowiedzi Mariusza (zatwierdzone, projekt gotowy do planu budowy)
- **Protokół testów na hamowni: ciągły ramping/sweep** po zakresie obrotów
  (typowe pull WOT), nie utrzymywane punkty stałe. Konsekwencje dla planu:
  - Próg pokrycia komórki ("min. 3 próbki") interpretujemy jako próbki
    złapane przelotem podczas sweepu — filtr stanu ustalonego musi być
    dobrany pod ruch ciągły (dopuszcza stałe tempo narastania RPM, odrzuca
    tylko gwałtowne skoki/szarpnięcia gazu, zmiany biegu, zdjęcie gazu).
  - Kompensacja opóźnienia kanału `lambdaValue` względem RPM/MAP/TPS staje
    się ważniejsza niż przy hold-ach — przy sweepie błąd czasowy realnie
    przesuwa próbkę do sąsiedniej komórki RPM. Domyślny parametr zostaje
    konfigurowalny, ale instrukcja/plan powinny zalecić jego kalibrację
    jako pierwszy krok po zebraniu pierwszego loga.
- **Closed-loop fuel correction: wyłączany na czas sesji tuningowych** —
  założenie z projektu potwierdzone, ostrzeżenie w raporcie zostaje jako
  zabezpieczenie.
- **Port COM: wybieralny w narzędziu** (lista dostępnych portów do wyboru
  przy starcie), **baudrate stały: 115200**.
- **`lambdaTable` też podlega korekcie/aktualizacji**, tym samym
  mechanizmem co `veTable` (interpolacja bilinearna, próg pokrycia,
  wygładzanie) — program zapisuje do niej rzeczywiście osiągnięte wartości
  lambda ze zebranego loga tam, gdzie pokrycie komórki jest wystarczające;
  raport pokrycia/zmian obejmuje obie tabele.
- **System docelowy: Windows** — pyserial sam obsługuje nazwy portów
  (`COM3` itd.), więc nie ma potrzeby specjalnego kodu per-OS; lista portów
  w CLI ma po prostu pokazywać to, co widzi Windows.
- **Pozostaje do zweryfikowania przy pierwszym teście (nie blokuje planu):**
  dokładne ramkowanie protokołu szeregowego (prefiks długości, CRC) — jeśli
  odczyt nie zadziała od razu, pierwszy krok diagnostyczny to podsłuchanie
  krótkiej sesji TunerStudio↔ECU (np. wirtualny port COM / sniffer), żeby
  odczytać realne bajty ramki.
