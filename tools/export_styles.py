"""Tool-specific ITSM export writers (ServiceNow, Jira, TOPdesk, Freshservice, Zendesk).

Builds tool-specific CSV exports from already-generated common-format rows using only the Python
standard library. Every value mapping is explicit and strict so unexpected inputs stop immediately.
"""
from __future__ import annotations

from collections.abc import Sequence
import csv
from datetime import date, datetime, timedelta
from pathlib import Path
import random

DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
TOPDESK_DATETIME_FORMAT = "%d-%m-%Y %H:%M"

# Default calendar-time SLA targets in seconds: (response_target_s, resolution_target_s).
# Mirrors SLA_TARGETS_SECONDS in tools/make_demo_data.py for direct callers.
DEFAULT_SLA_TARGETS_SECONDS: dict[str, tuple[int, int]] = {
    "P1": (15 * 60, 4 * 3600),
    "P2": (30 * 60, 8 * 3600),
    "P3": (4 * 3600, 72 * 3600),
    "P4": (8 * 3600, 120 * 3600),
}

# Company legal suffixes stripped when deriving fictional .example email domains.
_LEGAL_SUFFIXES = {"ag", "gmbh", "sa", "sarl", "ltd", "inc", "llc", "bv", "nv"}

# Fixed English month abbreviations so Jira timestamps never depend on OS locale.
ENGLISH_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)

# Exact ServiceNow incident/request list export columns.
SERVICENOW_COLUMNS = [
    "number",
    "opened_at",
    "sys_created_on",
    "priority",
    "urgency",
    "impact",
    "state",
    "category",
    "subcategory",
    "contact_type",
    "assignment_group",
    "assigned_to",
    "caller_id",
    "short_description",
    "company",
    "resolved_at",
    "closed_at",
    "reassignment_count",
    "reopen_count",
    "made_sla",
    "u_response_sla_met",
    "u_first_contact_resolution",
    "first_response_at",
    "sys_class_name",
]

# Exact Jira Service Management "Export Excel CSV (all fields)" columns.
# Reassignment count and reopen count are intentionally omitted (not present in this Jira export).
JIRA_COLUMNS = [
    "Summary",
    "Issue key",
    "Issue id",
    "Issue Type",
    "Status",
    "Priority",
    "Assignee",
    "Reporter",
    "Created",
    "Updated",
    "Resolved",
    "Resolution",
    "Component/s",
    "Custom field (Request Type)",
    "Custom field (Organizations)",
    "Custom field (Time to first response)",
    "Custom field (Time to resolution)",
    "Custom field (Satisfaction rating)",
    "Labels",
]

# Separate mapping file so tickets_jira.csv stays free of synthetic join columns.
JIRA_KEY_MAP_COLUMNS = ["Issue key", "client", "ticket_id"]

# --- ServiceNow mappings ---

# Common ticket type -> ServiceNow sys_class_name
SERVICENOW_CLASS_BY_TYPE: dict[str, str] = {
    "incident": "incident",
    "request": "sc_request",
    "change": "change_request",
    "problem": "problem",
}

# Common priority (P1-P4) -> ServiceNow priority label
SERVICENOW_PRIORITY_BY_COMMON: dict[str, str] = {
    "P1": "1 - Critical",
    "P2": "2 - High",
    "P3": "3 - Moderate",
    "P4": "4 - Low",
}

# Common priority -> valid (impact, urgency) pairs following the ServiceNow priority matrix:
# impact + urgency == 2 -> P1, == 3 -> P2, == 4 -> P3, in {5, 6} -> P4.
SERVICENOW_IMPACT_URGENCY_BY_PRIORITY: dict[str, list[tuple[str, str]]] = {
    "P1": [("1 - High", "1 - High")],
    "P2": [("1 - High", "2 - Medium"), ("2 - Medium", "1 - High")],
    "P3": [("2 - Medium", "2 - Medium"), ("1 - High", "3 - Low"), ("3 - Low", "1 - High")],
    "P4": [("3 - Low", "3 - Low"), ("2 - Medium", "3 - Low"), ("3 - Low", "2 - Medium")],
}

# Common status -> ServiceNow state (US spelling "Canceled" as in ServiceNow)
SERVICENOW_STATE_BY_STATUS: dict[str, str] = {
    "open": "New",
    "in_progress": "In Progress",
    "on_hold": "On Hold",
    "resolved": "Resolved",
    "closed": "Closed",
    "cancelled": "Canceled",
}

# Common channel -> ServiceNow contact_type ("portal" becomes "self-service")
SERVICENOW_CONTACT_BY_CHANNEL: dict[str, str] = {
    "phone": "phone",
    "email": "email",
    "portal": "self-service",
    "chat": "chat",
    "walk-in": "walk-in",
    "monitoring": "monitoring",
    "other": "other",
}

# --- Jira Service Management mappings ---

# Common ticket type -> Jira Issue Type
JIRA_ISSUE_TYPE_BY_TYPE: dict[str, str] = {
    "incident": "Incident",
    "request": "Service Request",
    "change": "Change",
    "problem": "Problem",
}

# Common status -> Jira Status
JIRA_STATUS_BY_STATUS: dict[str, str] = {
    "open": "Open",
    "in_progress": "In Progress",
    "on_hold": "Pending",
    "resolved": "Resolved",
    "closed": "Closed",
    "cancelled": "Canceled",
}

# Common priority (P1-P4) -> Jira Priority
JIRA_PRIORITY_BY_COMMON: dict[str, str] = {
    "P1": "Highest",
    "P2": "High",
    "P3": "Medium",
    "P4": "Low",
}

# Common status -> Jira Resolution ("Done" when resolved/closed, "Won't Do" when cancelled, else blank)
JIRA_RESOLUTION_BY_STATUS: dict[str, str] = {
    "open": "",
    "in_progress": "",
    "on_hold": "",
    "resolved": "Done",
    "closed": "Done",
    "cancelled": "Won't Do",
}

# Common boolean SLA flag -> Jira SLA status text (blanks stay blank)
JIRA_SLA_BY_BOOL: dict[str, str] = {
    "true": "Met",
    "false": "Breached",
    "": "",
}

VALID_BOOL_CELLS = {"true", "false", ""}

