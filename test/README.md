# Photo Tools — Test-Suite

Regressionstests und Unit-Tests für das Photo-Tools-Projekt. Sie laufen gegen
kastbare Workspaces (`tmp_path`) — es werden **keinerlei Daten aus dem
Repository verändert**.

## Inhalt

| Datei | Zweck |
|-------|-------|
| `conftest.py` | Fixtures: `workspace` (EXIF-JPEGs), `db_workspace`, `run_script` (Subprocess-Helper) |
| `test_image.py` | Unit-Tests für `src/lib/image.py` (Hashes, EXIF, Datetime) |
| `test_db.py` | Unit-Tests für `src/lib/cpigdb.py` (Insert, Duplikate, Löschen, Konsistenz, Stats) |
| `test_config.py` | Unit-Tests für `src/lib/config.py` (Fallbacks, Save/Load) |
| `test_logger.py` | Unit-Tests für `src/lib/logger.py` (Singleton, Logging, Datei-Ausgabe) |
| `test_scripts.py` | CLI-Smoke-Tests aller src-Skripte (Subprozess) |
| `test_system.py` | End-to-End Systemtests: kompletter Framework-Durchlauf (DB-Anlage, EXIF-Sortierung, Duplikate, Konsistenz) über die echten CLI-Skripte |
| `run_tests.py` | **Haupt-Einstieg:** führt alle Tests aus, inkl. Coverage-Report |

## Ausführen

### 1. Über den Test-Runner (venv, inkl. Coverage + Report)

```bash
./test/run.sh              # System- + Unit-Tests
./test/run.sh systemtest    # nur System-Tests (test/test_system.py)
./test/run.sh unittest      # nur Unit-/Regressionstests (run_tests.py, mit Coverage)
```

`run.sh` legt bei Bedarf ein virtuelles Environment an, installiert die Test
Abhängigkeiten und führt die Tests aus. Ohne Positionsargumente laufen beide
Testarten. Der Exit-Code ist 0 bei Erfolg, sonst ungleich 0.

### 2. Alles auf einmal (mit Coverage + Report) — direkt

```bash
python3 test/run_tests.py
```

Ergebnis: ein Markdown-Report unter `test/reports/report.md` und ein
HTML-Coverage-Report in `test/reports/coverage/index.html`. Der Exit-Code ist
0 bei Erfolg, ungleich 0 bei Fehlern.

### 3. Nur die Tests (ohne Report)

```bash
python3 -m pytest test/ -v
```

### 4. Nur Coverage

```bash
python3 -m pytest test/ --cov=src --cov-report=term-missing
```

## Abh-ängigkeiten

- Python ≥ 3.9
- `pytest`, `pytest-cov` (werden von `install.sh` installiert)
- Runtime-Abhängigkeiten: `imagehash`, `argcomplete`, `Pillow` (`requirements.txt`)

Hinweis: `test/run_tests.py` nutzt `sys.executable` — wenn du das Projekt in
dem virtuellen Umgebungen (`.photo_tool_env` von `install.sh`) installiert hast,
solltest du das Skript mit dem Python aus der venv aufrufen:

```bash
.photo_tool_env/bin/python3 test/run_tests.py
```

## Was wird überprüft?

- **Konfiguration**: Fehlende/ungültige Config fällt auf Defaults zurück;
  Config speichern und erneut laden.
- **Image-Verarbeitung**: MD5-/Image-Hash-Berechnung, EXIF-Auslese
  (`DateTimeOriginal`), sichere `None`-Behandlung bei fehlendem EXIF.
- **Datenbank**: `insert_image` mit Duplikatschutz, `find_doubles_by_md5`,
  `delete_file_entry`, `consistency_check` (lost files), `get_stats`.
- **CLI-Skripte**: `create_db.py`, `add_image.py`, `consistence_check.py`
  (Stats + `--delete-doubles` **ohne** `--verbose`).

## Bekannte Einschränkungen

- CLI-Tests laufen über Subprozesse. Sie tragen **keinen Coverage-Wert** zum
  Report bei — die 0%-Werte in `src/scripts/*.py` (Skripte) sind also kein
  Testversagen, sondern nur fehlende Instrumentierung. Die Bibliotheken
  (`src/lib/*.py`) werden vollständig durch die Unit-Tests gedeckt.
- `test_db.py` prüft bewusst nur das, was stabil ist.
- Es existiert kein CI-Workflow; der Report wird lokal erzeugt.

## Reinigung

`test/reports/` wird bei jedem Lauf von `run_tests.py` gelöscht und neu erzeugt.
`.pytest_cache/` und `htmlcov/` können gelöscht werden (`rm -rf .pytest_cache htmlcov`).
