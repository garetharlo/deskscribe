# The common hours format (team totals only)

Shift plans and timesheets are turned into this one format by their readers. It holds **team totals per day only**:
no row ever names a person. Names seen while reading are kept in memory as the leak-check list and nothing else.

One CSV file, UTF-8, comma separated, header row with exactly these columns:

| Column | Type | Meaning |
|---|---|---|
| `client` | text | Client the team works for. |
| `team` | text | Team name (e.g. Service Desk). |
| `date` | `YYYY-MM-DD` | The day. |
| `measure` | see below | What is counted. |
| `value` | number | Hours (decimal) or days (whole number) for the whole team that day. |
| `source` | `shift_plan` / `timesheets` | Which file it came from. |

Measures:
- from the shift plan: `planned_hours` (hours of work codes), `vacation_days`, `sick_days`, `holiday_days`,
  `people_planned` (people with a work code that day);
- from the timesheets: `booked_hours` (all booked hours), `overtime_hours` (booked hours marked as overtime, part of
  `booked_hours`).

## Rules
- **Blank is not zero.** A client-month with no timesheet rows at all has **no** `booked_hours`: the report shows
  "not provided" (an incomplete export), never 0. The same for the shift plan.
- Shift codes come from a code list (the shift plan map). An unknown code stops the reader with the list of codes;
  it is never guessed.
- A person planned twice on the same day, or booked on a day outside the file's months, stops the reader.
- Hours lead with what was delivered (booked), not "versus plan".