# 50 clearly fictional client employee names per client (150 unique names total),
# completely separate from STAFF_NAMES_BY_CLIENT in tools/make_demo_data.py.
CALLER_NAMES_BY_CLIENT: dict[str, list[str]] = {
    "Veltora Metallbau AG": [
        "Aurelia Haldenbach",
        "Balthasar Riedenmatt",
        "Celine Forstweger",
        "Dario Kuppelwald",
        "Elinor Schattenthal",
        "Florian Lindbuehl",
        "Gisela Erlenmoos",
        "Henrik Steinhag",
        "Irina Glanzenberg",
        "Jannik Buchenried",
        "Katrin Vogelsang",
        "Leander Kronenfeld",
        "Melina Birnenhald",
        "Noel Klingenberg",
        "Olivia Ahornweg",
        "Patrik Tannenried",
        "Romy Wiesenbuehl",
        "Sandro Felsenbach",
        "Tabea Morgenthal",
        "Ueli Brunnenthal",
        "Valerie Sommerhald",
        "Wernher Kastanienhof",
        "Xenia Blumenried",
        "Yannick Schilfwald",
        "Zora Quellenberg",
        "Adrien Valclaire",
        "Brice Montserran",
        "Camille Presvaux",
        "Delphine Courverger",
        "Etienne Hauterive",
        "Fleur Belvalet",
        "Gaetan Rocheclair",
        "Heloise Fontverne",
        "Ismael Grandcombe",
        "Justine Clairbois",
        "Lilianne Vernemont",
        "Maxime Beaucombe",
        "Noemie Chavanne",
        "Olivier Montbriel",
        "Perrine Valroche",
        "Alberto Piancastel",
        "Bianca Valdoro",
        "Claudio Rivabella",
        "Diletta Monteprato",
        "Edoardo Serrasole",
        "Francesca Bellariva",
        "Giacomo Pontefiore",
        "Ilaria Casalchiaro",
        "Duncan Ashbourne",
        "Eleanor Brackenridge",
    ],
    "Lindenquell Versand GmbH": [
        "Alina Bergwiesen",
        "Bastian Kirchhald",
        "Corinna Moosbuehl",
        "Dominik Haselried",
        "Ester Grubenfeld",
        "Fabio Eschenbach",
        "Greta Fichtenberg",
        "Hannes Weidengrund",
        "Ines Laubenthal",
        "Joel Rebenhang",
        "Klara Dornenmatt",
        "Lukas Kleefeld",
        "Mirjam Birkenhag",
        "Nils Holunderweg",
        "Orla Distelried",
        "Pascal Schwanenthal",
        "Rhea Falkenmoos",
        "Samuel Hirschbuehl",
        "Tanja Biberbach",
        "Ulrich Mattenfeld",
        "Vera Riedergarten",
        "Walter Stegwald",
        "Yara Nebelhorn",
        "Zeno Gletscherbach",
        "Amelie Boisclair",
        "Bruno Champclair",
        "Chloe Delamotte",
        "Damien Fleuryval",
        "Estelle Giraumont",
        "Fabrice Lagrave",
        "Giselle Marivaux",
        "Hugo Noyerval",
        "Iseult Orvalet",
        "Julien Pradelon",
        "Kenza Rivecombe",
        "Lucian Savernay",
        "Manon Terravaux",
        "Nathaniel Valbrune",
        "Oceane Vervaux",
        "Pierrick Villermont",
        "Agnese Castelfiore",
        "Bernardo Collinaia",
        "Carlotta Fontechiara",
        "Daniele Luceriva",
        "Emanuela Montebello",
        "Fabrizio Pratoverde",
        "Giorgia Roccaflora",
        "Iacopo Solimonte",
        "Arthur Willowmere",
        "Bridget Aldervale",
    ],
    "Brisenwerk Industrie AG": [
        "Anja Talwiesen",
        "Benno Kieselbach",
        "Carla Felsenried",
        "Dieter Hochmatten",
        "Elke Sonnenbuehl",
        "Franziskus Eibenwald",
        "Gundula Rothenbach",
        "Helmut Sandgruben",
        "Irmgard Lindenhag",
        "Jakob Wolkenberg",
        "Kerstin Seefelden",
        "Leonhard Grauhald",
        "Monika Weiermatt",
        "Norbert Eichhornweg",
        "Othmar Silberbach",
        "Petra Buchsbaum",
        "Rainer Schilfmoos",
        "Sabine Kalkstein",
        "Tobias Kiefernhald",
        "Ute Moosgraben",
        "Viktor Alpendorn",
        "Wilma Buchenhang",
        "Yvette Goldwiesen",
        "Zita Sternenfeld",
        "Alexis Briseval",
        "Bertrand Chardonnet",
        "Colette Darvaux",
        "Didier Espinasse",
        "Emilie Faverolles",
        "Florent Garnierval",
        "Genevieve Hameauclair",
        "Herve Jonquille",
        "Isabelle Lormont",
        "Jerome Malcombe",
        "Laetitia Niverval",
        "Mathieu Ormontel",
        "Nadia Prieurval",
        "Odile Quenot",
        "Renaud Roseray",
        "Sandrine Tourcombe",
        "Alessandro Albariva",
        "Benedetta Borgomonte",
        "Cristian Campochiaro",
        "Donatella Fiorevalli",
        "Ettore Granpiana",
        "Fiorella Lidochiaro",
        "Gabriele Montalbo",
        "Livia Pietraverde",
        "Colin Fernhollow",
        "Daphne Brookhaven",
    ],
}


def format_jira_datetime(value: str) -> str:
    """Format 'YYYY-MM-DD HH:MM:SS' as Jira 'dd/MMM/yy h:mm AM/PM' (English months, drops seconds)."""
    if not value:
        return ""
    dt = datetime.strptime(value, DATETIME_FORMAT)
    month_name = ENGLISH_MONTHS[dt.month - 1]
    hour_12 = dt.hour % 12 or 12
    am_pm = "AM" if dt.hour < 12 else "PM"
    return f"{dt.day:02d}/{month_name}/{dt.year % 100:02d} {hour_12}:{dt.minute:02d} {am_pm}"


def write_caller_names(
    out_dir: str | Path,
    caller_names_by_client: dict[str, list[str]] | None = None,
) -> Path:
    """Write all fictional client employee names (50 per client) to caller_names.txt."""
    callers = caller_names_by_client if caller_names_by_client is not None else CALLER_NAMES_BY_CLIENT
    all_caller_names: list[str] = []
    for names in callers.values():
        all_caller_names.extend(names)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    caller_path = out_path / "caller_names.txt"
    with open(caller_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(all_caller_names) + "\n")
    return caller_path


