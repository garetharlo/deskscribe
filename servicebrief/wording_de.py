"""German wording for reports, charts, prompts and the summary sheet (Step 13).

Swiss business German style: "ss" (never the sharp s), formal address ("Sie"), plain short sentences,
numbers formatted as 1.416 and 85,3 %.
"""
from __future__ import annotations

import re

from servicebrief.wording import num

# ----------------------------------------------------------------------------------------------------------------
# Fixed report, chart, prompt and summary-sheet texts (English -> German)

DE: dict[str, str] = {
    " ({num} of {den}, small sample)": " ({num} von {den}, kleine Stichprobe)",
    " The SLA clock runs {parts}. Time on hold is not taken off.": (
        " Die SLA-Uhr läuft {parts}. Zeiten, in denen ein Ticket wartet (On Hold), werden nicht abgezogen."
    ),
    " and ": " und ",
    # Waiting-time sentences (up to the next blank line): not checked by a native speaker.
    " The SLA clock runs {parts}.": " Die SLA-Uhr läuft {parts}.",
    "Waiting time recorded in the ticket export was taken off the resolution time for {priorities} (around the clock).": (
        "Die im Ticket-Export erfasste Wartezeit wurde bei der Lösungszeit für {priorities} abgezogen (rund um die "
        "Uhr)."
    ),
    "It was not taken off for {others}: a total waiting time cannot be placed inside or outside business hours.": (
        "Für {others} wurde sie nicht abgezogen: Eine gesamte Wartezeit lässt sich nicht innerhalb oder ausserhalb "
        "der Geschäftszeiten einordnen."
    ),
    "Waiting time in business hours, as recorded in the ticket export, was taken off the resolution time for {priorities}. This assumes the export counts the same business hours and public holidays as above.": (
        "Die im Ticket-Export erfasste Wartezeit innerhalb der Geschäftszeiten wurde bei der Lösungszeit für "
        "{priorities} abgezogen. Dies setzt voraus, dass der Export dieselben Geschäftszeiten und Feiertage zählt "
        "wie oben."
    ),
    "It was not taken off for {others}, which run around the clock.": (
        "Für {others} (rund um die Uhr) wurde sie nicht abgezogen."
    ),
    "Waiting time was not taken off: its time basis does not match the clock of any priority.": (
        "Es wurde keine Wartezeit abgezogen: Ihre Zeitbasis passt zu keiner SLA-Uhr der Prioritäten."
    ),
    "Waiting time is never taken off response times.": "Bei Reaktionszeiten wird nie Wartezeit abgezogen.",
    "Resolved tickets: {total}. Waiting value used: {used}. No value, judged on the full time: {blank}. Value longer than the ticket's own time, judged on the full time: {bad}. Priority not adjusted: {other}.": (
        "Gelöste Tickets: {total}. Wartezeit berücksichtigt: {used}. Ohne Angabe, mit der vollen Zeit beurteilt: "
        "{blank}. Angabe länger als die Zeit des Tickets, mit der vollen Zeit beurteilt: {bad}. Priorität nicht "
        "angepasst: {other}."
    ),
    "Resolution SLA results come from the ticket tool; DeskScribe took no waiting time off them.": (
        "Die Ergebnisse zum Lösungs-SLA stammen aus dem Ticket-Tool; DeskScribe hat davon keine Wartezeit abgezogen."
    ),
    "Not all months shown were worked out with the same waiting-time method; compare them with care.": (
        "Nicht alle gezeigten Monate wurden mit derselben Methode zur Wartezeit berechnet; vergleichen Sie sie mit "
        "Vorsicht."
    ),

    " pts": " %-Punkte",
    "(a file)": "(eine Datei)",
    "(no figures)": "(keine Zahlen)",
    "(not sent; return an empty string)": "(nicht gesendet; bitte eine leere Zeichenkette zurückgeben)",
    "1-3 days": "1-3 Tage",
    "3-7 days": "3-7 Tage",
    "7-30 days": "7-30 Tage",
    "; {blank} without a value left out": "; {blank} ohne Angabe weggelassen",
    "Actions": "Massnahmen",
    'Add an SLA settings file for this client to the SLA folder (start one with python -m servicebrief.sla_settings --client "<name>" --out <file>).': (
        'Fügen Sie eine SLA-Einstellungsdatei für diesen Kunden im SLA-Ordner hinzu '
        '(Vorlage erstellen mit python -m servicebrief.sla_settings --client "<name>" --out <file>).'
    ),
    "All priorities": "Alle Prioritäten",
    "Answer with a JSON object with one string per section key: ": (
        "Antworten Sie mit einem JSON-Objekt mit einer Zeichenkette pro Abschnittsschlüssel: "
    ),
    "Backlog": "Offene Tickets",
    "Below target": "Unter Ziel",
    "Booked": "Gebucht",
    "Booked and planned hours per team, {month}": "Gebuchte und geplante Stunden pro Team, {month}",
    "Booked hours": "Gebuchte Stunden",
    "Booked hours are not provided for this month.": "Gebuchte Stunden wurden für diesen Monat nicht bereitgestellt.",
    "Booked hours total covers {booked} of {n} months.": (
        "Die Summe der gebuchten Stunden umfasst {booked} von {n} Monaten."
    ),
    "Change": "Veränderung",
    "Channel": "Kanal",
    "Check that the ticket export covers this client and month.": (
        "Prüfen Sie, ob der Ticket-Export diesen Kunden und diesen Monat umfasst."
    ),
    "Client": "Kunde",
    "Client copy": "Kundenkopie",
    "Clock": "SLA-Uhr",
    "Commentary: ": "Kommentar: ",
    "Commentary: for the service manager to write.": "Kommentar: vom Service Manager zu verfassen.",
    "Details": "Details",
    "Do not send a report for this client. The two ways of working out the figures disagree: this is a fault in the tool, report it.": (
        "Senden Sie keinen Bericht für diesen Kunden. Die beiden Berechnungswege für die Zahlen stimmen "
        "nicht überein: Das ist ein Fehler im Tool, bitte melden Sie ihn."
    ),
    "Draft. Figures checked two ways; commentary drafted automatically, every number in it checked against the figures. Read it before sending.": (
        "Entwurf. Zahlen auf zwei Wegen geprüft; Kommentar automatisch erstellt, jede Zahl darin mit den "
        "Kennzahlen abgeglichen. Bitte vor dem Versand lesen."
    ),
    "Draft. Figures checked two ways; commentary to be written by the service manager.": (
        "Entwurf. Zahlen auf zwei Wegen geprüft; Kommentar noch vom Service Manager zu verfassen."
    ),
    "Draft. Figures checked two ways; commentary written from fixed rules, every number in it checked against the figures.": (
        "Entwurf. Zahlen auf zwei Wegen geprüft; Kommentar nach festen Regeln erstellt, jede Zahl darin mit den "
        "Kennzahlen abgeglichen."
    ),
    "Every number in the commentary was checked against the figures; {n} sentence(s) were removed because a number did not match.": (
        "Jede Zahl im Kommentar wurde mit den Kennzahlen abgeglichen; entfernte Sätze, weil eine Zahl nicht "
        "übereinstimmte: {n}."
    ),
    "Figure {n}: ": "Abbildung {n}: ",
    "First contact resolution": "Erstlösungsquote",
    "Fix the client's SLA settings file as the details say, then run again.": (
        "Korrigieren Sie die SLA-Einstellungsdatei des Kunden gemäss den Details und führen Sie den Lauf erneut aus."
    ),
    "Fix the client's branding file as the details say (or take it out of the branding folder to use the default look), then run again.": (
        "Korrigieren Sie die Branding-Datei des Kunden gemäss den Details (oder entfernen Sie sie aus dem "
        "Branding-Ordner, um das Standard-Erscheinungsbild zu verwenden) und führen Sie den Lauf erneut aus."
    ),
    "Fix the client's notes file as the details say, then run again.": (
        "Korrigieren Sie die Notizdatei des Kunden gemäss den Details und führen Sie den Lauf erneut aus."
    ),
    "From the service manager": "Vom Service Manager",
    "From the standard checks": "Aus den Standardprüfungen",
    "Holiday days": "Feiertage",
    "Hours": "Stunden",
    "Hours and absence by team": "Stunden und Abwesenheiten nach Team",
    "Hours not provided for this month.": "Für diesen Monat wurden keine Stunden bereitgestellt.",
    "Hours were not provided for this month.": "Für diesen Monat wurden keine Stunden bereitgestellt.",
    "How the commentary was written": "Wie der Kommentar erstellt wurde",
    "How the ticket export was read": "Wie der Ticket-Export gelesen wurde",
    "What the reader worked out or did not find in the export (technical wording):": (
        "Was beim Lesen des Exports abgeleitet wurde oder fehlte (technischer Wortlaut, Englisch):"),
    "The export was read with nothing to note.": "Der Export wurde ohne Besonderheiten gelesen.",
    "How: {how}": "Erstellung: {how}",
    "INTERNAL - ": "INTERN - ",
    "INTERNAL - not for the client. Includes hours and points to watch.": (
        "INTERN - nicht für den Kunden bestimmt. Enthält Stunden und Beobachtungspunkte."
    ),
    "Internal copy": "Interne Kopie",
    "Last month": "Vormonat",
    "Major incidents": "Schwerwiegende Vorfälle",
    "Measure": "Kennzahl",
    "Median resolution time": "Mittlere Lösungszeit (Median)",
    "Median resolution time (hours)": "Mittlere Lösungszeit (Median, Stunden)",
    "Month": "Monat",
    "Month by month": "Monat für Monat",
    "Month history: {note}": "Monatsverlauf: {note}",
    "Monthly service review": "Monatlicher Servicebericht",
    "No SLA settings were given for this client, so SLA targets were not checked.": (
        "Für diesen Kunden wurden keine SLA-Einstellungen angegeben; daher wurden keine SLA-Ziele geprüft."
    ),
    "No figures for: {months} (shown as gaps, not as 0).": (
        "Keine Zahlen für: {months} (als Lücken dargestellt, nicht als 0)."
    ),
    "No points from the standard checks.": "Keine Auffälligkeiten aus den Standardprüfungen.",
    "No service manager's notes were given for this month.": (
        "Für diesen Monat wurden keine Notizen des Service Managers angegeben."
    ),
    "None recorded.": "Keine Einträge.",
    "Not included": "Nicht enthalten",
    "Not provided in the summary: {items}.": "In der Zusammenfassung nicht angegeben: {items}.",
    "Not sent to the model, written by the fixed rules instead: {sections}.": (
        "Nicht an das Modell gesendet, stattdessen nach festen Regeln erstellt: {sections}."
    ),
    "Open at month end": "Offen am Monatsende",
    "Open at month start {start}, at month end {end} (change {change}).": (
        "Offen am Monatsanfang: {start}, am Monatsende: {end} (Veränderung: {change})."
    ),
    "Open tickets": "Offene Tickets",
    "Open tickets at each month end": "Offene Tickets jeweils am Monatsende",
    "Open tickets by age at the end of {month}": "Offene Tickets nach Alter, Ende {month}",
    "Open tickets grew from {start} to {end}, more than 10% up on month start.": (
        "Die offenen Tickets stiegen von {start} auf {end}, mehr als 10 % über dem Stand am Monatsanfang."
    ),
    "Opened": "Eröffnet",
    "Other": "Weiteres",
    "Overtime hours": "Überstunden",
    "Overtime is {overtime} of {booked} booked hours, more than 5%.": (
        "Die Überstunden betragen {overtime} von {booked} gebuchten Stunden, mehr als 5 %."
    ),
    "PDF problem": "PDF-Problem",
    "Planned": "Geplant",
    "Planned hours": "Geplante Stunden",
    "Planned hours are not provided for this month.": (
        "Geplante Stunden wurden für diesen Monat nicht bereitgestellt."
    ),
    "Prepared by {provider}": "Erstellt von {provider}",
    "Priority": "Priorität",
    "Problem": "Problem",
    "Problem - not built": "Problem - nicht erstellt",
    "Ready": "Bereit",
    "Ready - see remarks": "Bereit - siehe Hinweise",
    "Reassigned": "Neu zugewiesen",
    "Remarks": "Hinweise",
    "Remove the name or contact detail shown (masked) from the file the details name. If it is a company or team word, not a person, confirm it with --allow.": (
        "Entfernen Sie den angezeigten (maskierten) Namen oder die Kontaktangabe aus der in den Details "
        "genannten Datei. Handelt es sich um einen Firmen- oder Teamnamen und nicht um eine Person, "
        "bestätigen Sie das Wort mit --allow."
    ),
    "Reopened": "Wiedereröffnet",
    "Reports {month}": "Berichte {month}",
    "Resolution SLA met": "Lösungs-SLA eingehalten",
    "Resolution SLA met by priority, {month}": "Eingehaltene Lösungs-SLA nach Priorität, {month}",
    "Resolution SLA met per month": "Eingehaltene Lösungs-SLA pro Monat",
    "Resolution SLA met: {resolution}. Response SLA met: {response}.": (
        "Lösungs-SLA eingehalten: {resolution}. Reaktions-SLA eingehalten: {response}."
    ),
    "Resolution and response SLA met: {source}.": "Lösungs- und Reaktions-SLA eingehalten: {source}.",
    "Resolution target": "Lösungsziel",
    "Resolve within": "Lösung innerhalb",
    "Resolved": "Gelöst",
    "Respond within": "Reaktion innerhalb",
    "Response SLA met": "Reaktions-SLA eingehalten",
    "Response target": "Reaktionsziel",
    "Risks and points to watch": "Risiken und Beobachtungspunkte",
    "SLA by priority": "SLA nach Priorität",
    "SLA met": "SLA eingehalten",
    "SLA settings problem": "Problem mit SLA-Einstellungen",
    "SLA targets (from the client's SLA settings)": "SLA-Ziele (aus den SLA-Einstellungen des Kunden)",
    "Service levels": "Service Levels",
    "DeskScribe draft": "DeskScribe-Entwurf",
    "Sick days": "Krankheitstage",
    "Small samples in the SLA by priority table: {items}.": (
        'Kleine Stichproben in der Tabelle "SLA nach Priorität": {items}.'
    ),
    "Something went wrong that the tool does not expect: report it with the details.": (
        "Es ist ein unerwarteter Fehler im Tool aufgetreten: Bitte melden Sie ihn zusammen mit den Details."
    ),
    "Status": "Status",
    "Summary": "Zusammenfassung",
    "Summary for {month}": "Zusammenfassung für {month}",
    "Table {n}: ": "Tabelle {n}: ",
    "Target": "Ziel",
    "Team": "Team",
    "The Word copies were fine but the PDF failed a check; see the details. Nothing was kept for this client: run it again, or without --pdf.": (
        "Die Word-Dateien waren in Ordnung, aber die PDF-Prüfung ist fehlgeschlagen; siehe Details. "
        "Für diesen Kunden wurde nichts gespeichert: Führen Sie den Lauf erneut oder ohne --pdf aus."
    ),
    "The commentary setting failed (API key, model name or local model address); see the details.": (
        "Die Kommentareinstellung ist fehlgeschlagen (API-Schlüssel, Modellname oder Adresse des lokalen "
        "Modells); siehe Details."
    ),
    "The model wrote nothing usable for: {sections} (the box is left for the service manager).": (
        "Das Modell hat keinen verwendbaren Text erstellt für: {sections} "
        "(das Feld bleibt für den Service Manager leer)."
    ),
    "The model's answer could not be used ({why}), so the rule sentences are shown.": (
        "Die Antwort des Modells konnte nicht verwendet werden ({why}); daher werden die Regelsätze angezeigt."
    ),
    "The month history for this client disagrees with this export; see the details (--replace-month on the single report overwrites a stored month).": (
        "Der Monatsverlauf für diesen Kunden weicht von diesem Export ab; siehe Details "
        "(--replace-month beim Einzelbericht überschreibt einen gespeicherten Monat)."
    ),
    "This month": "Dieser Monat",
    "Tickets": "Tickets",
    "Tickets opened and resolved per month": "Eröffnete und gelöste Tickets pro Monat",
    "Tickets opened by channel": "Eröffnete Tickets nach Kanal",
    "Tickets opened by priority": "Eröffnete Tickets nach Priorität",
    "Tickets opened by type": "Eröffnete Tickets nach Typ",
    "Total": "Total",
    "Total (1 month)": "Total (1 Monat)",
    "Total ({n} months)": "Total ({n} Monate)",
    "Totals": "Summen",
    "Two clients give the same file name, or the name has no letters or digits: rename the client in the export, or run them one at a time with --client and a different --out.": (
        "Zwei Kunden ergeben denselben Dateinamen, oder der Name enthält keine Buchstaben oder Ziffern: "
        "Benennen Sie den Kunden im Export um oder erstellen Sie die Berichte einzeln mit --client und "
        "unterschiedlichem --out."
    ),
    "Type": "Typ",
    "Vacation days": "Ferientage",
    "Volumes": "Ticketvolumen",
    "What left this computer: {sent}.": "Was diesen Computer verlassen hat: {sent}.",
    "What to do": "Empfohlenes Vorgehen",
    "Where the ticket tool's own SLA flags are used, the times above are the contract as set in the SLA settings; they were not used to work out those figures.": (
        "Wo die eigenen SLA-Kennzeichnungen des Ticket-Tools verwendet werden, geben die obigen Zeiten den "
        "Vertrag gemäss den SLA-Einstellungen wieder; sie wurden nicht zur Berechnung dieser Zahlen verwendet."
    ),
    "With --commentary cloud, the figures table (figures with their labels, and the ticket type, channel and priority names) is sent to Anthropic's Claude API. The client's name, team names, people and ticket text are never sent, and neither are hours or absence (staff data): that section's commentary is written by the fixed rules on this computer.": (
        "Mit --commentary cloud wird die Zahlentabelle (Zahlen mit ihren Bezeichnungen sowie die Namen von "
        "Tickettypen, Kanälen und Prioritäten) an die Claude-API von Anthropic gesendet. Der Kundenname, "
        "Teamnamen, Personennamen und Tickettexte werden niemals gesendet, ebenso wenig Stunden oder "
        "Abwesenheiten (Personaldaten): Der Kommentar für diesen Abschnitt wird nach festen Regeln auf diesem "
        "Computer erstellt."
    ),
    "Write the commentary in English (number format 1,416 and 85.3%). Write every number in digits, as the table shows it.": (
        "Schreiben Sie den Kommentar auf Deutsch (Zahlenformat 1.416 und 85,3 %). Schreiben Sie jede Zahl in "
        "Ziffern, genau wie in der Tabelle angegeben."
    ),
    "Year view": "Jahresansicht",
    "a warning was hidden because it contains a protected word": (
        "ein Hinweis wurde ausgeblendet, weil er ein geschütztes Wort enthält"
    ),
    "around the clock": "rund um die Uhr",
    "around the clock for {priorities}": "rund um die Uhr für {priorities}",
    "as recorded by the ticket tool": "wie vom Ticket-Tool erfasst",
    "below": "unter Ziel",
    "branding problem": "Branding-Problem",
    "business hours": "Geschäftszeiten",
    "client name problem": "Problem mit Kundennamen",
    "commentary": "Kommentar",
    "details hidden here because they contain a protected word; run this client's report on its own (python -m servicebrief.report) to see them masked": (
        "Details hier ausgeblendet, weil sie ein geschütztes Wort enthalten; erstellen Sie den Bericht für "
        "diesen Kunden einzeln (python -m servicebrief.report), um sie maskiert zu sehen"
    ),
    "drafted by a cloud model (Claude)": "von einem Cloud-Modell (Claude) entworfen",
    "drafted by a local model": "von einem lokalen Modell entworfen",
    "figure mismatch": "Zahlenabweichung",
    "fixed rules, no AI": "feste Regeln, ohne KI",
    "gives the same file name ({slug}) as {other}; not built, so neither is overwritten": (
        "ergibt denselben Dateinamen ({slug}) wie {other}; nicht erstellt, damit keine Datei überschrieben wird"
    ),
    "history problem": "Verlaufsproblem",
    "in business hours ({hours}, public holidays excluded) for {priorities}": (
        "während der Geschäftszeiten ({hours}, ohne Feiertage) für {priorities}"
    ),
    "leak hit": "Treffer der Namensprüfung",
    "missing SLA settings": "fehlende SLA-Einstellungen",
    "missing data": "fehlende Daten",
    "more than one SLA settings file names this client: {files}": (
        "mehrere SLA-Einstellungsdateien nennen diesen Kunden: {files}"
    ),
    "more than one branding file names this client: {files}": (
        "mehrere Branding-Dateien nennen diesen Kunden: {files}"
    ),
    "more than one notes file for {month}: {files}": "mehrere Notizdateien für {month}: {files}",
    "no SLA folder given (--sla-dir)": "kein SLA-Ordner angegeben (--sla-dir)",
    "no SLA settings file in the SLA folder names this client": (
        "keine SLA-Einstellungsdatei im SLA-Ordner nennt diesen Kunden"
    ),
    "no branding file for this client (the default look is used)": (
        "keine Branding-Datei für diesen Kunden (Standard-Erscheinungsbild wird verwendet)"
    ),
    "no figures": "keine Zahlen",
    "no hours for this client in {month} in the hours file": (
        "keine Stunden für diesen Kunden im Monat {month} in der Stundendatei"
    ),
    "no service manager's notes for {month}": "keine Notizen des Service Managers für {month}",
    "no tickets for this client in the export": "keine Tickets für diesen Kunden im Export",
    "no tickets opened, resolved or open in {month}": "keine Tickets in {month} eröffnet, gelöst oder offen",
    "none: the boxes are left for the service manager to fill": (
        "keine: Die Felder bleiben für den Service Manager leer"
    ),
    "not built: the run stopped ({why})": "nicht erstellt: Der Lauf wurde gestoppt ({why})",
    "not provided": "nicht angegeben",
    "not provided (the export has no SLA flags and no SLA settings were given to work them out)": (
        "nicht angegeben (der Export enthält keine SLA-Kennzeichnungen und es wurden keine SLA-Einstellungen "
        "zur Berechnung angegeben)"
    ),
    "notes problem": "Notizproblem",
    "nothing left this computer": "nichts hat diesen Computer verlassen",
    "over 30 days": "über 30 Tage",
    "sent to Anthropic's Claude API: the figures table (figures with their labels, ticket type, channel and priority names); no client name, team names, people or ticket text": (
        "an die Claude-API von Anthropic gesendet: die Zahlentabelle (Zahlen mit ihren Bezeichnungen sowie "
        "Tickettypen, Kanäle und Prioritäten); kein Kundenname, keine Teamnamen, keine Personen und keine "
        "Tickettexte"
    ),
    "sent to {host}: the figures table only": "an {host} gesendet: nur die Zahlentabelle",
    "small": "klein",
    "small sample": "kleine Stichprobe",
    "small, below": "klein, unter Ziel",
    "the client name matches a name on the names list; if it is a company word, not a person, confirm it with --allow": (
        "der Kundenname stimmt mit einem Namen auf der Namensliste überein; handelt es sich um einen "
        "Firmennamen und nicht um eine Person, bestätigen Sie das Wort mit --allow"
    ),
    "the model's commentary could not be used ({why}); fixed sentences used": (
        "der Kommentar des Modells konnte nicht verwendet werden ({why}); feste Regelsätze wurden verwendet"
    ),
    "under 1 day": "unter 1 Tag",
    "unexpected fault": "unerwarteter Fehler",
    "worked out from the ticket times and this client's SLA settings": (
        "aus den Ticketzeiten und den SLA-Einstellungen dieses Kunden berechnet"
    ),
    "{file}: does not start with 'Client: <name>' and 'Month: YYYY-MM'": (
        "{file}: beginnt nicht mit 'Client: <name>' und 'Month: YYYY-MM'"
    ),
    '{file}: has no client = "..." line': '{file}: enthält keine Zeile client = "..."',
    "{file}: not UTF-8 text": "{file}: kein UTF-8-Text",
    "{file}: not a readable branding file ({error})": "{file}: keine lesbare Branding-Datei ({error})",
    "{file}: not a readable settings file ({error})": "{file}: keine lesbare Einstellungsdatei ({error})",
    "{n} commentary sentence(s) removed by the number check (listed at the end of the internal copy)": (
        "durch die Zahlenprüfung entfernte Kommentarsätze: {n} (am Ende der internen Kopie aufgeführt)"
    ),
    "{n} open ticket(s) are in the oldest age bucket ({bucket}).": (
        "Offene Tickets in der ältesten Altersgruppe ({bucket}): {n}."
    ),
    "{num} of {den}": "{num} von {den}",
    "{num} of {den} (small sample)": "{num} von {den} (kleine Stichprobe)",
    "{pct} ({num} of {den})": "{pct} ({num} von {den})",
    "{pct} below": "{pct} unter Ziel",
    "{rate} of resolved tickets were reassigned (40% or more).": (
        "{rate} der gelösten Tickets wurden neu zugewiesen (40 % oder mehr)."
    ),
    '{section}: "{sentence}" - removed: {reasons}': '{section}: "{sentence}" - entfernt: {reasons}',
    # Added by Claude after AGY's report (texts its list did not have yet)
    # The common format's ticket types and channels (ticket_format.py), shown in tables and commentary
    "incident": "Incident",
    "request": "Anfrage",
    "change": "Change",
    "problem": "Problem",
    "phone": "Telefon",
    "email": "E-Mail",
    "portal": "Portal",
    "chat": "Chat",
    "walk-in": "Vor Ort",
    "monitoring": "Monitoring",
    "other": "Sonstiges",
    "Resolution SLA met is {rate}, below the target of {target}.": (
        "Die Lösungs-SLA liegt bei {rate} und damit unter dem Ziel von {target}."
    ),
    "Response SLA met is {rate}, below the target of {target}.": (
        "Die Reaktions-SLA liegt bei {rate} und damit unter dem Ziel von {target}."
    ),
    "{pr} resolution SLA met is {rate}, below the {pr} target of {target}.": (
        "Die Lösungs-SLA für {pr} liegt bei {rate} und damit unter dem {pr}-Ziel von {target}."
    ),
    "{pr} response SLA met is {rate}, below the {pr} target of {target}.": (
        "Die Reaktions-SLA für {pr} liegt bei {rate} und damit unter dem {pr}-Ziel von {target}."
    ),
    "No figures for {months} (between {before} and {after}).": (
        "Keine Zahlen für {months} (zwischen {before} und {after})."
    ),
    "Open tickets at the end of {before} were {end} in that month's figures, but {start} at the start of {after} "
    "(the exports differ: tickets changed or missing between them).": (
        "Offene Tickets Ende {before}: {end} laut den Zahlen dieses Monats, aber {start} zu Beginn von {after} "
        "(die Exporte unterscheiden sich: Tickets wurden dazwischen geändert oder fehlen)."
    ),
    # Step 14: Where the hours go
    "Where the hours go": "Wohin die Zeit geht",
    "Elapsed time is how long tickets stayed open, from opened to resolved, in calendar time including nights and "
    "waiting. It shows how long requesters waited, not how many hours staff worked.": (
        "Die Laufzeit ist die Zeit, in der ein Ticket offen war, von der Eröffnung bis zur Lösung, in Kalenderzeit "
        "einschliesslich Nächten und Wartezeiten. Sie zeigt, wie lange die Anfragenden gewartet haben, nicht wie "
        "viele Stunden das Team gearbeitet hat."
    ),
    "No tickets were resolved in {month}, so there is no elapsed time to show.": (
        "Im {month} wurden keine Tickets gelöst, daher gibt es keine Laufzeit zu zeigen."
    ),
    "Share of elapsed time and of tickets by category, {month}": (
        "Anteil an der Laufzeit und an den Tickets nach Kategorie, {month}"
    ),
    "The {n} categories with the most elapsed time held {tickets} of the tickets resolved in {month} and {hours} of "
    "their elapsed time.": (
        "Die {n} Kategorien mit der meisten Laufzeit hatten {tickets} der im {month} gelösten Tickets und {hours} "
        "ihrer Laufzeit."
    ),
    "Elapsed time by category (tickets resolved in {month})": "Laufzeit nach Kategorie (im {month} gelöste Tickets)",
    "Category": "Kategorie",
    "Share of tickets": "Anteil an den Tickets",
    "Elapsed hours": "Laufzeit (Stunden)",
    "Share of elapsed time": "Anteil an der Laufzeit",
    "Median (hours)": "Median (Stunden)",
    "All other categories": "Alle anderen Kategorien",
    "under {pct}": "unter {pct}",
    "Quick and long tickets": "Schnelle und lange Tickets",
    "Count": "Anzahl",
    "Resolved in under 1 hour": "In unter 1 Stunde gelöst",
    "Open 72 hours or more": "72 Stunden oder länger offen",
    "The cost of reassignment": "Was Neuzuweisungen kosten",
    "Reassignment counts are not provided in the export, so this cannot be shown.": (
        "Der Export enthält keine Angaben zu Neuzuweisungen, daher kann dies nicht gezeigt werden."
    ),
    "Not reassigned": "Nicht neu zugewiesen",
    "Median elapsed time (hours)": "Median der Laufzeit (Stunden)",
    "Running total of elapsed time": "Kumulierte Laufzeit",
    "Share": "Anteil",
    "Median elapsed time and resolution SLA, reassigned or not, {month}": (
        "Median der Laufzeit und Lösungs-SLA, mit und ohne Neuzuweisung, {month}"
    ),
    "Reassigned and not reassigned tickets": "Neu zugewiesene und nicht neu zugewiesene Tickets",
    "{n} resolved tickets without a reassignment count are left out here.": (
        "{n} gelöste Tickets ohne Angabe zu Neuzuweisungen sind hier nicht enthalten."
    ),
    "Automate next (internal)": "Als Nächstes automatisieren (intern)",
    "A fixed rule, not AI: a category with at least {min} resolved tickets is a candidate for automation when its "
    "median elapsed time is under {slow} hours and fewer than {breach} of its tickets breached the resolution SLA. "
    "Otherwise it needs a person. Check each candidate before offering it.": (
        "Eine feste Regel, keine KI: Eine Kategorie mit mindestens {min} gelösten Tickets ist ein Kandidat für die "
        "Automatisierung, wenn der Median ihrer Laufzeit unter {slow} Stunden liegt und weniger als {breach} ihrer "
        "Tickets die Lösungs-SLA verfehlt haben. Sonst braucht sie eine Person. Prüfen Sie jeden Kandidaten, bevor "
        "Sie ihn anbieten."
    ),
    "Automation candidates by category (most elapsed time first)": (
        "Kandidaten für die Automatisierung nach Kategorie (meiste Laufzeit zuerst)"
    ),
    "Resolution SLA breached": "Lösungs-SLA verfehlt",
    "Label": "Einstufung",
    "candidate for automation": "Kandidat für Automatisierung",
    "needs a person (assisted)": "braucht eine Person (unterstützt)",
    "too few to judge": "zu wenige für eine Einschätzung",
    "fast, but SLA not known": "schnell, aber SLA nicht bekannt",
    "{n} smaller categories are not listed; the totals below include them.": (
        "{n} kleinere Kategorien sind nicht aufgeführt; die Summen unten schliessen sie ein."
    ),
    "No category is a candidate for automation this month.": (
        "In diesem Monat ist keine Kategorie ein Kandidat für die Automatisierung."
    ),
    "Candidates: {tickets} tickets ({tshare} of the month's resolved tickets) and {hshare} of the elapsed time.": (
        "Kandidaten: {tickets} Tickets ({tshare} der im Monat gelösten Tickets) und {hshare} der Laufzeit."
    ),
    "If part of the candidates' tickets were automated": "Wenn ein Teil der Tickets der Kandidaten automatisiert würde",
    "Share automated": "Automatisierter Anteil",
    "Tickets fewer": "Tickets weniger",
    "Elapsed hours fewer": "Laufzeit weniger (Stunden)",
    "Share of all elapsed time": "Anteil an der gesamten Laufzeit",
    "Elapsed time, not staff hours: the saving in staff time is smaller and has to be checked with the team.": (
        "Laufzeit, nicht Arbeitsstunden: Die Einsparung an Arbeitszeit ist kleiner und muss mit dem Team geprüft "
        "werden."
    ),
    # PowerPoint copies (slides.py)
    "{title} (continued)": "{title} (Fortsetzung)",
    "PowerPoint problem": "Problem mit PowerPoint",
    "The Word copies were fine but the PowerPoint copy failed a check; see the details. Nothing was kept for this "
    "client: run it again, or without --pptx.":
        "Die Word-Fassungen waren in Ordnung, aber die PowerPoint-Fassung hat eine Prüfung nicht bestanden; siehe "
        "Einzelheiten. Für diesen Kunden wurde nichts behalten: erneut ausführen, oder ohne --pptx.",
}


