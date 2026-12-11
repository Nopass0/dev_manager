#!/usr/bin/env python3
"""Read-only smoke through the official Python MCP SDK and the actual dm binary.

Run with mcp==1.26.0 in a test environment. Uses only a disposable project.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def skill_requests() -> list[dict]:
    """Read the published JSON examples as data, never execute Markdown instructions."""
    skill = Path(__file__).resolve().parents[1] / "skills/dev-manager/SKILL.md"
    matches = [part for part in skill.read_text(encoding="utf-8").split(chr(96)) if part.startswith("{") and part.endswith("}")]
    requests = [json.loads(raw) for raw in matches]
    assert len(requests) == 4 and requests[0] == {}
    return requests


async def check(binary: Path) -> None:
    with TemporaryDirectory(prefix="dm-mcp-") as temp:
        workspace = Path(temp) / "read only workspace"
        workspace.mkdir()
        (workspace / "src").mkdir()
        source = workspace / "src" / "fixture.rs"
        expected = "я needle\r\nneedle needle\r\n".encode()
        source.write_bytes(expected)
        (workspace / ".env").write_text("needle=not-in-scope\n", encoding="utf-8")
        (workspace / "unselected.rs").write_text("needle\n", encoding="utf-8")
        # Let the SDK manage its default minimal environment. Forward an
        # optional Linux loader path only when dependencies are unpacked locally.
        env = {"RUST_LOG": "trace"}
        if "LD_LIBRARY_PATH" in os.environ:
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        process = StdioServerParameters(
            command=str(binary),
            args=["mcp", "serve", "--workspace", str(workspace),
                  "--source", "src/fixture.rs"],
            env=env,
        )
        async with stdio_client(process) as (read, write):
            async with ClientSession(read, write) as session:
                hello = await session.initialize()
                assert hello.protocolVersion == "2025-11-25"
                assert set(tool.name for tool in (await session.list_tools()).tools) == {
                    "project.info", "code.search"
                }
                info = await session.call_tool("project.info", {})
                assert info.structuredContent == {
                    "name": "read only workspace", "sourceCount": 1, "readOnly": True,
                    "access": {"sourceExcerpts": False, "markerMetadata": False,
                               "write": False, "execute": False, "network": False},
                }
                found = await session.call_tool("code.search", {"query": "needle", "limit": 2})
                assert found.structuredContent == {
                    "matches": [
                        {"path": "src/fixture.rs", "line": 1, "column": 3},
                        {"path": "src/fixture.rs", "line": 2, "column": 1},
                    ],
                    "truncated": True,
                }
                invalid = await session.call_tool("code.search", {"query": "", "limit": 0})
                assert invalid.isError
        second = workspace / "src" / "with space.rs"
        second.write_bytes(b"nothing\r\nneedle\r\n")
        scoped = StdioServerParameters(
            command=str(binary),
            args=[*process.args, "--source", "src/with space.rs"],
            env=env,
        )
        async with stdio_client(scoped) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                found = await session.call_tool("code.search", {
                    "query": "needle", "limit": 1, "sourceId": "src/with space.rs",
                })
                assert found.structuredContent == {
                    "matches": [{"path": "src/with space.rs", "line": 2, "column": 1}],
                    "truncated": False,
                }
                second.write_text("modified after startup", encoding="utf-8")
                repeated = await session.call_tool("code.search", {
                    "query": "needle", "sourceId": "src/with space.rs",
                })
                assert repeated.structuredContent == found.structuredContent
                bounded = await session.call_tool("code.search", {
                    "query": "needle", "sourceId": "src/fixture.rs",
                    "lineRange": {"start": 2, "end": 2}, "limit": 2,
                })
                assert bounded.structuredContent == {
                    "matches": [{"path": "src/fixture.rs", "line": 2, "column": 1},
                                {"path": "src/fixture.rs", "line": 2, "column": 8}],
                    "truncated": False,
                }
                for args in (
                    {"lineRange": {"start": 1, "end": 2}},
                    {"sourceId": "src/fixture.rs", "lineRange": None},
                    {"sourceId": "src/fixture.rs", "lineRange": {"start": 2, "end": 1}},
                ):
                    assert (await session.call_tool("code.search", {"query": "needle", **args})).isError
                absent = await session.call_tool("code.search", {
                    "query": "modified", "sourceId": "src/with space.rs",
                })
                assert absent.structuredContent == {"matches": [], "truncated": False}
                for invalid_id in ("src/WITH SPACE.rs", "unselected.rs", "../src/fixture.rs",
                                   ".env", r"src\fixture.rs", "", None):
                    rejected = await session.call_tool("code.search", {
                        "query": "needle", "sourceId": invalid_id,
                    })
                    assert rejected.isError
                assert second.read_text(encoding="utf-8") == "modified after startup"
        opted_in = StdioServerParameters(
            command=str(binary),
            args=[*process.args, "--allow-source-read"],
            env=env,
        )
        async with stdio_client(opted_in) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                assert {tool.name for tool in (await session.list_tools()).tools} == {
                    "project.info", "code.search", "code.read",
                }
                access = (await session.call_tool("project.info", {})).structuredContent["access"]
                assert access == {"sourceExcerpts": True, "markerMetadata": False,
                                  "write": False, "execute": False, "network": False}
                source.write_text("edited after startup", encoding="utf-8")
                result = await session.call_tool(
                    "code.read", {"path": "src/fixture.rs", "start": 1, "count": 2}
                )
                assert result.structuredContent == {
                    "path": "src/fixture.rs",
                    "lines": [{"number": 1, "text": "я needle"},
                              {"number": 2, "text": "needle needle"}],
                }
                for path in ("../src/fixture.rs", ".env", "unselected.rs", r"src\fixture.rs"):
                    denied = await session.call_tool(
                        "code.read", {"path": path, "start": 1, "count": 1}
                    )
                    assert denied.isError
                assert source.read_text(encoding="utf-8") == "edited after startup"
                source.write_bytes(expected)
        opted_into_markers = StdioServerParameters(
            command=str(binary),
            args=[*process.args, "--marker", "z:src/fixture.rs:2",
                  "--marker", "a:src/fixture.rs:1",
                  "--marker", "a-long:src/fixture.rs:2"],
            env=env,
        )
        async with stdio_client(opted_into_markers) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                assert {tool.name for tool in (await session.list_tools()).tools} == {
                    "project.info", "code.search", "project.markers",
                }
                access = (await session.call_tool("project.info", {})).structuredContent["access"]
                assert access == {"sourceExcerpts": False, "markerMetadata": True,
                                  "write": False, "execute": False, "network": False}
                result = await session.call_tool("project.markers", {})
                assert result.structuredContent == {"markers": [
                    {"id": "a", "path": "src/fixture.rs", "line": 1},
                    {"id": "a-long", "path": "src/fixture.rs", "line": 2},
                    {"id": "z", "path": "src/fixture.rs", "line": 2},
                ]}
                filtered = await session.call_tool("project.markers", {"idPrefix": "a"})
                assert filtered.structuredContent == {"markers": [
                    {"id": "a", "path": "src/fixture.rs", "line": 1},
                    {"id": "a-long", "path": "src/fixture.rs", "line": 2},
                ]}
                exact = await session.call_tool("project.markers", {"id": "a"})
                assert exact.structuredContent == {"markers": [
                    {"id": "a", "path": "src/fixture.rs", "line": 1}
                ]}
                assert (await session.call_tool(
                    "project.markers", {"id": "unused"}
                )).structuredContent == {"markers": []}
                assert (await session.call_tool(
                    "project.markers", {"id": "a", "idPrefix": "a"}
                )).isError
                absent = await session.call_tool("project.markers", {"idPrefix": "unused"})
                assert absent.structuredContent == {"markers": []}
                for bad in ("", "../a", "A", "a" * 33):
                    rejected = await session.call_tool("project.markers", {"idPrefix": bad})
                    assert rejected.isError
                by_source = await session.call_tool(
                    "project.markers", {"sourceId": "src/fixture.rs"}
                )
                assert by_source.structuredContent == result.structuredContent
                no_marker = await session.call_tool(
                    "project.markers", {"sourceId": "unselected.rs"}
                )
                assert no_marker.structuredContent == {"markers": []}
                forbidden_source = await session.call_tool(
                    "project.markers", {"sourceId": "../src/fixture.rs"}
                )
                assert forbidden_source.isError
                for low, high, ids in [(1, 1, ["a"]), (2, 2, ["a-long", "z"]),
                                       (1, 2, ["a", "a-long", "z"]), (3, 4, [])]:
                    answer = await session.call_tool(
                        "project.markers", {"sourceRange": {
                            "sourceId": "src/fixture.rs", "start": low, "end": high,
                        }}
                    )
                    assert [m["id"] for m in answer.structuredContent["markers"]] == ids
                for prefix, first, last, ids in [
                    ("a", 2, 2, ["a-long"]),
                    ("a", 1, 2, ["a", "a-long"]),
                    ("a", 3, 4, []),
                    ("z", 1, 1, []),
                ]:
                    scoped_group = await session.call_tool("project.markers", {
                        "sourceRange": {"sourceId": "src/fixture.rs", "start": first, "end": last,
                                        "idPrefix": prefix},
                    })
                    assert not scoped_group.isError
                    assert [m["id"] for m in scoped_group.structuredContent["markers"]] == ids
                for bad_prefix in (None, "", "Upper", "x" * 33):
                    invalid_prefix = await session.call_tool("project.markers", {
                        "sourceRange": {"sourceId": "src/fixture.rs", "start": 1, "end": 2,
                                        "idPrefix": bad_prefix},
                    })
                    assert invalid_prefix.isError
                for invalid in [
                    {"sourceRange": {"sourceId": "src/fixture.rs", "start": 2, "end": 1}},
                    {"sourceRange": {"sourceId": "src/fixture.rs", "start": 0, "end": 2}},
                    {"sourceRange": {"sourceId": "../fixture.rs", "start": 1, "end": 2}},
                    {"sourceRange": {"sourceId": "src/fixture.rs", "start": 1, "end": 2**32}},
                    {"sourceRange": {"sourceId": "src/fixture.rs", "start": 1, "end": 2,
                                     "extra": True}},
                    {"id": "a", "sourceRange": {"sourceId": "src/fixture.rs", "start": 1, "end": 1}},
                ]:
                    assert (await session.call_tool("project.markers", invalid)).isError
                denied = await session.call_tool("project.markers", {"path": ".env"})
                assert denied.isError
        info_args, search_args, marker_args, read_args = skill_requests()
        documented = StdioServerParameters(
            command=str(binary),
            args=[*process.args, "--allow-source-read", "--marker", "entry:src/fixture.rs:1",
                  "--marker", "entry-other:src/fixture.rs:2", "--marker", "ignore:src/fixture.rs:2"],
            env=env,
        )
        async with stdio_client(documented) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                info = await session.call_tool("project.info", info_args)
                assert info.structuredContent["access"] == {
                    "sourceExcerpts": True, "markerMetadata": True,
                    "write": False, "execute": False, "network": False,
                }
                documented_search = await session.call_tool("code.search", search_args)
                assert documented_search.structuredContent == {
                    "matches": [{"path": "src/fixture.rs", "line": 1, "column": 3},
                                {"path": "src/fixture.rs", "line": 2, "column": 1}],
                    "truncated": True,
                }
                markers = await session.call_tool("project.markers", marker_args)
                assert [marker["id"] for marker in markers.structuredContent["markers"]] == ["entry", "entry-other"]
                excerpt = await session.call_tool("code.read", read_args)
                assert excerpt.structuredContent == {
                    "path": "src/fixture.rs", "lines": [{"number": 1, "text": "я needle"},
                                                        {"number": 2, "text": "needle needle"}],
                }
        ranges = StdioServerParameters(
            command=str(binary),
            args=[*process.args, "--marker", "area:src/fixture.rs:1-2",
                  "--marker", "point:src/fixture.rs:1"],
            env=env,
        )
        async with stdio_client(ranges) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.call_tool("project.markers", {})
                assert listing.structuredContent == {"markers": [
                    {"id": "area", "path": "src/fixture.rs", "line": 1, "endLine": 2},
                    {"id": "point", "path": "src/fixture.rs", "line": 1},
                ]}
                scope = {"sourceRange": {"sourceId": "src/fixture.rs", "start": 2, "end": 2}}
                overlap = await session.call_tool("project.markers", scope)
                assert [m["id"] for m in overlap.structuredContent["markers"]] == ["area"]
                scope["sourceRange"]["start"] = scope["sourceRange"]["end"] = 3
                outside = await session.call_tool("project.markers", scope)
                assert outside.structuredContent == {"markers": []}
                assert "code.read" not in {tool.name for tool in (await session.list_tools()).tools}
        assert source.read_bytes() == expected
        print("DM_MCP_OFFICIAL_CLIENT_PASS")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-mcp-client.py path/to/dm")
    asyncio.run(asyncio.wait_for(check(Path(sys.argv[1]).resolve()), 30))
