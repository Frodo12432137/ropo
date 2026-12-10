from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

# Ustawienia przy uruchomieniu strzałką w VS Code.
SCRIPT_DIR = Path(__file__).resolve().parent
INPUT_DIR = SCRIPT_DIR / 'GRIB2'  # Np. Path(r'C:\Dane\ECMWF\GRIB2')
OUTPUT_DIR = SCRIPT_DIR / 'wynik_grib2'  # Np. Path(r'C:\Dane\ECMWF\wynik_grib2')
INSPECT_ONLY = False  # True wypisuje parametry GRIB2 bez zapisu CSV.
MAX_STEP = None  # None przetwarza całą paczkę. Wpisz 1, aby sprawdzić tylko 0h i 1h.

# Column order from the A1E_PL schema used by the existing weath export.
ENS_PL_COLUMNS = (
    'latitude', 'longitude', 'time', 'step', 'surface', 'valid_time',
    't2m', 'u10', 'v10', 'tcc', 'ssrd', 'v100', 'u100', 'dsrp', 'vis', 'al',
    'zone', 'dataType', 'number', 'sf', 'sp', 'sd', 'crr', 'lsrr',
)
TIMESTAMP = '%Y%m%dT%H%M%SZ'
FILENAME = re.compile(
    r'pol_a1_ifs-ens_od_enfo_(?P<kind>pf|cf)_'
    r'(?P<run>\d{8}T\d{6}Z)_(?P<valid>\d{8}T\d{6}Z)_'
    r'(?P<hours>\d+)h_X\d+(?:\.grib2?|\.grb2?)?',
    re.IGNORECASE,
)
ALIASES = {'2t': 't2m', '10u': 'u10', '10v': 'v10', '100u': 'u100', '100v': 'v100'}
METADATA_COLUMNS = {'latitude', 'longitude', 'time', 'step', 'surface', 'valid_time', 'zone', 'dataType', 'number'}
WEATHER_COLUMNS = tuple(column for column in ENS_PL_COLUMNS if column not in METADATA_COLUMNS)


@dataclass(frozen=True)
class ForecastFile:
    path: Path
    run: datetime
    valid: datetime
    hours: int
    kind: str


def find_forecasts(folder: Path, max_step: int | None) -> dict[datetime, list[ForecastFile]]:
    forecasts = defaultdict(list)
    seen = set()
    for path in sorted(folder.iterdir()):
        match = FILENAME.fullmatch(path.name)
        if not path.is_file() or not match:
            continue
        hours = int(match['hours'])
        if max_step is not None and hours > max_step:
            continue
        run = datetime.strptime(match['run'].upper(), TIMESTAMP)
        valid = datetime.strptime(match['valid'].upper(), TIMESTAMP)
        kind = match['kind'].lower()
        if (valid - run).total_seconds() != hours * 3600:
            raise ValueError(f'{path.name}: znaczniki czasu nie zgadzają się z krokiem {hours}h')
        key = (run, hours, kind)
        if key in seen:
            raise ValueError(f'{path.name}: drugi plik dla tego samego uruchomienia, kroku i typu')
        seen.add(key)
        forecasts[run].append(ForecastFile(path, run, valid, hours, kind))
    if not forecasts:
        raise ValueError(f'Brak plików ENS pasujących do pol_a1_ifs-ens_od_enfo_… w {folder}')
    for files in forecasts.values():
        files.sort(key=lambda file: (file.hours, file.kind != 'pf'))
    return forecasts


def grib_time(eccodes, message, date_key, time_key):
    date = eccodes.codes_get_long(message, date_key)
    time = eccodes.codes_get_long(message, time_key)
    return datetime.strptime(f'{date:08d}{time:04d}', '%Y%m%d%H%M')


def read_forecast(eccodes, file, catalogue, *, inspect_only=False):
    grid_id = None
    coordinates = []
    members = defaultdict(dict)
    surface_level = None
    message_count = 0
    try:
        with file.path.open('rb') as source:
            try:
                while (message := eccodes.codes_grib_new_from_file(source)) is not None:
                    message_count += 1
                    try:
                        get = partial(eccodes.codes_get, message)
                        if get('edition') != 2:
                            raise ValueError(f"odczytano GRIB edycji {get('edition')}")
                        kind = get('dataType')
                        run = grib_time(eccodes, message, 'dataDate', 'dataTime')
                        valid = grib_time(eccodes, message, 'validityDate', 'validityTime')
                        if (kind, run, valid) != (file.kind, file.run, file.valid):
                            raise ValueError(
                                f'typ prognozy lub czasy w GRIB2 różnią się od nazwy pliku '
                                f'(odczytano {kind}, start {run}, ważność {valid})'
                            )

                        short_name = get('shortName')
                        level_type = get('typeOfLevel')
                        level = get('level')
                        column = ALIASES.get(short_name, short_name)
                        if column not in WEATHER_COLUMNS:
                            column = ''
                        catalogue[(short_name, level_type, level, get('units'), get('stepType'), column)] += 1
                        if inspect_only:
                            continue

                        member = -1
                        if file.kind == 'pf':
                            if not eccodes.codes_is_defined(message, 'perturbationNumber') or eccodes.codes_is_missing(message, 'perturbationNumber'):
                                raise ValueError('komunikat pf nie zawiera numeru członka zespołu')
                            member = get('perturbationNumber')
                        fields = members[member]
                        if not column:
                            continue
                        if column in fields:
                            raise ValueError(f'więcej niż jedno pole {column} dla członka {member}')

                        current_grid = get('md5GridSection')
                        if current_grid != grid_id:
                            latitudes = eccodes.codes_get_array(message, 'latitudes')
                            longitudes = eccodes.codes_get_array(message, 'longitudes')
                            new_coordinates = list(zip(latitudes.tolist(), longitudes.tolist()))
                            if coordinates and coordinates != new_coordinates:
                                raise ValueError('różne punkty lub kolejność punktów w komunikatach')
                            grid_id, coordinates = current_grid, new_coordinates

                        values = eccodes.codes_get_values(message)
                        if len(values) != len(coordinates):
                            raise ValueError('liczba wartości różni się od liczby punktów siatki')
                        if get('numberOfMissing'):
                            values[values == get('missingValue')] = float('nan')
                        fields[column] = values
                        if level_type == 'surface' and level == 0:
                            surface_level = 0
                    finally:
                        eccodes.codes_release(message)
            finally:
                eccodes.codes_grib_multi_support_reset_file(source)
    except (eccodes.CodesInternalError, OSError, ValueError) as exc:
        raise ValueError(f'{file.path.name}, komunikat {max(1, message_count)}: {exc}') from exc

    if not message_count:
        raise ValueError(f'{file.path.name}: brak komunikatów GRIB2')
    if not inspect_only and (not members or any(not fields for fields in members.values())):
        raise ValueError(f'{file.path.name}: dla co najmniej jednego członka brak parametrów schematu ENS')
    return coordinates, members, surface_level


