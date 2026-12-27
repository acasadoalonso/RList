# FAI Gliding Ranking List — MCP server

A [FastMCP](https://gofastmcp.com) server that exposes the FAI/IGC gliding
**Ranking List REST API v0.23** (`https://rankingdata.fai.org/rest/api`) as MCP
tools. It runs in Docker and serves streamable HTTP at `http://<host>:9002/mcp`.

## Run

```bash
cp .env.example .env        # optional: edit settings / credentials
docker compose up -d --build
curl localhost:9002/health  # {"status":"ok"}
```

Without compose:

```bash
docker build -t rlist-mcp .
docker run -d -p 9002:9001 --name rlist-mcp rlist-mcp
```

## Connect a client

Claude Code:

```bash
claude mcp add --transport http rlist http://localhost:9002/mcp
```

Any other MCP client: point it at `http://localhost:9002/mcp` (streamable HTTP).
For stdio, run `MCP_TRANSPORT=stdio python server.py` (or
`docker run -i --rm -e MCP_TRANSPORT=stdio rlist-mcp`).

## Tools

| Tool | API function | Purpose |
|---|---|---|
| `get_standings` | `rlstandings` | World ranking, paged; `gender` = all/female/male/junior; `histdate` for historical standings |
| `list_snapshot_dates` | `getsnapshotdates` | Dates usable as `histdate` |
| `get_pilot` | `rlpilot?id=` | Public pilot profile |
| `search_pilots` | `rlpilot?partialFullname=` | Name search (see notes) |
| `get_pilot_photo` | `pilotimg` | Pilot photo, as an image |
| `get_competition_info` | `getcompinfo` | Competition details + rated pilots |
| `get_competition_results` | `getcompresult` | Overall results with daily scores |
| `get_championship` | `getchampionshipcomps` | Championship details (`what="champ"`) or its classes (`what="comp"`) |
| `list_championships_and_competitions` | `getchampandcomps` | Championships of a year; `missing_results_only` |
| `list_championships_for_country` | `champlistforcountry` | Championship names in a country |
| `list_countries` | `rlcountries` | Countries and IOC codes |
| `get_country_scores` | `getcountryscores` | Country ranking for a year |
| `get_statistics` | `stats` | Overall counts |
| `get_championship_counts_per_year` | `getchampandcompstats` | Championships/competitions per year |
| `get_news` | `news` | News feed |
| `get_system_status` | `getsystemstatus` | Last scheduled DB job run |
| `get_pilot_full` * | `rlpilotfull` | Full profile with all results |
| `list_pilots_in_country` * | `pilotsInCountry` | Pilots of a country |

\* Registered only when credentials are configured.

All tools are read-only. The API's write/admin functions (`setnewuser`,
`setuserprofile`, `setnewuserprofile`, `setrlimage`, `setnewpassword`,
`setamsnewchampionship`), user lookups (`lookup*`) and PayPal transaction
functions are deliberately **not** exposed.

## Configuration

| Variable | Default | |
|---|---|---|
| `RL_API_BASE_URL` | `https://rankingdata.fai.org/rest/api` | Upstream API |
| `RL_API_TIMEOUT` | `30` | Seconds |
| `RL_API_USER` / `RL_API_PASSWORD` | — | Basic auth for protected functions |
| `RL_API_TOKEN` | — | Bearer token (used instead of Basic if set) |
| `MCP_TRANSPORT` | `http` | `http`, `sse` or `stdio` |
| `MCP_HOST` / `MCP_PORT` | `0.0.0.0` / `9001` | Listen address |
| `LOG_LEVEL` | `INFO` | |

## Notes on the live API (checked 2026-12-27)

- The API answers HTTP 200 even for errors; the server turns
  `status_message: "Error: ..."` into a tool error and "Data Not Found" into an
  empty result.
- `getchampionshipcomps` needs a lowercase `champid` parameter, not `champID`
  as the PDF says.
- Historical standings work through `rlstandings?histdate=`; the separate
  `getrlhistoricalstandings` function returns nothing, so it is not used.
- `rlpilot?partialFullname=` returned no matches for anonymous calls.
- `getchampandcomps` was failing on the server side ("No space left on device").
