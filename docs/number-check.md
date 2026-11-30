# The number check (Step 10)

Every sentence of commentary - written by a cloud model, the local model, or the built-in rules - passes this
check before it goes into a report. A sentence whose numbers are not all backed by the figures table is removed
and listed (with the reason) in the internal copy. The check never changes a sentence; it keeps it or removes it.

Code: `servicebrief/numcheck.py`. Tests: `tests/test_numcheck.py` (Claude), `tests/test_numcheck_agy.py` (AGY) and `tests/test_numcheck_review.py`
(the faults the review found).

## The API

```python
from servicebrief.numcheck import Fact, check_sentence, check_text, CheckResult

Fact(key: str, value: float | int, unit: str, label: str = "")
check_sentence(sentence: str, facts: list[Fact], lang: str = "en", allowed_phrases=()) -> list[str]
check_text(text: str, facts: list[Fact], lang: str = "en", allowed_phrases=()) -> CheckResult
CheckResult.kept: str                                # the sentences that passed, joined with one space
CheckResult.removed: list[tuple[str, list[str]]]     # (sentence, reasons) for every removed sentence
```

`check_sentence` returns the reasons a sentence fails; an empty list means it passes.
`check_text` splits a paragraph into sentences (at `.`, `!`, `?` followed by a space and a capital letter or the
end, never inside a number such as `85.3` or `1.416`) and checks each one.

### Fact units

| unit | value means | example fact | example text that matches |
|---|---|---|---|
| `count` | a whole number of things | opened = 1416 | "1,416 tickets" |
| `count_change` | signed change of a count | opened change = +97 | "up 97", "97 more" |
| `pct` | a level in percent (85.3 = 85.3%) | resolution SLA met = 85.3125 | "85.3%" |
| `pts` | signed change of a percent level, in points | SLA change = -2.4 | "down 2.4 points" |
| `change_pct` | signed relative change in percent | opened change = +7.36 | "up 7.4%", "7% more" |
| `hours` | hours | median resolution = 12.46 | "12.5 hours" |
| `days` | days | sick days = 3 | "3 days" |

Facts hold the exact values (not rounded); the check does the rounding.

## Rules

1. **Every number must match a fact.** A number in the sentence passes when a fact of a fitting unit, rounded to
   the number of decimals written, equals it. "85.3%" passes for 85.3125; "85%" passes for 85.3125; "85%" fails
   for 85.6 (that rounds to 86). Round-half-up and round-half-even on the decimal value are accepted (85.25 may be
   "85.3" or "85.2"), and so is the way the report's own tables print the figure (85.35 is held by the computer as
   85.3499... and printed "85.3", so both "85.3" and "85.4" pass). Whole counts must be exact: "1,400 tickets" fails for 1,416 unless an approximation word is used
   (rule 4).
2. **Which units fit.**
   - A number followed by `%`, `percent`, `per cent`, `Prozent` is a percentage: it matches `pct` facts, or
     `change_pct` facts when it is written as a change (rule 3).
   - A number followed by `points`, `pts`, `percentage points`, `Prozentpunkte`, `Punkte` matches `pts` facts.
   - A number followed by `hours`, `hour`, `h`, `Stunden`, `Std.` matches `hours` facts; `days`, `day`, `Tage`,
     `Tagen` matches `days` facts.
   - Any other number matches `count`, `count_change`, `hours` or `days` facts.
3. **Changes and their direction.** A number is a change when a direction word comes just before it
   (`up`, `down`, `rose`, `rise`, `increased`, `decreased`, `grew`, `fell`, `dropped`, `declined`, `by`;
   German `um`, `gestiegen`, `gesunken`, `Anstieg`, `Rückgang`, `plus`, `minus`) or just after it (`more`, `fewer`,
   `less`, `higher`, `lower`, `up`, `down`; German `mehr`, `weniger`, `höher`, `niedriger`), and the number is not
   introduced by `to`/`from` (German `auf`/`von`), which make it a level. A change matches only change facts
   (`count_change`, `change_pct`, `pts`) by size, and when the direction word has a sign (up/rose/more ... is
   plus, down/fell/fewer ... is minus) the fact's sign must agree. "Down 2.4 points" for a fact of +2.4 fails
   ("a change in the wrong direction"), and so does a signed word for a change of 0. `by` and `um` carry no sign;
   the sign then comes from a signed word one or two words further back ("fell by 2.4 points") or just after the
   number ("um 2,4 Prozentpunkte gesunken": `gestiegen`, `gesunken`, `gefallen`, `zurückgegangen`, `abgenommen`,
   `zugenommen` count after the number too). A written `+` or `-` (`+97`, `-7.4%`) also makes a number a change
   with that sign.