def _lookup_required(mapping: dict[str, str], value: str, field_name: str) -> str:
    if value not in mapping:
        raise ValueError(f"Unexpected {field_name} value {value!r}; expected one of {sorted(mapping)}")
    return mapping[value]


def _check_bool_cell(value: str, field_name: str) -> str:
    if value not in VALID_BOOL_CELLS:
        raise ValueError(f"Unexpected {field_name} value {value!r}; expected 'true', 'false', or ''")
    return value


def _assign_people(
    rows: Sequence[dict[str, str]],
    staff_names_by_client: dict[str, list[str]],
    caller_names_by_client: dict[str, list[str]],
    rng: random.Random,
) -> list[tuple[str, str]]:
    """Pick (assignee, caller) for each row using the export RNG; open/new tickets stay unassigned."""
    assigned: list[tuple[str, str]] = []
    for row in rows:
        client = row["client"]
        if client not in staff_names_by_client or not staff_names_by_client[client]:
            raise ValueError(f"No staff names available for client {client!r}")
        if client not in caller_names_by_client or not caller_names_by_client[client]:
            raise ValueError(f"No caller names available for client {client!r}")
        caller = rng.choice(caller_names_by_client[client])
        # Unassigned when open / New; assigned to one of that client's staff members otherwise.
        if row["status"] == "open":
            assignee = ""
        else:
            assignee = rng.choice(staff_names_by_client[client])
        assigned.append((assignee, caller))
    return assigned


def _project_keys_for_clients(rows: Sequence[dict[str, str]]) -> dict[str, str]:
    """Build a unique upper-case Jira project key per client (first 3 ASCII letters where unique)."""
    keys: dict[str, str] = {}
    used: set[str] = set()
    for row in rows:
        client = row["client"]
        if client in keys:
            continue
        letters = "".join(ch for ch in client if ch.isascii() and ch.isalpha()).upper()
        base = letters[:3] if len(letters) >= 3 else (letters or "SD")
        candidate = base
        suffix = 1
        while candidate in used:
            candidate = f"{base[:2]}{suffix}"
            suffix += 1
        keys[client] = candidate
        used.add(candidate)
    return keys


def _jira_updated_source(row: dict[str, str]) -> str:
    """Return the latest non-blank common timestamp for Jira's Updated field."""
    for col in ("closed_at", "resolved_at", "first_response_at", "opened_at"):
        val = row.get(col, "")
        if val:
            return val
    raise ValueError(f"Row {row.get('ticket_id')!r} has no timestamp for Jira Updated field")


def _sample_satisfaction_rating(status: str, sla_resolution_met: str, rng: random.Random) -> str:
    """Sample an optional 1-5 Jira CSAT rating on ~20% of resolved/closed tickets; blank otherwise."""
    if status not in {"resolved", "closed"}:
        return ""
    if rng.random() >= 0.20:
        return ""
    if sla_resolution_met == "false":
        return rng.choices(["1", "2", "3", "4", "5"], weights=[12, 24, 34, 20, 10], k=1)[0]
    return rng.choices(["1", "2", "3", "4", "5"], weights=[2, 4, 12, 34, 48], k=1)[0]


def write_servicenow_export(
    rows: Sequence[dict[str, str]],
    out_dir: str | Path,
    seed: int,
    staff_names_by_client: dict[str, list[str]],
    caller_names_by_client: dict[str, list[str]] | None = None,
) -> Path:
    """Write ServiceNow-style tickets_servicenow.csv and caller_names.txt from common-format rows."""
    callers = caller_names_by_client if caller_names_by_client is not None else CALLER_NAMES_BY_CLIENT
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_caller_names(out_path, callers)

    # Separate RNG from the main generator so the common output sequence is never affected.
    rng = random.Random(seed + 1001)
    people = _assign_people(rows, staff_names_by_client, callers, rng)

    sn_path = out_path / "tickets_servicenow.csv"
    with open(sn_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SERVICENOW_COLUMNS, lineterminator="\n")
        writer.writeheader()

        for row, (assignee, caller) in zip(rows, people):
            priority_code = row["priority"]
            sn_priority = _lookup_required(SERVICENOW_PRIORITY_BY_COMMON, priority_code, "priority")
            impact, urgency = rng.choice(SERVICENOW_IMPACT_URGENCY_BY_PRIORITY[priority_code])
            sn_state = _lookup_required(SERVICENOW_STATE_BY_STATUS, row["status"], "status")
            sn_class = _lookup_required(SERVICENOW_CLASS_BY_TYPE, row["type"], "type")

            channel = row.get("channel", "")
            sn_contact = (
                _lookup_required(SERVICENOW_CONTACT_BY_CHANNEL, channel, "channel") if channel else ""
            )

            made_sla = _check_bool_cell(row.get("sla_resolution_met", ""), "sla_resolution_met")
            resp_sla = _check_bool_cell(row.get("sla_response_met", ""), "sla_response_met")
            fcr_flag = _check_bool_cell(row.get("first_contact_resolution", ""), "first_contact_resolution")

            writer.writerow({
                "number": row["ticket_id"],
                "opened_at": row["opened_at"],
                "sys_created_on": row["opened_at"],
                "priority": sn_priority,
                "urgency": urgency,
                "impact": impact,
                "state": sn_state,
                "category": row.get("category", ""),
                "subcategory": row.get("subcategory", ""),
                "contact_type": sn_contact,
                "assignment_group": row.get("assignment_group", ""),
                "assigned_to": assignee,
                "caller_id": caller,
                "short_description": row.get("short_description", ""),
                "company": row["client"],
                "resolved_at": row.get("resolved_at", ""),
                "closed_at": row.get("closed_at", ""),
                "reassignment_count": row.get("reassignment_count", ""),
                "reopen_count": row.get("reopen_count", ""),
                "made_sla": made_sla,
                "u_response_sla_met": resp_sla,
                "u_first_contact_resolution": fcr_flag,
                "first_response_at": row.get("first_response_at", ""),
                "sys_class_name": sn_class,
            })

    return sn_path


