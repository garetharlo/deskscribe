# DeskScribe: How to Run the Windows Program

## 1. What DeskScribe is

DeskScribe turns a ticket tool's CSV or Excel (.xlsx) export into monthly client reports in Word (both a client copy and an internal copy), in English, German or Spanish, on this computer only. It works with exports from ServiceNow, Jira Service Management, TOPdesk, Freshservice, and Zendesk. Datto Autotask PSA is also listed, but it is untested with a real export.

## 2. Getting started

1. Save DeskScribe-windows.zip to a folder you own, such as your Documents folder.
2. Right-click the zip file and choose "Extract All". Do not run the program from inside the zip file.
3. Open the extracted DeskScribe folder.
4. Double-click DeskScribe.exe.

Keep the whole DeskScribe folder together: the program needs the "_internal" folder next to it, so do not move
DeskScribe.exe on its own (make a shortcut instead). Nothing is installed: to remove the program, delete the folder.
The first start can take 10 to 20 seconds.

## 3. The Windows warning

The Windows program is not digitally signed yet, so Windows may show "Windows protected your PC".

1. Only continue if you got the zip file from a source you trust, or built it yourself.
2. Click "More info", then click "Run anyway".
3. On a company laptop, it may be blocked completely. If so, ask your IT team to allow it, or try it on another computer. Do not turn off any security setting yourself.

## 4. Using it

When DeskScribe.exe starts, a black window opens. Keep that window open while you work, because it is the program. Your browser should open automatically to:

    http://127.0.0.1:8531/

If the browser does not open, copy that address from the black window and paste it into your browser.

The steps along the top of the page show where you are: Your files, Clients, Reports ready.

1. Your files
   - Box 1, "The ticket export": choose your CSV or .xlsx export file, the ticket tool, the month, and whether the export's
     column names are in English or German (look at its first line: "Priority" is English, "Priorität" is German).
   - Box 2, "Settings for each client": the SLA settings files (.toml), one per client (a client without one is not
     built), and, if you have them, the service manager's notes files (.txt). After the first month, choose no file
     here: the remembered ones are used (see section 5).
   - Box 3, "The reports": the report language, who writes the commentary (fixed rules, leave empty, the model on
     this laptop, or Claude in the cloud), and whether to also make PDF or PowerPoint copies.
   - "More options" (click to open): a staff names list for the leak check, words that are not people, branding files
     and logos, an hours file, and "Ask the column questions again". Most months you will not need these.
   Then click "Check the files".

No SLA settings or branding file yet? At the bottom of the first page, open "SLA settings and branding for a
client", type the client's name exactly as it is in the export, and fill in the form. What you save is
remembered, so choose no file for it. Remembered files have an Edit button.

2. Match your columns (only if needed)
   This appears only if your export does not fully match the tool's usual columns, dates, time zones or values (or
   if you ticked "Ask the column questions again"). Answer the questions and click "Save my answers and continue".
   Your answers are saved for next month.

3. Clients
   Shows how many ticket rows were read and the clients found for the month. A client without an SLA settings file
   is marked in yellow. Untick any client you do not want, then click "Make reports".

4. Reports ready
   Three boxes count the reports that are ready to send, ready but worth a look, and with a problem. Click
   "Download everything (zip)", or use the "Client copy" and "Internal copy" buttons next to each client. A problem
   comes with "What to do" in plain words.

## 5. Where the files go

Each run creates a new folder under:

    Documents\DeskScribe\runs

No run is ever deleted or overwritten.

So that next month needs only the ticket export, the page keeps copies of the SLA settings files, the branding files
and the staff names list (personal data) on this computer, in:

    %LOCALAPPDATA%\DeskScribe\remembered

Untick "Remember ... for next month" to keep nothing. To see or remove what is kept, open "Files remembered on this
computer" at the bottom of the first page. A file that differs from a remembered one only replaces it if you say so.
Deleting the DeskScribe program folder does not delete these files.

## 6. PDF copies

Word copies never need any extra software. PDF copies need LibreOffice (free) installed on the computer. If you do not have LibreOffice, leave the PDF box unticked.

PowerPoint copies ("Also make PowerPoint copies") need nothing extra. Each deck is made from the Word copy and says what
it says.

## 7. What leaves the computer

The page only listens on this computer (127.0.0.1). Nothing leaves your computer unless you choose "Claude (cloud)" for commentary (which requires ANTHROPIC_API_KEY to be set on the computer). In cloud mode, only the figures table (numbers with their labels, ticket types, channels, and priorities) is sent. Client names, team names, people, ticket text, and staff hours or absences are never sent.

## 8. Stopping

Close the black window, or click inside it and press Ctrl+C.

## 9. Command lines for later

To run commands without the browser, open a PowerShell window in the DeskScribe folder and run --help on any command:

    .\DeskScribe.exe batch --help
    .\DeskScribe.exe columns --help
    .\DeskScribe.exe report --help

## 10. If something goes wrong

- If the page stops, it explains the problem in plain words and tells you what to fix.
- If the black window says it cannot listen on 127.0.0.1:8531 (port already in use), another copy of DeskScribe is already open. Close the other copy, or open PowerShell in the DeskScribe folder and start it on another port:

    .\DeskScribe.exe page --port 8532
