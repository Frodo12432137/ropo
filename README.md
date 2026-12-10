# ECMWF GRIB2 ENS Polska — test lokalny

Test sprawdza, czy nową paczkę ECMWF można wyeksportować do układu CSV używanego przez dotychczasową ścieżkę ENS Polska. Przykładowa nazwa z dostawy to `pol_a1_ifs-ens_od_enfo_pf_20260901T000000Z_20260903T150000Z_63h_X2250`. Oznacza start 1 września 2026 o 00:00 UTC, ważność 3 września o 15:00 UTC i krok 63 godziny.

## Zmiany w odczycie GRIB i zapisie CSV

| Obszar | Dotychczasowy kod | Test GRIB2 |
| --- | --- | --- |
| Rozpoznanie pliku | Prefiks `A1E…` lub `T1E…`. Kod scalający wyznaczał wersję prognozy z pierwszych 11 znaków nazwy. | Parser pobiera z nowej nazwy typ `pf` lub `cf`, czas startu, czas ważności i krok. Sprawdza zgodność z metadanymi GRIB2. Grupuje pliki według pełnego czasu startu i sortuje po liczbowym kroku, więc `10h` następuje po `9h`. Obsługuje pliki bez rozszerzenia i pomija `.idx`. |
| Dekodowanie | `xarray` i `cfgrib` otwierały dane ENS w grupach według `dataType`, a parser pobierał część współrzędnych i numer członka według pozycji w indeksie. | ecCodes odczytuje komunikaty GRIB2 także wtedy, gdy jeden komunikat zawiera kilka pól. Dane trafiają do wiersza według członka zespołu, punktu siatki i kroku. Numer członka `pf` jest odczytywany z `perturbationNumber`. Prognoza kontrolna `cf` dostaje `number=-1`, zgodnie z konwencją starego parsera dla pola kontrolnego bez wymiaru `number`. |
| Nazwy parametrów | Nazwy kolumn pochodziły z `cfgrib` i schematu `A1E_PL`. | Zachowana jest kolejność 24 kolumn ze schematu `A1E_PL`. Nazwy ecCodes `2t`, `10u`, `10v`, `100u`, `100v` są zapisywane jako `t2m`, `u10`, `v10`, `u100`, `v100`. Wartości są zapisywane w jednostkach odczytanych z GRIB2. Brakujące wartości i nieobecne parametry pozostawiają puste komórki. |
| Siatka i scalanie | Parser zapisywał częściowe CSV, a osobny skrypt scalał je do `nowe`. Współrzędne były zaokrąglane do jednego miejsca po przecinku. | Jeden CSV na czas startu, np. `20260901T000000Z.csv`. Przed scaleniem parser sprawdza zgodność siatki i wykrywa duplikaty pól. Domyślne zaokrąglenie odpowiada staremu parserowi. Jeśli powstają przez nie duplikaty punktów, `--full-coordinates` pozwala zachować pełną precyzję. |

