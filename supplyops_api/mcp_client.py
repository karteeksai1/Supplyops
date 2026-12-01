"""Small stdio MCP client that inspects and calls the local Supplyops tools."""

import json
import sys
from pathlib import Path

import anyio
from mcp import Client, StdioServerParameters
from mcp.types import TextContent

from supplyops_api.settings import settings


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def server_parameters(organization_id: str | None = None) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "supplyops_api.mcp_server"],
        cwd=str(PROJECT_ROOT),
        env={
            "SUPPLYOPS_DATABASE_URL": settings.database_url,
            "SUPPLYOPS_MCP_ORGANIZATION_ID": organization_id or settings.mcp_organization_id,
        },
    )


async def main() -> None:
    async with Client(server_parameters()) as client:
        listed = await client.list_tools()
        print("Tools exposed by the Supplyops MCP server:")
        for tool in listed.tools:
            print(f"\nName: {tool.name}")
            print(f"Description: {tool.description}")
            print("Arguments:")
            print(json.dumps(tool.input_schema, indent=2, default=str))

        examples = (
            ("get_inventory", {"product_id": "P-100", "warehouse_id": "W-EAST"}),
            ("get_recent_demand", {"product_id": "P-100", "warehouse_id": "W-EAST", "days": 7}),
            ("list_open_purchase_orders", {"product_id": "P-100"}),
            ("get_supplier_lead_time", {"supplier_id": "S-ALPHA"}),
        )
        for tool_name, arguments in examples:
            result = await client.call_tool(tool_name, arguments)
            print(f"\nResult from {tool_name}({arguments}):")
            print(json.dumps(result.structured_content, indent=2, default=str))
            if result.is_error:
                print("Tool returned an error:", [block.text for block in result.content if isinstance(block, TextContent)])


if __name__ == "__main__":
    anyio.run(main)