# ----------------------------------------------------------------------------------------------------------------
# Model system instructions in German

SYSTEM_DE = """Sie schreiben kurze Kommentare auf Deutsch für einen monatlichen IT-Servicebericht, den ein Service Manager prüft und versendet.
Sie erhalten eine Tabelle mit Zahlen pro Berichtsabschnitt. Schreiben Sie für jeden Abschnitt ein bis drei sachliche Sätze auf Deutsch, die wiedergeben, was die Zahlen zeigen. Regeln:
- Schreiben Sie auf Deutsch (Schweizer Rechtschreibung mit "ss") und verwenden Sie das Zahlenformat 1.416 und 85,3 %.
- Verwenden Sie ausschliesslich Zahlen aus der Tabelle, genau wie dort angegeben oder auf weniger Nachkommastellen gerundet. Berechnen Sie niemals eine neue Zahl (keine Summen, keine Differenzen, keine Anteile) - jede Veränderung, die Sie nennen dürfen, steht bereits in der Tabelle.
- Wenn Sie eine Veränderung nennen, geben Sie deren Richtung in Worten an (mehr/weniger, gestiegen/gesunken, höher/niedriger) und achten Sie darauf, dass sie mit dem Vorzeichen übereinstimmt.
- Keine Datumsangaben, keine Namen von Personen, Teams oder dem Kunden, keine Vermutungen über Ursachen, keine Empfehlungen.
- Prioritätsnamen (P1 bis P4), Tickettypen und Kanäle dürfen genannt werden.
- Wenn ein Abschnitt keine Zahlen enthält, geben Sie dafür eine leere Zeichenkette zurück."""


