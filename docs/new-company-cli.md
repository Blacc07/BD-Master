# New-company discovery CLI

The new-company research stages are available through the main BD Master command.

## Find explicit domain mentions

Dry-run (default; no candidate records are written):

    python -m bd_master new-company-domains scan --db bd_master.sqlite3

Limit to one pipeline:

    python -m bd_master new-company-domains scan --pipeline market_making_hft --db bd_master.sqlite3

Persist unreviewed, non-qualifying candidates:

    python -m bd_master new-company-domains scan --persist --db bd_master.sqlite3

List persisted candidates:

    python -m bd_master new-company-domains list --db bd_master.sqlite3

## Inspect one candidate homepage

Dry-run (default):

    python -m bd_master research-new-company-domain 12 --db bd_master.sqlite3

Persist the fetched page as an unreviewed, non-qualifying observation:

    python -m bd_master research-new-company-domain 12 --persist --db bd_master.sqlite3

Candidate IDs are returned by the scan/list command. Homepage fetching uses the
existing bounded first-party fetcher. Neither a domain mention nor a reachable
homepage proves company identity. These records cannot qualify or submit a lead.