def write_jira_export(
    rows: Sequence[dict[str, str]],
    out_dir: str | Path,
    seed: int,
    staff_names_by_client: dict[str, list[str]],
    caller_names_by_client: dict[str, list[str]] | None = None,
) -> tuple[Path, Path]:
    """Write Jira Service Management tickets_jira.csv, jira_key_map.csv, and caller_names.txt."""
    callers = caller_names_by_client if caller_names_by_client is not None else CALLER_NAMES_BY_CLIENT
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_caller_names(out_path, callers)

    # Same RNG seed and person-assignment order as ServiceNow so each ticket keeps the same people.
    rng = random.Random(seed + 1001)
    people = _assign_people(rows, staff_names_by_client, callers, rng)
    project_keys = _project_keys_for_clients(rows)
    seq_by_client: dict[str, int] = {client: 10000 for client in project_keys}

    jira_path = out_path / "tickets_jira.csv"
    map_path = out_path / "jira_key_map.csv"

    with (
        open(jira_path, "w", newline="", encoding="utf-8") as jira_fh,
        open(map_path, "w", newline="", encoding="utf-8") as map_fh,
    ):
        jira_writer = csv.DictWriter(jira_fh, fieldnames=JIRA_COLUMNS, lineterminator="\n")
        jira_writer.writeheader()

        map_writer = csv.DictWriter(map_fh, fieldnames=JIRA_KEY_MAP_COLUMNS, lineterminator="\n")
        map_writer.writeheader()

        issue_id_seq = 100000
        for row, (assignee, reporter) in zip(rows, people):
            client = row["client"]
            seq_by_client[client] += 1
            issue_key = f"{project_keys[client]}-{seq_by_client[client]}"
            issue_id_seq += 1

            status = row["status"]
            jira_issue_type = _lookup_required(JIRA_ISSUE_TYPE_BY_TYPE, row["type"], "type")
            jira_status = _lookup_required(JIRA_STATUS_BY_STATUS, status, "status")
            jira_priority = _lookup_required(JIRA_PRIORITY_BY_COMMON, row["priority"], "priority")
            jira_resolution = _lookup_required(JIRA_RESOLUTION_BY_STATUS, status, "status")

            resp_sla_raw = _check_bool_cell(row.get("sla_response_met", ""), "sla_response_met")
            res_sla_raw = _check_bool_cell(row.get("sla_resolution_met", ""), "sla_resolution_met")
            fcr_raw = _check_bool_cell(row.get("first_contact_resolution", ""), "first_contact_resolution")

            # Labels carries "fcr" when first-contact resolution is true, blank otherwise.
            labels = "fcr" if fcr_raw == "true" else ""
            csat = _sample_satisfaction_rating(status, res_sla_raw, rng)

            jira_writer.writerow({
                "Summary": row.get("short_description", ""),
                "Issue key": issue_key,
                "Issue id": str(issue_id_seq),
                "Issue Type": jira_issue_type,
                "Status": jira_status,
                "Priority": jira_priority,
                "Assignee": assignee,
                "Reporter": reporter,
                "Created": format_jira_datetime(row["opened_at"]),
                "Updated": format_jira_datetime(_jira_updated_source(row)),
                "Resolved": format_jira_datetime(row.get("resolved_at", "")),
                "Resolution": jira_resolution,
                "Component/s": row.get("category", ""),
                "Custom field (Request Type)": row.get("subcategory", ""),
                "Custom field (Organizations)": client,
                "Custom field (Time to first response)": JIRA_SLA_BY_BOOL[resp_sla_raw],
                "Custom field (Time to resolution)": JIRA_SLA_BY_BOOL[res_sla_raw],
                "Custom field (Satisfaction rating)": csat,
                "Labels": labels,
            })

            map_writer.writerow({
                "Issue key": issue_key,
                "client": client,
                "ticket_id": row["ticket_id"],
            })

    return jira_path, map_path


# --- TOPdesk columns and mappings ---

# Exact TOPdesk export columns (semicolon separated, UTF-8 with BOM, dd-mm-yyyy HH:MM dates).
# No SLA flag columns: a reader derives resolution SLA from Completed date <= Target date.
TOPDESK_COLUMNS = [
    "Incident number",
    "Call type",
    "Branch",
    "Caller",
    "Operator group",
    "Operator",
    "Category",
    "Subcategory",
    "Priority",
    "Impact",
    "Urgency",
    "Status",
    "Entry type",
    "Brief description",
    "Call date",
    "Target date",
    "Response date",
    "Completed date",
    "Closed date",
    "Number of reassignments",
    "Reopened",
]

# Separate mapping file linking TOPdesk Incident number back to (client, ticket_id).
TOPDESK_KEY_MAP_COLUMNS = ["Incident number", "client", "ticket_id"]

# Common ticket type -> TOPdesk Call type
TOPDESK_CALL_TYPE_BY_TYPE: dict[str, str] = {
    "incident": "Incident",
    "request": "Request",
    "change": "Change",
    "problem": "Problem",
}

# Common priority (P1-P4) -> TOPdesk Priority label
TOPDESK_PRIORITY_BY_COMMON: dict[str, str] = {
    "P1": "P1 - Critical",
    "P2": "P2 - High",
    "P3": "P3 - Normal",
    "P4": "P4 - Low",
}

# Common priority -> consistent (Impact, Urgency) text pairs following the 3x3 ITIL matrix:
# High=1, Medium=2, Low=3; sum 2 -> P1, sum 3 -> P2, sum 4 -> P3, sum 5-6 -> P4.
TOPDESK_IMPACT_URGENCY_BY_PRIORITY: dict[str, list[tuple[str, str]]] = {
    "P1": [("High", "High")],
    "P2": [("High", "Medium"), ("Medium", "High")],
    "P3": [("Medium", "Medium"), ("High", "Low"), ("Low", "High")],
    "P4": [("Low", "Low"), ("Medium", "Low"), ("Low", "Medium")],
}

# Common status -> TOPdesk Status
TOPDESK_STATUS_BY_STATUS: dict[str, str] = {
    "open": "Registered",
    "in_progress": "In progress",
    "on_hold": "Waiting for user",
    "resolved": "Completed",
    "closed": "Closed",
    "cancelled": "Cancelled",
}

# Common channel -> TOPdesk Entry type
TOPDESK_ENTRY_BY_CHANNEL: dict[str, str] = {
    "phone": "Telephone",
    "email": "Email",
    "portal": "Self-Service Portal",
    "chat": "Chat",
    "walk-in": "Walk-in",
    "monitoring": "Monitoring",
    "other": "Other",
}

