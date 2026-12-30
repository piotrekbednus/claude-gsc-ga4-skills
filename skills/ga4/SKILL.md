---
name: ga4
description: Fetch Google Analytics 4 data (users, sessions, events, conversions, traffic sources, landing pages, countries, devices) for any of the user's GA4 properties, including the Google Workspace Marketplace listing, directly from Google's API. Use whenever a task needs GA4 or Google Analytics data, site traffic, sign-ups by source, or the Marketplace install funnel. For Google search queries and rankings use the gsc skill.
---

# Google Analytics 4

Read-only, Python standard library only. Works from any directory.

```bash
G=~/.claude/skills/ga4/scripts/ga4.py
python3 $G properties
python3 $G fields 123456789 --search source
python3 $G query 123456789 --days 28
python3 $G query 123456789 --metrics sessions --dimensions sessionSourceMedium --limit 50
python3 $G query 123456789 --start 2026-11-01 --end 2026-11-30 --dimensions date
python3 $G query 123456789 --metrics sessions,eventCount --dimensions sessionSourceMedium,eventName \
  --filter "eventName in session_start,sign_up,profile_completed"
```

## Choosing the property
Match the current repo's domain or product to the names in `properties` and use the
numeric id. Names can be close (example.com and example.co.uk), so ask if it
stays unclear. Marketplace listings are separate properties under the
account "Google Workspace Marketplace App Analytics".

## Options
- `--metrics`: default `sessions,totalUsers`. `--dimensions`: omit for totals.
  Look names up with `fields`; not every pair can be combined (Google returns HTTP 400).
- `--filter "dimension operator value"`: repeatable, combined with AND. Operators:
  contains, notContains, equals, notEquals, beginsWith, includingRegex, excludingRegex,
  in, notIn (comma-separated values). Letter case is ignored, also in regexes.
  Dimensions only, not metrics.
- `--limit`: default 1000; pages automatically. Sorted by the first metric, or by time
  when a time dimension is used.
- In zsh, `$VAR` holding several arguments is passed as one. Write the arguments out.

## Reading the data
- The default end date is 2 days ago, because newer data may be incomplete.
- **Never add up users across rows** (days, sources, pages): one person can be in several.
  Sessions can also repeat across `eventName` or `pagePath` rows. Take totals from a call
  without dimensions.
- For traffic sources use the session-scoped fields (`sessionSourceMedium`,
  `sessionDefaultChannelGroup`), not `source` / `medium`.
- Funnels: count `totalUsers` per event, not `eventCount`; events can fire twice.
- Dates follow the property's own time zone, shown as `timeZone`. Properties can differ.
- Check the `warning` field: possibly withheld rows, an "(other)" row, sampling, a cut-off list,
  dates for which Google no longer has all the data (details in `dataTruncationReasons`), or
  cost and revenue metrics the account may not see (`activeMetricRestrictions`).
- GA4 misses visitors who refuse tracking or block it. Take the number of accounts from
  the product's database; GA4 only shows how sources compare.
- For comparisons, use periods of equal length.

## Login problems
Credentials are in `~/.config/ga4` (client.json, token.json). Without a client.json there,
the one in `~/.config/gsc` is used. Never print them or copy them into a repo. On
`invalid_grant` or "Not logged in", run `python3 $G login` in the background and ask the
user to approve in the browser ("Google hasn't verified this app" is expected: Advanced,
then Go to). The app does not need Google's verification while only the user uses it. If
logins expire weekly, the app is back in "Testing": publish it at
https://console.cloud.google.com/auth/audience.