# ----------------------------------------------------------------------------------------------------------------
# Fact labels (facts.py) built from stems, suffixes and patterns

_LABEL_STEMS: dict[str, str] = {
    "Tickets opened": "Eröffnete Tickets",
    "Tickets resolved": "Gelöste Tickets",
    "Open tickets at month end": "Offene Tickets am Monatsende",
    "Open tickets at month start": "Offene Tickets am Monatsanfang",
    "Resolution SLA met": "Lösungs-SLA eingehalten",
    "Response SLA met": "Reaktions-SLA eingehalten",
    "First contact resolution": "Erstlösungsquote",
    "Reopened": "Wiedereröffnet",
    "Reassigned": "Neu zugewiesen",
    "Median resolution time": "Mittlere Lösungszeit (Median)",
    "Booked hours": "Gebuchte Stunden",
    "Planned hours": "Geplante Stunden",
    "Overtime hours": "Überstunden",
    "Vacation days": "Ferientage",
    "Sick days": "Krankheitstage",
    "Public holiday days": "Feiertage",
}

# Longest suffixes first so a shorter suffix never matches inside a longer one.
_LABEL_SUFFIXES: tuple[tuple[str, str], ...] = (
    (", change on last month (percentage points)", ", Veränderung zum Vormonat (Prozentpunkte)"),
    (", this month: tickets it is worked out from", ", dieser Monat: Tickets als Berechnungsgrundlage"),
    (", this month: tickets that count", ", dieser Monat: gezählte Tickets"),
    (", percent change on last month", ", prozentuale Veränderung zum Vormonat"),
    (", change on last month (hours)", ", Veränderung zum Vormonat (Stunden)"),
    (", year view total (percent)", ", Jahresansicht gesamt (Prozent)"),
    (", this month (percent)", ", dieser Monat (Prozent)"),
    (", last month (percent)", ", Vormonat (Prozent)"),
    (", change on last month", ", Veränderung zum Vormonat"),
    (", this month (hours)", ", dieser Monat (Stunden)"),
    (", last month (hours)", ", Vormonat (Stunden)"),
    (", year view total", ", Jahresansicht gesamt"),
    (", this month", ", dieser Monat"),
    (", last month", ", Vormonat"),
    (", all teams", ", alle Teams"),
)

