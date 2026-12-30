# Google Search Console and GA4 skills for Claude Code

Two small [Claude Code](https://claude.com/claude-code) skills that let Claude read your
own Google data and answer questions such as "which pages lost clicks last month?" or
"which sources bring sign-ups?".

| Skill | Reads |
|---|---|
| [`gsc`](skills/gsc) | Search Console: clicks, impressions, CTR and position by query, page, country, device and date. Also the index status of a URL |
| [`ga4`](skills/ga4) | Google Analytics 4: users, sessions, events, sources and landing pages |

- **Direct.** The scripts call Google's official APIs from your computer. No third-party connector.
- **Read-only.** They ask only for the `webmasters.readonly` and `analytics.readonly` scopes.
- **No dependencies.** One Python file per skill, standard library only.
- **Honest about gaps.** Google silently leaves rows out of some reports. The output carries
  a `warning` when that happens, so partial rows are not mistaken for totals. `gsc` also
  shows what share of the clicks the rows cover, and ends on the last complete day.

What the scripts print is read by Claude, so that data is sent to Anthropic like the rest
of your conversation.

## Install

You need Python 3.9 or newer.

```bash
git clone https://github.com/piotrekbednus/claude-gsc-ga4-skills.git
mkdir -p ~/.claude/skills
cp -R claude-gsc-ga4-skills/skills/gsc claude-gsc-ga4-skills/skills/ga4 ~/.claude/skills/
```

## Connect your Google account

You create your own Google Cloud OAuth client, so nobody else is involved. It is free.

1. Create a project in the [Google Cloud console](https://console.cloud.google.com/).
2. Enable the APIs you need:
   - for `gsc`: [Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com)
   - for `ga4`: [Analytics Data API](https://console.cloud.google.com/apis/library/analyticsdata.googleapis.com)
     and [Analytics Admin API](https://console.cloud.google.com/apis/library/analyticsadmin.googleapis.com)
3. Set up the [consent screen](https://console.cloud.google.com/auth/overview) with the
   audience "External", then publish the app on the
   [Audience page](https://console.cloud.google.com/auth/audience). In "Testing", the login
   expires every 7 days.
4. Create an [OAuth client](https://console.cloud.google.com/auth/clients) of the type
   **Desktop app** and download its JSON file.
5. Save the file and log in:

```bash
mkdir -p -m 700 ~/.config/gsc
mv ~/Downloads/client_secret_*.json ~/.config/gsc/client.json
chmod 600 ~/.config/gsc/client.json

python3 ~/.claude/skills/gsc/scripts/gsc.py login
python3 ~/.claude/skills/ga4/scripts/ga4.py login
```

`ga4` uses the same client file unless you put another one in `~/.config/ga4/client.json`.

Google may warn that it has not verified the app. That is expected, because the app is
your own: choose **Advanced**, then **Go to ...**. You do not need to submit it for
verification while only you use it.

## Use

Ask Claude in plain words, or type `/gsc` or `/ga4`. The scripts also work on their own:

```bash
python3 ~/.claude/skills/gsc/scripts/gsc.py sites
python3 ~/.claude/skills/gsc/scripts/gsc.py query sc-domain:example.com --dimensions page
python3 ~/.claude/skills/gsc/scripts/gsc.py inspect sc-domain:example.com https://example.com/
python3 ~/.claude/skills/ga4/scripts/ga4.py properties
python3 ~/.claude/skills/ga4/scripts/ga4.py query 123456789 --dimensions sessionSourceMedium
```

All options are in each skill's `SKILL.md`.

## Remove access

Delete `~/.config/gsc` and `~/.config/ga4`, then remove the app from your
[Google Account connections](https://myaccount.google.com/connections).

## About

Made by the developer of [Remindlo](https://www.remindlo.co.uk) (SMS and email reminders
for service businesses) and [Scanlo](https://scanlo.io) (trackable QR codes). Shared as is,
without support. Not affiliated with Google or Anthropic.

[MIT licence](LICENSE)