def write_rows(writer, file, coordinates, members, surface):
    days, hours = divmod(file.hours, 24)
    step = f'{days} days {hours:02d}:00:00'
    metadata = {
        'time': file.run.isoformat(sep=' '), 'step': step, 'surface': surface,
        'valid_time': file.valid.isoformat(sep=' '), 'zone': 'PL', 'dataType': file.kind,
    }
    for number, fields in sorted(members.items()):
        for index, (latitude, longitude) in enumerate(coordinates):
            row = dict(metadata, latitude=latitude, longitude=longitude, number=number)
            row.update({name: values[index] for name, values in fields.items() if isfinite(values[index])})
            writer.writerow(row)
    return len(members) * len(coordinates)


def write_cycle(eccodes, files, destination, full_coordinates, catalogue):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    reference_grid = None
    rows = 0
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=destination.parent,
                                suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            writer = csv.DictWriter(handle, ENS_PL_COLUMNS, lineterminator='\n')
            writer.writeheader()
            for file in files:
                grid, members, surface = read_forecast(eccodes, file, catalogue)
                if reference_grid is None:
                    reference_grid = grid
                    output_grid = grid if full_coordinates else [(round(lat, 1), round(lon, 1)) for lat, lon in grid]
                    if len(set(output_grid)) != len(output_grid):
                        raise ValueError('powtarzające się współrzędne CSV. Przy gęstej siatce użyj --full-coordinates')
                elif grid != reference_grid:
                    raise ValueError(f'{file.path.name}: zmiana siatki w obrębie uruchomienia')
                rows += write_rows(writer, file, output_grid, members, surface)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return rows


def print_catalogue(catalogue):
    print('shortName | typeOfLevel | level | units | stepType | kolumna CSV | komunikaty')
    for field, count in sorted(catalogue.items()):
        print(' | '.join(str(value) if value != '' else '—' for value in (*field, count)))
    present = {field[-1] for field in catalogue}
    missing = ', '.join(column for column in WEATHER_COLUMNS if column not in present)
    if missing:
        print(f'Kolumny pogodowe bez komunikatów: {missing}')


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description='Test lokalny ECMWF GRIB2 ENS Polska → CSV.')
    parser.add_argument('input_dir', nargs='?', type=Path, default=INPUT_DIR, help='Katalog z plikami GRIB2 ENS Polska')
    parser.add_argument('--output-dir', type=Path, default=OUTPUT_DIR, help='Katalog wyników')
    parser.add_argument('--inspect', action='store_true', help='Wypisz metadane komunikatów, bez zapisu CSV')
    parser.add_argument('--max-step', type=int, help='Najdłuższy krok prognozy w godzinach, włącznie')
    parser.add_argument('--full-coordinates', action='store_true', help='Zachowaj pełną precyzję siatki w CSV')
    if not argv:
        parser.set_defaults(inspect=INSPECT_ONLY, max_step=MAX_STEP)
    args = parser.parse_args(argv)
    if args.max_step is not None and args.max_step < 0:
        parser.error('--max-step musi wynosić co najmniej 0')

    try:
        cycles = find_forecasts(args.input_dir.expanduser(), args.max_step)
        import eccodes

        eccodes.codes_grib_multi_support_on()
        try:
            for run, files in sorted(cycles.items()):
                catalogue = Counter()
                stamp = run.strftime(TIMESTAMP)
                print(f'Uruchomienie {stamp}, plików: {len(files)}, kroki: {files[0].hours}–{files[-1].hours}h')
                if args.inspect:
                    for file in files:
                        read_forecast(eccodes, file, catalogue, inspect_only=True)
                else:
                    destination = args.output_dir.expanduser() / 'csv' / 'Polska' / 'ENS' / 'nowe' / f'{stamp}.csv'
                    rows = write_cycle(eccodes, files, destination, args.full_coordinates, catalogue)
                    print(f'Zapisano {rows} wierszy w {destination}')
                print_catalogue(catalogue)
        finally:
            eccodes.codes_grib_multi_support_off()
    except (OSError, ValueError, ImportError, RuntimeError) as exc:
        print(f'Błąd: {exc}', file=sys.stderr)
        if isinstance(exc, (ImportError, RuntimeError)):
            print('Instalacja dekodera: python -m pip install "eccodes>=2.43"', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