4. **Approximation words** just before a number loosen rule 1: `about`, `around`, `roughly`, `approximately`,
   `some`, `nearly`, `almost`, `close to`, `just over`, `just under`, `over`, `more than`, `above`, `under`,
   `less than`, `below`, `fewer than`; German `etwa`, `rund`, `ungefähr`, `ca.`, `fast`, `knapp`, `beinahe`,
   `über`, `mehr als`, `unter`, `weniger als`.
   - `about`-type words (about, around, roughly, approximately, some, close to, etwa, rund, ungefähr, ca.): the
     fact is within 5% of the number. ("Within N%" always means N% of the number as written, for percentages too:
     "about 80%" allows 76% to 84%.)
   - `over`-type (over, more than, above, just over, über, mehr als): the fact is above the number and within 10%.
   - `under`-type (under, less than, below, fewer than, unter, weniger als): the fact is below the number and
     within 10%.
   - `almost`-type (nearly, almost, just under, fast, knapp, beinahe): the fact is below the number (or equal) and
     within 5%.
   An approximation word and a direction word can stand together ("down about 100"): both apply.
5. **Multiples.** `doubled`, `twice as many`, `twice as high`, `verdoppelt`, `doppelt so` need a `change_pct`
   fact between +90 and +110; `tripled`, `verdreifacht` between +190 and +210; `halved`, `halbiert` between -55
   and -45 (the ends included). Other forms of the words count too (`doubles`, `halving`, `verdoppelte`).
6. **Number words** count as numbers: English `two` to `twelve`, German `zwei` to `zwölf` (matched like a plain
   number); `half`/`Hälfte` = 50%, `a third`/`one third`/`Drittel` = 33.3%, `a quarter`/`one quarter`/`Viertel` =
   25%, each matching a `pct` fact within 3 points. `one`/`ein`/`eins` are not checked (too common in ordinary words).
7. **Number formats.** English: `1,416`, `1416`, `85.3`, `-2.4`, `+97`, `−2.4` (the minus sign). German (`lang="de"`):
   `1.416` and `1'416` and `1 416` (also with a narrow or non-breaking space) are 1416 (spaces as thousands
   separators are read in German only); `85,3` is 85.3; the
   `%` may follow after a space (`85,3 %`). In German text `1,416` is one point four one six, not 1416, so it
   fails against a count of 1416. Swiss apostrophes (`1'416`, `1’416`) are accepted in both languages.
8. **Not checked (ignored):** priority names `P1` to `P4`; `Figure 3`, `Table 2`, `Abbildung 3`, `Tabelle 2`;
   a month with its year (`October 2026`, `Oktober 2026`, `2026-10`, `10/2026`); a 4-digit year 1990-2099 written
   without a separator and with no unit and no "tickets" after it ("2026 tickets" is checked as a number; the
   figures table writes counts with separators, 2,026 or 2.026, so a bare 2026 is a year); `24x7`, `24/7`; and any phrase in `allowed_phrases` (the
   report passes the ageing bucket names such as `1-3 days` and `over 30 days`, and the business hours such as
   `Mon-Fri 08:00-18:00`; matched without regard to capitals).
9. **Dates are flagged.** A day date (`15 October`, `October 15`, `15th`, `15.10.2026`, `2026-10-15`,
   `15/10/2026`, `1. Oktober`, and in German `15.10.`) is not in the figures, so the sentence fails ("names a date").
   Sentences are never split after `1.` or `15.10.` in German, nor after `ca.`, `Std.`, `z.B.`, `e.g.` and similar
   abbreviations; a line break counts as a space.
10. **Measure and direction (best effort).** When a sentence names exactly one measure (opened, resolved,
    backlog/open tickets, resolution SLA, response SLA, and their German words) and a signed direction word but
    no number, the measure's change fact must have that sign; "Fewer tickets were opened" when opened rose fails.
    The fact keys are `opened.change`, `resolved.change`, `backlog_end.change`, `sla_resolution.change_pts` and
    `sla_response.change_pts`; the words are in `MEASURES` in the code. When the fact is missing the rule says
    nothing. Ignored tokens (rule 8) do not count as numbers here.
11. **From and to.** When a sentence has one pair "from X to Y" (German "von X auf Y") and its direction words all
    point one way, they must agree with X and Y: "Open tickets rose from 498 to 182" fails.

12. **The right measure and month (added after the review).** Each fact has a topic: its measure (opened,
    resolved, backlog, resolution or response SLA, first-contact, reopened, reassigned, resolution time, hours,
    overtime, absence, the year view), and where it has one its priority, ticket type, channel, ageing bucket or
    month. When a sentence names measures, priorities, types, channels or months, a number may only match a fact
    with that topic: "Tickets resolved rose by 39" fails when 39 is the opened change; "P1 had 16 tickets" fails when
    16 is P2. A fact whose measure the check does not know is not limited this way.
    - Last month's figures (`.before`) match only when the sentence says so: "from", "von ... auf", or a last-month
      phrase ("last month", "im Vormonat") next to the number. "The median was 22.97 hours" fails when 22.97 is last
      month's; "86.9%, compared with 85.1% last month" passes and the swapped sentence fails.
    - Target figures (`target.*`) match only next to "target" or "Ziel".
