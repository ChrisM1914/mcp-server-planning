"""MCP server that exposes the AI Jobs REST API to an LLM."""

from typing import Annotated, Literal, Optional

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import Field

mcp = FastMCP("ai-jobs-mcp")

REST_BASE = "http://127.0.0.1:8070/api/v1"
TIMEOUT = httpx.Timeout(10.0)


async def call_rest(method: str, path: str, **kwargs) -> tuple[bool, object]:
    """One independent HTTP call (stateless). Returns (ok, data_or_message)."""
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.request(method, f"{REST_BASE}{path}", **kwargs)
    except httpx.TimeoutException:
        return (
            False,
            "ERROR: The jobs service took too long to respond. Try again shortly.",
        )
    except httpx.RequestError:
        return (
            False,
            "ERROR: Could not reach the jobs service. Make sure the Flask API is running.",
        )

    if resp.status_code >= 500:
        return (
            False,
            f"ERROR: The jobs service had an internal problem (HTTP {resp.status_code}). Try again later.",
        )
    try:
        body = resp.json()
    except ValueError:
        return False, "ERROR: The jobs service returned data that was not valid JSON."
    if resp.status_code == 404:
        return False, f"ERROR: Not found. {body.get('error', '')}".strip()
    if resp.status_code == 429:
        return False, "ERROR: Too many requests. Wait a moment and try again."
    if resp.status_code >= 400:
        detail = body.get("errors") or body.get("error") or "Invalid request."
        return (
            False,
            f"ERROR: The request was rejected. Fix these fields and retry: {detail}",
        )
    return True, body


# ---------------- TOOLS ----------------
@mcp.tool()
async def search_jobs(
    q: Annotated[
        Optional[str], Field(max_length=100, description="Keywords, e.g. 'llm'")
    ] = None,
    level: Annotated[Optional[str], Field(description="Job level, e.g. Senior")] = None,
    remote: Annotated[bool, Field(description="Only remote roles")] = False,
    salary_min: Annotated[
        Optional[int], Field(ge=0, le=1000, description="Minimum salary in $K")
    ] = None,
    limit: Annotated[
        int, Field(ge=1, le=50, description="Number of jobs to return")
    ] = 10,
    offset: Annotated[int, Field(ge=0, description="How many jobs to skip")] = 0,
) -> str:
    """Search live AI job postings (read-only GET). Returns a short text list."""
    params = {"limit": limit, "offset": offset}
    if q:
        params["q"] = q
    if level:
        params["level"] = level
    if remote:
        params["remote"] = "true"
    if salary_min is not None:
        params["salary_min"] = salary_min
    ok, data = await call_rest("GET", "/jobs", params=params)
    if not ok:
        return data
    jobs = data.get("jobs")
    if not isinstance(jobs, list):
        return "ERROR: Received unexpected data from the jobs service."
    if not jobs:
        return "No jobs match these filters. Try fewer filters."
    lines = [f"Showing {len(jobs)} of {data.get('matched', '?')} matches:"]
    for j in jobs:
        lines.append(
            f"- {j.get('title', 'Untitled')} | {j.get('company', '?')} | {j.get('location', '?')} | "
            f"{'Remote' if j.get('remote') else 'On-site'} | {j.get('salary') or 'Salary not listed'} | "
            f"Apply: {j.get('apply_url') or j.get('url', 'n/a')}"
        )
    return "\n".join(lines)


@mcp.tool()
async def list_saved_searches() -> str:
    """List all saved searches (GET)."""
    ok, data = await call_rest("GET", "/saved-searches")
    if not ok:
        return data
    if not data:
        return "There are no saved searches yet."
    return "\n".join(
        f"{s['id']}. {s['name']} ({s['frequency']}) -> {s['filters']}" for s in data
    )


@mcp.tool()
async def create_saved_search(
    name: Annotated[
        str, Field(min_length=3, max_length=60, description="Name for the search")
    ],
    email: Annotated[
        str,
        Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", description="Alert email address"),
    ],
    frequency: Annotated[
        Literal["daily", "weekly"], Field(description="How often to send alerts")
    ],
    filters: Annotated[
        Optional[dict],
        Field(description="Filters such as q, level, remote, salary_min"),
    ] = None,
) -> str:
    """Create a saved search (POST)."""
    ok, data = await call_rest(
        "POST",
        "/saved-searches",
        json={
            "name": name,
            "email": email,
            "frequency": frequency,
            "filters": filters or {},
        },
    )
    return f"Created saved search {data['id']}: {data['name']}" if ok else data


@mcp.tool()
async def update_saved_search(
    search_id: Annotated[int, Field(ge=1, description="ID of the saved search")],
    name: Annotated[str, Field(min_length=3, max_length=60)],
    email: Annotated[str, Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")],
    frequency: Literal["daily", "weekly"],
    filters: Optional[dict] = None,
) -> str:
    """Replace an existing saved search (PUT). All fields are required."""
    ok, data = await call_rest(
        "PUT",
        f"/saved-searches/{search_id}",
        json={
            "name": name,
            "email": email,
            "frequency": frequency,
            "filters": filters or {},
        },
    )
    return f"Updated saved search {data['id']}: {data['name']}" if ok else data


@mcp.tool()
async def delete_saved_search(
    search_id: Annotated[
        int, Field(ge=1, description="ID of the saved search to delete")
    ],
) -> str:
    """Delete a saved search (DELETE). Confirm with the user first."""
    ok, data = await call_rest("DELETE", f"/saved-searches/{search_id}")
    return data["message"] if ok else data


# ---------------- RESOURCES (read-only) ----------------
@mcp.resource("jobs://latest")
async def latest_jobs() -> str:
    """The 10 most recent job postings."""
    return await search_jobs(limit=10)


@mcp.resource("searches://all")
async def all_searches() -> str:
    """Every saved search."""
    return await list_saved_searches()


@mcp.resource("searches://{search_id}")
async def one_search(search_id: int) -> str:
    """One saved search by ID."""
    ok, data = await call_rest("GET", f"/saved-searches/{search_id}")
    return str(data)


# ---------------- PROMPTS (text only, no HTTP calls) ----------------
@mcp.prompt()
def job_search_assistant(
    role: str, remote_only: bool = False, min_salary_k: int = 0
) -> str:
    """Guide the model to run a job search."""
    return (
        f"Help me find AI jobs for: {role}. Remote only: {remote_only}. Minimum salary: ${min_salary_k}K.\n"
        "Call search_jobs with these values (q, remote, salary_min). If anything is missing, ask me first. "
        "Then summarize the results and show Apply links."
    )


@mcp.prompt()
def saved_search_checkin() -> str:
    """Collect the details needed before saving a search."""
    return (
        "I want to save a job search. Ask me for: a search name (3-60 characters), my email address, "
        "daily or weekly alerts, and my filters. Do not call create_saved_search until I have confirmed all of them."
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")
