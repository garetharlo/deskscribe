# Figure definitions (plain words)

Every number in a report comes from code following these rules. No AI model ever makes a number.
All figures are for one client and one calendar month, in the service's local time, unless said otherwise.
Cancelled tickets are left out of everything except the cancelled count.

## General rules

- **Blank is not zero.** Tickets with a blank value are left out of that figure, and the report says how many were
  left out. If none are left, the figure reads "not provided".
- **Small numbers.** A percentage built on fewer than 10 tickets is shown with its count ("3 of 4") and flagged as
  a small sample.
- **Rounding** happens only when shown: percentages 1 decimal, hours 1 decimal. Totals are summed before rounding.
- **Double check.** Each figure is calculated a second, independent way (for example row-by-row count vs grouped
  count). If the two disagree, the run stops. It never prints a figure it could not confirm.
- **Team totals only.** No figure is ever given for a single person.

## Volumes

- **Opened:** tickets with `opened_at` in the month.
- **Resolved:** tickets with `resolved_at` in the month (whenever they were opened).
- **Backlog at month end:** tickets opened on or before the last moment of the month and not resolved by then
  (blank `resolved_at`, or `resolved_at` after month end).
- **Backlog change:** backlog at month end minus backlog at the end of the previous month. Check:
  previous backlog + opened - resolved = this backlog (opened/resolved here counted so that cancelled tickets and
  the export cut-off are handled the same way on both sides).
- **Backlog ageing:** backlog tickets by age at month end: under 1 day, 1-3 days, 3-7 days, 7-30 days, over 30 days.
- Each volume is also shown by type, priority, category and channel.

## SLA

- **Resolution SLA attainment:** of the tickets resolved in the month with a known `sla_resolution_met`, the share
  that met it. Shown overall and by priority. Blanks are counted and reported, not guessed.
- **Response SLA attainment:** the same with `sla_response_met`.
- Flags are the ticket tool's own **final** state. Where a tool gives targets instead of flags, the reader calculates
  the flag from the target and says so in the report's notes.
- **Worked out from the times (Step 8).** Where a client's export has no flag at all for a measure (the column is
  blank on every non-cancelled ticket of that client), and the client's SLA settings file is given
  (`servicebrief/sla_settings.py`), the flag is worked out for each ticket resolved in the month:
  elapsed time from `opened_at` to `resolved_at` (resolution) or to `first_response_at` (response; blank stays blank)
  is compared with that priority's target. **Met = elapsed <= target** (exactly on the target counts as met).
  Clock `24x7`: calendar time. Clock `business`: only time inside the business hours on working days that are not
  public holidays (a ticket opened on Saturday starts counting on Monday at opening time). Done two independent
  ways (numpy business-day arithmetic, and a plain day-by-day loop); any difference stops the run.
  A business-hours ticket spanning a year the settings list no holidays for stops the run (a missing list is never
  read as "no holidays"). If the export has some flags for the client, the tool's flags are used as they are and
  blanks stay blanks (flags are never mixed). Without settings and without flags the SLA is "not provided".
  The report says which source was used. Known limits: time on hold is not taken off unless the waiting-time
  setting below is on; times are local wall-clock times, so an elapsed time across a summer-time change is one hour
  off.
- **Waiting time (off unless chosen).** `[waiting_time]` in the client's SLA settings (`take_off`, `column`, `unit`:
  seconds, minutes, hours, h:mm or h:mm:ss, `measured_in`: calendar or business) names a column of the export that
  holds each ticket's **total** waiting time. It is never derived from statuses, update counts or SLA clocks, and the
  unit is never detected. Only worked-out **resolution** flags change: **met = elapsed on the priority's clock minus
  waiting <= target**. A total cannot be placed inside or outside business hours, so a `calendar` total is taken off
  `24x7` priorities only and a `business` total off `business` priorities only (your word that the export counts the
  same hours and holidays; the tool cannot check it). Each ticket resolved in the month is counted once, in this
  order: priority not adjusted (other clock); no value (blank, judged on the full time); not usable (waiting longer
  than the elapsed time, judged on the full time, never cut to fit); used (including 0). The counts must add up to the
  resolved tickets; both calculation paths work them out on their own. Response flags, flags from the ticket tool,
  resolution (cycle) time and every hours figure are unchanged.
- **Targets.** The share targets (overall and per priority, resolution and response) come from the client's SLA
  settings file; they are used only by the risk rules and the target marks on the SLA charts.

