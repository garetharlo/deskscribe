# Report rules (the monthly Word report, `servicebrief/report.py`)

## The one rule
The report never computes a figure. Every number comes from the figure engine (`figures.month_figures`) and the
hours engine (`hours_figures.hours_month`), which check each figure two independent ways. The report only picks,
formats and lays out. The only arithmetic is the change between two months (this month minus last month, both from
the engine) and the threshold comparisons in the risk rules below.

## Showing numbers
- Blank is not zero: None, or a rate with no known tickets (den == 0), is printed "not provided".
- Rates use `describe_rate` (it also marks small samples: fewer than 10 known tickets).
- Counts have a thousands separator (1,234); hours one decimal.
- Change column: counts as a signed difference (+12, -3, 0); median hours as a signed difference with one
  decimal; rates in percentage points (+2.1 pts) only when both months have a known, not-small rate, else "-".
- If the previous month is before the client's first month with data, "last month" and the change show "-".
- No person's name appears: the engine knows only client and team names.

## Trend months
Up to 13 months ending at the report month, never before the client's first month with a (non-cancelled) ticket
opened. Months before the data starts are left out, not shown as 0.

## Stops (plain ValueError)
Client not in the ticket file; the month has no tickets opened or resolved for the client; month not written as YYYY-MM; an SLA settings file that cannot be used safely (another client's file, an unknown or missing
setting, a target not above 0 and at most 1, public holidays missing for a year that must be worked out). The
command line prints "Stopped: <reason>" instead of a traceback.

## Risks and points to watch (a bullet per rule that applies; otherwise "No points from the standard checks.")
1. SLA met below the client's targets (SLA settings file): overall resolution, overall response, then for each
   priority resolution and response (only where that target is set and the rate is known). Without a settings
   file: one bullet "No SLA settings were given for this client, so SLA targets were not checked."
2. Open tickets at month end are up more than 10% on month start (end x 10 > start x 11; exactly 10% does not count).
   Not checked in the client's first data month (the start is 0 only because the data starts there).
3. Any open ticket at month end in the oldest ageing bucket (over 30 days).
4. Reassigned share of resolved tickets at or above 40%.
5. Overtime hours above 5% of booked hours (exactly 5% does not count).
6. Not provided: no hours (no file, or no rows for this client and month); booked or planned hours missing; any of
   these summary figures not provided: resolution SLA, response SLA, first contact resolution, reopened,
   reassigned, median resolution time.
7. A small sample (fewer than 10 known tickets) in the SLA by priority table, resolution or response.

Rules 1 and 4 add "(n of m, small sample)" when fewer than 10 tickets are behind the rate, and print 2 decimals
when 1 decimal would round onto the threshold (89.95% is not shown as "90.0%, below 90.0%").

## Layout
A4, 2 cm margins, built-in styles only (Title, Heading 1, Heading 2, Normal, Caption, List Bullet, table style
"Light Grid Accent 1"). Charts 16 cm wide with a caption below (Figure n: ...); tables with a caption above
(Table n: ...). Footer "DeskScribe draft - <client> - <month>". Document properties: author DeskScribe,
title "Monthly service review <client> <month>", created and modified set to the first day of the next month, so the
same input gives the same document text. Each section except Risks and the service manager's notes ends with its
commentary ("Commentary: ..." in bold, Step 10) or, when there is none, the empty box
"Commentary: for the service manager to write."

## Command line
python -m servicebrief.report --tickets T --client C --month YYYY-MM --out out/x.docx --names N [--hours H]
[--sla-settings S] [--notes F] [--allow WORD] [--history DIR] [--replace-month]
[--commentary none|rules|cloud|local] [--language en|de|es] [--model M] [--local-url URL]
prints the output path. Chart pictures go to a folder `<out stem>_charts` next to the output file.

## Two copies and the leak check (Day 6)
- One run makes both copies: `<stem>_client.docx` (summary, volumes, service levels, backlog) and
  `<stem>_internal.docx` (all of that plus hours, overtime and risks; marked INTERNAL on page 1 and in the footer).
