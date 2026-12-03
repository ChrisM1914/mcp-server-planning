# MCP Server Planning: AI Jobs Assistant

**Author:** Chris McDowell
**Repository:** mcp-server-planning
**Status:** Planning document

This document outlines my plan to build a Model Context Protocol (MCP) server that lets an AI assistant search current AI job postings and manage saved job searches. The MCP server serves as a translator between the AI client and the RESTful API from my Module 4 planning document (RESTFUL-API-PLANNING). Instead of handling raw HTTP requests, the model works with a small set of named tools, resources, and prompts.

---

## a. Underlying API Selection

**Public API chosen:** Artificial Intelligence Jobs API
**Documentation:** https://artificialintelligencejobs.co/developers
**Endpoint:** `GET https://artificialintelligencejobs.co/api/jobs`

**Purpose.** It provides a free JSON feed with no API key required, covering roughly 20,000 live AI job postings from about 600 companies and updating twice a day. Filters: `q`, `category`, `city`, `region`, `company`, `level`, `remote`, `salary_min`, `limit`, `offset`.

**Why it suits exposure to an AI model**

- There are no keys or sign-ups needed which eliminates the threat of leaked secrets or passing credentials through the MCP layer.
- It is safe to experiment with because the feed is read-only, so search queries cannot make any changes to external data.
- Each filter uses a simple typed value (text, true/false, whole number), which maps cleanly to a tool input schema.
- Results come back as small structured JSON with clear fields (title, company, remote, salary, apply_url) that are easy to summarize.

**My own RESTful API (extended to full CRUD).** My Flask backend wraps the public API and adds a `saved-searches` resource so that I can practice all four CRUD methods.

| Verb   | Endpoint                      | Purpose                             | Success | Errors        |
| ------ | ----------------------------- | ----------------------------------- | ------- | ------------- |
| GET    | `/api/v1/jobs`                | Pass-through to the public jobs API | 200     | 502           |
| POST   | `/api/v1/saved-searches`      | Create a saved search               | 201     | 400, 500      |
| GET    | `/api/v1/saved-searches`      | List saved searches                 | 200     | 500           |
| GET    | `/api/v1/saved-searches/<id>` | Read one saved search               | 200     | 404, 500      |
| PUT    | `/api/v1/saved-searches/<id>` | Replace a saved search              | 200     | 400, 404, 500 |
| DELETE | `/api/v1/saved-searches/<id>` | Delete a saved search               | 200     | 404, 500      |

Saved search JSON:

```json
{
  "name": "Remote LLM roles",
  "email": "me@example.com",
  "frequency": "weekly",
  "filters": { "q": "llm", "remote": true, "salary_min": 200 }
}
```

**Resource identification.** Every resource has its own address named after a noun, not an action: `/api/v1/saved-searches` is the collection and `/api/v1/saved-searches/7` is one saved search. The list of jobs lives at `/api/v1/jobs`. Filters narrow the list through the query string.

**Statelessness.** Each request includes everything the server needs: filters, `limit` and `offset` sit in the URL, and creates or updates the full JSON body. There are no prior requests tracked by the Flask server or the MCP server. This is the foundation for the MCP design, because every tool call can be handled on its own.

---

## b. MCP Capability Mapping

### MCP protocol principles

- **JSON-RPC 2.0.** All MCP messages are JSON-RPC requests and responses, for example `tools/list`, `tools/call`, `resources/read` and `prompts/get`. A tool call looks like this:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/call",
  "params": {
    "name": "search_jobs",
    "arguments": { "q": "llm", "remote": true, "limit": 5 }
  }
}
```

- **Transport: stdio.** The MCP client launches `python mcp_server.py` as a child process and exchanges JSON-RPC messages over stdin/stdout. I chose stdio because the server runs locally next to the AI client (VS Code or Claude Desktop), needs no open network port, and is the simplest and safest option for one user. If I ever decide to share the server later the same code can run with `streamable-http` by changing one line (`mcp.run(transport="streamable-http")`). SSE is the older HTTP option and is being replaced by streamable-http.
- **Resource URIs.** Resources give the AI model named data endpoints it can browse and read, like `jobs://latest`, `searches://all`, and the template `searches://{search_id}`. The model lists resources with `resources/list` and `resources/templates/list` and reads one with `resources/read`.

### Tools (`@mcp.tool()`): actions the model can run