# --- Freshservice columns and mappings ---

# Exact Freshservice CSV export columns (comma separated, yyyy-mm-dd HH:MM:SS dates).
# Reassignment count and reopen count are intentionally omitted (not present in this export).
FRESHSERVICE_COLUMNS = [
    "Ticket Id",
    "Subject",
    "Type",
    "Status",
    "Priority",
    "Source",
    "Department",
    "Requester Name",
    "Requester Email",
    "Agent",
    "Group",
    "Category",
    "Sub-Category",
    "Created Date",
    "Due by Time",
    "First Responded Time",
    "Resolved Time",
    "Closed Time",
    "Resolution Status",
    "First Response Status",
    "Agent interactions",
    "Tags",
]

# Separate mapping file linking Freshservice Ticket Id back to (client, ticket_id).
FRESHSERVICE_KEY_MAP_COLUMNS = ["Ticket Id", "client", "ticket_id"]

# Common ticket type -> Freshservice Ticket Id prefix
FRESHSERVICE_PREFIX_BY_TYPE: dict[str, str] = {
    "incident": "INC",
    "request": "SR",
    "change": "CHN",
    "problem": "PRB",
}

# Common ticket type -> Freshservice Type
FRESHSERVICE_TYPE_BY_TYPE: dict[str, str] = {
    "incident": "Incident",
    "request": "Service Request",
    "change": "Change",
    "problem": "Problem",
}

# Common status -> Freshservice Status (no Cancelled status; cancelled maps to Closed + tag 'cancelled')
FRESHSERVICE_STATUS_BY_STATUS: dict[str, str] = {
    "open": "Open",
    "in_progress": "Open",
    "on_hold": "Pending",
    "resolved": "Resolved",
    "closed": "Closed",
    "cancelled": "Closed",
}

# Common priority (P1-P4) -> Freshservice Priority
FRESHSERVICE_PRIORITY_BY_COMMON: dict[str, str] = {
    "P1": "Urgent",
    "P2": "High",
    "P3": "Medium",
    "P4": "Low",
}

# Common channel -> Freshservice Source
FRESHSERVICE_SOURCE_BY_CHANNEL: dict[str, str] = {
    "phone": "Phone",
    "email": "Email",
    "portal": "Portal",
    "chat": "Chat",
    "walk-in": "Walkup",
    "monitoring": "Monitoring",
    "other": "Other",
}

# Common boolean SLA flag -> Freshservice Resolution/First Response Status (blanks stay blank)
FRESHSERVICE_SLA_BY_BOOL: dict[str, str] = {
    "true": "Within SLA",
    "false": "SLA Violated",
    "": "",
}

# --- Zendesk columns and mappings ---

# Zendesk CSV export columns (names as in Zendesk help article 4408886165402, Step 16) (comma separated, yyyy-mm-dd HH:MM:SS +0100/+0200 dates).
# No SLA columns: a reader must evaluate SLA against configured targets or report "not provided".
ZENDESK_COLUMNS = [
    "ID",
    "Requester",
    "Requester email",
    "Organization",
    "Subject",
    "Status",
    "Priority",
    "Ticket type",
    "Via",
    "Group",
    "Assignee",
    "Created at",
    "Updated at",
    "Solved at",
    "First reply time in minutes",
    "Full resolution time in minutes",
    "Reopens",
    "Group stations",
    "Tags",
]

# Separate mapping file linking Zendesk Id back to (client, ticket_id).
ZENDESK_KEY_MAP_COLUMNS = ["ID", "client", "ticket_id"]

# Common status -> Zendesk Status (cancelled maps to 'closed' + tag 'cancelled';
# Zendesk 'pending' and 'hold' both correspond to common 'on_hold' — we emit 'hold' for on_hold).
ZENDESK_STATUS_BY_STATUS: dict[str, str] = {
    "open": "new",
    "in_progress": "open",
    "on_hold": "hold",
    "resolved": "solved",
    "closed": "closed",
    "cancelled": "closed",
}

# Common priority (P1-P4) -> Zendesk Priority
ZENDESK_PRIORITY_BY_COMMON: dict[str, str] = {
    "P1": "urgent",
    "P2": "high",
    "P3": "normal",
    "P4": "low",
}

# Common ticket type -> Zendesk Type
ZENDESK_TYPE_BY_TYPE: dict[str, str] = {
    "incident": "incident",
    "request": "question",
    "change": "task",
    "problem": "problem",
}

# Common channel -> Zendesk Via
ZENDESK_VIA_BY_CHANNEL: dict[str, str] = {
    "phone": "Phone call (incoming)",
    "email": "Mail",
    "portal": "Web form",
    "chat": "Chat",
    "walk-in": "Walk-in",
    "monitoring": "Api",
    "other": "Other",
}


def _client_email_domain(client: str) -> str:
    """Derive a fictional RFC 2606 .example domain from a client company name."""
    words = [
        "".join(ch for ch in token.lower() if ch.isascii() and ch.isalnum())
        for token in client.split()
    ]
    words = [w for w in words if w]
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    label = "".join(words) or "client"
    return f"{label}.example"


def make_requester_email(caller_name: str, client: str) -> str:
    """Build a fictional first.last@<clientdomain>.example address using only the .example TLD."""
    parts = [
        "".join(ch for ch in token.lower() if ch.isascii() and ch.isalnum())
        for token in caller_name.split()
    ]
    parts = [p for p in parts if p]
    if not parts:
        raise ValueError(f"Cannot build requester email from blank caller name {caller_name!r}")
    return f"{'.'.join(parts)}@{_client_email_domain(client)}"


def format_topdesk_datetime(value: str) -> str:
    """Format 'YYYY-MM-DD HH:MM:SS' as TOPdesk 'dd-mm-yyyy HH:MM' (drops seconds)."""
    if not value:
        return ""
    dt = datetime.strptime(value, DATETIME_FORMAT)
    return dt.strftime(TOPDESK_DATETIME_FORMAT)


def _last_sunday(year: int, month: int) -> date:
    """Return the last Sunday of a 31-day month (March or October) in `year`."""
    if month not in (3, 10):
        raise ValueError(f"Expected month 3 or 10 for EU/Swiss DST rule, got {month}")
    last_day = date(year, month, 31)
    days_since_sunday = (last_day.weekday() + 1) % 7
    return last_day - timedelta(days=days_since_sunday)


