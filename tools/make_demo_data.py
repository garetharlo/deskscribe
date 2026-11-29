"""Deterministic synthetic ITSM ticket generator for DeskScribe.

Uses Python standard library modules only (argparse, csv, datetime, json, math, pathlib, random).
All companies, staff names, descriptions and counts are completely fictional.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence
from contextlib import ExitStack
import csv
from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import random

try:
    from tools import export_styles
except ImportError:
    import export_styles  # type: ignore[no-redef]

VALID_STYLES = ("common", "servicenow", "jira", "topdesk", "freshservice", "zendesk")

# Exact column order required by servicebrief/ticket_format.py
COLUMNS = [
    "ticket_id", "client", "type", "priority", "category", "subcategory", "channel", "assignment_group",
    "opened_at", "first_response_at", "resolved_at", "closed_at", "status",
    "reassignment_count", "reopen_count", "first_contact_resolution",
    "sla_response_met", "sla_resolution_met", "short_description",
]

DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
EXPORT_TIME = datetime(2026, 12, 1, 6, 0, 0)
END_YEAR = 2026
END_MONTH = 11

TYPES = ("incident", "request", "change", "problem")
PRIORITIES = ("P1", "P2", "P3", "P4")
TYPE_PREFIX = {"incident": "INC", "request": "REQ", "change": "CHG", "problem": "PRB"}

# Calendar-time SLA targets in seconds: (response_target_s, resolution_target_s)
SLA_TARGETS_SECONDS: dict[str, tuple[int, int]] = {
    "P1": (15 * 60, 4 * 3600),
    "P2": (30 * 60, 8 * 3600),
    "P3": (4 * 3600, 72 * 3600),
    "P4": (8 * 3600, 120 * 3600),
}

# Three clearly fictional Swiss-style client companies of different sizes
CLIENTS: list[dict] = [
    {
        "name": "Veltora Metallbau AG",
        "id_base": 100000,
        "monthly_tickets": 250,
        "mixed_german": True,
        "records_fcr": True,
        "bad_month": "2026-03",
        "incident_date": date(2026, 3, 18),
        "incident_category": "Network",
        "incident_subcategory": "LAN outage",
        "burst_tickets": 45,
        "new_category": None,
        "new_category_start": None,
        "day_channels": [
            ("phone", 0.40),
            ("email", 0.33),
            ("portal", 0.16),
            ("walk-in", 0.06),
            ("chat", 0.03),
            ("monitoring", 0.02),
        ],
    },
    {
        "name": "Lindenquell Versand GmbH",
        "id_base": 300000,
        "monthly_tickets": 600,
        "mixed_german": False,
        "records_fcr": False,  # Tool does not record first_contact_resolution
        "bad_month": "2026-06",
        "incident_date": date(2026, 6, 16),
        "incident_category": "Email",
        "incident_subcategory": "Mail flow",
        "burst_tickets": 95,
        "new_category": "Warehouse App",
        "new_category_start": date(2026, 5, 1),
        "day_channels": [
            ("portal", 0.42),
            ("email", 0.26),
            ("chat", 0.17),
            ("phone", 0.11),
            ("monitoring", 0.02),
            ("walk-in", 0.02),
        ],
    },
    {
        "name": "Brisenwerk Industrie AG",
        "id_base": 600000,
        "monthly_tickets": 1400,
        "mixed_german": False,
        "records_fcr": True,
        "bad_month": "2026-09",
        "incident_date": date(2026, 9, 17),
        "incident_category": "VPN & remote",
        "incident_subcategory": "VPN login",
        "burst_tickets": 210,
        "new_category": None,
        "new_category_start": None,
        "day_channels": [
            ("portal", 0.36),
            ("phone", 0.25),
            ("email", 0.21),
            ("chat", 0.09),
            ("monitoring", 0.06),
            ("walk-in", 0.03),
        ],
    },
]

OFF_HOURS_CHANNELS: list[tuple[str, float]] = [
    ("monitoring", 0.52),
    ("portal", 0.21),
    ("email", 0.19),
    ("phone", 0.06),
    ("chat", 0.02),
]

# 20 clearly fictional staff names per client team (Swiss German, French, Italian, English styles)
STAFF_NAMES_BY_CLIENT: dict[str, list[str]] = {
    "Veltora Metallbau AG": [
        "Pirmin Oberhalder",
        "Seraina Tannbuehler",
        "Reto Kellenmatt",
        "Flurina Gschwendner",
        "Beatrix Zurbruggen",
        "Severin Lugenbach",
        "Mireille Valmontet",
        "Thibault Fontclair",
        "Coralie Beauvernet",
        "Bastien Rochevaux",
        "Elodie Chavornet",
        "Matteo Roccapiana",
        "Chiara Montevalli",
        "Lorenzo Castelmoro",
        "Giulia Serranova",
        "Davide Campoverde",
        "Callum Ferncroft",
        "Harriet Meadowbrook",
        "Gavin Thornfield",
        "Imogen Wyndcliff",
    ],
    "Lindenquell Versand GmbH": [
        "Andrin Breitenhald",
        "Ladina Rothenfluh",
        "Silvan Eggenmatt",
        "Rahel Niederbuehl",
        "Gianluca Tiefenbach",
        "Fabienne Sonnenhald",
        "Quentin Delavaux",
        "Amandine Clairmontel",
        "Cedric Montfleury",
        "Solene Grandverger",
        "Romain Belcombe",
        "Alessia Pietralba",
        "Niccolo Vallechiara",
        "Federica Fontaniva",
        "Simone Borgoverde",
        "Elena Rivaforni",
        "Trevor Hazelwood",
        "Philippa Ravensbrook",
        "Malcolm Briarwood",
        "Tamsin Oakridge",
    ],
    "Brisenwerk Industrie AG": [
        "Curdin Haldenried",
        "Ursina Kaltenmoos",
        "Kaspar Steinbuehler",
        "Margrit Eichenried",
        "Loris Weissenfluh",
        "Nadine Hintermatt",
        "Gaspard Vauclaire",
        "Maelle Rochebrune",
        "Loic Champverger",
        "Pauline Hautevaux",
        "Benoit Vercombe",
        "Tommaso Altamonte",
        "Beatrice Sassoferro",
        "Filippo Casalverde",
        "Martina Pontechiaro",
        "Enrico Valserena",
        "Alistair Dunbrook",
        "Rosalind Silverthorne",
        "Nigel Alderwick",
        "Fiona Heathercliffe",
    ],
}

# 12 standard categories + 1 mid-year rollout category ("Warehouse App").
# Speed tiers drive Pareto effort skew: "fast" categories hold high ticket count but small elapsed time;
# "slow" categories hold moderate count but a large share of elapsed hours.
CATEGORIES: dict[str, dict] = {
    "Account & access": {
        "speed": "fast",
        "subcategories": ["Password reset", "MFA token", "Folder permission", "Account locked"],
        "specialist_groups": [("2nd Level", 0.60), ("Security", 0.25), ("Application Support", 0.15)],
        "en": [
            "Password reset needed for domain login",
            "MFA token not working after phone swap",
            "Read/write access requested for shared project folder",
            "User account locked after repeated sign-in attempts",
        ],
        "de": [
            "Passwort zuruecksetzen fuer ERP Login",
            "MFA Token auf neuem Geraet einrichten",
            "Zugriff auf Gruppenlaufwerk fehlt",
            "Benutzerkonto gesperrt nach Anmeldung",
        ],
    },
    "Email": {
        "speed": "medium",
        "subcategories": ["Mailbox quota", "Shared mailbox", "Mail flow", "Calendar sync"],
        "specialist_groups": [("Application Support", 0.60), ("2nd Level", 0.40)],
        "en": [
            "Mailbox quota full - unable to send external mail",
            "Add team member to shared customer mailbox",
            "External emails delayed in mail flow queue",
            "Outlook calendar sync stuck on desktop client",
        ],
        "de": [
            "Postfach voll - Senden nicht moeglich",
            "Berechtigung fuer Shared Mailbox anpassen",
            "Externe Mails kommen stark verzoegert an",
            "Kalender Synchronisation in Outlook haengt",
        ],
    },
    "Software install": {
        "speed": "slow",
        "subcategories": ["Standard app", "Licence request", "Plugin update", "Version upgrade"],
        "specialist_groups": [("Application Support", 0.65), ("Workplace", 0.20), ("2nd Level", 0.15)],
        "en": [
            "Install PDF editor on workstation",
            "New licence assignment needed for reporting tool",
            "Browser plugin update failing with permission prompt",
            "Upgrade desktop ERP client to current release",
        ],
        "de": [
            "Installation PDF Editor auf Arbeitsplatz",
            "Lizenz fuer Auswertungstool freischalten",
            "Plugin Update bricht mit Fehlermeldung ab",
            "Upgrade ERP Client auf aktuelle Version",
        ],
    },
    "VPN & remote": {
        "speed": "medium",
        "subcategories": ["VPN login", "Split tunnel", "Remote desktop", "Certificate expired"],
        "specialist_groups": [("Network Team", 0.70), ("2nd Level", 0.30)],
        "en": [
            "VPN login fails with gateway timeout from home office",
            "Internal intranet unreachable over VPN tunnel",
            "Remote desktop session drops every few minutes",
            "Device certificate expired for remote access",
        ],
        "de": [
            "VPN Anmeldung aus Homeoffice schlaegt fehl",
            "Internes Portal ueber VPN nicht erreichbar",
            "Remote Desktop Verbindung trennt regelmaessig",
            "Zertifikat fuer Fernzugriff abgelaufen",
        ],
    },
    "Hardware": {
        "speed": "slow",
        "subcategories": ["Laptop fault", "Docking station", "Monitor replacement", "Battery issue"],
        "specialist_groups": [("Workplace", 0.75), ("2nd Level", 0.25)],
        "en": [
            "Laptop fan loud and system overheating under load",
            "USB-C docking station not detecting external screens",
            "Replacement monitor requested after panel flicker",
            "Laptop battery no longer holding charge",
        ],
        "de": [
            "Laptop ueberhitzt und schaltet im Betrieb ab",
            "Dockingstation erkennt externe Bildschirme nicht",
            "Ersatzmonitor benoetigt wegen Bildflackern",
            "Laptop Akku laedt nicht mehr vollstaendig",
        ],
    },
    "Network": {
        "speed": "medium",
        "subcategories": ["Wi-Fi drop", "Switch port", "LAN outage", "DNS lookup"],
        "specialist_groups": [("Network Team", 0.80), ("2nd Level", 0.20)],
        "en": [
            "Wi-Fi signal dropping in meeting room wing",
            "Desk wall port inactive after room move",
            "Floor switch unreachable - multiple desks offline",
            "Internal DNS lookup failing for file server hostname",
        ],
        "de": [
            "WLAN Verbindung im Sitzungszimmer instabil",
            "Netzwerkdose nach Umzug ohne Signal",
            "Switch Ausfall - mehrere Arbeitsplaetze offline",
            "DNS Aufloesung fuer internen Dateiserver gestort",
        ],
    },
    "Printing": {
        "speed": "fast",
        "subcategories": ["Paper jam", "Printer mapping", "Toner & maintenance", "Scan to email"],
        "specialist_groups": [("Workplace", 0.65), ("2nd Level", 0.35)],
        "en": [
            "Recurring paper jam in tray 2 on floor printer",
            "Map corridor multifunction printer on new laptop",
            "Replace toner drum on shipping label printer",
            "Scan to email failing with SMTP error",
        ],
        "de": [
            "Papierstau bei Etagendrucker Fach 2",
            "Netzwerkdrucker im Korridor verbinden",
            "Tonerwechsel beim Etikettendrucker",
            "Scan to Email meldet Verbindungsfehler",
        ],
    },
    "Onboarding": {
        "speed": "slow",
        "subcategories": ["New starter kit", "Account provisioning", "Badge & access"],
        "specialist_groups": [("Workplace", 0.60), ("Application Support", 0.25), ("2nd Level", 0.15)],
        "en": [
            "Prepare laptop and headset kit for new starter next month",
            "Create user profile and department group memberships",
            "Provision building access badge and SSO profile",
        ],
        "de": [
            "Arbeitsplatz und Laptop fuer Neueintritt vorbereiten",
            "Benutzerprofil und Abteilungsrechte anlegen",
            "Zutrittsbadge und Anmeldung fuer Eintritt einrichten",
        ],
    },
    "Phone": {
        "speed": "fast",
        "subcategories": ["Softphone audio", "Call forwarding", "Voicemail setup", "Headset"],
        "specialist_groups": [("Workplace", 0.55), ("2nd Level", 0.45)],
        "en": [
            "No microphone audio in softphone calls",
            "Configure call forwarding for duty helpline",
            "Reset voicemail PIN on extension",
            "Wireless headset pairing lost after reboot",
        ],
        "de": [
            "Kein Mikrofonton bei Softphone Anrufen",
            "Rufumleitung fuer Pikettnummer einrichten",
            "Voicemail PIN zuruecksetzen bitte",
            "Headset Kopplung nach Neustart verloren",
        ],
    },
    "Security alert": {
        "speed": "medium",
        "subcategories": ["Phishing report", "Endpoint alert", "Suspicious sign-in", "USB block"],
        "specialist_groups": [("Security", 0.85), ("2nd Level", 0.15)],
        "en": [
            "Suspicious invoice phishing email reported by user",
            "Endpoint protection quarantined attachment on laptop",
            "Unusual sign-in location alert triggered on account",
            "Encrypted USB storage exception check requested",
        ],
        "de": [
            "Verdachtige Phishing Nachricht zur Pruefung gemeldet",
            "Endpoint Schutz hat Datei in Quarantaene verschoben",
            "Warnung wegen ungewoehnlichem Anmeldeort",
            "Freigabe fuer verschluesselten USB Stick pruefen",
        ],
    },
    "Offboarding": {
        "speed": "slow",
        "subcategories": ["Account disable", "Device return", "Mailbox archive"],
        "specialist_groups": [("Workplace", 0.55), ("Security", 0.25), ("2nd Level", 0.20)],
        "en": [
            "Schedule account disable and token revoke for leaver",
            "Collect laptop and peripherals after departure date",
            "Convert leaver mailbox to archive and set auto-reply",
        ],
        "de": [
            "Konto deaktivieren zum Austrittsdatum",
            "Rueckgabe von Laptop und Zubehoer erfassen",
            "Postfach archivieren und Abwesenheitsmeldung setzen",
        ],
    },
    "Other": {
        "speed": "medium",
        "subcategories": ["General enquiry", "Status check", "Documentation"],
        "specialist_groups": [("2nd Level", 0.70), ("Application Support", 0.30)],
        "en": [
            "General question regarding mobile device guideline",
            "Follow-up status enquiry on pending request",
            "Request updated user guide for conference room system",
        ],
        "de": [
            "Allgemeine Anfrage zur Richtlinie fuer Mobilgeraete",
            "Rueckfrage zum aktuellen Bearbeitungsstand",
            "Kurzanleitung fuer Konferenzraumsystem angefragt",
        ],
    },
    "Warehouse App": {
        "speed": "medium",
        "subcategories": ["Scanner sync", "Picking screen", "Label queue", "Batch import"],
        "specialist_groups": [("Application Support", 0.80), ("2nd Level", 0.20)],
        "en": [
            "Handheld barcode scanner sync failing in Warehouse App",
            "Order picking screen freezes on pallet confirmation",
            "Dispatch label queue stuck in Warehouse App print service",
            "Nightly stock batch import warning in Warehouse App",
        ],
        "de": [
            "Scanner Synchronisation in Warehouse App gestort",
        ],
    },
}

# Category weights by ticket type so top categories hold most volume while keeping realistic type alignment.
CATEGORY_WEIGHTS_BY_TYPE: dict[str, list[tuple[str, float]]] = {
    "incident": [
        ("Account & access", 0.28),
        ("Email", 0.17),
        ("VPN & remote", 0.14),
        ("Network", 0.10),
        ("Hardware", 0.10),
        ("Printing", 0.06),
        ("Phone", 0.05),
        ("Security alert", 0.05),
        ("Software install", 0.03),
        ("Other", 0.02),
    ],
    "request": [
        ("Account & access", 0.24),
        ("Software install", 0.25),
        ("Email", 0.12),
        ("Onboarding", 0.10),
        ("Hardware", 0.08),
        ("Offboarding", 0.06),
        ("Printing", 0.04),
        ("VPN & remote", 0.04),
        ("Phone", 0.03),
        ("Other", 0.04),
    ],
    "change": [
        ("Network", 0.28),
        ("Software install", 0.24),
        ("Security alert", 0.14),
        ("Email", 0.12),
        ("VPN & remote", 0.12),
        ("Account & access", 0.06),
        ("Other", 0.04),
    ],
    "problem": [
        ("Network", 0.28),
        ("Email", 0.22),
        ("VPN & remote", 0.18),
        ("Hardware", 0.14),
        ("Software install", 0.12),
        ("Security alert", 0.06),
    ],
}

MONITORING_CATEGORIES: list[tuple[str, float]] = [
    ("Security alert", 0.38),
    ("Network", 0.34),
    ("Email", 0.16),
    ("VPN & remote", 0.12),
]

# Weekday volume multipliers (Monday=0 busiest, weekend much quieter)
WEEKDAY_WEIGHTS: dict[int, float] = {
    0: 1.38,  # Monday
    1: 1.08,  # Tuesday
    2: 1.00,  # Wednesday
    3: 0.96,  # Thursday
    4: 0.86,  # Friday
    5: 0.10,  # Saturday
    6: 0.08,  # Sunday
}

# Hour-of-day weights on weekdays: strong 08:00-17:00 peak, quiet nights
WEEKDAY_HOUR_WEIGHTS: list[tuple[int, float]] = [
    (0, 0.4), (1, 0.3), (2, 0.3), (3, 0.3), (4, 0.4), (5, 0.6),
    (6, 1.4), (7, 4.5),
    (8, 15.0), (9, 17.5), (10, 15.5), (11, 12.5),
    (12, 6.5), (13, 13.5), (14, 14.0), (15, 12.0), (16, 9.5),
    (17, 4.2), (18, 1.8), (19, 1.1), (20, 0.8), (21, 0.6), (22, 0.5), (23, 0.4),
]

# Hour-of-day weights on weekends/holidays: flatter, monitoring alerts continue overnight
OFFDAY_HOUR_WEIGHTS: list[tuple[int, float]] = [
    (0, 1.0), (1, 0.9), (2, 0.9), (3, 0.9), (4, 0.9), (5, 1.0),
    (6, 1.1), (7, 1.3), (8, 2.0), (9, 2.5), (10, 2.8), (11, 2.6),
    (12, 2.0), (13, 2.2), (14, 2.3), (15, 2.1), (16, 1.9), (17, 1.6),
    (18, 1.4), (19, 1.2), (20, 1.1), (21, 1.1), (22, 1.0), (23, 1.0),
]

TYPO_SUBSTITUTIONS: list[tuple[str, str]] = [
    ("Password", "Passwrd"),
    ("please", "pls"),
    ("account", "acct"),
    ("connection", "conn"),
    ("workstation", "wrkstation"),
    ("External", "Extrnal"),
    ("requested", "reqstd"),
    ("Anmeldung", "Anmeldng"),
    ("Verbindung", "Verbindng"),
]


def easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday for `year`."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def swiss_holidays(year: int) -> set[date]:
    """Return the eight Swiss public holidays specified in the brief for `year`."""
    easter = easter_sunday(year)
    return {
        date(year, 1, 1),                      # New Year
        easter - timedelta(days=2),            # Good Friday
        easter + timedelta(days=1),            # Easter Monday
        easter + timedelta(days=39),           # Ascension
        easter + timedelta(days=50),           # Whit Monday
        date(year, 8, 1),                      # Swiss National Day (1 August)
        date(year, 12, 25),                    # Christmas
        date(year, 12, 26),                    # St Stephen's Day
    }


def weighted_choice(rng: random.Random, weighted_items: list[tuple[str, float]] | list[tuple[int, float]]):
    """Deterministic weighted pick without needing external libraries."""
    total = sum(w for _, w in weighted_items)
    pick = rng.random() * total
    upto = 0.0
    for item, weight in weighted_items:
        upto += weight
        if pick <= upto:
            return item
    return weighted_items[-1][0]


def sample_poisson(rng: random.Random, lam: float) -> int:
    """Sample a Poisson(lam) count using only `math` and `random`."""
    if lam <= 0.0:
        return 0
    if lam < 30.0:
        limit = math.exp(-lam)
        k = 0
        prod = 1.0
        while prod > limit:
            k += 1
            prod *= rng.random()
        return k - 1
    return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))


def month_range(months: int) -> tuple[list[str], date, date]:
    """Return ordered YYYY-MM labels plus inclusive start/end dates ending Nov 2026."""
    end_idx = END_YEAR * 12 + (END_MONTH - 1)
    start_idx = end_idx - (months - 1)
    labels: list[str] = []
    for idx in range(start_idx, end_idx + 1):
        y, m0 = divmod(idx, 12)
        labels.append(f"{y:04d}-{m0 + 1:02d}")
    start_y, start_m0 = divmod(start_idx, 12)
    start_date = date(start_y, start_m0 + 1, 1)
    end_date = date(END_YEAR, END_MONTH, 30)
    return labels, start_date, end_date


def pick_opened_time(rng: random.Random, day: date, is_holiday: bool, is_burst: bool) -> datetime:
    """Pick ticket arrival timestamp with weekday 08:00-17:00 peak and night/weekend tail."""
    if is_burst:
        hour = rng.choices([8, 9, 10, 11, 12, 13, 14, 15], weights=[12, 26, 22, 14, 8, 8, 6, 4], k=1)[0]
    elif is_holiday or day.weekday() >= 5:
        hour = int(weighted_choice(rng, OFFDAY_HOUR_WEIGHTS))
    else:
        hour = int(weighted_choice(rng, WEEKDAY_HOUR_WEIGHTS))
    minute = rng.randint(0, 59)
    second = rng.randint(0, 59)
    return datetime(day.year, day.month, day.day, hour, minute, second)


def pick_channel_and_type(
    rng: random.Random,
    client: dict,
    opened_dt: datetime,
    is_holiday: bool,
    is_burst: bool,
) -> tuple[str, str]:
    """Choose channel and ticket type; monitoring alerts continue overnight and on weekends."""
    if is_burst:
        channel = str(weighted_choice(rng, [("phone", 0.45), ("portal", 0.25), ("email", 0.18), ("monitoring", 0.12)]))
        return channel, "incident"

    is_off_hours = is_holiday or opened_dt.weekday() >= 5 or opened_dt.hour < 7 or opened_dt.hour >= 20
    if is_off_hours:
        channel = str(weighted_choice(rng, OFF_HOURS_CHANNELS))
    else:
        channel = str(weighted_choice(rng, client["day_channels"]))

    if channel == "monitoring":
        ticket_type = str(weighted_choice(rng, [
            ("incident", 0.96),
            ("problem", 0.03),
            ("change", 0.01),
        ]))
    else:
        ticket_type = str(weighted_choice(rng, [
            ("incident", 0.521),
            ("request", 0.428),
            ("change", 0.042),
            ("problem", 0.009),
        ]))
    return channel, ticket_type


def pick_priority(rng: random.Random, ticket_type: str, is_burst: bool) -> str:
    """Choose priority: incidents ~1% P1 / 7% P2 / 52% P3 / 40% P4; requests mostly P3/P4."""
    if is_burst:
        return str(weighted_choice(rng, [("P1", 0.16), ("P2", 0.68), ("P3", 0.16)]))
    if ticket_type == "incident":
        return str(weighted_choice(rng, [("P1", 0.010), ("P2", 0.070), ("P3", 0.520), ("P4", 0.400)]))
    if ticket_type == "request":
        return str(weighted_choice(rng, [("P2", 0.015), ("P3", 0.435), ("P4", 0.550)]))
    if ticket_type == "change":
        return str(weighted_choice(rng, [("P1", 0.002), ("P2", 0.048), ("P3", 0.550), ("P4", 0.400)]))
    return str(weighted_choice(rng, [("P1", 0.020), ("P2", 0.180), ("P3", 0.550), ("P4", 0.250)]))


def pick_category(
    rng: random.Random,
    client: dict,
    day: date,
    channel: str,
    ticket_type: str,
    is_burst: bool,
) -> tuple[str, str]:
    """Choose category and subcategory, including mid-year rollout for one client."""
    if is_burst:
        return client["incident_category"], client["incident_subcategory"]

    has_new_cat = (
        client["new_category"] is not None
        and client["new_category_start"] is not None
        and day >= client["new_category_start"]
    )
    if has_new_cat:
        new_cat_share = 0.15 if (day.year == 2026 and day.month == 5) else 0.10
        if rng.random() < new_cat_share:
            cat = client["new_category"]
            sub = rng.choice(CATEGORIES[cat]["subcategories"])
            return cat, sub

    if channel == "monitoring":
        cat = str(weighted_choice(rng, MONITORING_CATEGORIES))
    else:
        cat = str(weighted_choice(rng, CATEGORY_WEIGHTS_BY_TYPE[ticket_type]))
    sub = rng.choice(CATEGORIES[cat]["subcategories"])
    return cat, sub


def pick_routing_and_reassignment(
    rng: random.Random,
    category: str,
    channel: str,
    is_burst: bool,
) -> tuple[int, str]:
    """Return (true_reassignment_count, assignment_group) with 40-50% reassigned overall."""
    speed = CATEGORIES[category]["speed"]
    if is_burst:
        p_reassign = 0.72
    elif speed == "fast":
        p_reassign = 0.22
    elif speed == "medium":
        p_reassign = 0.48
    else:
        p_reassign = 0.72

    if rng.random() < p_reassign:
        hops = int(weighted_choice(rng, [(1, 0.62), (2, 0.25), (3, 0.09), (4, 0.04)]))
        if hops >= 2 and rng.random() < 0.05:
            group = "Service Desk"
        else:
            group = str(weighted_choice(rng, CATEGORIES[category]["specialist_groups"]))
        return hops, group

    # Non-reassigned tickets: most resolved by Service Desk; monitoring/specialist queues take a few directly
    if channel == "monitoring" or rng.random() < 0.12:
        group = str(weighted_choice(rng, CATEGORIES[category]["specialist_groups"]))
    else:
        group = "Service Desk"
    return 0, group


def sample_resolution_seconds(
    rng: random.Random,
    priority: str,
    ticket_type: str,
    category: str,
    is_reassigned: bool,
    reopen_count: int,
    is_burst: bool,
    in_breach_wave: bool,
) -> int:
    """Draw skewed resolution time (~1/3 <1h, ~1/3 >=72h, ~87% normal SLA met, slow categories heavy)."""
    _, target_s = SLA_TARGETS_SECONDS[priority]
    speed = CATEGORIES[category]["speed"]
    if category == "Warehouse App":
        speed = "slow" if rng.random() < 0.35 else "medium"

    # Determine whether resolution SLA breaches
    if is_burst:
        p_breach = 0.78
    else:
        if not is_reassigned:
            base_breach = {"fast": 0.03, "medium": 0.05, "slow": 0.08}[speed]
        else:
            base_breach = {"fast": 0.16, "medium": 0.21, "slow": 0.26}[speed]
        if reopen_count > 0:
            base_breach += 0.18
        if in_breach_wave:
            base_breach += 0.38
        p_breach = min(0.85, base_breach)

    breached = rng.random() < p_breach

    if not breached:
        # Must finish at or before priority resolution target
        if priority == "P1":
            if not is_reassigned and reopen_count == 0 and rng.random() < 0.65:
                hours = rng.uniform(0.15, 0.80)
            else:
                hours = rng.uniform(0.75, 2.50)
        elif priority == "P2":
            if not is_reassigned and reopen_count == 0 and rng.random() < 0.45:
                hours = rng.uniform(0.20, 0.95)
            else:
                hours = rng.uniform(1.60, 7.75)
        else:
            # P3 (target 72h) or P4 (target 120h)
            if not is_reassigned and reopen_count == 0:
                if speed == "fast":
                    hours = rng.uniform(0.08, 0.95) if rng.random() < 0.78 else rng.uniform(1.05, 10.0)
                elif speed == "medium":
                    if ticket_type == "incident":
                        hours = rng.uniform(0.12, 0.95) if rng.random() < 0.62 else rng.uniform(1.10, 34.0)
                    else:
                        r = rng.random()
                        if r < 0.38:
                            hours = rng.uniform(0.15, 0.95)
                        elif priority == "P4" and r < 0.76:
                            hours = rng.uniform(72.5, 117.0)
                        else:
                            hours = rng.uniform(2.0, 48.0)
                else:  # slow category, not reassigned
                    r = rng.random()
                    if r < 0.18:
                        hours = rng.uniform(0.22, 0.95)
                    elif priority == "P4" and r < 0.80:
                        hours = rng.uniform(73.0, 118.5)
                    else:
                        hours = rng.uniform(20.0, 70.5)
            else:
                # Reassigned or reopened, still within SLA
                if speed == "fast":
                    r = rng.random()
                    if reopen_count == 0 and r < 0.24:
                        hours = rng.uniform(0.35, 0.96)
                    elif priority == "P4" and r < 0.68:
                        hours = rng.uniform(72.5, 115.0)
                    else:
                        hours = rng.uniform(2.5, 66.0)
                elif speed == "medium":
                    r = rng.random()
                    if reopen_count == 0 and r < 0.08:
                        hours = rng.uniform(0.45, 0.96)
                    elif priority == "P4" and r < 0.86:
                        hours = rng.uniform(72.5, 118.5)
                    else:
                        hours = rng.uniform(8.0, 70.5)
                else:  # slow category, reassigned
                    if priority == "P4" and rng.random() < 0.95:
                        hours = rng.uniform(74.0, 119.0)
                    else:
                        hours = rng.uniform(30.0, 71.2)

        seconds = int(round(hours * 3600))
        return max(60, min(seconds, target_s))

    # Breached resolution SLA: strictly greater than target_s
    if priority == "P1":
        hours = rng.uniform(4.1, 10.5 if is_burst else 8.5)
    elif priority == "P2":
        hours = rng.uniform(73.0, 125.0) if rng.random() < 0.25 else rng.uniform(8.3, 46.0)
    elif priority == "P3":
        r = rng.random()
        if r < 0.11:
            hours = rng.uniform(912.0, 1680.0)  # 38-70 days: feeds >30d aged backlog
        elif speed == "slow":
            hours = rng.uniform(110.0, 420.0)
        elif in_breach_wave:
            hours = rng.uniform(85.0, 240.0)
        else:
            hours = rng.uniform(73.0, 210.0)
    else:  # P4 breached (>120h)
        r = rng.random()
        if r < 0.12:
            hours = rng.uniform(912.0, 1750.0)  # 38-73 days: feeds >30d aged backlog
        elif speed == "slow":
            hours = rng.uniform(160.0, 520.0)
        elif in_breach_wave:
            hours = rng.uniform(135.0, 330.0)
        else:
            hours = rng.uniform(121.5, 310.0)

    seconds = int(round(hours * 3600))
    return max(target_s + 60, seconds)


def sample_first_response_seconds(
    rng: random.Random,
    priority: str,
    resolution_seconds: int,
    is_burst: bool,
    in_breach_wave: bool,
) -> int:
    """Draw first response time <= resolution_seconds; ~88-90% response SLA met normally."""
    resp_target_s, _ = SLA_TARGETS_SECONDS[priority]
    can_breach = resolution_seconds >= resp_target_s + 120
    if can_breach:
        if is_burst:
            p_resp_breach = 0.70
        elif in_breach_wave:
            p_resp_breach = 0.48
        else:
            p_resp_breach = 0.27
    else:
        p_resp_breach = 0.0

    if rng.random() < p_resp_breach:
        upper = min(resolution_seconds, resp_target_s * 5)
        return rng.randint(resp_target_s + 60, max(resp_target_s + 60, upper))

    cap = min(resp_target_s, resolution_seconds)
    low = min(30, cap)
    return rng.randint(low, max(low, int(cap * 0.92)))


def build_short_description(
    rng: random.Random,
    client: dict,
    category: str,
    is_burst: bool,
) -> tuple[str, bool]:
    """Create short realistic ticket text, mixing DE/EN for one client and seeding ~0.5% name leaks."""
    cat_info = CATEGORIES[category]
    if is_burst:
        base = {
            "Network": "Major LAN switch outage - floor connectivity down",
            "Email": "Exchange mail flow outage - inbound and outbound queues stalled",
            "VPN & remote": "Primary VPN gateway outage - remote users unable to connect",
        }.get(category, rng.choice(cat_info["en"]))
    elif client["mixed_german"] and rng.random() < 0.50:
        base = rng.choice(cat_info["de"])
    else:
        base = rng.choice(cat_info["en"])

    # Small realistic prefix/suffix variations and occasional typos/abbreviations
    r_var = rng.random()
    if r_var < 0.10:
        base = f"pls check: {base}"
    elif r_var < 0.18:
        base = f"{base} - blocks work"
    elif r_var < 0.25:
        base = f"[remote] {base}"
    elif r_var < 0.31:
        base = f"user rpts: {base}"

    if rng.random() < 0.16:
        for src, dst in TYPO_SUBSTITUTIONS:
            if src in base:
                base = base.replace(src, dst, 1)
                break

    # Deliberately seed a fictional staff name in ~0.5% of descriptions for leak-check testing
    if rng.random() < 0.005:
        staff_name = rng.choice(STAFF_NAMES_BY_CLIENT[client["name"]])
        leak_templates = [
            f"{base} - pls call back {staff_name}",
            f"{base} (handed over by {staff_name})",
            f"req logged with {staff_name}: {base}",
        ]
        return rng.choice(leak_templates), True

    return base, False


def format_dt(dt: datetime) -> str:
    return dt.strftime(DATETIME_FORMAT)


def parse_styles(raw_styles: str | Sequence[str]) -> tuple[str, ...]:
    """Validate and normalise --styles (comma list or sequence from VALID_STYLES)."""
    if isinstance(raw_styles, str):
        parts = [part.strip().lower() for part in raw_styles.split(",")]
    else:
        parts = [str(part).strip().lower() for part in raw_styles]

    if not parts or any(not part for part in parts):
        raise ValueError(f"--styles must be a non-empty comma list from {', '.join(VALID_STYLES)}")

    chosen: list[str] = []
    for part in parts:
        if part not in VALID_STYLES:
            raise ValueError(f"Unknown style {part!r}; choose from {', '.join(VALID_STYLES)}")
        if part not in chosen:
            chosen.append(part)
    return tuple(chosen)


def build_readme(
    seed: int,
    scale: float,
    months_list: list[str],
    total_rows: int,
    leak_count: int,
    styles: Sequence[str] = ("common",),
) -> str:
    """Build deterministic README text describing the synthetic dataset."""
    span = f"{months_list[0]} to {months_list[-1]}"
    lines = [
        "# DeskScribe Demo Dataset (Synthetic)",
        "",
        "**Made-up data only.** Every company name, staff name, ticket description and figure in this folder is",
        "fictional and generated by `tools/make_demo_data.py`.",
        "",
        "## Generation settings",
        f"- Seed: `{seed}`",
        f"- Scale: `{scale}`",
        f"- Months ({len(months_list)}): `{span}`",
        f"- Export cut-off: `{format_dt(EXPORT_TIME)}`",
        f"- Total rows in `tickets.csv`: `{total_rows}`",
        f"- Deliberately seeded staff-name leaks: `{leak_count}` (listed in `answer_key.json`)",
        "",
        "## Fictional clients",
        "- **Veltora Metallbau AG** (~250 tickets/month at scale 1): mixed German/English descriptions; bad month `2026-03` (Network outage on `2026-03-18` + SLA breach wave).",
        "- **Lindenquell Versand GmbH** (~600 tickets/month at scale 1): `first_contact_resolution` always blank; new category `Warehouse App` rolled out on `2026-05-01`; bad month `2026-06` (Email outage on `2026-06-16` + SLA breach wave).",
        "- **Brisenwerk Industrie AG** (~1,400 tickets/month at scale 1): enterprise volume; bad month `2026-09` (VPN outage on `2026-09-17` + SLA breach wave).",
        "",
        "## Built-in patterns",
        "- Weekday 08:00-17:00 peak with Monday busiest; quiet weekends and Swiss public holidays; monitoring alerts continue overnight.",
        "- Summer (July-August) ~15% lower volume; January post-holiday spike.",
        "- Skewed resolution times (~1/3 under 1 hour, ~1/3 at 72 hours or more), Pareto category effort skew, 40-50% reassignment rate with higher resolution time and SLA breach cost.",
        "- ~2% blanks in optional fields (`category`, `first_contact_resolution`, `reassignment_count`, `sla_response_met`), ~1% cancelled tickets, ~3-5% reopens, steady backlog with >30-day aged tail.",
        "",
    ]

    style_set = set(styles)
    if style_set == {"common"}:
        return "\n".join(lines)

    extra_lines = [
        "## Extra export styles",
        f"- Styles generated: `{', '.join(styles)}`",
    ]
    if "common" not in style_set:
        extra_lines.append("- `tickets.csv` was not written because `common` was omitted from `--styles`.")
    if "servicenow" in style_set:
        extra_lines.append(
            "- `tickets_servicenow.csv`: ServiceNow incident/request list export style (24 columns, "
            "`YYYY-MM-DD HH:MM:SS` dates, US `Canceled` state, `self-service` for portal, fictional "
            "`assigned_to` and `caller_id` names)."
        )
    if "jira" in style_set:
        extra_lines.append(
            "- `tickets_jira.csv`: Jira Service Management \"Export Excel CSV (all fields)\" style "
            "(19 columns, fictional `Assignee` and `Reporter` names). Dates use `dd/MMM/yy h:mm AM/PM` "
            "(English month names), so seconds are lost (realistic Jira export behaviour). Reassignment "
            "count and reopen count are omitted because Jira does not include them in this export."
        )
        extra_lines.append(
            "- `jira_key_map.csv`: maps each Jira `Issue key` back to `(client, ticket_id)` so "
            "`tickets_jira.csv` stays free of synthetic join columns."
        )
    if "topdesk" in style_set:
        extra_lines.append(
            "- `tickets_topdesk.csv`: TOPdesk export style (21 columns, semicolon separated, UTF-8 with BOM, "
            "`dd-mm-yyyy HH:MM` dates without seconds, no SLA flag columns; a reader compares `Completed date` "
            "against `Target date`)."
        )
        extra_lines.append(
            "- `topdesk_key_map.csv`: maps each TOPdesk `Incident number` back to `(client, ticket_id)`."
        )
    if "freshservice" in style_set:
        extra_lines.append(
            "- `tickets_freshservice.csv`: Freshservice export style (22 columns, comma separated, "
            "`YYYY-MM-DD HH:MM:SS` dates, `.example` requester emails; cancelled tickets use `Closed` with "
            "`cancelled` tag; reassignment and reopen counts omitted)."
        )
        extra_lines.append(
            "- `freshservice_key_map.csv`: maps each Freshservice `Ticket Id` back to `(client, ticket_id)`."
        )
    if "zendesk" in style_set:
        extra_lines.append(
            "- `tickets_zendesk.csv`: Zendesk export style (19 columns, comma separated, "
            "`YYYY-MM-DD HH:MM:SS +0100/+0200` Europe/Zurich dates, `.example` requester emails, whole-minute "
            "reply/resolution durations, no SLA columns; cancelled tickets use `closed` with `cancelled` tag)."
        )
        extra_lines.append(
            "- `zendesk_key_map.csv`: maps each Zendesk `Id` back to `(client, ticket_id)`."
        )
    if style_set & {"servicenow", "jira", "topdesk", "freshservice", "zendesk"}:
        if style_set & {"topdesk", "freshservice", "zendesk"}:
            extra_lines.append(
                "- `caller_names.txt`: 150 fictional client employee names (50 per client), separate from "
                "`staff_names.txt`, used for requester/caller columns."
            )
        else:
            extra_lines.append(
                "- `caller_names.txt`: 150 fictional client employee names (50 per client), separate from "
                "`staff_names.txt`, used for `caller_id` / `Reporter`."
            )
    extra_lines.append("")
    return "\n".join(lines + extra_lines)


def generate_demo_data(
    out_dir: str | Path,
    seed: int = 7,
    months: int = 13,
    scale: float = 1.0,
    styles: str | Sequence[str] = "common",
    hours: bool = False,
) -> dict:
    """Generate demo tickets (common and optional tool styles), answer_key.json, staff_names.txt, and README.md."""
    if months < 1:
        raise ValueError(f"--months must be at least 1 (got {months})")
    if scale <= 0:
        raise ValueError(f"--scale must be greater than 0 (got {scale})")
    parsed_styles = parse_styles(styles)
    style_set = set(parsed_styles)
    write_common = "common" in style_set
    need_rows = bool(style_set - {"common"})

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    months_list, start_date, end_date = month_range(months)
    years = {y for y in range(start_date.year, end_date.year + 1)}
    holidays: set[date] = set()
    for y in sorted(years):
        holidays.update(swiss_holidays(y))

    # Initialise live answer_key counters before generating any rows
    client_counts: dict[str, dict[str, dict]] = {
        c["name"]: {
            m: {
                "opened": 0,
                "cancelled": 0,
                "total_rows": 0,
                "by_priority": {p: 0 for p in PRIORITIES},
                "by_type": {t: 0 for t in TYPES},
            }
            for m in months_list
        }
        for c in CLIENTS
    }
    seeded_name_leaks: list[str] = []
    seq_by_client: dict[str, int] = {c["name"]: c["id_base"] for c in CLIENTS}
    total_rows = 0
    common_rows: list[dict[str, str]] = []

    bad_month_windows: dict[str, tuple[date, date, datetime]] = {}
    for c in CLIENTS:
        inc_d = c["incident_date"]
        wave_start = max(inc_d.replace(day=1), inc_d - timedelta(days=11))
        next_month_first = (inc_d.replace(day=28) + timedelta(days=4)).replace(day=1)
        month_end_day = next_month_first - timedelta(days=1)
        tail_start = month_end_day - timedelta(days=9)
        month_end_dt = datetime(month_end_day.year, month_end_day.month, month_end_day.day, 23, 59, 59)
        bad_month_windows[c["name"]] = (wave_start, tail_start, month_end_dt)

    tickets_csv_path = out_path / "tickets.csv"
    with ExitStack() as stack:
        writer = None
        if write_common:
            csv_file = stack.enter_context(open(tickets_csv_path, "w", newline="", encoding="utf-8"))
            writer = csv.DictWriter(csv_file, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()

        cur_day = start_date
        while cur_day <= end_date:
            is_holiday = cur_day in holidays
            day_weight = 0.09 if is_holiday else WEEKDAY_WEIGHTS[cur_day.weekday()]

            if cur_day.month in (7, 8):
                seasonal = 0.85
            elif cur_day.month == 1 and not is_holiday:
                seasonal = 1.18
            else:
                seasonal = 1.00

            day_events: list[tuple[datetime, int, bool]] = []
            for c_idx, client in enumerate(CLIENTS):
                base_daily = (client["monthly_tickets"] * scale) / 23.58
                n_normal = sample_poisson(rng, base_daily * day_weight * seasonal)
                for _ in range(n_normal):
                    opened_dt = pick_opened_time(rng, cur_day, is_holiday, is_burst=False)
                    day_events.append((opened_dt, c_idx, False))

                if cur_day == client["incident_date"]:
                    n_burst = max(8, int(round(client["burst_tickets"] * scale)))
                    for _ in range(n_burst):
                        opened_dt = pick_opened_time(rng, cur_day, is_holiday, is_burst=True)
                        day_events.append((opened_dt, c_idx, True))

            # Chronological order within each day
            day_events.sort(key=lambda item: (item[0], item[1]))

            for opened_dt, c_idx, is_burst in day_events:
                client = CLIENTS[c_idx]
                client_name = client["name"]
                wave_start, tail_start, month_end_dt = bad_month_windows[client_name]
                in_bad_month = f"{cur_day.year:04d}-{cur_day.month:02d}" == client["bad_month"]
                in_breach_wave = in_bad_month and cur_day >= wave_start
                in_month_end_tail = in_bad_month and cur_day >= tail_start

                channel, ticket_type = pick_channel_and_type(rng, client, opened_dt, is_holiday, is_burst)
                priority = pick_priority(rng, ticket_type, is_burst)
                category, subcategory = pick_category(rng, client, cur_day, channel, ticket_type, is_burst)

                seq_by_client[client_name] += 1
                ticket_id = f"{TYPE_PREFIX[ticket_type]}{seq_by_client[client_name]:07d}"

                short_desc, has_leak = build_short_description(rng, client, category, is_burst)
                if has_leak:
                    seeded_name_leaks.append(ticket_id)

                # ~2% blank category (blank category implies blank subcategory)
                out_category = category
                out_subcategory = subcategory
                if (not is_burst) and rng.random() < 0.02:
                    out_category = ""
                    out_subcategory = ""

                # ~1% cancelled tickets (outside the major incident burst)
                is_cancelled = (not is_burst) and (rng.random() < 0.01)

                true_reassignments, assignment_group = pick_routing_and_reassignment(
                    rng, category, channel, is_burst
                )

                if is_cancelled:
                    cancel_delay_s = rng.randint(900, 48 * 3600)
                    closed_dt = min(EXPORT_TIME, opened_dt + timedelta(seconds=cancel_delay_s))
                    row = {
                        "ticket_id": ticket_id,
                        "client": client_name,
                        "type": ticket_type,
                        "priority": priority,
                        "category": out_category,
                        "subcategory": out_subcategory,
                        "channel": channel,
                        "assignment_group": assignment_group,
                        "opened_at": format_dt(opened_dt),
                        "first_response_at": "",
                        "resolved_at": "",
                        "closed_at": format_dt(closed_dt),
                        "status": "cancelled",
                        "reassignment_count": "" if rng.random() < 0.02 else "0",
                        "reopen_count": "0",
                        "first_contact_resolution": "",
                        "sla_response_met": "",
                        "sla_resolution_met": "",
                        "short_description": short_desc,
                    }
                else:
                    # ~3-5% reopen rate
                    if rng.random() < 0.04:
                        reopen_count = 2 if rng.random() < 0.15 else 1
                    else:
                        reopen_count = 0

                    res_seconds = sample_resolution_seconds(
                        rng=rng,
                        priority=priority,
                        ticket_type=ticket_type,
                        category=category,
                        is_reassigned=(true_reassignments > 0),
                        reopen_count=reopen_count,
                        is_burst=is_burst,
                        in_breach_wave=in_breach_wave,
                    )
                    if in_month_end_tail and priority != "P1" and rng.random() < 0.60:
                        # Incident tail: keep 60% of non-P1 tickets in the last 10 days open past month end,
                        # resolving 1-3 weeks into the next month (past priority SLA target).
                        _, res_target_s = SLA_TARGETS_SECONDS[priority]
                        min_tail_dt = max(
                            month_end_dt + timedelta(days=5, hours=rng.randint(6, 18)),
                            opened_dt + timedelta(seconds=res_target_s + 3600),
                        )
                        max_tail_dt = month_end_dt + timedelta(days=20, hours=18)
                        if min_tail_dt < max_tail_dt:
                            span_s = int((max_tail_dt - min_tail_dt).total_seconds())
                            tail_resolved_dt = min_tail_dt + timedelta(seconds=rng.randint(0, span_s))
                            res_seconds = max(res_seconds, int((tail_resolved_dt - opened_dt).total_seconds()))
                    resp_seconds = sample_first_response_seconds(
                        rng=rng,
                        priority=priority,
                        resolution_seconds=res_seconds,
                        is_burst=is_burst,
                        in_breach_wave=in_breach_wave,
                    )

                    first_resp_dt = opened_dt + timedelta(seconds=resp_seconds)
                    resolved_dt = opened_dt + timedelta(seconds=res_seconds)
                    resp_target_s, res_target_s = SLA_TARGETS_SECONDS[priority]

                    if resolved_dt <= EXPORT_TIME:
                        close_delay_s = rng.randint(72 * 3600, 120 * 3600)
                        closed_dt = resolved_dt + timedelta(seconds=close_delay_s)
                        if closed_dt <= EXPORT_TIME:
                            status = "closed"
                            closed_at_str = format_dt(closed_dt)
                        else:
                            status = "resolved"
                            closed_at_str = ""
                        resolved_at_str = format_dt(resolved_dt)
                        first_resp_str = format_dt(first_resp_dt)

                        sla_res_str = "true" if (resolved_dt - opened_dt).total_seconds() <= res_target_s else "false"
                        if rng.random() < 0.02:
                            sla_resp_str = ""
                        else:
                            sla_resp_str = (
                                "true" if (first_resp_dt - opened_dt).total_seconds() <= resp_target_s else "false"
                            )

                        # FCR true only when resolved by Service Desk without reassignment
                        blank_reassign = rng.random() < 0.02
                        reassignment_str = "" if blank_reassign else str(true_reassignments)

                        if not client["records_fcr"] or rng.random() < 0.02:
                            fcr_str = ""
                        elif (
                            assignment_group == "Service Desk"
                            and true_reassignments == 0
                            and not blank_reassign
                            and reopen_count == 0
                            and rng.random() < 0.84
                        ):
                            fcr_str = "true"
                        else:
                            fcr_str = "false"
                    else:
                        # Still open at EXPORT_TIME: resolved_at, closed_at, sla_resolution_met and FCR are blank
                        resolved_at_str = ""
                        closed_at_str = ""
                        sla_res_str = ""
                        fcr_str = ""
                        reassignment_str = "" if rng.random() < 0.02 else str(true_reassignments)
                        reopen_count = 0

                        if first_resp_dt > EXPORT_TIME:
                            status = "open"
                            first_resp_str = ""
                            if (EXPORT_TIME - opened_dt).total_seconds() > resp_target_s:
                                sla_resp_str = "" if rng.random() < 0.02 else "false"
                            else:
                                sla_resp_str = ""
                        else:
                            first_resp_str = format_dt(first_resp_dt)
                            age_hours = (EXPORT_TIME - opened_dt).total_seconds() / 3600.0
                            status = "on_hold" if (age_hours > 120 and rng.random() < 0.45) else "in_progress"
                            if rng.random() < 0.02:
                                sla_resp_str = ""
                            else:
                                sla_resp_str = (
                                    "true"
                                    if (first_resp_dt - opened_dt).total_seconds() <= resp_target_s
                                    else "false"
                                )

                    row = {
                        "ticket_id": ticket_id,
                        "client": client_name,
                        "type": ticket_type,
                        "priority": priority,
                        "category": out_category,
                        "subcategory": out_subcategory,
                        "channel": channel,
                        "assignment_group": assignment_group,
                        "opened_at": format_dt(opened_dt),
                        "first_response_at": first_resp_str,
                        "resolved_at": resolved_at_str,
                        "closed_at": closed_at_str,
                        "status": status,
                        "reassignment_count": reassignment_str,
                        "reopen_count": str(reopen_count),
                        "first_contact_resolution": fcr_str,
                        "sla_response_met": sla_resp_str,
                        "sla_resolution_met": sla_res_str,
                        "short_description": short_desc,
                    }

                if writer is not None:
                    writer.writerow(row)
                if need_rows:
                    common_rows.append(row)
                total_rows += 1

                # Update answer_key live while generating (cancelled excluded from opened/priority/type)
                month_key = f"{opened_dt.year:04d}-{opened_dt.month:02d}"
                bucket = client_counts[client_name][month_key]
                bucket["total_rows"] += 1
                if is_cancelled:
                    bucket["cancelled"] += 1
                else:
                    bucket["opened"] += 1
                    bucket["by_priority"][priority] += 1
                    bucket["by_type"][ticket_type] += 1

            cur_day += timedelta(days=1)

    answer_key = {
        "seed": seed,
        "scale": scale,
        "months": months_list,
        "export_time": format_dt(EXPORT_TIME),
        "note": (
            "Counted while generating. Following docs/figure-definitions.md, 'opened', 'by_priority' and 'by_type' "
            "exclude cancelled tickets; 'cancelled' counts cancelled tickets opened in that month; "
            "'total_rows' equals opened + cancelled."
        ),
        "client_profiles": {
            c["name"]: {
                "monthly_target": c["monthly_tickets"],
                "bad_month": c["bad_month"],
                "major_incident_date": c["incident_date"].isoformat(),
                "major_incident_category": c["incident_category"],
                "new_category": c["new_category"],
                "new_category_start": c["new_category_start"].isoformat() if c["new_category_start"] else None,
                "records_first_contact_resolution": c["records_fcr"],
            }
            for c in CLIENTS
        },
        "clients": client_counts,
        "seeded_name_leaks": seeded_name_leaks,
    }

    answer_key_path = out_path / "answer_key.json"
    with open(answer_key_path, "w", encoding="utf-8", newline="\n") as jf:
        json.dump(answer_key, jf, indent=2)
        jf.write("\n")

    all_staff_names: list[str] = []
    for c in CLIENTS:
        all_staff_names.extend(STAFF_NAMES_BY_CLIENT[c["name"]])
    staff_names_path = out_path / "staff_names.txt"
    with open(staff_names_path, "w", encoding="utf-8", newline="\n") as sf:
        sf.write("\n".join(all_staff_names) + "\n")

    readme_path = out_path / "README.md"
    with open(readme_path, "w", encoding="utf-8", newline="\n") as rf:
        rf.write(build_readme(seed, scale, months_list, total_rows, len(seeded_name_leaks), styles=parsed_styles))

    # Build optional tool-specific exports after common rows are complete, with their own RNG.
    if "servicenow" in style_set:
        export_styles.write_servicenow_export(
            rows=common_rows,
            out_dir=out_path,
            seed=seed,
            staff_names_by_client=STAFF_NAMES_BY_CLIENT,
        )
    if "jira" in style_set:
        export_styles.write_jira_export(
            rows=common_rows,
            out_dir=out_path,
            seed=seed,
            staff_names_by_client=STAFF_NAMES_BY_CLIENT,
        )
    if "topdesk" in style_set:
        export_styles.write_topdesk_export(
            rows=common_rows,
            out_dir=out_path,
            seed=seed,
            staff_names_by_client=STAFF_NAMES_BY_CLIENT,
            sla_targets_seconds=SLA_TARGETS_SECONDS,
        )
    if "freshservice" in style_set:
        export_styles.write_freshservice_export(
            rows=common_rows,
            out_dir=out_path,
            seed=seed,
            staff_names_by_client=STAFF_NAMES_BY_CLIENT,
            sla_targets_seconds=SLA_TARGETS_SECONDS,
        )
    if "zendesk" in style_set:
        export_styles.write_zendesk_export(
            rows=common_rows,
            out_dir=out_path,
            seed=seed,
            staff_names_by_client=STAFF_NAMES_BY_CLIENT,
        )

    # Optional shift plans, timesheets, and hours_answer_key.json (uses its own RNG, never touches ticket outputs).
    if hours:
        try:
            from tools import make_demo_hours
        except ImportError:
            import make_demo_hours  # type: ignore[no-redef]
        make_demo_hours.generate_demo_hours(
            out_dir=out_path,
            seed=seed,
            months_list=months_list,
        )

    return answer_key


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate deterministic synthetic ITSM demo data.")
    parser.add_argument("--out", type=Path, default=Path("data/demo"), help="Output directory (default: data/demo)")
    parser.add_argument("--seed", type=int, default=7, help="Random seed (default: 7)")
    parser.add_argument("--months", type=int, default=13, help="Months ending Nov 2026 (default: 13)")
    parser.add_argument("--scale", type=float, default=1.0, help="Ticket volume scale factor (default: 1.0)")
    parser.add_argument(
        "--styles",
        default="common",
        help="Comma-separated export styles from common,servicenow,jira,topdesk,freshservice,zendesk (default: common)",
    )
    parser.add_argument(
        "--hours",
        action="store_true",
        help="Also generate synthetic shift plans, timesheets.csv, and hours_answer_key.json",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    generate_demo_data(
        out_dir=args.out,
        seed=args.seed,
        months=args.months,
        scale=args.scale,
        styles=args.styles,
        hours=args.hours,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