| Tool                  | Input schema                                                                                                                                                                   | Returns                                                                 | REST call                            |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------- | ------------------------------------ |
| `search_jobs`         | `q` (str, max 100, optional), `level` (str, optional), `remote` (bool, default false), `salary_min` (int 0–1000, optional), `limit` (int 1–50, default 10), `offset` (int ≥ 0) | Text list of jobs with company, location, remote, salary and apply link | GET `/api/v1/jobs`                   |
| `list_saved_searches` | none                                                                                                                                                                           | Text list of saved searches                                             | GET `/api/v1/saved-searches`         |
| `create_saved_search` | `name` (str 3–60), `email` (valid email), `frequency` ("daily" or "weekly"), `filters` (object, optional)                                                                      | Confirmation with the new ID                                            | POST `/api/v1/saved-searches`        |
| `update_saved_search` | `search_id` (int ≥ 1) plus the same fields as create                                                                                                                           | Confirmation                                                            | PUT `/api/v1/saved-searches/<id>`    |
| `delete_saved_search` | `search_id` (int ≥ 1)                                                                                                                                                          | Confirmation message                                                    | DELETE `/api/v1/saved-searches/<id>` |

All tools return plain text strings that an LLM can read directly.

### Resources (`@mcp.resource()`): read-only data

| URI                      | What the model reads       | REST call                         |
| ------------------------ | -------------------------- | --------------------------------- |
| `jobs://latest`          | The 10 newest job postings | GET `/api/v1/jobs?limit=10`       |
| `searches://all`         | Every saved search         | GET `/api/v1/saved-searches`      |
| `searches://{search_id}` | One saved search           | GET `/api/v1/saved-searches/<id>` |

Resources only ever map to GET requests. Nothing readable will not modify stored data.

### Prompts (`@mcp.prompt()`): user-facing templates

| Prompt                 | Arguments                             | What it does                                                                                                                          |
| ---------------------- | ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `job_search_assistant` | `role`, `remote_only`, `min_salary_k` | Tells the model to call `search_jobs` with those values, ask for anything missing, then summarize results with apply links            |
| `saved_search_checkin` | none                                  | Tells the model to collect the name, email, frequency and filters, and not to call `create_saved_search` until the user confirms them |

The prompts show the model what information is required and in what format before it invokes a tool.

---

## c. Interaction Data Flow (Textual)

```
[User] asks: "Find remote senior LLM jobs paying 200K+"
   |
   v
[MCP Host: AI app with the LLM]
   1. LLM decides to use the search_jobs tool
   |
   v
[MCP Client (inside the host)]
   2. Sends JSON-RPC tools/call over stdio
   |
   v
[MCP Server: mcp_server.py]
   3. Validates arguments against the tool's schema
   4. Builds the REST request (async httpx)
   |
   v
[Flask REST API: /api/v1/jobs]  -->  [Public AI Jobs API]
   5. Returns JSON
   |
   v
[MCP Server]
   6. Converts JSON to a short text result (or a readable error string)
   |
   v
[MCP Client] -> [LLM] -> 7. LLM writes the final answer to the user
```

### Asynchronous HTTP

Each tool is an `async def` function and uses `httpx.AsyncClient` with a 10-second timeout. `await` lets the server handle other requests while waiting for the REST API.

### Decorator implementation

```python
@mcp.tool()
async def search_jobs(
    q: Annotated[Optional[str], Field(max_length=100, description="Keywords, e.g. 'llm'")] = None,
    remote: Annotated[bool, Field(description="Only remote roles")] = False,
    salary_min: Annotated[Optional[int], Field(ge=0, le=1000, description="Minimum salary in $K")] = None,
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> str:
    """Search live AI job postings (read-only GET). Returns a short text list."""
    params = {"limit": limit}
    if q: params["q"] = q
    if remote: params["remote"] = "true"
    if salary_min is not None: params["salary_min"] = salary_min
    ok, data = await call_rest("GET", "/jobs", params=params)   # httpx, awaited
    if not ok:
        return data            # already a readable error string
    ...                        # format data["jobs"] into text lines
```

The function's docstring becomes the tool description the model sees. The type hints and `Field(...)` constraints become the JSON input schema.

### Statelessness

`call_rest` opens a new `AsyncClient` for every call and closes it right after. The server does not store session data, no cached results and no "current search". Every tool depends only on its parameters, so any call can be repeated or run in any order. The SQLite database behind the Flask API holds the persistent saved searches.

### Data validation flow

1. The client sends JSON-RPC `tools/call` with `arguments`.
2. The MCP SDK validates the arguments against the schema generated from the type hints (types, ranges, lengths, allowed values, email pattern).
3. If validation fails, the REST call is never made and the model receives an error describing the bad fields.
4. If it passes, the tool makes the REST call.
5. The Flask API validates again, because the server must never trust its caller.

### Dynamic context and error handling

**Mapping JSON to MCP responses.** The REST JSON is converted to compact text. For example, a job becomes `- Title | Company | Location | Remote | Salary | Apply: url`. Missing salary becomes "Salary not listed", and an empty list becomes "No jobs match these filters. Try fewer filters."

**Error propagation.** `call_rest` turns every failure into a plain string that begins with `ERROR:`:

| Problem                      | Message the model receives                                                     |
| ---------------------------- | ------------------------------------------------------------------------------ |
| REST API returns 500 or more | `ERROR: The jobs service had an internal problem (HTTP 500). Try again later.` |
| Timeout                      | `ERROR: The jobs service took too long to respond. Try again shortly.`         |
| Service not running          | `ERROR: Could not reach the jobs service. Make sure the Flask API is running.` |
| 400 bad data                 | `ERROR: The request was rejected. Fix these fields and retry: {...}`           |
| 404                          | `ERROR: Not found. Saved search 99 not found.`                                 |
| 429                          | `ERROR: Too many requests. Wait a moment and try again.`                       |
| Not valid JSON               | `ERROR: The jobs service returned data that was not valid JSON.`               |

Raw stack traces and internal details never reach the model.

---

## d. Prompt Context & Parameter Extraction

### Structuring the conversation

The `@mcp.prompt()` templates tell the model which parameters it must collect and in what format, before calling a tool:

- `job_search_assistant` prompts for role keywords, remote preference and minimum salary (in thousands of dollars), and asks the user for anything missing.
- `saved_search_checkin` gathers the search name (3 to 60 characters), a valid email, daily or weekly alerts, and filters, then asks the user to confirm.

This is the AI equivalent of form handling. The prompt is the form, and the tool schema is the validation.

### Validation inside the tools

- **Schema validation.** `Field(min_length, max_length, ge, le, pattern)` and `Literal["daily", "weekly"]` catch bad inputs early before any HTTP call.
- **Error messages for correction.** The model receives a message naming the field and the rule (for example "name must be at least 3 characters"). The model can then ask the user for a fix and retry.
- **Second line of defense.** The Flask API re-checks the validation and returns `{"errors": {...}}` with 400, which the MCP server passes on as a readable string.
- **Destructive action.** The `delete_saved_search` tool description tells the model to confirm with the user before deleting anything.

### Resource safety: separation of concerns

| Capability        | Can it change data?                            | Role                               |
| ----------------- | ---------------------------------------------- | ---------------------------------- |
| `@mcp.prompt()`   | No. Returns text only and makes no HTTP calls. | Requests information from the user |
| `@mcp.resource()` | No. GET only.                                  | Read-only context                  |
| `@mcp.tool()`     | Yes (POST, PUT, DELETE) or read (GET)          | The only place an action happens   |

Prompts only ask for and describe the information needed. Nothing changes until the model deliberately calls a tool with validated arguments. Because the REST API is stateless, a failed or repeated call cannot leave a half-finished session behind.

---

## e. Technology Stack

| Part                | Technology                                                                         | Reason                                                                           |
| ------------------- | ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| Language            | Python 3.10+                                                                       | Used throughout this course                                                      |
| MCP library         | Official MCP Python SDK (`mcp[cli]<2`, `FastMCP`)                                  | Provides the `@tool`, `@resource` and `@prompt` decorators and schema validation |
| Server framework    | The SDK's built-in server over stdio (`mcp.run`)                                   | No extra web framework needed for a local server                                 |
| REST calls          | `httpx` (async)                                                                    | Async calls inside tools                                                         |
| Underlying REST API | Flask with SQLite (`requests` for the public API pass-through)                     | Matches the Notes API tutorial                                                   |
| Validation          | Pydantic (`Field`) via the SDK                                                     | Schema rules in the type hints                                                   |
| Testing             | `pytest`, MCP `ClientSession` with `stdio_client`, curl, MCP Inspector (`mcp dev`) | Covers the REST API and the MCP layer                                            |
| Tools               | VS Code, Git and GitHub Desktop                                                    | Already set up for this course                                                   |

---

## f. Implementation Steps

1. **Project setup.** Create the folder, a virtual environment, install `flask`, `requests`, `httpx`, `mcp[cli]<2` and `pytest`, and freeze `requirements.txt`. Add `.gitignore`.
2. **Build and test the REST API.** Write `app.py` with the CRUD endpoints and test each with curl until all return the expected status codes.
3. **Implement the tools.** Write `call_rest` and the five `@mcp.tool()` functions with schemas and friendly errors.
4. **Define the resources.** Add `jobs://latest`, `searches://all` and `searches://{search_id}`, each mapped to a GET.
5. **Create the prompts.** Add `job_search_assistant` and `saved_search_checkin`.
6. **Integration testing.** Run `test_client.py` (MCP `ClientSession` over stdio) to list tools, resources and prompts and to call them, including a malformed call to confirm the error handling. Test with the REST API stopped to confirm the "could not reach" message. Optionally run `mcp dev mcp_server.py` to inspect the server visually.
7. **Final review and documentation.** Re-check that every tool matches this document, record the contract (tool names, schemas, URIs), and commit and push to the public repository.

---

## Risks and Open Questions

- The public API documents no error codes or rate limits, so errors are handled by category and requests are kept small (`limit` capped at 50).
- The save-search feature stores an email address. A real deployment would need a privacy notice, secure storage and authentication.
- stdio suits one local user. A shared server would need streamable-http and authentication.
- The MCP SDK is changing quickly (version 2 renamed `FastMCP`), so the version is pinned to `mcp<2`.
