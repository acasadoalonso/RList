"""FastMCP server for the FAI Gliding Ranking List REST API (v0.23).

API documentation: "Ranking list REST api v.0.23" (LRB TECH).
Base URL: https://rankingdata.fai.org/rest/api/<function>

Every function is an HTTP GET. The API wraps results as:
    {"status": 200, "status_message": "Data Found" | "Data Not Found" | "Error: ...",
     "numRecords": N, "data": ..., [pagination fields]}
It answers HTTP 200 even for errors and unknown functions, so this server
checks ``status_message`` itself.
"""

from __future__ import annotations

import logging
import os
from datetime import date
from typing import Annotated, Any, Literal

import httpx
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.utilities.types import Image
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

log = logging.getLogger("rlist-mcp")

# --------------------------------------------------------------------------- #
# Configuration (environment variables)
# --------------------------------------------------------------------------- #
BASE_URL = os.getenv("RL_API_BASE_URL", "https://rankingdata.fai.org/rest/api").rstrip("/")
TIMEOUT = float(os.getenv("RL_API_TIMEOUT", "30"))

# Optional credentials for the functions the API protects (since v0.13/v0.22).
# Basic auth (user + password) or a Bearer token; Bearer wins if both are set.
RL_USER = os.getenv("RL_API_USER")
RL_PASSWORD = os.getenv("RL_API_PASSWORD")
RL_TOKEN = os.getenv("RL_API_TOKEN")
HAS_AUTH = bool(RL_TOKEN or (RL_USER and RL_PASSWORD))

READ_ONLY = {"readOnlyHint": True, "openWorldHint": True}

mcp = FastMCP(
    name="FAI Gliding Ranking List",
    instructions=(
        "Tools for the FAI/IGC gliding pilot ranking list (rankingdata.fai.org). "
        "Use get_standings for the world ranking (paged, rank 1 first; filter by "
        "gender/junior, or pass a snapshot date from list_snapshot_dates for "
        "historical standings). Use get_pilot for one pilot by ranking-list ID "
        "(pilotid), get_competition_info / get_competition_results with a compid "
        "(the 'lastcomp'/'compid' fields in standings), and list_countries for "
        "the three-letter IOC country codes the API expects."
    ),
)

_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        headers = {"Accept": "application/json", "User-Agent": "rlist-mcp/1.0"}
        auth = None
        if RL_TOKEN:
            headers["Authorization"] = f"Bearer {RL_TOKEN}"
        elif RL_USER and RL_PASSWORD:
            auth = httpx.BasicAuth(RL_USER, RL_PASSWORD)
        _client = httpx.AsyncClient(
            base_url=BASE_URL, headers=headers, auth=auth, timeout=TIMEOUT,
            follow_redirects=True,
        )
    return _client


async def _get_raw(function: str, params: dict[str, Any] | None = None) -> httpx.Response:
    clean = {k: v for k, v in (params or {}).items() if v is not None}
    try:
        resp = await _http().get(f"/{function}", params=clean)
    except httpx.HTTPError as exc:
        raise ToolError(f"Ranking list API unreachable ({function}): {exc}") from exc
    if resp.status_code == 401:
        raise ToolError(
            f"'{function}' needs authorization: set RL_API_USER/RL_API_PASSWORD "
            "or RL_API_TOKEN for the MCP server."
        )
    if resp.status_code >= 400:
        raise ToolError(f"Ranking list API error {resp.status_code} for '{function}': {resp.text[:300]}")
    return resp


