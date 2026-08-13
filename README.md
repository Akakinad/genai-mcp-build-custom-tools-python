# Building GraphRAG Python MCP Tools

A complete implementation of a GraphRAG MCP server built with FastMCP, Neo4j, and Python. This project demonstrates how to build production-quality MCP servers that expose graph-backed tools, resources, prompts, and advanced features like sampling and completions.

Built as part of the [Neo4j GraphAcademy — Building GraphRAG Python MCP tools](https://graphacademy.neo4j.com/courses/genai-mcp-build-custom-tools-python) course.

---

## What is MCP?

The Model Context Protocol (MCP) is an open standard developed by Anthropic that allows AI agents to connect to external tools and data sources in a standardized way.

**Three types of MCP features:**

| Feature | Controlled by | Purpose |
|---|---|---|
| **Tool** | LLM decides | Execute code, query database |
| **Resource** | Client app decides | Load reference data by URI |
| **Prompt** | User decides | Pre-written conversation templates |

**Two transport methods:**

| Transport | How it starts | Best for |
|---|---|---|
| `stdio` | AI host starts it automatically | Local development |
| `http` | You start it manually | Production, cloud deployment |

---

## Project Structure

genai-mcp-build-custom-tools-python/
├── server/
│ ├── main.py # Main MCP server — tools, resources, pagination
│ ├── sampling.py # Advanced: LLM sampling feature
│ ├── advanced.py # Advanced: completions with low-level API
│ └── pyproject.toml # Dependencies
├── strawberry/
│ └── main.py # First MCP server — count_letters tool
├── client/
│ └── main.py # Interactive test client
├── solutions/ # Course reference solutions
└── .vscode/
└── mcp.json # VS Code MCP configuration


---

## What Was Built

### 1. First MCP Server — `strawberry/main.py`

The simplest possible MCP server — one tool that counts letter occurrences.

```python
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("Strawberry")

@mcp.tool()
def count_letters(text: str, search: str) -> int:
    """Count occurrences of a letter in the text"""
    return text.lower().count(search.lower())

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
```

**Key lesson:** `if __name__ == "__main__": mcp.run(...)` must ALWAYS be the last line — any `@mcp.tool()` decorators after it are never registered.

---

### 2. Main GraphRAG Server — `server/main.py`

A production-quality MCP server connected to Neo4j with 3 tools and 1 resource.

#### Lifespan Management

Creates ONE Neo4j driver on startup, reuses it across all tool calls, closes it on shutdown:

```python
@dataclass
class AppContext:
    driver: AsyncDriver
    database: str

@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    driver = AsyncGraphDatabase.driver(uri, auth=(username, password))
    try:
        yield AppContext(driver=driver, database=database)  # server runs here
    finally:
        await driver.close()  # cleanup on shutdown

mcp = FastMCP("Movies GraphRAG Server", lifespan=app_lifespan)
```

**Why lifespan matters:**
- Without it → new database connection created for every tool call (slow, wasteful)
- With it → one connection created on startup, reused for all tool calls (fast, efficient)

#### Tool 1 — `graph_statistics`

Counts all nodes and relationships in the graph:

```python
@mcp.tool()
async def graph_statistics(ctx: Context) -> dict[str, int]:
    """Count the number of nodes and relationships in the graph."""
    driver = ctx.request_context.lifespan_context.driver
    records, _, _ = await driver.execute_query(
        r"RETURN COUNT {()} AS nodes, COUNT {()-[]->()} AS relationships"
    )
    return dict(records[0])
```

**Result:** `{"nodes": 28863, "relationships": 166261}`

#### Tool 2 — `get_movies_by_genre`

Searches movies by genre with a limit parameter. Uses `ctx` for logging:

```python
@mcp.tool()
async def get_movies_by_genre(genre: str, limit: int = 10, ctx: Context = None) -> list[dict]:
    """Get movies by genre from the Neo4j database."""
    await ctx.info(f"Searching for {genre} movies...")
    # queries Neo4j → returns top movies ordered by IMDB rating
```

#### Tool 3 — `list_movies_by_genre` (Paginated)

Browses movies page by page using cursor-based pagination:

```python
@mcp.tool()
async def list_movies_by_genre(genre: str, page_size: int = 10, cursor: int = 0, ctx: Context = None) -> dict:
    """Browse movies in a genre with pagination support."""
    skip = cursor * page_size  # calculate where to start
    # SKIP $skip LIMIT $limit in Cypher
```

**How pagination works:**

cursor=0, page_size=2 → SKIP 0 LIMIT 2 → page 1 (movies 1-2)
cursor=2, page_size=2 → SKIP 4 LIMIT 2 → page 3 (movies 5-6)
next_cursor=None → last page reached


**Response structure:**
```json
{
  "genre": "Action",
  "movies": [...],
  "next_cursor": 2,
  "page": 1,
  "page_size": 2,
  "has_more": true
}
```

#### Resource — `movie://{tmdb_id}`

Exposes movie details by TMDB ID as a resource URI:

```python
@mcp.resource("movie://{tmdb_id}")
async def get_movie(tmdb_id: str) -> str:
    """Get detailed information about a specific movie by TMDB ID."""
    # returns formatted Markdown with title, plot, cast, directors, genres
```

**Examples:**
- `movie://603` → The Matrix
- `movie://13` → Forrest Gump
- `movie://550` → Fight Club

**Tools vs Resources:**
- Tool → LLM decides when to call it, can have side effects
- Resource → client decides when to load it, always read-only

#### Context Object

Every tool receives `ctx: Context` which provides:

```python
ctx.request_context.lifespan_context.driver  # Neo4j driver
await ctx.info("message")     # log info
await ctx.warning("message")  # log warning
await ctx.error("message")    # log error
await ctx.report_progress(progress=i, total=n, message="...")  # progress updates
```

---

### 3. Sampling Server — `server/sampling.py`

Advanced feature: tools that call the LLM during execution to generate natural language from raw data.

```python
@mcp.tool()
async def explain_movie_data(movie_title: str, ctx: Context) -> str:
    """Get a natural language explanation of movie data using LLM sampling."""
    
    # Step 1: get raw data from Neo4j
    movie_data = await get_movie_details(movie_title, ctx)
    
    # Step 2: check if client supports sampling
    if not ctx.session.client_params.capabilities.sampling:
        return str(movie_data)  # fallback: return raw data
    
    # Step 3: ask LLM to describe the movie
    result = await ctx.session.create_message(
        messages=[SamplingMessage(role="user", content=TextContent(...))],
        max_tokens=200
    )
    return result.content.text
```

**Without sampling:** `{'title': 'Matrix, The', 'released': '1999-03-31', 'actors': [...]}`

**With sampling:** "The Matrix is a groundbreaking sci-fi thriller that blends mind-bending action with philosophical questions about reality..."

**Transport:** HTTP — must be started manually before use.

---

### 4. Completions Server — `server/advanced.py`

Advanced feature: autocomplete suggestions for tool parameters using the low-level MCP Server API.

```python
server = Server("Movies Completions Server")

@server.completion()
async def handle_completion(ref, argument) -> types.CompleteResult:
    """When user types a genre name, suggest matching genres from Neo4j."""
    if argument.name == "genre":
        records, _, _ = await driver.execute_query(
            "MATCH (g:Genre) WHERE g.name STARTS WITH $prefix RETURN g.name",
            prefix=argument.value
        )
        return types.CompleteResult(
            completion=types.Completion(
                values=[record["name"] for record in records]
            )
        )
```

**Why low-level API:** FastMCP 1.9.4 doesn't support `@mcp.completion()` — completions require the low-level `Server` class. MCP 2.0 adds this to FastMCP.

**Transport:** stdio — VS Code starts it automatically via `mcp.json`.

---

## Transport Methods Comparison

| | stdio | HTTP |
|---|---|---|
| Who starts the server | AI host (Cursor/VS Code) automatically | You start it manually |
| Can deploy to Railway | ❌ No | ✅ Yes |
| Multiple clients | ❌ No | ✅ Yes |
| Visible in terminal | ❌ Hidden subprocess | ✅ Yes |
| Config in mcp.json | `"command": "uv", "args": [...]` | `"type": "http", "url": "..."` |

---

## Setup

### Prerequisites
- Python 3.11+
- `uv` package manager
- Neo4j Sandbox (Recommendations dataset) or AuraDB

### Install
```bash
git clone https://github.com/Akakinad/genai-mcp-build-custom-tools-python
cd genai-mcp-build-custom-tools-python
```

### Configure credentials
```bash
cat > .env << 'EOF'
NEO4J_URI=bolt://your-sandbox-ip:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your-password
NEO4J_DATABASE=neo4j
EOF
```

### Install dependencies
```bash
cd server
uv add "mcp[cli]==1.9.4" neo4j python-dotenv
```

### Verify setup
```bash
uv --directory client run test_environment.py
```

---

## Running the Servers

### First server (strawberry)
```bash
cd strawberry
uv run main.py
```

### Main GraphRAG server
```bash
cd server
uv run main.py
```

### Sampling server
```bash
cd server
uv run sampling.py
```

### Completions server (stdio — started automatically by VS Code)
Configured in `.vscode/mcp.json` — VS Code starts it automatically.

### Interactive test client
```bash
# In a separate terminal while server is running
uv --directory client run main.py
```

---

## VS Code / Cursor MCP Configuration

### `.vscode/mcp.json` (VS Code)
```json
{
  "servers": {
    "movies-sampling": {
      "type": "http",
      "url": "http://localhost:8000/mcp"
    },
    "movies-completions": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "/path/to/server/advanced.py"]
    }
  }
}
```

### `~/.cursor/mcp.json` (Cursor)
```json
{
  "mcpServers": {
    "movies-sampling": {
      "type": "http",
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

---

## Testing in VS Code / Cursor

With the sampling server running, ask your AI assistant:

Explain the movie "Matrix, The" using the movies-sampling MCP tool

Use the movies-completions MCP tool to search for Action movies

What is the graph statistics of the Neo4j database?


---

## Key Concepts Learned

- **FastMCP** — high-level decorator-based MCP server framework
- **Lifespan management** — initialize resources once, share across all tools
- **Context object** — access driver, logging, progress, session capabilities
- **GraphRAG** — using graph traversal to retrieve structured context for LLMs
- **Pagination** — `SKIP` and `LIMIT` in Cypher for large datasets
- **Sampling** — tools that call the LLM during execution
- **Completions** — autocomplete suggestions from live database queries
- **Transport methods** — stdio vs HTTP trade-offs
- **MCP versioning** — 1.9.4 vs 2.0 feature differences

---

## Course

Part of the [Neo4j Generative AI & GraphRAG learning path](https://graphacademy.neo4j.com/categories/generative-ai)

**Course:** [Building GraphRAG Python MCP tools](https://graphacademy.neo4j.com/courses/genai-mcp-build-custom-tools-python)






<!-- # Building GraphRAG Python MCP Tools

A complete implementation of a GraphRAG MCP server built with FastMCP, Neo4j, and Python.
Built as part of the Neo4j GraphAcademy course.

## Project Structure

- server/main.py      - Main MCP server: tools, resources, pagination
- server/sampling.py  - Advanced: LLM sampling feature
- server/advanced.py  - Advanced: completions with low-level API
- strawberry/main.py  - First MCP server: count_letters tool
- client/main.py      - Interactive test client
- .vscode/mcp.json    - VS Code MCP configuration

## What Was Built

### Tool 1 - graph_statistics
Counts all nodes and relationships in Neo4j.
Result: {nodes: 28863, relationships: 166261}

### Tool 2 - get_movies_by_genre
Searches movies by genre ordered by IMDB rating.
Uses ctx for logging: await ctx.info()

### Tool 3 - list_movies_by_genre (Paginated)
Cursor-based pagination using SKIP and LIMIT in Cypher.
cursor=0, page_size=2 → SKIP 0 LIMIT 2 → page 1
cursor=2, page_size=2 → SKIP 4 LIMIT 2 → page 3

### Resource - movie://{tmdb_id}
Exposes movie details by TMDB ID as a resource URI.
movie://603 → The Matrix
movie://13  → Forrest Gump

### Sampling Server - sampling.py
Tools that call the LLM during execution to convert raw Neo4j data into natural language.
Transport: HTTP (must be started manually)

### Completions Server - advanced.py
Autocomplete suggestions for tool parameters from live Neo4j queries.
Uses low-level Server API (FastMCP 1.9.4 does not support completions natively).
Transport: stdio (VS Code starts it automatically)

## Key Concepts

### Lifespan Management
Creates ONE Neo4j driver on startup, reuses across all tool calls, closes on shutdown.
Without it: new connection per tool call (slow)
With it: one connection reused (fast, efficient)

### Context Object
- ctx.request_context.lifespan_context.driver  → Neo4j driver
- await ctx.info()                              → log info
- await ctx.report_progress()                  → progress updates
- ctx.session.client_params.capabilities       → client capabilities

### Transport Methods
- stdio: AI host starts server automatically, local only, no cloud deployment
- http:  You start server manually, works remotely, deployable to Railway

### Pagination
cursor=0 x page_size=10 = SKIP 0  → page 1
cursor=1 x page_size=10 = SKIP 10 → page 2
next_cursor=None means last page reached

### Sampling
Tool fetches raw data from Neo4j, then asks LLM to describe it in natural language.
Requires: ctx.session.client_params.capabilities.sampling == True

### Completions
As user types a genre name, server queries Neo4j for matching genres and returns suggestions.
Requires low-level Server API in MCP 1.9.4.

## Setup

Prerequisites: Python 3.11+, uv, Neo4j Sandbox (Recommendations dataset)

1. Clone the repo
2. Create .env file with Neo4j credentials
3. Install: cd server && uv add mcp[cli]==1.9.4 neo4j python-dotenv
4. Verify: uv --directory client run test_environment.py

## Running

Start main server:     cd server && uv run main.py
Start sampling server: cd server && uv run sampling.py
Run client:            uv --directory client run main.py

## VS Code MCP Configuration

.vscode/mcp.json configures two servers:
- movies-sampling: http at localhost:8000
- movies-completions: stdio started automatically by VS Code

## Testing

Ask your AI assistant in VS Code or Cursor:
- Explain the movie Matrix, The using the movies-sampling MCP tool
- Use the movies-completions MCP tool to search for Action movies
- What is the graph statistics of the Neo4j database?

## Course

Neo4j Generative AI and GraphRAG learning path
https://graphacademy.neo4j.com/categories/generative-ai

Building GraphRAG Python MCP tools
https://graphacademy.neo4j.com/courses/genai-mcp-build-custom-tools-python -->
