# Task 1: grader.js pure module + SW precache + script tag

**Status:** DONE

## Commit

SHA: `6a210a9` — feat(labs): grader.js pure checkpoint helpers + SW precache (afrilumen-v9)

## Test Summary

- `node --check static/js/labs/grader.js` ✓ (no output, exit 0)
- `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8033/static/js/labs/grader.js` ✓ (returned 200)

## Changes Made

1. **Created** `static/js/labs/grader.js` — Pure autograder module (window.AlGrader IIFE) with:
   - `normalizeOutput()` — cleans and normalizes cell output
   - `compareOutput()` — exact or substring match
   - `maxPoints()` — parses checkpoint points (default 1)
   - `isValidCheckpoint()` — validates assert/output checkpoint structure
   - `gradeOutput()` — grades output against expected, returns status/points/message
   - `summarize()` — aggregates cell results into pass/fail/earned/possible counts

2. **Updated** `templates/sw.js`:
   - Line 2: Bumped cache name from `afrilumen-v8` → `afrilumen-v9`
   - Line 14: Added `'/static/js/labs/grader.js',` to APP_SHELL precache list

3. **Updated** `templates/labs/index.html`:
   - Line 635: Added `<script src="{% static 'js/labs/grader.js' %}?v=1"></script>`
   - Line 636: Bumped `labs-app.js` version `?v=12` → `?v=13`

## Concerns

None. All deliverables verified and committed.
