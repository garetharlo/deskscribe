# Real export samples (public data only)

`servicenow_uci498_sample.csv`: 52 incidents from the "Incident management process enriched event log" (UCI
Machine Learning Repository, dataset 498, https://archive.ics.uci.edu/dataset/498, licence CC BY 4.0; Amaral,
Fantinato, Peres, 2018). A real, anonymised ServiceNow export: one row per incident = its last event, all 36 columns
as published. The only change: the dataset's missing-value marker `?` is written as an empty cell, as a ServiceNow
CSV export writes it. Picked with a fixed seed (Step 16): 40 closed phone incidents plus every other contact type.

`jira_cloud_trial_sample.csv`: a real "CSV - all fields" export (Jira's issue search, Export) from a free Jira
Service Management trial site set up for this project on 26 Nov 2026: 9 made-up tickets, 2 made-up organisations.
The only change: the site owner's name and account id are replaced by "Demo Agent" and a zero id. What it showed:
issue types are written "[System] Incident" / "[System] Service request"; statuses include "Completed",
"Work in progress", "Waiting for customer"; the SLA columns hold clock times ("36:00"); there is no "Component/s" or
"Labels" column when none are used; a new site has no resolutions, so finished tickets have an empty "Resolved".
