import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    params = StdioServerParameters(command=sys.executable, args=["mcp_server.py"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as client:
            await client.initialize()
            print("TOOLS:", [t.name for t in (await client.list_tools()).tools])
            print(
                "RESOURCES:",
                [str(r.uri) for r in (await client.list_resources()).resources],
            )
            print("PROMPTS:", [p.name for p in (await client.list_prompts()).prompts])

            result = await client.call_tool("list_saved_searches", {})
            print(result.content[0].text)

            # Deliberately malformed input: the schema should reject it
            bad = await client.call_tool(
                "create_saved_search",
                {"name": "ab", "email": "x", "frequency": "monthly"},
            )
            print("isError:", bad.isError)
            print(bad.content[0].text[:300])


asyncio.run(main())