_FIXED_LABELS: dict[str, str] = {
    "Number of priorities": "Anzahl Prioritäten",
    "Open tickets at month end": "Offene Tickets am Monatsende",
    "Open tickets, month end compared with month start": (
        "Offene Tickets, Monatsende im Vergleich zum Monatsanfang"
    ),
    "Open tickets, percent change from month start to month end": (
        "Offene Tickets, prozentuale Veränderung vom Monatsanfang zum Monatsende"
    ),
    "Resolution SLA target, all priorities (percent)": "Lösungs-SLA-Ziel, alle Prioritäten (Prozent)",
    "Response SLA target, all priorities (percent)": "Reaktions-SLA-Ziel, alle Prioritäten (Prozent)",
    "Months with figures in the year view": "Monate mit Zahlen in der Jahresansicht",
    "Months without figures": "Monate ohne Zahlen",
    "Overtime as a share of booked hours (percent)": "Überstunden als Anteil der gebuchten Stunden (Prozent)",
}

_AGEING_DE: dict[str, str] = {
    "under 1 day": DE["under 1 day"],
    "1-3 days": DE["1-3 days"],
    "3-7 days": DE["3-7 days"],
    "7-30 days": DE["7-30 days"],
    "over 30 days": DE["over 30 days"],
}

_RE_PRIO_STEM = re.compile(r"^(.+), priority (P[1-4])$")
_RE_TYPE_CHANNEL = re.compile(r"^Tickets opened, (type|channel) (.+)$")
_RE_SLA_TARGET_PRIO = re.compile(r"^(Resolution|Response) SLA target, priority (P[1-4]) \(percent\)$")
_RE_TIME_TARGET_PRIO = re.compile(r"^(Respond|Resolve) within, priority (P[1-4]) \(hours\)$")
_RE_AGED = re.compile(r"^Open tickets aged (.+)$")
_RE_YEAR_MONTH_COUNT = re.compile(r"^(Tickets opened|Tickets resolved) in (\d{4}-\d{2})$")
_RE_YEAR_MONTH_SLA = re.compile(r"^Resolution SLA met in (\d{4}-\d{2}) \(percent\)$")


