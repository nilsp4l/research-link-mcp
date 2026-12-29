import asyncio
import re
from pathlib import Path

from research_link.server import build


def test_readme_lists_every_tool_with_its_parameters(lib):
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    section = readme.split("## MCP tools")[1].split("\n## ")[0]
    listed = {m[1]: set(re.findall(r"\w+", m[2])) for m in re.finditer(r"^\| `(\w+)\(([^)]*)\)`", section, re.M)}
    tools = {t.name: set(t.input_schema.get("properties", {})) for t in asyncio.run(build(lib).list_tools())}
    assert listed == tools
