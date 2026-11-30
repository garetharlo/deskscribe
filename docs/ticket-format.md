# The common ticket format

Every ticket export (ServiceNow, Jira Service Management, TOPdesk, Freshservice, Zendesk, UCI 498 ...) is turned
into this one format by a reader. The figure engine only ever sees this format.

One CSV file, UTF-8, comma separated, one row per ticket, header row with exactly these column names. An Excel
`.xlsx` file with the same columns works too (see below).

## Excel (`.xlsx`) files

A ticket tool's export, or a file in this format, may be an `.xlsx` workbook. It is read in memory, read-only; nothing
is converted on disk and no formula is run.

- The tickets must be on one sheet. Data on a second sheet (hidden or not), or only on a hidden sheet, stops the read.
- The header is the first row that is not empty. Hidden and filtered rows are read, as in a CSV saved from Excel.
- A date cell is read from its stored date and time, however it is displayed.
- A whole number is read without decimals. A zero-padded number format (`000000`) keeps its zeros.
- A formula is read by its saved result.
- These stop the read, with the row and column, when they are in a column that is used: a formula with no saved result,
  an Excel error, a time or duration, a date where text or a number is expected, a plain number in a date column, a
  number in a text column that may not be what Excel shows (special format, decimals, over 15 digits), and, in a
  tool's export, a date column holding both real dates and text.
- Old `.xls` files, password-protected files and very large files stop the read.
- The hours file is CSV only.
- A waiting-time column (see below) holds numbers in the declared unit, or text as in a CSV. An Excel duration
  (a `[h]:mm` or `[h]:mm:ss` format) is converted only when the declared unit is `h:mm` or `h:mm:ss`. A time of day,
  a plain number for `h:mm`, a duration for another unit, a date or a number in a special format stops the read.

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
| `waiting_seconds` | no (the column itself may be left out) | whole number >= 0 | Total time the ticket waited. Only ever the **last** column. Blank = not known; 0 = it did not wait. |

## Waiting time

The reader writes `waiting_seconds` only when a client's SLA settings ask for it (`[waiting_time]`); otherwise the file
is as it always was. On the page this happens by itself. On the command line, give the settings to the reader:
`python -m servicebrief.columns ... --sla-settings sla_client.toml` (repeat for more clients). Settings that take
waiting time off, with a ticket file without this column, stop the report.

How the named column must be written, by `unit`: `seconds` a whole number; `minutes` and `hours` a number, with a
decimal point if it has decimals; `h:mm` and `h:mm:ss` hours (may be more than 24), then minutes and seconds 00-59.
Values are rounded to whole seconds. Negative values, a decimal comma, thousands separators or text stop the read,
with the line numbers.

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
