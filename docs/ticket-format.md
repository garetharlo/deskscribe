# The common ticket format

Every ticket export (ServiceNow, Jira Service Management, TOPdesk, Freshservice, Zendesk, UCI 498 ...) is turned
into this one format by a reader. The figure engine only ever sees this format.

One CSV file, UTF-8, comma separated, one row per ticket, header row with exactly these column names.

| Column | Required | Type | Meaning |
|---|---|---|---|
| `ticket_id` | yes | text | Unique within one client. |
| `client` | yes | text | Client (customer company) the ticket belongs to. |
| `type` | yes | `incident` / `request` / `change` / `problem` | |
| `priority` | yes | `P1` / `P2` / `P3` / `P4` | P1 = most urgent. Readers map tool values onto these. |
| `category` | no | text | Top-level category. Blank = "uncategorised". |
| `subcategory` | no | text | |
| `channel` | no | `phone` / `email` / `portal` / `chat` / `walk-in` / `monitoring` / `other` | How the ticket came in. |
| `assignment_group` | no | text | Team that resolved it (a team, never a person). |
| `opened_at` | yes | datetime | When the ticket was opened. |
| `first_response_at` | no | datetime | First response to the requester. |
| `resolved_at` | no | datetime | When it was resolved. Blank = not resolved (yet). |
| `closed_at` | no | datetime | When it was closed. |
| `status` | yes | `open` / `in_progress` / `on_hold` / `resolved` / `closed` / `cancelled` | Status at export time. |
| `reassignment_count` | no | whole number >= 0 | Times passed to another group. |
| `reopen_count` | no | whole number >= 0 | Times reopened after resolution. |
| `first_contact_resolution` | no | `true` / `false` | Resolved at the first contact, no hand-off. |
| `sla_response_met` | no | `true` / `false` | Response SLA, as the ticket tool recorded it, **final state**. |
| `sla_resolution_met` | no | `true` / `false` | Resolution SLA, as the ticket tool recorded it, **final state**. |
| `short_description` | no | text | Used only for grouping contact drivers. Never printed in a report. |

## Rules

- **Datetimes:** ISO 8601, `YYYY-MM-DD HH:MM:SS`, local time of the service (set per run, default
  `Europe/Zurich`). Readers convert to this.
- **Blank is not zero.** An empty cell means "not known". It is never read as 0 or false. A figure built only on
  blanks is shown as "not provided".
- **No person fields.** Requester, caller, assignee and agent names are never in this format. Readers drop them on
  reading. Names seen while reading are kept in memory only, as the list the leak check looks for.
- `resolved_at` must not be before `opened_at`; `closed_at` must not be before `resolved_at`. A reader stops with a
  clear message on such a row (it does not quietly drop it).
- SLA flags must be the **final** state of the ticket. Some tools flip the flag to false once breached; taking the
  "best" value over a ticket's history gives a false 100% (the bug found in delivery-analytics).
- Cancelled tickets are kept in the file but left out of every figure except "cancelled" counts.