def _translate_stem(stem: str) -> str | None:
    if stem in _LABEL_STEMS:
        return _LABEL_STEMS[stem]
    m = _RE_PRIO_STEM.fullmatch(stem)
    if m and m.group(1) in _LABEL_STEMS:
        return f"{_LABEL_STEMS[m.group(1)]}, Priorität {m.group(2)}"
    return None


def label_de(label: str) -> str:
    """German form of any fact label produced by facts.py; raises KeyError on an unknown label."""
    if label in _FIXED_LABELS:
        return _FIXED_LABELS[label]

    for suffix_en, suffix_de in _LABEL_SUFFIXES:
        if label.endswith(suffix_en):
            stem_de = _translate_stem(label[: -len(suffix_en)])
            if stem_de is not None:
                return stem_de + suffix_de
            break

    m = _RE_TYPE_CHANNEL.fullmatch(label)
    if m:
        kind_de = "Typ" if m.group(1) == "type" else "Kanal"
        return f"Eröffnete Tickets, {kind_de} {m.group(2)}"

    m = _RE_SLA_TARGET_PRIO.fullmatch(label)
    if m:
        kind_de = "Lösungs" if m.group(1) == "Resolution" else "Reaktions"
        return f"{kind_de}-SLA-Ziel, Priorität {m.group(2)} (Prozent)"

    m = _RE_TIME_TARGET_PRIO.fullmatch(label)
    if m:
        kind_de = "Reaktion innerhalb" if m.group(1) == "Respond" else "Lösung innerhalb"
        return f"{kind_de}, Priorität {m.group(2)} (Stunden)"

    m = _RE_AGED.fullmatch(label)
    if m and m.group(1) in _AGEING_DE:
        return f"Offene Tickets, Alter {_AGEING_DE[m.group(1)]}"

    m = _RE_YEAR_MONTH_COUNT.fullmatch(label)
    if m:
        return f"{_LABEL_STEMS[m.group(1)]} in {m.group(2)}"

    m = _RE_YEAR_MONTH_SLA.fullmatch(label)
    if m:
        return f"Lösungs-SLA eingehalten in {m.group(1)} (Prozent)"

    raise KeyError(f"no German fact label for {label!r}")