def zurich_utc_offset(dt: datetime) -> str:
    """Return Europe/Zurich UTC offset ('+0200' summer time, '+0100' winter time).

    Swiss/EU summer time runs from the last Sunday of March (02:00 CET -> 03:00 CEST)
    to the last Sunday of October (03:00 CEST -> 02:00 CET).
    """
    mar_sun = _last_sunday(dt.year, 3)
    oct_sun = _last_sunday(dt.year, 10)
    dst_start = datetime(dt.year, 3, mar_sun.day, 2, 0, 0)
    dst_end = datetime(dt.year, 10, oct_sun.day, 3, 0, 0)
    return "+0200" if dst_start <= dt < dst_end else "+0100"


def format_zendesk_datetime(value: str) -> str:
    """Format 'YYYY-MM-DD HH:MM:SS' as Zendesk 'YYYY-MM-DD HH:MM:SS +0100/+0200'."""
    if not value:
        return ""
    dt = datetime.strptime(value, DATETIME_FORMAT)
    return f"{dt.strftime(DATETIME_FORMAT)} {zurich_utc_offset(dt)}"


def _topdesk_client_bases(rows: Sequence[dict[str, str]]) -> dict[str, int]:
    """Choose per-client monthly offsets so 4-digit TOPdesk Incident numbers stay unique across clients."""
    max_per_client: dict[str, int] = {}
    counts: dict[tuple[str, str], int] = {}
    client_order: list[str] = []
    for row in rows:
        client = row["client"]
        if client not in max_per_client:
            client_order.append(client)
            max_per_client[client] = 0
        dt = datetime.strptime(row["opened_at"], DATETIME_FORMAT)
        yymm = f"{dt.year % 100:02d}{dt.month:02d}"
        key = (client, yymm)
        counts[key] = counts.get(key, 0) + 1
        if counts[key] > max_per_client[client]:
            max_per_client[client] = counts[key]

    # Prefer clean 1000-step bases when every client stays within 4 digits (<= 9999).
    clean_bases: dict[str, int] = {}
    next_base = 0
    for client in client_order:
        clean_bases[client] = next_base
        end_num = next_base + max_per_client[client]
        next_base = ((end_num // 1000) + 1) * 1000
    if all(clean_bases[c] + max_per_client[c] <= 9999 for c in client_order):
        return clean_bases

    # Fallback 1: tight non-overlapping offsets if they fit within 4 digits.
    tight_bases: dict[str, int] = {}
    next_base = 0
    for client in client_order:
        tight_bases[client] = next_base
        next_base += max_per_client[client]
    if next_base <= 9999:
        return tight_bases

    # Fallback 2: independent 1-based numbering per client and month.
    return {client: 0 for client in client_order}


def _topdesk_target_date(
    row: dict[str, str],
    sla_targets_seconds: dict[str, tuple[int, int]],
) -> str:
    """Compute TOPdesk Target date (dd-mm-yyyy HH:MM) so (completed <= target) matches sla_resolution_met."""
    res_sla = _check_bool_cell(row.get("sla_resolution_met", ""), "sla_resolution_met")
    if not res_sla:
        return ""
    priority = row["priority"]
    if priority not in sla_targets_seconds:
        raise ValueError(f"Unknown priority {priority!r}; expected one of {sorted(sla_targets_seconds)}")
    _, res_target_s = sla_targets_seconds[priority]
    opened_dt = datetime.strptime(row["opened_at"], DATETIME_FORMAT)
    target_min = (opened_dt + timedelta(seconds=res_target_s)).replace(second=0)

    resolved_raw = row.get("resolved_at", "")
    if resolved_raw:
        completed_min = datetime.strptime(resolved_raw, DATETIME_FORMAT).replace(second=0)
        # Keep minute-level comparison (completed <= target) consistent with sla_resolution_met
        # even if a hand-crafted row breaches by less than 60 seconds within the same clock minute.
        if res_sla == "true" and completed_min > target_min:
            target_min = completed_min
        elif res_sla == "false" and completed_min <= target_min:
            target_min = completed_min - timedelta(minutes=1)

    return target_min.strftime(TOPDESK_DATETIME_FORMAT)


def _topdesk_reopened(value: str) -> str:
    """Map common reopen_count to TOPdesk Reopened ('Yes'/'No', blank stays blank)."""
    if value == "":
        return ""
    if not value.isdigit():
        raise ValueError(f"Unexpected reopen_count value {value!r}; expected non-negative integer or ''")
    return "Yes" if int(value) > 0 else "No"


def _sample_freshservice_interactions(row: dict[str, str], rng: random.Random) -> str:
    """Sample a realistic whole number of agent interactions for a Freshservice ticket."""
    status = row["status"]
    if status == "open" and not row.get("first_response_at", ""):
        return "0"
    if status == "cancelled":
        return "1" if row.get("first_response_at", "") else "0"
    if row.get("first_contact_resolution", "") == "true":
        return "1"
    reassign_raw = row.get("reassignment_count", "")
    reopen_raw = row.get("reopen_count", "")
    hops = int(reassign_raw) if reassign_raw.isdigit() else 0
    reopens = int(reopen_raw) if reopen_raw.isdigit() else 0
    return str(1 + hops + reopens + rng.randint(0, 3))


def _whole_minutes_between(start_str: str, end_str: str, field_name: str) -> str:
    """Return whole elapsed minutes between start_str and end_str, or '' if end_str is blank."""
    if not end_str:
        return ""
    start_dt = datetime.strptime(start_str, DATETIME_FORMAT)
    end_dt = datetime.strptime(end_str, DATETIME_FORMAT)
    delta_s = (end_dt - start_dt).total_seconds()
    if delta_s < 0:
        raise ValueError(f"{field_name} ({end_str!r}) is before opened_at ({start_str!r})")
    return str(int(round(delta_s / 60.0)))


def _zendesk_group_stations(reassignment_count: str) -> str:
    """Map common reassignment_count to Zendesk Group stations (reassignment_count + 1; blank stays blank)."""
    if reassignment_count == "":
        return ""
    if not reassignment_count.isdigit():
        raise ValueError(
            f"Unexpected reassignment_count value {reassignment_count!r}; expected non-negative integer or ''"
        )
    return str(int(reassignment_count) + 1)


def write_topdesk_export(
    rows: Sequence[dict[str, str]],
    out_dir: str | Path,
    seed: int,
    staff_names_by_client: dict[str, list[str]],
    caller_names_by_client: dict[str, list[str]] | None = None,
    sla_targets_seconds: dict[str, tuple[int, int]] | None = None,
) -> tuple[Path, Path]:
    """Write TOPdesk tickets_topdesk.csv (semicolon, UTF-8 BOM), topdesk_key_map.csv, and caller_names.txt."""
    callers = caller_names_by_client if caller_names_by_client is not None else CALLER_NAMES_BY_CLIENT
    targets = sla_targets_seconds if sla_targets_seconds is not None else DEFAULT_SLA_TARGETS_SECONDS
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_caller_names(out_path, callers)

    # Same RNG seed and person-assignment order as ServiceNow/Jira so each ticket keeps the same people.
    rng = random.Random(seed + 1001)
    people = _assign_people(rows, staff_names_by_client, callers, rng)
    client_bases = _topdesk_client_bases(rows)
    seq_by_client_month: dict[tuple[str, str], int] = {}

    td_path = out_path / "tickets_topdesk.csv"
    map_path = out_path / "topdesk_key_map.csv"

    with (
        open(td_path, "w", newline="", encoding="utf-8-sig") as td_fh,
        open(map_path, "w", newline="", encoding="utf-8") as map_fh,
    ):
        td_writer = csv.DictWriter(td_fh, fieldnames=TOPDESK_COLUMNS, delimiter=";", lineterminator="\n")
        td_writer.writeheader()

        map_writer = csv.DictWriter(map_fh, fieldnames=TOPDESK_KEY_MAP_COLUMNS, lineterminator="\n")
        map_writer.writeheader()

        for row, (operator, caller) in zip(rows, people):
            client = row["client"]
            opened_dt = datetime.strptime(row["opened_at"], DATETIME_FORMAT)
            yymm = f"{opened_dt.year % 100:02d}{opened_dt.month:02d}"
            cm_key = (client, yymm)
            seq_by_client_month[cm_key] = seq_by_client_month.get(cm_key, client_bases[client]) + 1
            incident_number = f"I {yymm} {seq_by_client_month[cm_key]:04d}"

            priority_code = row["priority"]
            td_priority = _lookup_required(TOPDESK_PRIORITY_BY_COMMON, priority_code, "priority")
            impact, urgency = rng.choice(TOPDESK_IMPACT_URGENCY_BY_PRIORITY[priority_code])
            td_call_type = _lookup_required(TOPDESK_CALL_TYPE_BY_TYPE, row["type"], "type")
            td_status = _lookup_required(TOPDESK_STATUS_BY_STATUS, row["status"], "status")

            channel = row.get("channel", "")
            td_entry = _lookup_required(TOPDESK_ENTRY_BY_CHANNEL, channel, "channel") if channel else ""

            target_date = _topdesk_target_date(row, targets)
            reopened = _topdesk_reopened(row.get("reopen_count", ""))

            td_writer.writerow({
                "Incident number": incident_number,
                "Call type": td_call_type,
                "Branch": client,
                "Caller": caller,
                "Operator group": row.get("assignment_group", ""),
                "Operator": operator,
                "Category": row.get("category", ""),
                "Subcategory": row.get("subcategory", ""),
                "Priority": td_priority,
                "Impact": impact,
                "Urgency": urgency,
                "Status": td_status,
                "Entry type": td_entry,
                "Brief description": row.get("short_description", ""),
                "Call date": format_topdesk_datetime(row["opened_at"]),
                "Target date": target_date,
                "Response date": format_topdesk_datetime(row.get("first_response_at", "")),
                "Completed date": format_topdesk_datetime(row.get("resolved_at", "")),
                "Closed date": format_topdesk_datetime(row.get("closed_at", "")),
                "Number of reassignments": row.get("reassignment_count", ""),
                "Reopened": reopened,
            })

            map_writer.writerow({
                "Incident number": incident_number,
                "client": client,
                "ticket_id": row["ticket_id"],
            })

    return td_path, map_path


def write_freshservice_export(
    rows: Sequence[dict[str, str]],
    out_dir: str | Path,
    seed: int,
    staff_names_by_client: dict[str, list[str]],
    caller_names_by_client: dict[str, list[str]] | None = None,
    sla_targets_seconds: dict[str, tuple[int, int]] | None = None,
) -> tuple[Path, Path]:
    """Write Freshservice tickets_freshservice.csv, freshservice_key_map.csv, and caller_names.txt."""
    callers = caller_names_by_client if caller_names_by_client is not None else CALLER_NAMES_BY_CLIENT
    targets = sla_targets_seconds if sla_targets_seconds is not None else DEFAULT_SLA_TARGETS_SECONDS
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_caller_names(out_path, callers)

    # Same RNG seed and person-assignment order as ServiceNow/Jira so each ticket keeps the same people.
    rng = random.Random(seed + 1001)
    people = _assign_people(rows, staff_names_by_client, callers, rng)

    fs_path = out_path / "tickets_freshservice.csv"
    map_path = out_path / "freshservice_key_map.csv"

    with (
        open(fs_path, "w", newline="", encoding="utf-8") as fs_fh,
        open(map_path, "w", newline="", encoding="utf-8") as map_fh,
    ):
        fs_writer = csv.DictWriter(fs_fh, fieldnames=FRESHSERVICE_COLUMNS, lineterminator="\n")
        fs_writer.writeheader()

        map_writer = csv.DictWriter(map_fh, fieldnames=FRESHSERVICE_KEY_MAP_COLUMNS, lineterminator="\n")
        map_writer.writeheader()

        ticket_seq = 1000
        for row, (agent, requester) in zip(rows, people):
            client = row["client"]
            ticket_seq += 1
            prefix = _lookup_required(FRESHSERVICE_PREFIX_BY_TYPE, row["type"], "type")
            fs_ticket_id = f"{prefix}-{ticket_seq}"

            status = row["status"]
            fs_type = _lookup_required(FRESHSERVICE_TYPE_BY_TYPE, row["type"], "type")
            fs_status = _lookup_required(FRESHSERVICE_STATUS_BY_STATUS, status, "status")
            priority_code = row["priority"]
            fs_priority = _lookup_required(FRESHSERVICE_PRIORITY_BY_COMMON, priority_code, "priority")

            channel = row.get("channel", "")
            fs_source = _lookup_required(FRESHSERVICE_SOURCE_BY_CHANNEL, channel, "channel") if channel else ""

            if priority_code not in targets:
                raise ValueError(f"Unknown priority {priority_code!r}; expected one of {sorted(targets)}")
            _, res_target_s = targets[priority_code]
            opened_dt = datetime.strptime(row["opened_at"], DATETIME_FORMAT)
            due_by_str = (opened_dt + timedelta(seconds=res_target_s)).strftime(DATETIME_FORMAT)

            res_sla_raw = _check_bool_cell(row.get("sla_resolution_met", ""), "sla_resolution_met")
            resp_sla_raw = _check_bool_cell(row.get("sla_response_met", ""), "sla_response_met")
            fcr_raw = _check_bool_cell(row.get("first_contact_resolution", ""), "first_contact_resolution")

            # Tags carries 'fcr' when first-contact resolution is true and 'cancelled' for cancelled tickets.
            tags: list[str] = []
            if fcr_raw == "true":
                tags.append("fcr")
            if status == "cancelled":
                tags.append("cancelled")

            fs_writer.writerow({
                "Ticket Id": fs_ticket_id,
                "Subject": row.get("short_description", ""),
                "Type": fs_type,
                "Status": fs_status,
                "Priority": fs_priority,
                "Source": fs_source,
                "Department": client,
                "Requester Name": requester,
                "Requester Email": make_requester_email(requester, client),
                "Agent": agent,
                "Group": row.get("assignment_group", ""),
                "Category": row.get("category", ""),
                "Sub-Category": row.get("subcategory", ""),
                "Created Date": row["opened_at"],
                "Due by Time": due_by_str,
                "First Responded Time": row.get("first_response_at", ""),
                "Resolved Time": row.get("resolved_at", ""),
                "Closed Time": row.get("closed_at", ""),
                "Resolution Status": FRESHSERVICE_SLA_BY_BOOL[res_sla_raw],
                "First Response Status": FRESHSERVICE_SLA_BY_BOOL[resp_sla_raw],
                "Agent interactions": _sample_freshservice_interactions(row, rng),
                "Tags": ", ".join(tags),
            })

            map_writer.writerow({
                "Ticket Id": fs_ticket_id,
                "client": client,
                "ticket_id": row["ticket_id"],
            })

    return fs_path, map_path


def write_zendesk_export(
    rows: Sequence[dict[str, str]],
    out_dir: str | Path,
    seed: int,
    staff_names_by_client: dict[str, list[str]],
    caller_names_by_client: dict[str, list[str]] | None = None,
) -> tuple[Path, Path]:
    """Write Zendesk tickets_zendesk.csv, zendesk_key_map.csv, and caller_names.txt."""
    callers = caller_names_by_client if caller_names_by_client is not None else CALLER_NAMES_BY_CLIENT
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_caller_names(out_path, callers)

    # Same RNG seed and person-assignment order as ServiceNow/Jira so each ticket keeps the same people.
    rng = random.Random(seed + 1001)
    people = _assign_people(rows, staff_names_by_client, callers, rng)

    zd_path = out_path / "tickets_zendesk.csv"
    map_path = out_path / "zendesk_key_map.csv"

    with (
        open(zd_path, "w", newline="", encoding="utf-8") as zd_fh,
        open(map_path, "w", newline="", encoding="utf-8") as map_fh,
    ):
        zd_writer = csv.DictWriter(zd_fh, fieldnames=ZENDESK_COLUMNS, lineterminator="\n")
        zd_writer.writeheader()

        map_writer = csv.DictWriter(map_fh, fieldnames=ZENDESK_KEY_MAP_COLUMNS, lineterminator="\n")
        map_writer.writeheader()

        zd_id_seq = 100000
        for row, (assignee, requester) in zip(rows, people):
            client = row["client"]
            zd_id_seq += 1
            zd_id = str(zd_id_seq)

            status = row["status"]
            zd_status = _lookup_required(ZENDESK_STATUS_BY_STATUS, status, "status")
            zd_priority = _lookup_required(ZENDESK_PRIORITY_BY_COMMON, row["priority"], "priority")
            zd_type = _lookup_required(ZENDESK_TYPE_BY_TYPE, row["type"], "type")

            channel = row.get("channel", "")
            zd_via = _lookup_required(ZENDESK_VIA_BY_CHANNEL, channel, "channel") if channel else ""

            fcr_raw = _check_bool_cell(row.get("first_contact_resolution", ""), "first_contact_resolution")
            reopen_raw = row.get("reopen_count", "")
            if reopen_raw != "" and not reopen_raw.isdigit():
                raise ValueError(f"Unexpected reopen_count value {reopen_raw!r}; expected non-negative integer or ''")

            # Tags are space separated: 'fcr' when FCR is true, 'cancelled' for cancelled tickets.
            tags: list[str] = []
            if fcr_raw == "true":
                tags.append("fcr")
            if status == "cancelled":
                tags.append("cancelled")

            zd_writer.writerow({
                "ID": zd_id,
                "Requester": requester,
                "Requester email": make_requester_email(requester, client),
                "Organization": client,
                "Subject": row.get("short_description", ""),
                "Status": zd_status,
                "Priority": zd_priority,
                "Ticket type": zd_type,
                "Via": zd_via,
                "Group": row.get("assignment_group", ""),
                "Assignee": assignee,
                "Created at": format_zendesk_datetime(row["opened_at"]),
                "Updated at": format_zendesk_datetime(_jira_updated_source(row)),
                "Solved at": format_zendesk_datetime(row.get("resolved_at", "")),
                "First reply time in minutes": _whole_minutes_between(
                    row["opened_at"], row.get("first_response_at", ""), "first_response_at"
                ),
                "Full resolution time in minutes": _whole_minutes_between(
                    row["opened_at"], row.get("resolved_at", ""), "resolved_at"
                ),
                "Reopens": reopen_raw,
                "Group stations": _zendesk_group_stations(row.get("reassignment_count", "")),
                "Tags": " ".join(tags),
            })

            map_writer.writerow({
                "ID": zd_id,
                "client": client,
                "ticket_id": row["ticket_id"],
            })

    return zd_path, map_path
