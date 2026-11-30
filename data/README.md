# Kaderdaten für das Fußball-Bingo

`squads.json` enthält die aktuellen Profikader der Bundesliga, Premier League,
La Liga, Serie A und Ligue 1. Die App lädt diese Datei, wenn man beim
Fußball-Bingo die Mannschaften auswählt. Eine Kopie liegt zusätzlich in der App,
damit es auch offline funktioniert.

- **Quelle Kader:** englischsprachige Wikipedia (Abschnitt „Current squad“ der
  Vereinsartikel), Autoren: Wikipedia-Mitwirkende. **Bearbeitet:** auf
  Spielernamen reduziert, Kurznamen ergänzt. Lizenz:
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.de).
  Diese Datei steht deshalb ebenfalls unter **CC BY-SA 4.0**.
- **Quelle Vereinsnamen (deutsch):** Wikidata, [CC0](https://creativecommons.org/publicdomain/zero/1.0/deed.de).
- **Erzeugt von:** `tools/build_squads.py`, automatisch zweimal pro Woche über
  `.github/workflows/squads.yml`. Fehlerhafte Abrufe überschreiben nie gute Daten.
- **Sperrliste:** Namen in `exclude.txt` werden beim nächsten Lauf entfernt
  (z. B. wenn ein Spieler nicht im Spiel erscheinen möchte).

Inoffiziell. Keine Verbindung zu Vereinen, Ligen oder Spielern. Es werden keine
Logos, Wappen oder Bilder verwendet, nur Namen als Text.
