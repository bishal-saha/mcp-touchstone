"""Well-written tools as the official SDK and Pydantic generate them: a false-positive probe.

The schemas carry what real servers send: $defs + $ref (a nested model and an enum), anyOf with
null for optional parameters, titles and defaults. The schema suite must find nothing here.
"""

from enum import StrEnum
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

server = MCPServer("pydantic-probe", version="1.0.0")


class Unit(StrEnum):
    celsius = "celsius"
    fahrenheit = "fahrenheit"


class Location(BaseModel):
    city: str = Field(description="City name, for example 'Pune'.")
    country: str | None = Field(
        default=None, description="ISO country code, if the city name is ambiguous."
    )


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def get_forecast(
    location: Annotated[Location, Field(description="Where to forecast.")],
    unit: Annotated[Unit, Field(description="Temperature unit.")] = Unit.celsius,
    days: Annotated[int | None, Field(description="Days ahead, 1 to 7; omit for today.")] = None,
) -> str:
    """Weather forecast for one location over the next few days."""
    return "sunny"


@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def list_cities() -> list[str]:
    """Cities the weather source knows about."""
    return ["Pune"]


if __name__ == "__main__":
    server.run()
