# DeskScribe

DeskScribe turns a service desk's ticket export into a monthly service review in Word (and PDF or PowerPoint), in English,
German or Spanish, with figures, charts and draft commentary. It is meant for IT service managers and managed service providers
with several clients.

It runs on your own computer. For each client it makes two copies: one for the client and one for internal use.

**The Spanish (European Spanish) has not been checked by a native speaker;** the internal copy says so too. Its number
check is stricter than the English and German ones: it removes any commentary sentence it cannot fully verify. The
page's own screens are in English, and Spanish export column names are not read.

**Status:** an early project, shared as it is. It has been built and tested with made-up data and small public or
trial samples, not used in production. It is not actively maintained. Check every figure before you send a report.

## Example report

The client copy for a made-up company, built from made-up data:

- English: [PDF](examples/example-report-english.pdf), [Word](examples/example-report-english.docx)
- German: [PDF](examples/example-report-german.pdf), [Word](examples/example-report-german.docx)

![The first three pages of the English example report](examples/preview.png)

## What it reads

CSV or Excel (`.xlsx`) exports from ServiceNow, Jira Service Management, TOPdesk, Freshservice and Zendesk (English
or German column names). If your columns differ, the page asks you to match them. Product names belong to their
owners; this project is not affiliated with any of them.

Datto Autotask PSA exports are read too (English column names only), but this is **untested with a real export**: it
was built from the vendor's public help pages. See `docs/ticket-format.md`.

An `.xlsx` file needs its tickets on one sheet. Old `.xls` files must be saved as `.xlsx` or CSV first, and the hours
file is still CSV only. See `docs/ticket-format.md`.

## Windows program

**There is no ready-made download yet.** The project has a GitHub Actions workflow
(`.github/workflows/windows-program.yml`) that builds a Windows program, tests it with made-up data and keeps it as a
zip, but it has not been run yet. It starts only by hand or for a version tag, and it publishes no release.

Once it has run: open the repository's "Actions" tab, choose "Windows program", open a successful run and download
`DeskScribe-windows` under "Artifacts". GitHub asks you to sign in for this, and keeps such files only for a limited
time. The download is a zip that holds `DeskScribe-windows.zip`; extract that one too.

Or build it yourself on Windows with Python 3.12 (this downloads the libraries listed in
`tools/program-requirements.txt`); the zip is then `out/exe/DeskScribe-windows.zip`:

```powershell
python tools/build_exe.py
```

The program is **not digitally signed**, so Windows may warn ("Windows protected your PC") or a company laptop may
block it. `docs/how-to-windows-program.md` (inside the zip as `HOW TO.txt`) says how to run it.

## Try it

Needs Python 3.12. In PowerShell, from this folder:

```powershell
pip install -r requirements.txt
```

Make some made-up data and settings:

```powershell
python tools/make_demo_data.py
```

```powershell
python tools/make_demo_sla.py
```

Build the reports for the three made-up clients:

```powershell
python -m servicebrief.batch --tickets data/demo/tickets.csv --month 2026-11 --names data/demo/staff_names.txt --sla-dir data/demo --out out/example --commentary rules
```

Or use the page in your browser:

```powershell
python -m servicebrief.page
```

Each client needs SLA settings, and can have branding. Make and edit them on the page ("SLA settings and branding
for a client", at the bottom of the first screen), or write the `.toml` files yourself.

If your export has each ticket's total waiting time (waiting for the customer, on hold), a client's SLA settings can
take it off the resolution times the tool works out. It is off unless you choose it; see
`docs/figure-definitions.md`.

(The Python package is called `servicebrief`, the project's first name.)

PDF copies need [LibreOffice](https://www.libreoffice.org/).

PowerPoint copies are optional too: tick "Also make PowerPoint copies" on the page, or add `--pptx`. Each deck is made
from the finished Word copy, so it says what that copy says and nothing else. They need no other program.

## Privacy

- Figures are calculated by the code. Commentary comes from fixed rules unless you choose a model.
- The page can remember each client's SLA settings and branding files, and the staff names list, so that next month
  needs only the ticket export. They are plain copies on your computer, in `%LOCALAPPDATA%\DeskScribe\remembered`
  (`~/.local/share/deskscribe/remembered` elsewhere; `--remember DIR` chooses another folder). Untick "Remember" to
  keep nothing, and see or remove them under "Files remembered on this computer". A different file replaces a
  remembered one only if you say so. The staff names list is personal data.
- A local model keeps everything on your computer.
- `--local-url` and `--model` point it at any OpenAI-compatible local server, such as Ollama or LM Studio.
  In the page, choose "Model on this laptop" and fill in the two boxes (empty boxes keep the defaults).
- The optional cloud commentary (needs your own `ANTHROPIC_API_KEY`, and costs money) sends the figures table, with
  its labels and the ticket type, channel and priority names, to Anthropic. See `docs/report-rules.md`.
- A leak check looks for names and other personal details before a report is written. It is a safety net, not a
  guarantee. Read each report yourself.

## Tests

```powershell
pip install -r requirements-dev.txt
```

Some tests need the made-up data first:

```powershell
python tools/make_demo_data.py
```

```powershell
python tools/make_demo_sla.py
```

```powershell
python tools/make_demo_sla.py --business
```

```powershell
python -m pytest
```

## More

- `docs/ticket-format.md`, `docs/hours-format.md`: input formats
- `docs/figure-definitions.md`: how each figure is worked out
- `docs/report-rules.md`, `docs/number-check.md`: what goes in a report and how numbers are checked
- `tools/build_exe.py` builds the Windows program; `tools/smoke_exe.py` tests the built one with made-up data

Much of the code was written with AI coding assistants.

## Ideas for anyone who picks this up

None of these are built or promised.

**Easier to use**

- A ready-made Windows download: the GitHub Actions workflow that builds it is added, but has not been run yet.

**Inputs and accuracy**

- Support more ticket tools, such as HaloPSA, ConnectWise or ManageEngine. Left out so far because no publicly
  documented export column names were found for them.

## Sample data and licence

Code: MIT, see `LICENSE`.

`tests/data/real/servicenow_uci498_sample.csv` is a sample of the "Incident management process enriched event log"
(UCI Machine Learning Repository, dataset 498, https://archive.ics.uci.edu/dataset/498; Amaral, Fantinato, Peres,
2018), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: one row per incident, and the
missing-value marker `?` written as an empty cell. `tests/data/real/README.md` has the details. Figures in
`tests/data/delivery_analytics_effort_by_category.csv` come from the author's earlier analysis of that same dataset.
These files are not covered by the MIT licence.
