---
name: gsc
description: Fetch Google Search Console data (clicks, impressions, CTR, average position by query, page, date, country, device, plus Google generative AI performance) and the index status of a URL for any of the user's sites, directly from Google's API. Use whenever a task needs Search Console or GSC data, organic search performance, rankings from Google, which queries or pages get traffic, performance in AI Overviews / AI Mode, or whether a page is indexed.
---

# Google Search Console

Read-only, Python standard library only. Works from any directory.

```bash
G=~/.claude/skills/gsc/scripts/gsc.py
python3 $G sites
python3 $G query sc-domain:example.com --days 28
python3 $G query sc-domain:example.com --dimensions query,page --limit 500
python3 $G query sc-domain:example.com --start 2026-11-01 --end 2026-11-30 --dimensions date
python3 $G query sc-domain:example.com --dimensions query --filter "page contains /blog/"
python3 $G query sc-domain:example.com --ai --dimensions page
python3 $G inspect sc-domain:example.com https://example.com/a https://example.com/b
```

## Choosing the site
Infer the domain from the current repo (config, README, sitemap, CNAME) and match it
to `sites` output. Use the identifier exactly as listed (`sc-domain:x` or
`https://x/`). Ask only if several properties plausibly match.

## Options
- `--dimensions`: date, query, page, country, device, searchAppearance (comma separated; omit for totals)
- `--type`: web (default), image, video, news, discover, googleNews
- `--filter "dimension operator value"`: repeatable, combined with AND. Operators:
  contains, notContains, equals, notEquals, includingRegex, excludingRegex
- `--ai`: generative AI features only. Not available by query, and has no average position.
- `--limit`: default 1000; pages through results automatically. Rows are sorted by clicks
  (by date for the date dimension).

## Reading the data
- Without `--end`, the period ends on the last day Google has finished processing.
  `complete_through` in the output names that day.
- `coverage` compares the rows shown with the total of the same request without
  dimensions. Quote its `total` as the total, never a sum of rows. A `share` well below 1
  means hidden queries or a `--limit` cut-off. With `page`, a share can
  exceed 1, because one search can show several pages, so 1 or more does not prove that
  nothing is missing. If the filters themselves hide data
  (a `query` filter, or `page` with `country` or `device`), that `total` is incomplete too.
- `ctr` is a fraction. A lower `position` is better.
- **Some breakdowns silently lose most of the data.** Google leaves rare queries out when
  `query` is used, and also when `page` is combined with `country` or `device`, whether as
  a dimension or a filter. The output then has a `warning` field. The loss can be
  well over half of the clicks.
  - Accurate totals: no dimensions, `date`, `country`, `device`, `country,device`, or a
    page filter with no other split.
  - Usually complete, but not guaranteed: `page` and `page,date`. Google may drop rows when
    grouping by page; `warning` says so when the rows add up to less than the total.
  - True page figures by country or device do not exist in the API. Report the page total
    and the country total separately, and say that the combined rows are a sample.
  - Hidden share of a page = its `page` total minus the sum of its `page,query` rows.
  - `--ai` data showed no such loss for `page,country`.
- Site totals come from a call without dimensions. Summing `page` rows gives more
  impressions, because one search can show several pages. Do not compare the two.
- For comparisons, use periods of equal length.

## Checking whether a page is indexed
`inspect` shows what Google has stored about each URL: index status (`coverageState`), last
crawl, the canonical Google chose against the one the page declares, and structured data
with its issues. It is not a live test, so a recent change shows only after the next
crawl. Google allows 2,000 checks a day per property. An `error` applies to that URL only.

## Login problems
Credentials are in `~/.config/gsc` (client.json, token.json). Never print them or copy
them into a repo. On `invalid_grant` or "Not logged in", run `python3 $G login` in the
background and ask the user to approve in the browser. If this happens weekly, the
Google Cloud app is still in "Testing": the user should publish it at
https://console.cloud.google.com/auth/audience and log in again.