Przejście na bezpośredni odczyt przez ecCodes jest sposobem przetestowania nowej paczki. Biblioteka obsługuje obie edycje GRIB. Tabela opisuje zmiany w konkretnym parserze i w dostawie, których zgodność z rzeczywistymi danymi trzeba jeszcze sprawdzić. [Przykład dekodowania ECMWF](https://confluence.ecmwf.int/pages/viewpage.action?pageId=583775619) · [Komunikaty wielopolowe GRIB2](https://confluence.ecmwf.int/spaces/ECC/pages/47284671/grib_multi) · [Baza parametrów ECMWF](https://codes.ecmwf.int/grib/param-db/)

## Jak otworzyć pliki na komputerze służbowym

Skopiuj `run_local_grib2_test.py` do katalogu roboczego i otwórz go w VS Code. Wybierz interpreter Pythona 3.9 lub nowszy. Sprawdź w terminalu VS Code, czy ten interpreter ma ecCodes. Jeśli go brakuje, zainstaluj go w używanym środowisku. [Instrukcja ecCodes dla Pythona](https://github.com/ecmwf/eccodes-python#installation)

```powershell
python -m pip install "eccodes>=2.43"
python -m eccodes selfcheck
```

### Uruchomienie strzałką w VS Code

Na początku skryptu ustaw `INPUT_DIR` na pełną ścieżkę do katalogu `GRIB2`, skopiowaną z paska adresu w Eksploratorze. Ścieżka może prowadzić na dysk sieciowy. `OUTPUT_DIR` domyślnie wskazuje `wynik_grib2` obok pliku `.py`. Możesz podać inną ścieżkę, np. taką jak w poniższym przykładzie.

```python
INPUT_DIR = Path(r'C:\Dane\ECMWF\GRIB2')
OUTPUT_DIR = Path(r'C:\Dane\ECMWF\wynik_grib2')
INSPECT_ONLY = True
MAX_STEP = 1
```

Zapisz plik i kliknij **▶ Run Python File** w prawym górnym rogu edytora. Przy ustawieniach z przykładu w terminalu pojawi się tabela z parametrami GRIB2 dla kroków do 1h. Do próbnego CSV ustaw `INSPECT_ONLY = False`. Do zapisu całej paczki ustaw też `MAX_STEP = None`. Jeśli najpierw robisz próbny eksport, możesz nadać mu osobny `OUTPUT_DIR`.

### Uruchomienie z PowerShella

Ścieżki podane w terminalu mają pierwszeństwo przed ustawieniami w pliku. Z `--inspect` skrypt wyświetli tabelę z `shortName`, poziomem, jednostką, typem kroku, kolumną CSV i liczbą komunikatów. Wystarczy zdjęcie tej tabeli.

```powershell
$grib = 'TU_WKLEJ_PEŁNĄ_ŚCIEŻKĘ_DO_FOLDERU_GRIB2'
python .\run_local_grib2_test.py $grib --inspect --max-step 1
```

Eksport próbny z tych samych kroków można zapisać osobno. Po udanej próbie pomiń `--max-step`, aby przetworzyć całą paczkę.

```powershell
python .\run_local_grib2_test.py $grib --max-step 1 --output-dir .\wynik_proba
python .\run_local_grib2_test.py $grib --output-dir .\wynik_grib2
```

Wyniki znajdziesz w `wynik_grib2\csv\Polska\ENS\nowe`. Plik CSV dla danego uruchomienia pojawia się po pomyślnym przetworzeniu wszystkich wybranych plików tego uruchomienia. Ponowne udane uruchomienie w tym samym katalogu podmienia odpowiadający CSV. Skrypt czyta pliki wejściowe w miejscu na dysku i zapisuje wynik w podanym katalogu. Log pokazuje pierwszy i ostatni znaleziony krok oraz liczbę plików. Jest to zakres znalezionych danych, a kompletność dostawy zależy od oczekiwanego harmonogramu.

## Wynik testu i zgodność z bazą

Na wygenerowanych plikach GRIB2 sprawdzono odczyt komunikatów wielopolowych, `pf` i `cf`, grupowanie dwóch uruchomień, krok przekraczający dobę, zachowanie schematu CSV i pustych wartości oraz odrzucanie konfliktów bez publikowania częściowego CSV. Nagłówek porównano z lokalną kopią konfiguracji `A1E_PL`.

Na paczce służbowej pozostaje sprawdzić, które parametry i jednostki są faktycznie dostarczane, zwłaszcza dla pól akumulowanych i albedo, oraz czy współrzędne i wartości odpowiadają plikowi używanemu przez import. Warto porównać też nazwy wynikowych plików. Jeśli import korzysta ze starego 11-znakowego identyfikatora zamiast samej zawartości CSV, trzeba potwierdzić regułę nazewnictwa na przykładowym pliku z produkcji. Test obejmuje ENS Polska.
