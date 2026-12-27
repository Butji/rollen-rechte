# Rollen & Rechte

Integration für Home Assistant, die Benutzer und Tablets auf das begrenzt, was ihre Rolle erlaubt. Gesperrt wird in Home Assistant selbst. Deshalb gilt die Sperre im lokalen Netz genauso wie über Tailscale, Funnel, die REST-Schnittstelle und die Companion-App.

## Was eine Rolle festlegt

- **Benutzer und Tablets**, für die sie gilt. Jedes Tablet braucht ein eigenes Konto ohne Administratorrechte.
- **Dashboards oder einzelne Reiter.** Was sie brauchen, liest die Integration selbst aus: Entitäten, Knöpfe, Skripte, Vorlagen, Kameras, Medienordner und eigene Kartenskripte. Ändert sich ein Dashboard, ändern sich die Rechte mit.
- **Geräte, Bereiche, Labels und Entitäten** zusätzlich zu den Dashboards, jeweils „nur sehen“ oder „bedienen“.
- **Zugangsweg:** lokales Netz, Tailscale, Internet.
- **Ausnahmen:** Jedes automatisch ermittelte Recht lässt sich von Hand ändern.

Tore, Schlösser, Alarmanlagen und Ähnliches werden nur dann bedienbar, wenn das Dashboard einen ausdrücklichen Knopf dafür hat. Eine reine Anzeige genügt nicht.

Schaltet ein freigegebenes Skript im Hintergrund andere Entitäten, funktioniert das. Direkt bedienen kann der Benutzer sie trotzdem nicht.

Zeigt ein Dashboard eine Karte, einen Abschnitt oder ein Badge nur bestimmten Benutzern (Sichtbarkeit „Benutzer“), zählt sie für eine Rolle nur mit, wenn mindestens einer ihrer Benutzer sie sieht. Was dabei wegfällt, steht unter „Ermittelte Rechte“. Bedingungen, die vom Zustand, vom Bildschirm oder von der Uhrzeit abhängen, blenden für die Rechte nichts aus.

## Gruppen und Kopieren

- **Gruppen** gliedern die Rollenliste, zum Beispiel in Fahrzeuge, Personen und Funktionen. Sie ändern keine Rechte. Über „Gruppen“ auf der Seite „Rollen“ lassen sie sich anlegen, umbenennen und löschen. Die Gruppe einer Rolle wählst du beim Bearbeiten der Rolle. Wird eine Gruppe gelöscht, bleiben ihre Rollen bestehen.
- **Kopieren** legt aus einer vorhandenen Rolle eine neue an. Übernommen wird alles, auch Probelauf oder Aktiv, nur die Benutzer nicht. Die Kopie entsteht erst mit „Speichern“.

## Installation

Voraussetzung ist Home Assistant 2026.12 oder neuer.

1. Backup anlegen.
2. Repository im Marketplace als eigenes Repository vom Typ „Integration“ hinzufügen und herunterladen. Alternativ den Ordner `custom_components/rollen_rechte` nach `/config/custom_components/` kopieren.
3. Home Assistant neu starten.
4. **Einstellungen › Geräte & Dienste › Integration hinzufügen › Rollen & Rechte**.

Danach steht „Rollen & Rechte“ in der Seitenleiste, sichtbar nur für Administratoren. Ohne Rolle ändert sich nichts.

## Einführen

1. Rolle anlegen. Sie startet im **Probelauf**: Nichts wird gesperrt, das Protokoll zeigt, was gesperrt würde.
2. Die Tablets einige Tage normal benutzen, auch unterwegs. Im Protokoll fehlende Rechte mit „Erlauben“ übernehmen.
3. Rolle für ein einzelnes Tablet auf **Aktiv** stellen und alles durchprobieren. Erst danach die übrigen zuordnen.

Wer keine Rolle hat, behält vollen Zugriff. Die Seite „Benutzer“ zeigt diese Konten an.

## Wenn etwas klemmt

- **Alle in den Probelauf** auf der Seite „Rollen“ hebt alle Sperren auf, außer bei einzeln gesperrten Konten. Das geht auch mit der Aktion `rollen_rechte.alle_in_probelauf`.
- **Integration löschen** gibt jedem Benutzer seine früheren Rechte zurück.
- **Fehlt die Integration nach einem Neustart oder lädt sie nicht**, bleiben die Gruppenrechte von HA bestehen. Gesperrte Entitäten bleiben gesperrt. Skripte, die im Hintergrund andere Entitäten schalten, brechen für eingeschränkte Benutzer dann ab, und einzelne Wege zum Mitlesen sind offen.

## Verlorenes Tablet

Unter „Benutzer“ auf **Sperren** tippen oder die Aktion `rollen_rechte.benutzer_sperren` mit dem Namen aufrufen. Offene Verbindungen enden sofort. Standortmeldungen der Companion-App kommen weiter an.

## Grenzen

- Administratoren und der Besitzer lassen sich nicht einschränken.
- Dateien unter `/config/www` (Adresse `/local/…`) liefert HA ohne Anmeldung aus. Das kann diese Integration nicht ändern.
- Ein freigegebenes Skript nimmt die Daten an, die der Benutzer ihm schickt. Skripte, die Dateien schreiben oder Befehle ausführen, sollten ihre Eingaben prüfen.
- Dashboards, die HA selbst zusammenstellt, und Karten, die Entitäten selbst aussuchen, lassen sich nicht vollständig auslesen. Die Seite weist darauf hin.
- Die Integration greift auf Interna von HA zu, die sich ändern können. Nach jedem Start prüft sie sich selbst. Fehlt eine Schutzschicht, meldet sie das unter „Reparaturen“, und `binary_sensor.rollen_rechte_schutz_aktiv` geht auf „aus“.

## So funktioniert die Sperre

| Schicht | Was sie prüft |
|---|---|
| Benutzergruppen von HA | Zustände, Verlauf und Entitätsaktionen. Gilt auch ohne diese Integration |
| Aktionsaufrufe | Jede Aktion, die ein Benutzer auslöst, samt ihrer Ziele |
| WebSocket-Befehle | Alles, was nicht ausdrücklich freigegeben ist, wird abgelehnt. Antworten enthalten nur Freigegebenes |
| HTTP-Adressen | Ebenso: Nicht freigegebene Adressen werden abgelehnt |
| Webhook der Companion-App | Aktionen, Ereignisse und Vorlagen, die ohne Anmeldung ankommen |

## Entitäten und Aktionen

| Name | Zweck |
|---|---|
| `binary_sensor.rollen_rechte_schutz_aktiv` | An, wenn alle Schichten eingehängt sind |
| `sensor.rollen_rechte_abgelehnte_zugriffe` | Abgelehnte Zugriffe seit dem Neustart, mit dem letzten Fall als Attribut |
| `rollen_rechte.benutzer_sperren` / `benutzer_entsperren` | Konto nach Namen sperren oder freigeben |
| `rollen_rechte.alle_in_probelauf` | Notausgang |