13. **Better and worse.** "improved", "better", "verbessert", "besser" and "worse", "deteriorated",
    "verschlechtert", "schlechter" take their sign from the measure named: better is up for SLA met, first-contact
    and resolved; down for the backlog, reopened, reassigned and resolution times. With no measure, or one of each
    kind, they carry no sign. The measure carries over to the next part of the sentence ("Tickets opened were 275,
    unchanged from last month"). "is", "was", "lag" before a number make it a level ("Response SLA was 81.0%, up
    from 86.6%" is read as a level of 81.0 coming from 86.6, and fails because 86.6 to 81.0 is down). "25 is down
    from 32" is a level; "39 below last month" is a change of -39.
14. **Target claims.** "met", "missed", "above", "below target" (German "erreicht", "verfehlt", "über", "unter dem
    Ziel") are checked against the SLA figure and its target: a claim the figures contradict fails; a claim about a
    priority with too few tickets fails ("too few tickets to say"); a claim about a priority with no target set
    fails; "every priority" or "all priorities" fail when any one missed or had too few tickets; "the other
    priorities" fail when any other one missed.
15. **No and zero.** "no tickets ...", "zero", "null", "kein" count as 0 and need a fact of 0 for the measure
    named ("No tickets were reopened" fails when 13 were). Number words above twelve ("twenty", "zwanzig") are
    flagged: the model is told to write numbers in digits.

Changes to earlier rules after the review: rule 4's approximations are tighter for percentages and points - about
is within 1 point (0.5 for small values), over/under within 2 points, almost within 2 points below ("about 90%"
fails for 86.9%). Rule 3's word lists now also hold "shrank", "dipped", "climbed", "expanded", "wuchs", "erhöht",
"nahm ... ab" / "nahm ... zu", "ging ... zurück", "under/over last month" and the unit "pp". Rule 11's "von X auf Y"
needs both words; "Ziel von 90 %" is not a "from".

A sentence without numbers and without a checkable direction is kept: the check cannot judge words.

## Spanish (`lang="es"`, `servicebrief/numcheck_es.py`)

Spanish does not use the rules above as they stand. It is stricter: a sentence is kept only when the check understands
all of it, and anything it cannot prove removes it. Tests: `tests/test_numcheck_es.py`. Not checked by a native
speaker, and not yet tried against a real model's answers.

- **Words:** every word must be on the list in the code. Unknown words (opinions, causes, "la mayoría", "excelente",
  future tenses) remove the sentence.
- **Numbers:** `1.416`, `1416` or `1 416`, decimal comma, `85,3 %`; "puntos" are changes in points. "cero" and "dos"
  to "doce" are read, "un ticket" is 1, "ningún ticket" is 0. Larger number words, fractions, multiples ("la mitad",
  "el doble", "se duplicó"), "al menos", ranges and dates remove the sentence. A bare year is checked as a number.
- **One thing at a time:** a part of a sentence (cut at commas, brackets, "y", "pero", "frente a") may speak of one
  measure only. "tickets abiertos" are tickets opened; "tickets pendientes" are those still open. "SLA" alone is not
  enough. A priority, type or channel carries on into the next part unless it says "general".
- **Last month:** its figures match only when the sentence says so next to them; this month's figures and changes
  never match a sentence about what "el mes anterior" did.
- **Directions:** "subió", "bajó", "más", "menos", "mejoró", "sin cambios" and the like must be proved by the
  measure's change, by "de X a Y", or by a checked change figure. A change must say which way it went. Comparisons
  are only understood with last month: not "más que P1" or "más que en septiembre".
- **Claims:** "por debajo / por encima de su objetivo" and "cumplió su objetivo" are checked against the figure and
  its target (equal counts as met, not as above); resolution or response must be clear. "El tipo de ticket más
  frecuente", "el canal más utilizado", "la prioridad con más tickets nuevos" must be the largest. Other "most/least",
  "todos", "ningún" and negations are removed.
- **Nothing to check** (no number, direction, claim): removed.
- Known limits: as in the other languages, a number is accepted when a figure of the right topic rounds to it ("1 día"
  passes for 0,5 days), and two figures of the same topic with the same value cannot be told apart. Many good
  sentences with unusual wording are removed; the internal copy lists each with its reason.

## Known limits

- A number can match an unrelated fact that happens to have the same value ("3 tickets" passes if any count is 3).
  Commentary is checked per report section against that section's facts only, which narrows this.
- "improved" and "worsened" have no sign when the sentence names no measure, or measures of both kinds.
- A plain number that is a level may match a change fact of the same size ("97 tickets" passes if a change is +97).
- A count written without a separator that looks like a year ("2026 were opened") is not checked; the model is
  told to write numbers as the table shows them, with separators.
- Removals on the safe side (a good sentence removed): "1st line support" and "In October 12 tickets ..." are read as dates; "half an hour" needs a percent near 50.
  Each is listed in the internal copy with its reason, so the service manager can put it back by hand.
- Safe-side removals seen in the review: "versus 236 in September" (a last-month figure without a last-month word
  next to it), "improved by 1.7%" when the fact is in points.
- Not caught: "Opened tickets improved by 39" (opened has no better direction); "P3 had 126 and P4 had 126" when
  only one has 126 and both priorities are in the section; "There were no P1 tickets" when some other P1 figure
  is 0 by chance.