- Every copy is saved under a temporary name, checked by `servicebrief/leakcheck.py` (every part of the .docx plus
  every label drawn into the charts) and only renamed if there are zero hits. On a hit the file is deleted and the
  run stops with the hits (names masked). If either copy fails, neither is left behind.
- The names list (`--names`, one name or e-mail per line) is required. No word is exempt automatically: a client or
  team name that contains a staff surname stops the run until the user confirms the word with `--allow`.
- What the check catches and its known limits are listed at the top of `servicebrief/leakcheck.py`.

## The service manager's notes (Step 7)
- One plain text file per client and month (`--notes`); start one with
  `python -m servicebrief.notes --client C --month YYYY-MM --out notes.txt` (never overwrites). Format and rules
  are at the top of `servicebrief/notes.py`.
- "From the service manager" comes right after the summary in both copies: Major incidents, Actions, Other.
  Risks appear only in the internal copy, under "Risks and points to watch" ("From the service manager", then
  "From the standard checks"). An empty section says "None recorded."; no notes file at all says so in one line.
- The notes are read and leak-checked before anything else, line by line, so a hit names the line of the notes
  file (the name itself is masked). A notes file for another client or month, an unknown heading, or a heading
  written any other way stops the run: no point can slip into the section above it.

## SLA settings per client (Step 8)
- One small TOML file per client, kept from month to month (`--sla-settings`); start one with
  `python -m servicebrief.sla_settings --client C --out sla.toml` (never overwrites). It holds per priority: respond
  within / resolve within (hours), the clock (`business` or `24x7`) and the target shares; the overall target
  shares; business days and hours; public holidays per year. Format and stops are at the top of
  `servicebrief/sla_settings.py`; how flags are worked out is in `docs/figure-definitions.md` (SLA).
- Service levels (both copies) starts with one sentence saying where the SLA figures come from (the ticket tool's
  own flags, or worked out from the ticket times and the settings, with the clock used), and, when settings are
  given, a table "SLA targets" (respond within, resolve within, clock, response and resolution target per
  priority, plus the overall targets).
- With `[waiting_time]` on, "Time on hold is not taken off" is replaced by sentences saying for which priorities
  waiting time was taken off, on which basis, and how many tickets had a value, had none, had one longer than their own
  time or were not adjusted; with the tool's own flags, that nothing was taken off them. The export's column name is
  never printed. A further sentence appears when the months shown used different waiting-time methods. The German of
  these sentences has not been checked by a native speaker.
- The SLA trend chart's target line is the overall resolution target; the SLA by priority chart marks each
  priority's resolution target and draws bars below target in vermillion with "below" on the label.

## Month history and year view (Step 9)
- `--history DIR` keeps one JSON file per client (`servicebrief/history.py`): each month's finished figures (and its
  hours totals). Fill it once from a longer export with `python -m servicebrief.history fill ...`; `show` lists what is
  stored. After both copies pass the leak check, the report month is saved. The same figures again change nothing; a
  month stored with different figures stops the run (before anything is built) with the differences listed, until
  `--replace-month` is given. A file for another client, a month under the wrong key, or a broken or hand-edited
  entry stops the run. Every word stored (categories, channels, team names) passes the leak check before anything is
  written; `fill` checks every month first, so either all months are stored or none.
- With a history, earlier months come ONLY from it (an export taken at a month's end does not hold the full picture
  of earlier months). A month not stored is a gap (no figures), never 0. Without `--history`, earlier months are
  worked out from the export as before.
- What does not add up across months is listed in the internal copy under Risks as "Month history: ..." bullets: a
  month missing between two stored months, and open tickets at one month's end that differ from the next month's start.
- "Year view" (both copies, after Backlog): table "Month by month", up to 12 months ending at the report month, never
  before the client's first month with figures. Columns: opened, resolved, open at month end, resolution and response
  SLA met (short form: 87.5%, "3 of 4" when fewer than 10 are known, "not provided"), median resolution time (hours).
  A month without figures shows "no figures" in every cell. Last row "Total (n months)" over the n months with figures:
  opened and resolved added; SLA rates from the summed counts; "-" for open at month end and the median (they cannot
  be added). The totals are worked out two ways (`history.year_totals`) and stop on any difference.
