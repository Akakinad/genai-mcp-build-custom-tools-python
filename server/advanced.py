
import os
import asyncio
from dotenv import load_dotenv
load_dotenv(dotenv_path="/Users/akinsholaakinade/genai-mcp-build-custom-tools-python/.env")

from neo4j import AsyncGraphDatabase
import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
username = os.getenv("NEO4J_USERNAME", "neo4j")
password = os.getenv("NEO4J_PASSWORD", "password")
database = os.getenv("NEO4J_DATABASE", "neo4j")

driver = AsyncGraphDatabase.driver(uri, auth=(username, password))

server = Server("Movies Completions Server")

@server.completion()
async def handle_completion(
    ref: types.PromptReference | types.ResourceReference,
    argument: types.CompletionArgument
) -> types.CompleteResult:
    """Provide genre completions."""
    if argument.name == "genre":
        records, _, _ = await driver.execute_query(
            """
            MATCH (g:Genre)
            WHERE g.name STARTS WITH $prefix
            RETURN g.name AS name
            ORDER BY name ASC
            LIMIT 10
            """,
            prefix=argument.value,
            database_=database
        )
        return types.CompleteResult(
            completion=types.Completion(
                values=[record["name"] for record in records]
            )
        )
    return types.CompleteResult(
        completion=types.Completion(values=[])
    )

@server.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="search_by_genre",
            description="Search movies by genre with autocomplete support.",
            inputSchema={
                "type": "object",
                "properties": {
                    "genre": {
                        "type": "string",
                        "description": "Genre name (e.g., Action, Comedy, Drama)"
                    }
                },
                "required": ["genre"]
            }
        )
    ]

@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    if name == "search_by_genre":
        genre = arguments.get("genre", "")
        records, _, _ = await driver.execute_query(
            """
            MATCH (m:Movie)-[:IN_GENRE]->(g:Genre {name: $genre})
            RETURN m.title AS title, m.imdbRating AS rating
            ORDER BY m.imdbRating DESC
            LIMIT 5
            """,
            genre=genre,
            database_=database
        )
        movies = [f"{r['title']} ({r['rating']})" for r in records]
        result = f"Top {genre} movies:\n" + "\n".join(movies)
        return [types.TextContent(type="text", text=result)]
    return [types.TextContent(type="text", text="Unknown tool")]

async def main():
    async with stdio_server() as (read, write):
        await server.run(
            read,
            write,
            server.create_initialization_options()
        )

if __name__ == "__main__":
    asyncio.run(main())