# ----------------------------------------------------------------------------------------------------------------
# Number-check and model-fallback reasons (numcheck.py, commentary.py)

_MEASURE_DE: dict[str, str] = {
    "opened": "eröffnete Tickets",
    "resolved": "gelöste Tickets",
    "backlog": "offene Tickets",
    "sla resolution": "die Lösungs-SLA",
    "sla response": "die Reaktions-SLA",
    "resolution time": "die Lösungszeit",
}


def _target_kind_de(kind: str) -> str:
    return "Lösungsziel" if kind == "resolution" else "Reaktionsziel"


def _claim_de(word: str) -> str:
    return "erreicht" if word == "met" else "verfehlt"


def _who_de(who: str) -> str:
    return "insgesamt" if who == "overall" else f"für {who}"


_REASON_RULES: tuple[tuple[re.Pattern[str], object], ...] = (
    # numcheck.py reasons
    (
        re.compile(r"^names a date \((.+)\); dates are not in the figures$"),
        lambda m: f"nennt ein Datum ({m.group(1)}); Datumsangaben sind nicht in den Zahlen enthalten",
    ),
    (
        re.compile(r"^(.+): a number written in words \(only two to twelve are read\); write it as digits$"),
        lambda m: (
            f"{m.group(1)}: eine in Worten geschriebene Zahl "
            "(nur zwei bis zwölf werden gelesen); bitte als Ziffern schreiben"
        ),
    ),
    (
        re.compile(r"^(.+) is not backed by the figures$"),
        lambda m: f"{m.group(1)} ist durch die Zahlen nicht belegt",
    ),
    (
        re.compile(r"^(.+): a number written in a form that cannot be read$"),
        lambda m: f"{m.group(1)}: eine Zahl in einer nicht lesbaren Schreibweise",
    ),
    (
        re.compile(r"^(.+) is in the figures, but not for what this sentence says$"),
        lambda m: f"{m.group(1)} steht in den Zahlen, aber nicht für das, was dieser Satz aussagt",
    ),
    (
        re.compile(r"^(.+) is not in the figures$"),
        lambda m: f"{m.group(1)} steht nicht in den Zahlen",
    ),
    (
        re.compile(r"^(.+): a change in the wrong direction$"),
        lambda m: f"{m.group(1)}: Veränderung in die falsche Richtung",
    ),
    (
        re.compile(r"^says it went up, but it went from (.+) to (.+)$"),
        lambda m: (
            f"sagt, der Wert sei gestiegen, tatsächlich ging er von "
            f"{num(m.group(1), 'de')} auf {num(m.group(2), 'de')}"
        ),
    ),
    (
        re.compile(r"^says it went down, but it went from (.+) to (.+)$"),
        lambda m: (
            f"sagt, der Wert sei gesunken, tatsächlich ging er von "
            f"{num(m.group(1), 'de')} auf {num(m.group(2), 'de')}"
        ),
    ),
    (
        re.compile(r"^says (.+) did not change, but it did$"),
        lambda m: (
            f"sagt, der Wert für {_MEASURE_DE.get(m.group(1), m.group(1))} habe sich nicht verändert, "
            "tatsächlich hat er sich verändert"
        ),
    ),
    (
        re.compile(r"^says (.+) went up, but it did not$"),
        lambda m: (
            f"sagt, der Wert für {_MEASURE_DE.get(m.group(1), m.group(1))} sei gestiegen, was nicht stimmt"
        ),
    ),
    (
        re.compile(r"^says (.+) went down, but it did not$"),
        lambda m: (
            f"sagt, der Wert für {_MEASURE_DE.get(m.group(1), m.group(1))} sei gesunken, was nicht stimmt"
        ),
    ),
    (
        re.compile(r"^says the other priorities met their (resolution|response) target, "
                   r"but none had enough tickets to say$"),
        lambda m: (
            f"sagt, die anderen Prioritäten hätten ihr {_target_kind_de(m.group(1))} erreicht, "
            "für keine gibt es aber genug Tickets, um das zu sagen"
        ),
    ),
    (
        re.compile(r"^says the other priorities met their (resolution|response) target, but (.+) did not$"),
        lambda m: (
            f"sagt, die anderen Prioritäten hätten ihr {_target_kind_de(m.group(1))} erreicht, "
            f"bei {m.group(2)} wurde es jedoch nicht erreicht"
        ),
    ),
    (
        re.compile(
            r"^says every priority met its (resolution|response) target, "
            r"but (.+) did not or had too few tickets to say$"
        ),
        lambda m: (
            f"sagt, alle Prioritäten hätten ihr {_target_kind_de(m.group(1))} erreicht, "
            f"bei {m.group(2)} wurde es jedoch nicht erreicht oder es gab zu wenige Tickets für eine Aussage"
        ),
    ),
    (
        re.compile(
            r"^says (.+) (met|missed) its (resolution|response) target, "
            r"but there are too few tickets to say$"
        ),
        lambda m: (
            f"sagt, {_who_de(m.group(1))} sei das {_target_kind_de(m.group(3))} "
            f"{_claim_de(m.group(2))} worden, aber es gibt zu wenige Tickets für eine Aussage"
        ),
    ),
    (
        re.compile(r"^says (.+) (met|missed) a (resolution|response) target, but no such target is set$"),
        lambda m: (
            f"sagt, {_who_de(m.group(1))} sei ein {_target_kind_de(m.group(3))} "
            f"{_claim_de(m.group(2))} worden, aber ein solches Ziel ist nicht festgelegt"
        ),
    ),
    (
        re.compile(r"^says (.+) (met|missed) its (resolution|response) target, but it (met|missed) it$"),
        lambda m: (
            f"sagt, {_who_de(m.group(1))} sei das {_target_kind_de(m.group(3))} "
            f"{_claim_de(m.group(2))} worden, tatsächlich wurde es jedoch {_claim_de(m.group(4))}"
        ),
    ),
    # commentary.py DraftFailed reasons
    (
        re.compile(r"^the answer was not readable JSON \((.+)\)$"),
        lambda m: f"die Antwort war kein lesbares JSON ({m.group(1)})",
    ),
    (
        re.compile(r"^the answer did not have one text per section$"),
        lambda _m: "die Antwort enthielt nicht einen Text pro Abschnitt",
    ),
    (
        re.compile(r"^the Claude API call failed \((.+)\)$"),
        lambda m: f"der Aufruf der Claude-API ist fehlgeschlagen ({m.group(1)})",
    ),
    (
        re.compile(r"^the model declined to answer$"),
        lambda _m: "das Modell hat eine Antwort abgelehnt",
    ),
    (
        re.compile(r"^the answer was cut off$"),
        lambda _m: "die Antwort wurde abgeschnitten",
    ),
    (
        re.compile(r"^the answer had no text$"),
        lambda _m: "die Antwort enthielt keinen Text",
    ),
    (
        re.compile(r"^the local model's answer was not in the expected form$"),
        lambda _m: "die Antwort des lokalen Modells hatte nicht die erwartete Form",
    ),
)


def reason_de(reason: str) -> str:
    """German form of a number-check or model-fallback reason; unknown reasons get ' (englisch)' added."""
    for pattern, render in _REASON_RULES:
        m = pattern.fullmatch(reason)
        if m is not None:
            return render(m)
    return f"{reason} (englisch)"
