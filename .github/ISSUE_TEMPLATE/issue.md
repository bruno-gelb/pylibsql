---
name: Issue
about: Anything to fix or build in pylibsql
---

<!--
The title follows the subject line rules of https://cbea.ms/git-commit/:

- imperative mood: it completes «If done, this issue will ...» («Map SQLITE_BUSY to OperationalError», not «Error
  mapping for SQLITE_BUSY»)
- 50 characters or fewer
- starts with a capital letter («pylibsql» stays lowercase)
- no period at the end

Labels: one `impact:` and one `effort:`, matching the Impact section, and a type (`enhancement`, `bug`,
`documentation`).
-->

## Impact

<!-- High, Medium or Low, then who gains and how: which users (sqlite3 code moving to a server, SQLAlchemy apps,
everyone), how often, and how much it moves (a crash avoided, a sqlite3 behavior matched, a round trip saved). For
example: "**High**: every SQLAlchemy app. Alembic's batch mode fails on any table another one refers to." Then a
rough effort guess: low (a sitting or two), medium (a few days) or high (a week or more, or big unknowns). -->

## What

<!-- The problem or the feature. For a bug: the code, what happened, and what stdlib sqlite3 does with the same
code. -->

## Done when

<!-- What has to pass or work for this to be closed: the tests, against which backends. -->