## Speed and quality

- **Resolution time** (elapsed, also called cycle time): `resolved_at - opened_at`, in hours, calendar time including
  waiting and nights. Shown as median (main figure) and average. It measures how long the client waited, **not** how
  many hours staff worked on it, and the report labels it so.
- **First response time:** `first_response_at - opened_at`, median.
- **First-contact resolution (FCR):** of the tickets resolved in the month with a known `first_contact_resolution`,
  the share marked true.
- **Reopen rate:** of the tickets resolved in the month with a known `reopen_count`, the share with 1 or more.
- **Reassignment rate:** of the tickets resolved in the month with a known `reassignment_count`, the share with 1 or more.

## Where the hours go (method from delivery-analytics; Step 14)

Worked out in `servicebrief/delivery.py` from figures the engine has already checked two ways; it checks that the
parts add up to the whole and stops (FigureMismatch) if not. All for tickets **resolved in the month**.

- **Elapsed time** is cycle time: `resolved_at - opened_at` in calendar hours, nights and waiting included. It is
  how long requesters waited, **not** staff hours, and the report says so wherever it shows it.
- **Per category** (`category_effort`, both paths): resolved tickets, total elapsed hours, median elapsed hours,
  resolution SLA (num/den/blank). Blank category = "uncategorised". Not kept in the month history (used for the
  report's own month only), so months stored before Step 14 still match a rerun.
- **Elapsed-time share by category:** the 10 categories with the most elapsed time (ties by name), then one
  "All other categories" row (no median: a median of medians would be wrong; SLA from the summed counts). Shares
  are over **all** resolved tickets of the month. (delivery-analytics works its published shares out over the
  categories with 30 or more tickets only, so on UCI 498 our top 10 come out slightly lower: 68.3% of tickets
  and 78.1% of elapsed time instead of 69% / 79%; the per-category figures themselves match exactly, see `tests/test_uci498_delivery.py`.)
- **Quick vs long:** share of resolved tickets under 1 hour and 72 hours or more, and their share of elapsed time.
- **Cost of reassignment:** tickets with a known reassignment count, split into reassigned (1 or more) and not:
  count, median elapsed time, share of elapsed time, resolution SLA. Tickets without a count are left out and the
  report says how many. No counts at all: "not provided".
- **Automate-next list (internal copy only):** a written rule, never AI. A category with at least 10 resolved
  tickets is a *candidate for automation* when its median elapsed time is under 15 hours and its resolution SLA
  breach rate is under 30%; otherwise it *needs a person (assisted)*; with fewer than 10 tickets it is *too few
  to judge*. Fast but no known SLA value: *fast, but SLA not known* (not a candidate). The 30% test uses
  whole counts (no rounding). Up to 15 categories are listed (most elapsed
  time first); the totals include all. *Human-only* and a per-client "automatable" list (delivery-analytics
  phase 2) need a per-client setting that does not exist yet: parked.
- **Savings range:** automating 40 / 60 / 80% of the candidates' tickets: tickets fewer, elapsed hours fewer and
  share of all elapsed time, labelled "elapsed time, not staff hours". It assumes the automated tickets are
  average for their categories; the candidates are the fast ones, so the real win is mostly contact volume.

## Hours (from shift plan and timesheets, team totals)

- **Planned hours:** sum of planned shift hours for the team in the month.
- **Delivered hours:** sum of hours booked in the timesheets for the team in the month.
- **Overtime hours:** booked hours marked as overtime. Internal copy only.
- Hours lead with what was delivered (not "versus plan" wording).

## Trends

- **Month-on-month:** each headline figure against the previous month, as a change in points (percentages) or percent
  (counts).
- **Year view:** the last 12 months of each headline figure. Missing months are shown as gaps, never as 0.
- **Month history (Step 9):** each month's finished figures are kept per client (`servicebrief/history.py`). With a
  history, earlier months are taken only from it, as they were reported; they are never worked out again from a
  later month-end export (that export holds the month's open tickets, not the full picture of earlier months).
  Switching the waiting-time setting on or off for a stored month is a different figure: it stops until
  `--replace-month`. The report says when the months shown used different waiting-time methods.
  Year totals: opened and resolved added over the months with figures; SLA rates from the summed counts (not an
  average of percentages); worked out two ways (from the headline figures and from the figures by priority).
  Open tickets at one month's end must equal the next month's start; any difference is listed, never hidden.
