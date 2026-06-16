# 🧩 DEV STATUS – Produktkonfigurator

## 📅 Stand: 19.04.2026 (Abends)

---

## ✅ SYSTEMSTATUS: STABIL – UI IM UMBAU (KONTROLLIERT)

Das System ist weiterhin stabil.
Heute lag der Fokus auf:

👉 **UI-Struktur der Request-Detail-Seite (Review / Technik / Produktion)**

---

# 🔷 1. REQUEST REVIEW SEITE

## ✔ Funktional

- Kunde-Daten werden korrekt angezeigt
- Technik-Konfiguration funktioniert (HTMX)
- Parameter werden geladen
- Speicherung funktioniert
- Stepper stabil

---

## ❗ Aktuelles Problem

👉 **Technik-Parameter werden nicht immer angezeigt**

### Ursache

- `row.technician` ist oft leer (noch nicht gespeichert)
- UI zeigt nur gespeicherte Werte
- aktueller Form-State (`param_state`) wird nicht berücksichtigt

---

## ✔ Geplanter Fix

👉 Anzeige-Reihenfolge:

1. `param_state` (aktueller Input)
2. `row.technician` (gespeichert)
3. Fallback: `–`

---

## ⚠️ Wichtig

👉 **Kein Umbau der Seite notwendig**

- Layout bleibt wie es ist
- Cards bleiben bestehen
- HTMX bleibt unverändert

👉 Fix ist rein **Render-Logik**

---

# 🔷 2. UI / LAYOUT

## ✔ Positiv

- Grundlayout funktioniert gut
- Sticky Header + Stepper sinnvoll
- Kunde / Technik Split ist logisch
- Produktion als Tabelle funktioniert

---

## ❗ Offene UI-Themen

- Card-in-Card Struktur unsauber
- Parameter-Darstellung zu verschachtelt
- Vergleich Kunde vs Technik noch nicht optimal

---

## 🚀 Geplante UI-Schritte (kontrolliert!)

1. **Technik-Datenanzeige fixen (PRIO 1)**
2. Danach:
   - Card-Struktur vereinfachen
   - Parameter nebeneinander darstellen (Vergleich)

3. Optional:
   - Diff-Highlight (Änderungen sichtbar machen)

---

# 🔷 3. PRODUKTION

## ✔ Funktioniert

- Tabelle umgesetzt
- Dynamische Rows via HTMX
- Speicherung stabil
- Buttons im Header sinnvoll platziert

---

## ❗ Offen

- Delete-Funktion fehlt
- UX kann verbessert werden (Spacing / Lesbarkeit)

---

# 🔷 4. DATEI-UPLOAD

## ✔ Voll funktionsfähig

- Upload
- Anzeige
- Löschung (userbezogen)

---

# 🔷 5. KONFIGURATOR (CORE)

## ✔ Stabil

- Regel-Engine funktioniert
- Level-Auswahl via HTMX stabil
- Parameter werden korrekt geladen

---

## ❗ Achtung

👉 `config_chain.html` darf aktuell **nicht verändert werden**

→ zentrale Logik für HTMX

---

# 🔷 6. WICHTIGE ERKENNTNIS HEUTE

👉 Das Problem war **kein UI-Problem**, sondern:

> ❗ **Datenanzeige vs. gespeicherter Zustand**

---

👉 Lehre:

- Erst Datenfluss klären
- Dann UI umbauen
- Nicht beides gleichzeitig

---

# 🔷 7. AKTUELLER STAND

## 🟢 Stabil

- Workflow
- Speicherung
- HTMX
- Produktion
- Upload

---

## 🟡 In Arbeit

- Technik-Parameter Anzeige
- UI-Struktur Review-Seite

---

## 🔴 Noch offen

- Vergleich Kunde vs Technik (visuell)
- Card-in-Card Auflösung
- Diff-Highlight
- Produktion Delete

---

# 🚀 NÄCHSTER SCHRITT (klar definiert)

👉 **Technik-Parameter korrekt anzeigen (param_state einbauen)**

→ minimaler Eingriff
→ kein Risiko
→ Grundlage für alles weitere

---

# 🧠 FAZIT

Das System ist:

✔ stabil
✔ funktional
✔ flexibel

👉 Der Fokus verschiebt sich jetzt von
**„Backend + Logik“ → „UI + Benutzerführung“**

---

👉 Wichtig:
Nicht überoptimieren – Schritt für Schritt.