- Internal copy only: a column "Booked hours" (stored hours of the month, or from the hours file for the report month
  and for months worked out from the export; "not provided" when unknown), a total over the known months (two ways:
  plain sum and `math.fsum` over teams) and, when not every month is known, "Booked hours total covers k of n months."
- If some months have no figures: "No figures for: <months> (shown as gaps, not as 0)."

## Commentary (Step 10)
- `--commentary` chooses who writes the few sentences at the end of each section:
  - `none`: nobody; every section gets the empty box for the service manager. Page 1 says "commentary to be written
    by the service manager".
  - `rules` (the default): fixed sentences, no AI (`servicebrief/commentary.py`). For buyers who cannot use a cloud
    key or a local model, the report is complete without one.
  - `cloud`: Claude drafts it through the official `anthropic` package (default model `claude-opus-5-5`, `--model`
    to change it; the API key comes from `ANTHROPIC_API_KEY`). **Only the figures table leaves the machine**: the
    figures with their labels, and the ticket type, channel and priority names. The client's name, team names,
    people and ticket text are never sent; the prompt is searched for the client name, the team names and the names
    list before sending, and any hit stops the run with nothing sent. The run prints this, the CLI help says it,
    and the internal copy says it.
    Hours, overtime and absence are never sent to the cloud (they are about staff, even as team totals): the hours
    section always gets the rule sentences in cloud mode, and the internal copy says so.
  - `local`: a model with an OpenAI-compatible `/chat/completions` address (`--local-url`, default the laptop's
    `http://127.0.0.1:8890/v1`, model `gpt-oss-120b`). On this computer nothing leaves it; another address is named
    in the internal copy. The page (`python -m servicebrief.page`) has the same two settings as boxes shown for "Model
    on this laptop"; empty means the default. It refuses an address that does not start with `http://` or `https://`,
    has spaces, a user name, `?` or `#`, or a port outside 1 to 65535, and a name over 200 characters or on more than
    one line. For an address on another computer it says so before the reports are made.
- `--language en|de|es`: the whole report's language, commentary included. German and Spanish use 1.416 and 85,3 %.
- The facts table (`servicebrief/facts.py`) is built per section from the engine's figures; the only figures made
  there are the changes the tables show (difference, percent change worked out two ways, change in points). A figure
  that is not provided gives no fact. Small samples (fewer than 10) give their counts but no percent.
- Every sentence, from any writer, passes the number check (`servicebrief/numcheck.py`, rules in
  `docs/number-check.md`) against its own section's facts. A sentence with a number not in the figures, a change
  the wrong way round, or a date is removed. A rule sentence that fails the check is a fault in the code and stops
  the run.
- The commentary is written once per run; both copies get the same text. The client copy has no hours commentary.
- Internal copy only, last section "How the commentary was written": how (mode and model), what left the computer,
  how many sentences were removed, and one bullet per removed sentence with its reasons.
- When a model's answer cannot be used (refused, cut off, not readable JSON, a section missing, the connection
  lost), the rule sentences are used, the run prints why, and the internal copy says so. No SDK, no API key, a
  wrong key or model name, or a local model that does not answer stops the run (a setting to fix).
- Cost: one call per report. With the cloud option this uses the Claude API credit.

## Many clients in one run (Step 11)
- `python -m servicebrief.batch --tickets T --month YYYY-MM --names N --out DIR [--hours H] [--sla-dir D]
  [--notes-dir D] [--history D] [--client C ...]` plus the commentary options of the single report.