async def _call(function: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call an API function and return its JSON envelope, raising on API errors."""
    resp = await _get_raw(function, params)
    try:
        body = resp.json()
    except ValueError as exc:
        raise ToolError(f"'{function}' returned non-JSON data: {resp.text[:300]}") from exc
    if not isinstance(body, dict):
        return {"data": body}
    msg = str(body.get("status_message", ""))
    if msg.lower().startswith("error"):
        raise ToolError(f"Ranking list API reported an error for '{function}': {msg}")
    return body


def _data(body: dict[str, Any]) -> Any:
    """Return the payload, or [] when the API says 'Data Not Found'."""
    data = body.get("data")
    return [] if data is None else data


def _year(year: int | None) -> int:
    return year if year is not None else date.today().year


Country = Annotated[
    str,
    Field(
        description="Three-letter IOC country code, e.g. GER, POL, NOR, USA.",
        pattern=r"^[A-Za-z]{3}$",
    ),
]
PilotId = Annotated[int, Field(ge=1, description="Ranking-list pilot ID (pilotid).")]
CompId = Annotated[int, Field(ge=1, description="Competition ID (compid / lastcomp).")]
IsoDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$", description="Date as YYYY-MM-DD.")]


# --------------------------------------------------------------------------- #
# Standings
# --------------------------------------------------------------------------- #
@mcp.tool(annotations=READ_ONLY)
async def get_standings(
    page_size: Annotated[int, Field(ge=1, le=500, description="Pilots per page.")] = 20,
    page_num: Annotated[int, Field(ge=0, description="Page number, 0-based.")] = 0,
    gender: Annotated[
        Literal["all", "female", "male", "junior"],
        Field(description="Ranking subset: all pilots, female, male or junior."),
    ] = "all",
    histdate: Annotated[
        IsoDate | None,
        Field(description="Historical standings at this snapshot date (see list_snapshot_dates). Omit for current standings."),
    ] = None,
) -> dict[str, Any]:
    """Get the world gliding ranking list, ranked pilot no. 1 first.

    Each entry has pilotid, name, nationality, rankingpts, rankingpos,
    poschange/ptschange and the pilot's last counting competition
    (compid, compname, compclass, ovposition, location, startdate).
    """
    body = await _call(
        "rlstandings",
        {
            "page_size": page_size,
            "page_num": page_num,
            "gender": None if gender == "all" else gender,
            "histdate": histdate,
        },
    )
    return {
        "page": body.get("Pagination-Page", page_num),
        "page_size": body.get("Pagination-Limit", page_size),
        "total_pages": body.get("Pagination-TotalPages"),
        "last_update": body.get("last_update"),
        "selection": body.get("Genderselecton", gender),
        "histdate": histdate,
        "pilots": _data(body),
    }


@mcp.tool(annotations=READ_ONLY)
async def list_snapshot_dates() -> list[str]:
    """List the dates for which historical ranking snapshots exist (newest first).

    Use one as `histdate` in get_standings.
    """
    data = _data(await _call("getsnapshotdates", {"plainjson": 1}))
    return [row.get("SnapShotDate") for row in data if isinstance(row, dict)]


# --------------------------------------------------------------------------- #
# Pilots
# --------------------------------------------------------------------------- #
@mcp.tool(annotations=READ_ONLY)
async def get_pilot(pilot_id: PilotId) -> dict[str, Any]:
    """Get the public profile of one pilot by ranking-list ID.

    Includes name, club, nationality, ranking points/position, last competition,
    glider details per class and free-text answers. Deceased pilots and dates of
    birth are not returned by the API.
    """
    data = _data(await _call("rlpilot", {"id": pilot_id}))
    if not data:
        raise ToolError(f"No pilot found with ID {pilot_id}.")
    return data[0] if isinstance(data, list) else data


@mcp.tool(annotations=READ_ONLY)
async def search_pilots(
    name: Annotated[str, Field(min_length=2, description="Part of the pilot's full name, e.g. 'lars rune'.")],
) -> list[dict[str, Any]]:
    """Find pilot profiles by part of their full name.

    Note: the live server may return no matches for anonymous callers; if so,
    use get_standings and look up the pilot there, or configure credentials.
    """
    data = _data(await _call("rlpilot", {"partialFullname": name}))
    return data if isinstance(data, list) else [data]


@mcp.tool(annotations=READ_ONLY)
async def get_pilot_photo(pilot_id: PilotId) -> Image:
    """Get a pilot's profile photo as an image."""
    resp = await _get_raw("pilotimg", {"id": pilot_id})
    ctype = resp.headers.get("content-type", "").split(";")[0].strip()
    if not ctype.startswith("image/"):
        raise ToolError(f"No photo found for pilot {pilot_id}.")
    return Image(data=resp.content, format=ctype.removeprefix("image/"))


# --------------------------------------------------------------------------- #
# Competitions and championships
# --------------------------------------------------------------------------- #
@mcp.tool(annotations=READ_ONLY)
async def get_competition_info(comp_id: CompId) -> dict[str, Any]:
    """Get information about a competition (class within a championship).

    Returns name, dates, location, organiser, class, category, rating points
    and the top-rated pilot entries used for the competition rating.
    """
    data = _data(await _call("getcompinfo", {"compid": comp_id}))
    if not data:
        raise ToolError(f"No competition found with ID {comp_id}.")
    # The API returns [info_dict, [top pilots...]]
    if isinstance(data, list):
        info = next((d for d in data if isinstance(d, dict)), {})
        entries = next((d for d in data if isinstance(d, list)), [])
        return {**info, "rated_pilots": entries}
    return data


@mcp.tool(annotations=READ_ONLY)
async def get_competition_results(comp_id: CompId) -> list[dict[str, Any]]:
    """Get the results of a competition: overall standings with each pilot's
    glider, nationality, overall points and per-day position and score."""
    data = _data(await _call("getcompresult", {"compid": comp_id}))
    if not data:
        raise ToolError(f"No results found for competition {comp_id}.")
    return data


@mcp.tool(annotations=READ_ONLY)
async def get_championship(
    champ_id: Annotated[int, Field(ge=1, description="Championship ID (champid).")],
    what: Annotated[
        Literal["champ", "comp"],
        Field(description="'champ' for championship details, 'comp' for its competitions (classes)."),
    ] = "champ",
) -> list[dict[str, Any]]:
    """Get a championship's details or the list of its competitions (classes)."""
    # The PDF documents "champID", but the live server only honours lowercase
    # "champid"; unknown IDs come back as a placeholder row with champid 0.
    data = _data(await _call("getchampionshipcomps", {"champid": champ_id, "cmd": what}))
    rows = [r for r in data if not (isinstance(r, dict) and r.get("champid") == 0)]
    if not rows:
        raise ToolError(f"No championship found with ID {champ_id}.")
    return rows


@mcp.tool(annotations=READ_ONLY)
async def list_championships_and_competitions(
    year: Annotated[int | None, Field(ge=1990, le=2100, description="Season year; default the current year.")] = None,
    missing_results_only: Annotated[
        bool, Field(description="Only championships where one or more competitions have no results yet.")
    ] = False,
) -> Any:
    """List the championships and their competitions for a year (nested)."""
    params: dict[str, Any] = {"year": _year(year), "nestedjson": 1}
    if missing_results_only:
        params["hasresults"] = "true"
    return _data(await _call("getchampandcomps", params))


@mcp.tool(annotations=READ_ONLY)
async def list_championships_for_country(country: Country) -> list[str]:
    """List the names of championships held in a country."""
    data = _data(await _call("champlistforcountry", {"country": country.upper(), "plainjson": 1}))
    return [row.get("champName") for row in data if isinstance(row, dict)]


# --------------------------------------------------------------------------- #
# Countries and statistics
# --------------------------------------------------------------------------- #
@mcp.tool(annotations=READ_ONLY)
async def list_countries() -> list[dict[str, Any]]:
    """List countries in the ranking list with their three-letter codes
    (fields: fullname, countryabbr)."""
    return _data(await _call("rlcountries", {"plainjson": 1}))


@mcp.tool(annotations=READ_ONLY)
async def get_country_scores(
    year: Annotated[int | None, Field(ge=1990, le=2100, description="Season year; default the current year.")] = None,
) -> list[dict[str, Any]]:
    """Get the country ranking for a year: position, country points,
    position change and number of ranked pilots."""
    return _data(await _call("getcountryscores", {"year": _year(year)}))


@mcp.tool(annotations=READ_ONLY)
async def get_statistics() -> dict[str, Any]:
    """Get overall ranking-list statistics: number of pilots, pilots with
    points, championships, competitions, etc."""
    data = _data(await _call("stats"))
    return data[0] if isinstance(data, list) and data else data


@mcp.tool(annotations=READ_ONLY)
async def get_championship_counts_per_year(
    year: Annotated[int | None, Field(ge=1990, le=2100, description="Season year; default the current year.")] = None,
) -> list[dict[str, Any]]:
    """Get the number of championships and competitions per year."""
    return _data(await _call("getchampandcompstats", {"year": _year(year)}))


@mcp.tool(annotations=READ_ONLY)
async def get_news(
    limit: Annotated[int, Field(ge=1, le=500, description="Maximum number of news items (newest first).")] = 20,
) -> list[dict[str, Any]]:
    """Get the ranking-list news feed (date + text), newest first."""
    data = _data(await _call("news"))
    return data[:limit] if isinstance(data, list) else data


@mcp.tool(annotations=READ_ONLY)
async def get_system_status() -> dict[str, Any]:
    """Get when the ranking list's scheduled database job last ran."""
    body = await _call("getsystemstatus")
    return {"status_message": body.get("status_message"), **(_data(body) or {})}


# --------------------------------------------------------------------------- #
# Authenticated read-only functions (registered only when credentials are set)
# --------------------------------------------------------------------------- #
if HAS_AUTH:

    @mcp.tool(annotations=READ_ONLY, tags={"auth"})
    async def get_pilot_full(
        pilot_id: Annotated[int | None, Field(ge=1, description="Ranking-list pilot ID.")] = None,
        name: Annotated[str | None, Field(description="Part of first name, surname or country.")] = None,
        limit: Annotated[int, Field(ge=1, le=100, description="Max profiles when searching by name.")] = 10,
    ) -> Any:
        """(Authenticated) Full pilot profile including all competition results.
        Give either pilot_id or name."""
        if not pilot_id and not name:
            raise ToolError("Give pilot_id or name.")
        params = {"id": pilot_id} if pilot_id else {"partialFullname": name, "limit": limit}
        return _data(await _call("rlpilotfull", params))

    @mcp.tool(annotations=READ_ONLY, tags={"auth"})
    async def list_pilots_in_country(country: Country) -> Any:
        """(Authenticated) List the pilots registered for a country."""
        return _data(await _call("pilotsInCountry", {"country": country.upper()}))


# --------------------------------------------------------------------------- #
# Health check for Docker
# --------------------------------------------------------------------------- #
@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    transport = os.getenv("MCP_TRANSPORT", "http")
    if transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(
            transport=transport,
            host=os.getenv("MCP_HOST", "0.0.0.0"),
            port=int(os.getenv("MCP_PORT", "8000")),
            show_banner=False,
        )


if __name__ == "__main__":
    main()