- Clients: everyone with tickets opened or resolved in the month (the single report's own rule), plus everyone
  named by an SLA settings file who is not in the export at all (so a missing client shows up as "missing data").
  `--client` limits the run. A client in the export with nothing opened or resolved in the month gets a "Not
  included" row, even with an SLA file.
- A client name that matches the names list, has no letters or digits, or gives the same file name as another
  client ("Acme Ltd" and "Acme-Ltd") is a problem row (masked where it matches a name); nothing is built for it.
- Before a client is built, its report files for the month from an earlier run are deleted (only
  `<client>_<month>_client.docx`, `_internal.docx` and the `_charts` folder), so old figures never stand beside a
  problem row. A failed client leaves nothing behind.
- Details show file names, not folder paths (a path in a user's own folder would otherwise be hidden by the leak
  check). A prompt leak in cloud or local mode is that client's "leak hit", not a run stop.
- SLA settings and notes files are matched by their contents (`client = "..."`; `Client:` and `Month:`), not by
  file name. Notes for other months in the same folder are ignored. Two files for one client = a problem.
- A client with a problem is not built and gets a row with the kind of problem, what to do, and the details:
  missing SLA settings, SLA settings problem, leak hit, figure mismatch, missing data, notes problem, history
  problem, client name problem, unexpected fault. The others carry on. The whole run stops only for something that
  affects everyone (the ticket, hours or names file, the month, the commentary setting); a commentary stop still
  writes the sheet.
- Notes headers are read as the single report reads them (any case, "# " comments, extra spaces).
- Built clients are "Ready", or "Ready - see remarks" (no notes for the month, no hours in the hours file,
  commentary sentences removed, model commentary not usable).
- The summary sheet `DIR/summary_<month>.xlsx` (and the same list printed) is leak-checked: a detail that would
  name someone is replaced by a note. Exit code 0 when no client has a problem, 1 otherwise.
- A missing SLA settings file stops that client (decision): without targets the service-level section and the
  risk list would be incomplete.

## Files the page remembers
- With "Remember ... for next month" ticked (the default), the page keeps a copy of each client's SLA settings file,
  branding file (with its logos) and the staff names list, in a folder of the user account
  (`%LOCALAPPDATA%\DeskScribe\remembered`, else `~/.local/share/deskscribe/remembered`; the option `--remember DIR`
  or the variable `DESKSCRIBE_REMEMBER` give another). The command lines (batch, report) do not use it.
- Only a file the strict reader accepts is remembered, and only when the files check succeeds.
- Next month, a client with tickets in the month and no new file gets the remembered one; with no names list chosen,
  the remembered list is used (the names found in the export are still added). A remembered client who is not in the
  export is named on the Clients screen and not built.
- A file that differs from the remembered one is used for this run; the Clients screen asks whether to replace the
  remembered one or keep it, and nothing is made until that is answered. The old one is replaced only
  once the reports are made. With "Remember" unticked the new file is
  used this time only.
- A remembered file that can no longer be read stops the check with the reason. So does a chosen SLA or branding file
  whose client cannot be told while one of that kind is remembered.
- The first screen lists what is remembered, where, and removes it. The names themselves are not shown. Removing does
  not delete the copies in earlier run folders.

## Making and editing the files in the page
- On the first screen, "SLA settings and branding for a client" opens a form for a client's name; each remembered
  SLA settings or branding file also has an Edit button. A save is always remembered (the "Remember" tick is
  about uploaded files).
- The same strict readers check the file before it is kept. A bad value stops with the reason, keeps what was typed
  and writes nothing. A logo chosen at that moment has to be chosen again.
- Targets are typed as percentages (an empty box is `"none"`), holidays as one `year: dates` line per year. A new
  SLA form starts with the example numbers of the command line's starting file and no holiday year.
- An existing file is replaced only by the button "Save and replace the remembered one", and not if it changed after
  the form was opened (the form then says so). With nothing changed, nothing is written.
- A save rewrites the file. Comment lines are kept only at its top. A setting the readers do not know is not dropped:
  the save stops and names it. A file that is not readable TOML cannot be edited here, and is left as it is.
- An uploaded logo is kept as `logos/logo` or `logos/provider_logo` (`.png` or `.jpg`) beside the branding file.

## Branding (Step 12)
- One TOML file per client (any file name): `python -m servicebrief.branding --client "<name>" --out FILE` writes a
  starting file (never overwrites). Only `client` is required; it must equal the report's client or the run stops.
  Keys: `display_name` (how the client is named on the cover and footer; default the client name), `provider_name`
  (the service provider), `logo`, `provider_logo` (paths relative to the file; PNG or JPEG), `main_colour`,
  `second_colour` (#RRGGBB), `template` (`standard` or `compact`).
- The reader stops on: an unknown key (named, with the nearest known key), a wrong type, an empty or multi-line name,
  a client mismatch, a colour that `charts.check_colours` rejects (its message is passed on), a template not in the
  list, a logo that does not exist, is not really a PNG or JPEG (the first bytes are checked, not the file name), is
  over 2 MB or over 4000 pixels a side, or that Pillow cannot open.
- Logos are re-encoded with Pillow to a fresh PNG in the run's work folder (`<charts folder>/branding/`) with no
  metadata (EXIF, PNG text chunks, colour profile names). Only that copy goes into the report; the original never does.
- Cover: provider logo and client logo (each at most 4 cm wide and 2 cm high), then "Monthly service review", the
  display name, the month, and `Prepared by <provider_name>` when given. Footer:
  `<provider_name> - ` before the usual text, with the display name instead of the client name.
- `main_colour`: Title, Heading 1 and Heading 2, the shading of every table's header row (white bold text when white on
  that colour has a contrast of at least 4.5 to 1, otherwise black), and the main chart series. `second_colour` is the
  second chart series. Both are passed to every chart function; without them no colour argument is passed at all.
- `compact`: margins 1.5 cm, Normal text 9.5 pt, charts 13 cm wide instead of 16; content and order unchanged.
  `standard` is the usual layout.
- Without a branding file the report is as before (same text, order, styles and tables).
- The display name, provider name and client name are text in the document, so the leak check covers them, and all
  three are on the list of organisation names the commentary prompt never sends to a model. Both copies get the same
  branding. `python -m servicebrief.report ... --branding FILE`.
- Many clients: `python -m servicebrief.batch ... --branding-dir D`. Files are matched by their `client = "..."`
  line, like the SLA files. A client with no file gets the usual look, and a remark "no branding file" (only when
  `--branding-dir` was given). Two files for one client, a file that is not readable, or a file the reader stops on
  is a problem row of the kind "branding problem" (the client's report is not built; the others carry on).
- Demo: `python tools/make_demo_branding.py` writes `data/demo/branding/<short>.toml` and made-up logos (coloured shapes
  with initials; no real company's logo); `python tools/build_demo_reports.py --branding` builds the demo reports with
  them (Lindenquell uses the compact layout).
- Added after the review: with a main colour, tables use plain grid lines (no theme-blue stripes), and the
  captions and the line under the title take the main colour. Display and provider names are at most 80
  characters, with no invisible formatting characters (such as a right-to-left override).

## PDF copies (Step 12)
- `--pdf` on the single report and on the many-clients run also makes `<name>_client.pdf` and
  `<name>_internal.pdf`, using LibreOffice (free; Word is not needed). The Word file stays the master; the PDF is
  LibreOffice's rendering of it (`servicebrief/pdf.py`).
- Each conversion runs headless with a fresh, throw-away LibreOffice profile and a 180 s limit (on time-out the
  whole process tree is stopped). The PDF must be a real PDF with pages, contain every number the Word file shows
  (body, tables, footer), and pass the leak check on its text and document properties. It is saved under a
  temporary name first. Any failure removes everything that run made for the client.
- An earlier run's PDFs for the same name are removed before building, so they never stand beside new Word copies.
  A PDF open in a viewer stops with "close it if it is open in a PDF viewer".
- No LibreOffice with `--pdf`: the run stops before anything is built, with how to install it
  (`winget install TheDocumentFoundation.LibreOffice`) or `DESKSCRIBE_SOFFICE` to point at it.
- Known limits: the number check is one way (a number added by the conversion would not be caught; LibreOffice
  does not add any); XMP metadata is not leak-checked (LibreOffice does not write it). Each PDF takes about
  15-30 s on a laptop.

## PowerPoint copies
- Off unless asked for: `--pptx` on the single report and the many-clients run, or the page's tick box. Also makes
  `<name>_client.pptx` and `<name>_internal.pptx` (`servicebrief/slides.py`, python-pptx). Neither LibreOffice nor
  PowerPoint is needed, and PDF copies are a separate choice.
- Each deck is made from the finished Word copy and from nothing else: the module never sees the tickets, hours,
  notes or settings. So the client deck holds only what the client Word copy holds.
- All of the Word copy goes in, in its order: cover, every paragraph and bullet (empty commentary boxes too), every
  table and chart, logos and footer, in its fonts and colours. A section starts a new slide; what does not fit goes on
  to a slide titled "... (continued)", with a table's header row repeated. Text is never shrunk. Not carried over:
  Word's page layout, including the "compact" branding template (slides always use the same margins and sizes).
- Checked before the deck gets its name: every word of the Word copy is on a slide, every text on a slide is a piece
  of the Word copy's text (plus "(continued)"), the pictures are the same, there are no speaker notes, and the leak
  check passes on every part of the file (slides, alt text, shape names, file properties, text inside pictures; a part
  it cannot read is a hit). Any failure removes everything that run made for the client.
- The file properties say "DeskScribe" as author and last editor; the empty template's thumbnail, printer settings and
  application properties are removed.
- Known limits: the room for text is estimated with a wider font than the report's, so some slides have space to
  spare; a short sentence or a commentary can land on a slide of its own. Looked at in LibreOffice, not in Microsoft
  PowerPoint.

## Spanish
- European Spanish (es-ES). **Not checked by a native speaker**; the internal copy of a Spanish report says so under
  "Cómo se redactó el comentario" (German has no such sentence).
- Every text of `wording_de.py` has its Spanish in `wording_es.py` (a test compares both with the code). The fixed-rule
  sentences are in `commentary_es.py`, the stricter number check in `numcheck_es.py` (`docs/number-check.md`).
- Numbers: decimal comma, a full stop between thousands from 1.000 upwards (1.416, not the "1416" or "1 416" some
  style guides prefer for four digits), a space before %. Months: "marzo de 2026"; chart months "mar 26"; business
  hours "lun-vie 08:00-18:00".
- Notes headings: `## Incidentes graves`, `## Acciones`, `## Riesgos`, `## Otros` (`--language es` writes that
  template).
- Left in English or as written, as in a German report: category, team, client and person-given texts (the export,
  notes and branding files are never translated), the reader's notes on how the export was read (the heading says
  they are in English), the word "uncategorised" for a ticket without a category, error details from deeper down,
  command-line and log messages, "SLA", "P1" to "P4", the units
  "min", "h" and "s", the model's name, "DeskScribe", the notes lines "Client:" and "Month:", and the page itself.

## Where the hours go (Step 14)
- Section 4a, after Backlog, in both copies: the elapsed-time note, the effort chart (share of elapsed time and of
  tickets per category, with the running total), the sentence on the top 10, the table by category (top 10, all
  other categories, total), quick and long tickets, and "The cost of reassignment" (chart and table). The
  internal copy adds "Automate next (internal)": the rule in words, the candidates table and the savings table.
  The section ends with the empty commentary box (no drafted commentary for it yet).
- Figures and rules: `docs/figure-definitions.md`, "Where the hours go". The report computes nothing itself;
  `delivery.py` does, from figures checked two ways.
- Category names come from the export: they are in the leak check (document text and chart labels), so a
  person's name used as a category stops the copy like any other leak.
- No ticket resolved in the month: one sentence, no charts. No reassignment counts: one sentence, no chart.
- German: every text through `tr()`; category names stay as exported.
- Real-data check: `tests/test_uci498_delivery.py` (needs `data/uci498/uci498.zip`) matches all 30 published
  per-category figures of delivery-analytics and its top-10 headline (69% / 79%).
