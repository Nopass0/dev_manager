#!/usr/bin/env python3
"""Read-only smoke through the official Python MCP SDK and the actual dm binary.

Run with mcp==1.26.0 or mcp==1.29.0 in a test environment. Uses only a disposable project.
"""
import asyncio
from contextlib import AsyncExitStack
import json
from importlib.metadata import version
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def skill_requests() -> list[dict]:
    """Read the published JSON examples as data, never execute Markdown instructions."""
    repository = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-B", str(repository / "scripts/test-mcp-skill-sync.py")],
                    check=True, timeout=60)
    subprocess.run([sys.executable, "-B", str(repository / "scripts/sync-mcp-skill.py"),
                    "--check"], check=True, timeout=15)
    with TemporaryDirectory(prefix="dm-mcp standalone skill ") as temp:
        # Only this folder is copied. Relative links must remain within it,
        # not fall back to the original checkout or a sibling project.
        root = Path(temp) / "isolated project" / ".agents/skills/dev-manager"
        shutil.copytree(repository / "skills/dev-manager", root)
        for markdown in root.rglob("*.md"):
            for link in re.findall(r"\]\(([^)]+)\)", markdown.read_text(encoding="utf-8")):
                if link.startswith(("https://", "http://", "#")):
                    continue
                destination = (markdown.parent / link.split("#", 1)[0]).resolve()
                assert destination.is_relative_to(root.resolve()), (markdown, link)
                assert destination.is_file(), (markdown, link)
        skill = root / "SKILL.md"
        matches = [part for part in skill.read_text(encoding="utf-8").split(chr(96))
                   if part.startswith("{") and part.endswith("}")]
        requests = [json.loads(raw) for raw in matches]
        print("DM_MCP_ISOLATED_SKILL_LINKS_PASS")
    assert len(requests) == 4 and requests[0] == {}
    return requests


async def validate_project_info(session: ClientSession, workspace: Path, count: int,
                                *, sources: bool = False, markers: bool = False) -> None:
    tools = (await session.list_tools()).tools
    schema = next(tool.outputSchema for tool in tools if tool.name == "project.info")
    assert schema is not None
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    info = await session.call_tool("project.info", {})
    data = info.structuredContent
    assert not info.isError
    assert data == {
        "name": workspace.name, "sourceCount": count, "readOnly": True,
        "access": {"sourceExcerpts": sources, "markerMetadata": markers,
                   "write": False, "execute": False, "network": False},
    }
    assert json.loads(info.content[0].text) == data
    validator.validate(data)
    for malformed in (
        {**data, "root": str(workspace)},
        {**data, "sourceCount": -1},
        {**data, "sourceCount": 65},
        {**data, "readOnly": False},
        {**data, "access": {**data["access"], "write": True}},
        {**data, "access": {**data["access"], "execute": True}},
        {**data, "access": {**data["access"], "network": True}},
        {**data, "access": {**data["access"], "sourceExcerpts": "true"}},
        {**data, "access": {"sourceExcerpts": sources, "markerMetadata": markers}},
    ):
        assert not validator.is_valid(malformed), malformed


async def check_documented_cli(binary: Path) -> None:
    example = Path(__file__).resolve().parents[1] / "skills/dev-manager/references/starter"
    config = json.loads((example / "client.example.json").read_text(encoding="utf-8"))
    assert config["command"] == "dm"
    with TemporaryDirectory(prefix="dm-mcp-documented-") as temp:
        root = Path(temp)
        workspace = root / "starter example"
        shutil.copytree(example, workspace)
        source = workspace / "src/fixture.rs"
        original = source.read_bytes()
        args = config["args"].copy()
        args[args.index("--workspace") + 1] = str(workspace)

        env = {"RUST_LOG": "off"}
        if "LD_LIBRARY_PATH" in os.environ:
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        process = StdioServerParameters(command=str(binary), args=args, env=env)
        async with stdio_client(process) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await validate_project_info(session, workspace, 1, markers=True)
                assert {tool.name for tool in (await session.list_tools()).tools} == {
                    "project.info", "code.search", "project.markers",
                }
                found = await session.call_tool("code.search", {"query": "RELEASE_LABEL"})
                assert not found.isError
                assert found.structuredContent == {"matches": [
                    {"path": "src/fixture.rs", "line": 1, "column": 11},
                    {"path": "src/fixture.rs", "line": 4, "column": 5},
                ], "truncated": False}
                marker = await session.call_tool("project.markers", {"id": "label"})
                assert not marker.isError
                assert marker.structuredContent == {"markers": [
                    {"id": "label", "path": "src/fixture.rs", "line": 3, "endLine": 5},
                ]}
        # The metadata-only startup config stays unchanged. A separate
        # explicit opt-in reads just the range identified by the same marker.
        request = json.loads((example / "excerpt.example.json").read_text(encoding="utf-8"))
        span = marker.structuredContent["markers"][0]
        assert request == {"tool": "code.read", "arguments": {
            "path": span["path"], "start": span["line"],
            "count": span["endLine"] - span["line"] + 1,
        }}
        excerpt_process = StdioServerParameters(
            command=str(binary), args=[*args, "--allow-source-read"], env=env,
        )
        async with stdio_client(excerpt_process) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await validate_project_info(session, workspace, 1, sources=True, markers=True)
                answer = await session.call_tool(request["tool"], request["arguments"])
                expected = {"path": "src/fixture.rs", "lines": [
                    {"number": 3, "text": "pub fn release_label() -> &'static str {"},
                    {"number": 4, "text": "    RELEASE_LABEL"},
                    {"number": 5, "text": "}"},
                ]}
                assert not answer.isError and answer.structuredContent == expected
                assert json.loads(answer.content[0].text) == expected
                schema = next(tool.outputSchema for tool in (await session.list_tools()).tools
                              if tool.name == "code.read")
                Draft202012Validator(schema).validate(expected)
        assert source.read_bytes() == original

        help_text = subprocess.run([binary, "mcp", "serve", "--help"], cwd=root,
                                   capture_output=True, text=True, encoding="utf-8",
                                   timeout=8, check=True).stdout
        for shell in ("bash", "powershell"):
            completion = subprocess.run([binary, "completions", shell], cwd=root,
                                        capture_output=True, text=True, encoding="utf-8",
                                        timeout=8, check=True)
            assert not completion.stderr
            for flag in ("--workspace", "--source", "--marker", "--allow-source-read"):
                assert flag in help_text and flag in completion.stdout, (shell, flag)
        print("DEV_MCP_DOCUMENTED_STARTER_AND_COMPLETIONS_PASS")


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
        empty = StdioServerParameters(command=str(binary),
                                      args=process.args[:4], env=env)
        async with stdio_client(empty) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await validate_project_info(session, workspace, 0)

        async with stdio_client(process) as (read, write):
            async with ClientSession(read, write) as session:
                hello = await session.initialize()
                assert hello.protocolVersion == "2025-11-25"
                assert set(tool.name for tool in (await session.list_tools()).tools) == {
                    "project.info", "code.search"
                }
                await validate_project_info(session, workspace, 1)
                found = await session.call_tool("code.search", {"query": "needle", "limit": 2})
                assert found.structuredContent == {
                    "matches": [
                        {"path": "src/fixture.rs", "line": 1, "column": 3},
                        {"path": "src/fixture.rs", "line": 2, "column": 1},
                    ],
                    "truncated": True,
                }
                search_schema = next(tool.outputSchema for tool in (await session.list_tools()).tools
                                     if tool.name == "code.search")
                assert search_schema is not None
                Draft202012Validator.check_schema(search_schema)
                search_validator = Draft202012Validator(search_schema)
                search_validator.validate(found.structuredContent)
                assert json.loads(found.content[0].text) == found.structuredContent
                empty_result = await session.call_tool("code.search", {"query": "not found"})
                assert empty_result.structuredContent == {"matches": [], "truncated": False}
                search_validator.validate(empty_result.structuredContent)
                valid_location = found.structuredContent["matches"][0]
                for bad in [
                    {"matches": [dict(valid_location, text="not metadata")], "truncated": False},
                    {"matches": [dict(valid_location, column=0)], "truncated": False},
                    {"matches": [valid_location] * 101, "truncated": True},
                    {"matches": [], "truncated": False, "contents": "unexpected"},
                ]:
                    assert not search_validator.is_valid(bad)
                invalid = await session.call_tool("code.search", {"query": "", "limit": 0})
                assert invalid.isError
        second = workspace / "src" / "with space.rs"
        second.write_bytes("nothing\r\nneedle\r\n// literal a+b and A+B\r\n🧊 e\u0301 é e\u0301\r\n".encode("utf-8"))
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
                for literal, expected_column in (("a+b", 12), ("A+B", 20), ("a.b", None)):
                    response = await session.call_tool("code.search", {
                        "query": literal, "sourceId": "src/with space.rs",
                    })
                    assert not response.isError
                    hits = ([] if expected_column is None else [
                        {"path": "src/with space.rs", "line": 3, "column": expected_column},
                    ])
                    assert response.structuredContent == {"matches": hits, "truncated": False}
                    assert json.loads(response.content[0].text) == response.structuredContent
                folded = await session.call_tool("code.search", {
                    "query": "A+b", "sourceId": "src/with space.rs",
                    "lineRange": {"start": 3, "end": 3}, "asciiIgnoreCase": True,
                })
                assert not folded.isError
                assert folded.structuredContent == {"matches": [
                    {"path": "src/with space.rs", "line": 3, "column": 12},
                    {"path": "src/with space.rs", "line": 3, "column": 20},
                ], "truncated": False}
                for flag in ("true", None):
                    invalid = await session.call_tool("code.search", {
                        "query": "a+b", "asciiIgnoreCase": flag,
                    })
                    assert invalid.isError
                folded_unicode = await session.call_tool("code.search", {
                    "query": "É", "asciiIgnoreCase": True, "sourceId": "src/with space.rs",
                })
                assert folded_unicode.structuredContent == {"matches": [], "truncated": False}
                # Scalar columns are neither UTF-8 bytes nor grapheme clusters.
                for query, columns in (("é", [6]), ("e\u0301", [3, 8])):
                    response = await session.call_tool("code.search", {
                        "query": query, "sourceId": "src/with space.rs",
                        "lineRange": {"start": 4, "end": 4},
                    })
                    assert not response.isError
                    expected_locations = {"matches": [
                        {"path": "src/with space.rs", "line": 4, "column": column}
                        for column in columns
                    ], "truncated": False}
                    assert response.structuredContent == expected_locations
                    assert json.loads(response.content[0].text) == expected_locations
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
        # A restart takes a fresh bounded snapshot without inheriting the
        # previous process's optional access or silently re-reading in place.
        async with stdio_client(scoped) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                assert {tool.name for tool in (await session.list_tools()).tools} == {
                    "project.info", "code.search",
                }
                replacement = await session.call_tool("code.search", {
                    "query": "modified", "sourceId": "src/with space.rs",
                })
                assert replacement.structuredContent == {"matches": [
                    {"path": "src/with space.rs", "line": 1, "column": 1},
                ], "truncated": False}
                old_match = await session.call_tool("code.search", {
                    "query": "needle", "sourceId": "src/with space.rs",
                })
                assert old_match.structuredContent == {"matches": [], "truncated": False}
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
                await validate_project_info(session, workspace, 1, sources=True)
                source.write_text("edited after startup", encoding="utf-8")
                result = await session.call_tool(
                    "code.read", {"path": "src/fixture.rs", "start": 1, "count": 2}
                )
                assert result.structuredContent == {
                    "path": "src/fixture.rs",
                    "lines": [{"number": 1, "text": "я needle"},
                              {"number": 2, "text": "needle needle"}],
                }
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                schema = tools["code.read"].outputSchema
                assert schema is not None, "opt-in code.read must advertise its output contract"
                Draft202012Validator.check_schema(schema)
                read_validator = Draft202012Validator(schema)
                read_validator.validate(result.structuredContent)
                assert json.loads(result.content[0].text) == result.structuredContent
                line = result.structuredContent["lines"][0]
                for malformed in (
                    {"path": "src/fixture.rs", "lines": []},
                    {"path": "src/fixture.rs", "lines": [line] * 33},
                    {"path": "src/fixture.rs", "lines": [{**line, "number": 0}]},
                    {"path": "src/fixture.rs", "lines": [{**line, "text": False}]},
                    {"path": "src/fixture.rs", "lines": [{**line, "text": "x" * 2049}]},
                    {"path": "src/fixture.rs", "lines": [{**line, "extra": True}]},
                    {**result.structuredContent, "source": "unexpected"},
                ):
                    assert not read_validator.is_valid(malformed), malformed
                for path in ("../src/fixture.rs", ".env", "unselected.rs", r"src\fixture.rs"):
                    denied = await session.call_tool(
                        "code.read", {"path": path, "start": 1, "count": 1}
                    )
                    assert denied.isError
                assert source.read_text(encoding="utf-8") == "edited after startup"
                source.write_bytes(expected)
        # The schema bounds line objects; the server still owns UTF-8 byte
        # accounting and complete-range checks, including multi-byte text.
        boundary = workspace / "src" / "boundary.rs"
        boundary_lines = [""] + ["ordinary"] * 31 + ["я" * 1024, "я", "🔧" * 511, "Z", "X", "Z"]
        boundary_bytes = "\r\n".join(boundary_lines).encode()
        boundary.write_bytes(boundary_bytes)
        boundary_process = StdioServerParameters(
            command=str(binary),
            args=[*opted_in.args, "--source", "src/boundary.rs"], env=env,
        )
        async with stdio_client(boundary_process) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                schema = next(t.outputSchema for t in (await session.list_tools()).tools
                              if t.name == "code.read")
                validator = Draft202012Validator(schema)
                # Cross-line ranges straddle the byte cap, excluding CRLF.
                # A separate read ends on the final line without EOL.
                assert [sum(len(line.encode()) for line in boundary_lines[33:end])
                        for end in (36, 37, 38)] == [2047, 2048, 2049]
                for start, count in ((1, 32), (33, 1), (34, 3), (34, 4), (38, 1)):
                    answer = await session.call_tool("code.read", {
                        "path": "src/boundary.rs", "start": start, "count": count,
                    })
                    assert not answer.isError
                    validator.validate(answer.structuredContent)
                    assert answer.structuredContent == {
                        "path": "src/boundary.rs",
                        "lines": [{"number": n, "text": boundary_lines[n - 1]}
                                  for n in range(start, start + count)],
                    }
                    assert json.loads(answer.content[0].text) == answer.structuredContent
                for start, count in ((1, 33), (33, 2), (34, 5), (38, 2)):
                    rejected = await session.call_tool("code.read", {
                        "path": "src/boundary.rs", "start": start, "count": count,
                    })
                    assert rejected.isError and rejected.structuredContent is None
        assert boundary.read_bytes() == boundary_bytes
        print("DEV_MCP_EXCERPT_SCHEMA_AND_BYTE_BOUNDARY_PASS")
        print("DM_MCP_EXCERPT_CRLF_AND_FINAL_LINE_PASS")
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
                await validate_project_info(session, workspace, 1, markers=True)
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
                await validate_project_info(session, workspace, 1, sources=True, markers=True)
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
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                assert set(tools) == {"project.info", "code.search", "project.markers"}
                schema = tools["project.markers"].outputSchema
                assert schema is not None
                Draft202012Validator.check_schema(schema)
                validator = Draft202012Validator(schema)
                listing = await session.call_tool("project.markers", {})
                validator.validate(listing.structuredContent)
                assert json.loads(listing.content[0].text) == listing.structuredContent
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
                validator.validate(outside.structuredContent)
                assert json.loads(outside.content[0].text) == outside.structuredContent
                point = listing.structuredContent["markers"][1]
                assert not validator.is_valid({"markers": [{**point, "line": 0}]})
                assert not validator.is_valid({"markers": [{**point, "endLine": "2"}]})
                assert not validator.is_valid({"markers": [{**point, "text": "unexpected"}]})
                assert not validator.is_valid({"markers": [point] * 17})
                assert "code.read" not in {tool.name for tool in (await session.list_tools()).tools}
        # Startup mistakes fail before stdio negotiation; one malformed
        # marker must not leave a reduced session running.
        long_source = workspace / "src" / "with space.rs"
        source_fixture = b"ordinary test line\r\n" * 36
        long_source.write_bytes(source_fixture)
        base = [str(binary), *process.args, "--source", "src/with space.rs"]
        max_read_only_markers = [f"m{i:02d}:src/with space.rs:{i + 1}" for i in reversed(range(16))]
        for markers in (
            [*max_read_only_markers, "extra:src/with space.rs:17"],
            ["area:src/with space.rs:2-34"],   # 33 inclusive lines
            ["area:src/with space.rs:35-37"],  # past EOF
            ["area:src/with space.rs:3-2"],    # reversed
            ["area:src/with space.rs:02-3"],   # noncanonical numeric form
            ["area:src/with space.rs:4", "area:src/fixture.rs:1"],
        ):
            rejected = await asyncio.create_subprocess_exec(
                *base, *[part for marker in markers for part in ("--marker", marker)],
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env={**os.environ, **env},
            )
            stdout, stderr = await rejected.communicate(b"")
            assert rejected.returncode == 1, (markers, rejected.returncode)
            assert stdout == b""
            assert b"ID:SOURCE:START-END" in stderr
        reopened = StdioServerParameters(
            command=str(binary),
            args=[*base[1:], "--marker", "area:src/with space.rs:2-33",
                  "--marker", "point:src/with space.rs:36-36"],
            env=env,
        )
        async with stdio_client(reopened) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                all_markers = await session.call_tool("project.markers", {})
                assert all_markers.structuredContent == {"markers": [
                    {"id": "area", "path": "src/with space.rs", "line": 2, "endLine": 33},
                    {"id": "point", "path": "src/with space.rs", "line": 36},
                ]}
                for first, last, prefix, ids in [
                    (1, 1, "a", []), (2, 2, "a", ["area"]),
                    (33, 34, "a", ["area"]), (34, 35, "a", []),
                    (36, 36, "p", ["point"]), (36, 36, "a", []),
                ]:
                    response = await session.call_tool("project.markers", {
                        "sourceRange": {"sourceId": "src/with space.rs", "start": first,
                                        "end": last, "idPrefix": prefix},
                    })
                    assert not response.isError
                    assert [marker["id"] for marker in response.structuredContent["markers"]] == ids
                assert "code.read" not in {tool.name for tool in (await session.list_tools()).tools}
        capped = StdioServerParameters(
            command=str(binary),
            args=[*base[1:], *[part for marker in max_read_only_markers for part in ("--marker", marker)]],
            env=env,
        )
        async with stdio_client(capped) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                all_markers = await session.call_tool("project.markers", {})
                assert all_markers.structuredContent == {"markers": [
                    {"id": f"m{i:02d}", "path": "src/with space.rs", "line": i + 1}
                    for i in range(16)
                ]}
                assert "code.read" not in {tool.name for tool in (await session.list_tools()).tools}
        assert source.read_bytes() == expected and long_source.read_bytes() == source_fixture
        await check_empty_startup_scope(binary, Path(temp), env)
        await check_independent_snapshots(binary, Path(temp), env)
        await check_search_limit_boundary(binary, Path(temp), env)
        await check_source_count_boundary(binary, Path(temp), env)
        await check_source_file_byte_boundary(binary, Path(temp), env)
        await check_exact_source_id_roundtrip(binary, Path(temp), env)
        await check_query_utf8_budget(binary, Path(temp), env)
        await check_literal_match_boundaries(binary, Path(temp), env)
        await check_concurrent_metadata_reads(binary, Path(temp), env)
        await check_independent_snapshot_generations(binary, Path(temp), env)
        await check_marker_id_boundaries(binary, Path(temp), env)
        await check_marker_source_id_byte_boundary(binary, Path(temp), env)
        await check_source_id_byte_boundary(binary, Path(temp), env)
        await check_project_name_scalar_boundary(binary, Path(temp), env)
        print("DM_MCP_OFFICIAL_CLIENT_PASS")


async def check_empty_startup_scope(binary: Path, root: Path, env: dict[str, str]) -> None:
    """A populated workspace with no --source arguments stays an empty snapshot."""
    workspace = root / "empty selection"
    workspace.mkdir()
    fixture = workspace / "sample.rs"
    data = b"ordinary visible example\r\n"
    fixture.write_bytes(data)
    params = StdioServerParameters(
        command=str(binary),
        args=["mcp", "serve", "--workspace", str(workspace)],
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 0)
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert set(tools) == {"project.info", "code.search"}
            info = await session.call_tool("project.info", {"sourceOffset": 0})
            assert not info.isError
            assert info.structuredContent["sourcePage"] == {"ids": [], "nextOffset": None}
            assert json.loads(info.content[0].text) == info.structuredContent
            Draft202012Validator(tools["project.info"].outputSchema).validate(info.structuredContent)
            search = await session.call_tool("code.search", {"query": "ordinary"})
            assert not search.isError
            assert search.structuredContent == {"matches": [], "truncated": False}
            assert json.loads(search.content[0].text) == search.structuredContent
            Draft202012Validator(tools["code.search"].outputSchema).validate(search.structuredContent)
            beyond = await session.call_tool("project.info", {"sourceOffset": 1})
            assert beyond.isError
            recovered = await session.call_tool("project.info", {"sourceOffset": 0})
            assert not recovered.isError and recovered.structuredContent == info.structuredContent
    assert fixture.read_bytes() == data
    print("DM_MCP_EMPTY_STARTUP_SCOPE_PASS")


async def check_independent_snapshots(binary: Path, root: Path, env: dict[str, str]) -> None:
    """Same relative Unicode source and marker ID remain local to each stdio session."""
    source_id = "src/план работ.rs"
    first, second = root / "project one", root / "project two"
    a, b = first / source_id, second / source_id
    for path in (a, b):
        path.parent.mkdir(parents=True)
    first_line = "ровно 🔧e\u0301 alpha"
    a_initial = (first_line + "\r\nalpha again\r\n").encode("utf-8")
    a_edited = "new snapshot\n".encode("utf-8")
    b_initial = "отдельно\r\nпункт beta\r\nbeta\r\n".encode("utf-8")
    a.write_bytes(a_initial)
    b.write_bytes(b_initial)

    async def start(stack: AsyncExitStack, project: Path, lines: str,
                    *, excerpts: bool = False) -> ClientSession:
        params = StdioServerParameters(
            command=str(binary),
            args=["mcp", "serve", "--workspace", str(project), "--source", source_id,
                  "--marker", f"entry:{source_id}:{lines}",
                  *(["--allow-source-read"] if excerpts else [])],
            env=env,
        )
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        expected_tools = {"project.info", "code.search", "project.markers"}
        if excerpts:
            expected_tools.add("code.read")
        assert {tool.name for tool in (await session.list_tools()).tools} == expected_tools
        await validate_project_info(session, project, 1, sources=excerpts, markers=True)
        return session

    async def data(session: ClientSession, tool: str, args: dict) -> dict:
        answer = await session.call_tool(tool, args)
        assert not answer.isError
        assert answer.structuredContent is not None
        return answer.structuredContent

    async def marker(session: ClientSession) -> list[dict]:
        return (await data(session, "project.markers", {"id": "entry"}))["markers"]

    async def find(session: ClientSession, query: str) -> dict:
        return await data(session, "code.search", {"query": query, "sourceId": source_id})

    async with AsyncExitStack() as stack:
        one = await start(stack, first, "1-2", excerpts=True)
        two = await start(stack, second, "2-3")
        assert (await data(one, "project.info", {}))["name"] == first.name
        assert (await data(two, "project.info", {}))["name"] == second.name
        before_one, before_two = await marker(one), await marker(two)
        assert before_one == [{"id": "entry", "path": source_id, "line": 1, "endLine": 2}]
        assert before_two == [{"id": "entry", "path": source_id, "line": 2, "endLine": 3}]
        before_matches = (await find(one, "alpha"))["matches"]
        assert before_matches == [
            {"path": source_id, "line": 1, "column": 11},
            {"path": source_id, "line": 2, "column": 1},
        ]
        assert (await find(two, "beta"))["matches"] == [
            {"path": source_id, "line": 2, "column": 7},
            {"path": source_id, "line": 3, "column": 1},
        ]
        assert await find(one, "beta") == {"matches": [], "truncated": False}
        assert await find(two, "alpha") == {"matches": [], "truncated": False}
        a.write_bytes(a_edited)
        assert await marker(one) == before_one and await marker(two) == before_two
        assert await find(one, "new snapshot") == {"matches": [], "truncated": False}
        assert (await find(one, "alpha"))["matches"] == before_matches
        hit = before_matches[0]
        excerpt = await data(one, "code.read", {
            "path": hit["path"], "start": hit["line"], "count": 1,
        })
        assert excerpt == {"path": source_id, "lines": [{"number": 1, "text": first_line}]}
        offset = hit["column"] - 1
        assert excerpt["lines"][0]["text"][offset:offset + len("alpha")] == "alpha"
        assert a.read_bytes() == a_edited and b.read_bytes() == b_initial
    async with AsyncExitStack() as stack:
        fresh = await start(stack, first, "1")
        assert await marker(fresh) == [{"id": "entry", "path": source_id, "line": 1}]
        assert (await find(fresh, "new snapshot"))["matches"] == [
            {"path": source_id, "line": 1, "column": 1}
        ]
        assert await find(fresh, "alpha") == {"matches": [], "truncated": False}
    assert a.read_bytes() == a_edited and b.read_bytes() == b_initial



async def check_source_count_boundary(binary: Path, root: Path, env: dict[str, str]) -> None:
    """The exact source cap is accepted without silently including another file."""
    workspace = root / "source cap project"
    (workspace / "src").mkdir(parents=True)
    names = [f"src/member {i:02d}.rs" for i in range(65)]
    fixture = b"snapshot member\r\n"
    for name in names:
        (workspace / name).write_bytes(fixture)
    base = ["mcp", "serve", "--workspace", str(workspace)]
    # Reverse the arguments to show that search output uses stable source IDs.
    selected = [part for name in reversed(names[:64]) for part in ("--source", name)]
    params = StdioServerParameters(command=str(binary), args=[*base, *selected], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 64)
            schema = next(t.outputSchema for t in (await session.list_tools()).tools
                          if t.name == "project.info")
            assert schema is not None
            offset = 0
            enumerated: list[str] = []
            while True:
                assert offset == len(enumerated) < 64
                info = await session.call_tool("project.info", {"sourceOffset": offset})
                assert not info.isError
                data = info.structuredContent
                Draft202012Validator(schema).validate(data)
                assert json.loads(info.content[0].text) == data
                assert data["access"]["sourceExcerpts"] is False
                page = data["sourcePage"]
                assert page["ids"] == names[offset:offset + 4]
                enumerated.extend(page["ids"])
                nxt = page["nextOffset"]
                if nxt is None:
                    break
                assert isinstance(nxt, int) and nxt > offset
                offset = nxt
            assert enumerated == names[:64] and names[64] not in enumerated
            # Clients may resume from any source offset, not only from a
            # cursor that the server returned previously. Check every
            # overlapping page and its exact bounded next offset twice.
            for start in range(65):
                expected_page = {
                    "ids": names[start:min(start + 4, 64)],
                    "nextOffset": start + 4 if start + 4 < 64 else None,
                }
                first = await session.call_tool("project.info", {"sourceOffset": start})
                second = await session.call_tool("project.info", {"sourceOffset": start})
                for page_answer in (first, second):
                    assert not page_answer.isError
                    actual = page_answer.structuredContent
                    assert actual["sourcePage"] == expected_page
                    assert actual["sourceCount"] == 64
                    assert json.loads(page_answer.content[0].text) == actual
                    Draft202012Validator(schema).validate(actual)
                assert first.structuredContent == second.structuredContent
            end = await session.call_tool("project.info", {"sourceOffset": 64})
            assert not end.isError and end.structuredContent["sourcePage"] == {
                "ids": [], "nextOffset": None,
            }
            for invalid in ({"sourceOffset": 65}, {"sourceOffset": None}, {"sourceOffset": -1},
                            {"sourceOffset": "1"}, {"sourcePath": "../ignored.rs"}):
                assert (await session.call_tool("project.info", invalid)).isError
            await validate_project_info(session, workspace, 64)
            result = await session.call_tool("code.search", {"query": "snapshot member", "limit": 65})
            expected = {
                "matches": [{"path": name, "line": 1, "column": 1} for name in names[:64]],
                "truncated": False,
            }
            assert not result.isError and result.structuredContent == expected
            assert json.loads(result.content[0].text) == expected
            assert {tool.name for tool in (await session.list_tools()).tools} == {"project.info", "code.search"}
    over = subprocess.run([str(binary), *base, *selected, "--source", names[64]],
                          input=b"", capture_output=True, timeout=5, env={**os.environ, **env})
    assert over.returncode != 0 and not over.stdout
    assert b"at most 64 source files" in over.stderr
    assert all((workspace / name).read_bytes() == fixture for name in names)
    print("DM_MCP_SOURCE_COUNT_BOUNDARY_PASS")
    print("DM_MCP_SOURCE_PAGINATION_PASS")


async def check_source_file_byte_boundary(binary: Path, root: Path,
                                          env: dict[str, str]) -> None:
    """A complete file at the startup snapshot cap is never silently truncated."""
    workspace = root / "source byte limit"
    workspace.mkdir()
    source_id = "точная граница.rs"
    source = workspace / source_id
    tail = "é LAST_TOKEN"
    suffix = b"\r\n" + tail.encode()
    size = 128 * 1024
    data = b"//" + b"x" * (size - 2 - len(suffix)) + suffix
    assert len(data) == size
    source.write_bytes(data)
    args = ["mcp", "serve", "--workspace", str(workspace), "--source", source_id,
            "--allow-source-read", "--marker", f"tail:{source_id}:2"]
    params = StdioServerParameters(command=str(binary), args=args, env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 1, sources=True, markers=True)
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            cases = [
                ("code.search", {"query": "LAST_TOKEN", "sourceId": source_id},
                 {"matches": [{"path": source_id, "line": 2, "column": 3}], "truncated": False}),
                ("project.markers", {"id": "tail"},
                 {"markers": [{"id": "tail", "path": source_id, "line": 2}]}),
                ("code.read", {"path": source_id, "start": 2, "count": 1},
                 {"path": source_id, "lines": [{"number": 2, "text": tail}]}),
            ]
            for tool, arguments, expected in cases:
                answer = await session.call_tool(tool, arguments)
                assert not answer.isError and answer.structuredContent == expected
                assert json.loads(answer.content[0].text) == expected
                Draft202012Validator(tools[tool].outputSchema).validate(expected)
    assert source.read_bytes() == data

    larger = data + b"!"
    source.write_bytes(larger)
    rejected = subprocess.run([str(binary), *args], cwd=workspace, input=b"",
                              capture_output=True, timeout=5, env={**os.environ, **env})
    assert rejected.returncode != 0 and not rejected.stdout
    assert b"128 KiB" in rejected.stderr, rejected.stderr
    assert source.read_bytes() == larger
    print("DM_MCP_SOURCE_FILE_BYTE_BOUNDARY_PASS")


async def check_exact_source_id_roundtrip(binary: Path, root: Path,
                                          env: dict[str, str]) -> None:
    """Reuse the same discovered Unicode ID across three read-only tools."""
    workspace = root / "explicit Unicode source IDs"
    (workspace / "src").mkdir(parents=True)
    name = "src/Файл с пробелом.rs"
    other_name = "src/other.rs"
    fixtures = {name: "заголовок\r\nneedle exactly\r\n".encode(),
                other_name: b"another needle\r\n"}
    for source_id, raw in fixtures.items():
        (workspace / source_id).write_bytes(raw)
    args = ["mcp", "serve", "--workspace", str(workspace), "--source", name,
            "--source", other_name, "--allow-source-read", "--marker", f"proof:{name}:2"]
    params = StdioServerParameters(command=str(binary), args=args, env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 2, sources=True, markers=True)
            page = await session.call_tool("project.info", {"sourceOffset": 0})
            assert not page.isError
            listing = page.structuredContent["sourcePage"]
            assert listing == {"ids": [other_name, name], "nextOffset": None}
            source_id = listing["ids"][1]

            async def check(tool, arguments, expected):
                result = await session.call_tool(tool, arguments)
                assert not result.isError
                assert result.structuredContent == expected
                assert json.loads(result.content[0].text) == expected

            await check("code.search", {"query": "needle", "sourceId": source_id},
                        {"matches": [{"path": name, "line": 2, "column": 1}], "truncated": False})
            await check("code.read", {"path": source_id, "start": 2, "count": 1},
                        {"path": name, "lines": [{"number": 2, "text": "needle exactly"}]})
            await check("project.markers", {"sourceId": source_id},
                        {"markers": [{"id": "proof", "path": name, "line": 2}]})
            wrong_case = source_id.replace("Ф", "ф")
            assert wrong_case != source_id
            for tool, arguments in [
                ("code.search", {"query": "needle", "sourceId": wrong_case}),
                ("code.read", {"path": wrong_case, "start": 2, "count": 1}),
            ]:
                result = await session.call_tool(tool, arguments)
                assert result.isError and result.structuredContent is None
            await check("project.markers", {"sourceId": wrong_case}, {"markers": []})
    assert all((workspace / source_id).read_bytes() == raw for source_id, raw in fixtures.items())
    print("DM_MCP_DISCOVERED_UNICODE_ID_ROUNDTRIP_PASS")


async def check_query_utf8_budget(binary: Path, root: Path, env: dict[str, str]) -> None:
    """Verify the documented UTF-8 byte budget with ordinary multibyte queries."""
    project = root / "unicode queries"
    project.mkdir()
    name = "строки.rs"
    source = project / name
    latin, emoji = "é" * 128, "🧊" * 64
    data = f"key {latin}\r\nsecond {emoji}\r\n".encode("utf-8")
    source.write_bytes(data)
    params = StdioServerParameters(command=str(binary), env=env, args=[
        "mcp", "serve", "--workspace", str(project), "--source", name,
    ])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for needle, line, column in ((latin, 1, 5), (emoji, 2, 8)):
                assert len(needle.encode("utf-8")) == 256
                result = await session.call_tool("code.search", {"query": needle, "sourceId": name})
                expected = {"matches": [{"path": name, "line": line, "column": column}],
                            "truncated": False}
                assert not result.isError and result.structuredContent == expected
                assert json.loads(result.content[0].text) == expected
                too_long = await session.call_tool("code.search", {
                    "query": needle + "a", "sourceId": name,
                })
                assert too_long.isError
            still_readable = await session.call_tool("code.search", {"query": "second"})
            assert still_readable.structuredContent == {
                "matches": [{"path": name, "line": 2, "column": 1}], "truncated": False,
            }
    assert source.read_bytes() == data
    print("DM_MCP_QUERY_UTF8_BUDGET_PASS")


async def check_search_limit_boundary(binary: Path, root: Path, env: dict[str, str]) -> None:
    """Distinguish an exactly filled result page from one with an omitted match."""
    project = root / "literal result cap"
    project.mkdir()
    first, second = "a results.rs", "z tail.rs"
    fixtures = {first: b"flag flag\r\n" * 50, second: b"flag\r\n"}
    for name, content in fixtures.items():
        (project / name).write_bytes(content)
    params = StdioServerParameters(
        command=str(binary),
        args=["mcp", "serve", "--workspace", str(project), "--source", second, "--source", first],
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert set(tools) == {"project.info", "code.search"}
            schema = tools["code.search"].outputSchema
            assert schema is not None
            validator = Draft202012Validator(schema)
            locations = [
                {"path": first, "line": line, "column": column}
                for line in range(1, 51) for column in (1, 6)
            ]

            async def search(extra, matches, truncated):
                answer = await session.call_tool("code.search", {"query": "flag", **extra})
                assert not answer.isError
                expected = {"matches": matches, "truncated": truncated}
                assert answer.structuredContent == expected
                validator.validate(answer.structuredContent)
                assert json.loads(answer.content[0].text) == expected

            await search({"limit": 100}, locations, True)
            await search({"sourceId": first, "limit": 100}, locations, False)
            await search({"sourceId": first, "limit": 99}, locations[:99], True)
            ranged = {"sourceId": first, "lineRange": {"start": 50, "end": 50}}
            await search({**ranged, "limit": 2}, locations[-2:], False)
            await search({**ranged, "limit": 1}, locations[-2:-1], True)
            assert (await session.call_tool("code.search", {"query": "flag", "limit": 101})).isError
            await search({"sourceId": second, "limit": 1},
                         [{"path": second, "line": 1, "column": 1}], False)
    assert all((project / name).read_bytes() == content for name, content in fixtures.items())
    print("DM_MCP_EXACT_SEARCH_LIMIT_PASS")


async def check_literal_match_boundaries(binary: Path, root: Path, env: dict[str, str]) -> None:
    """Exercise literal punctuation, non-overlapping matches and EOF through stdio."""
    project = root / "literal and eof"
    project.mkdir()
    name = "границы поиска.rs"
    source = project / name
    original = "é🔧 .* .* caf\r\naaaaa\r\nCafé CAFE\u0301 КЕДР кедр\r\nend .*".encode("utf-8")
    source.write_bytes(original)
    sibling = project / "other.rs"
    sibling_bytes = b"caf CAF cafe\r\n"
    sibling.write_bytes(sibling_bytes)
    params = StdioServerParameters(
        command=str(binary),
        args=["mcp", "serve", "--workspace", str(project), "--source", name, "--source", sibling.name],
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert set(tools) == {"project.info", "code.search"}
            schema = tools["code.search"].outputSchema
            assert schema is not None
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema)

            async def expect(query, positions, extra=None, truncated=False):
                answer = await session.call_tool("code.search", {
                    "query": query, "sourceId": name, **(extra or {}),
                })
                expected = {"matches": [
                    {"path": name, "line": line, "column": column}
                    for line, column in positions
                ], "truncated": truncated}
                assert not answer.isError
                assert answer.structuredContent == expected
                assert json.loads(answer.content[0].text) == expected
                validator.validate(answer.structuredContent)

            await expect(".*", [(1, 4), (1, 7), (4, 5)])
            await expect("aa", [(2, 1), (2, 3)])
            await expect("aa", [(2, 1)], {"limit": 1}, truncated=True)
            await expect("aa", [(2, 1), (2, 3)], {"limit": 2})
            await expect(".*", [(4, 5)], {"lineRange": {"start": 4, "end": 4}, "limit": 1})
            # ASCII case folding neither folds non-ASCII case nor normalizes accents.
            insensitive = {"asciiIgnoreCase": True}
            await expect("CAFé", [])
            await expect("CAFé", [(3, 1)], insensitive)
            await expect("cafe\u0301", [(3, 6)], insensitive)
            await expect("CAFÉ", [], insensitive)
            await expect("кедр", [(3, 17)], insensitive)
            scoped = {"asciiIgnoreCase": True, "lineRange": {"start": 3, "end": 3}}
            # The sibling and excluded lines must not influence truncation.
            await expect("caf", [(3, 1)], {**scoped, "limit": 1}, truncated=True)
            await expect("caf", [(3, 1), (3, 6)], {**scoped, "limit": 2})
            await expect("caf", [], {**scoped, "lineRange": {"start": 4, "end": 4}, "limit": 1})
    assert source.read_bytes() == original
    assert sibling.read_bytes() == sibling_bytes
    print("DM_MCP_LITERAL_MATCH_BOUNDARIES_PASS")


async def check_concurrent_metadata_reads(binary: Path, root: Path, env: dict[str, str]) -> None:
    """Verify response correlation for ordinary concurrent SDK reads."""
    project = root / "one read-only session"
    project.mkdir()
    first, second = "first.rs", "second.rs"
    files = {first: "alpha\r\n".encode(), second: "é beta".encode()}
    for name, content in files.items():
        (project / name).write_bytes(content)
    params = StdioServerParameters(
        command=str(binary),
        args=["mcp", "serve", "--workspace", str(project), "--source", second, "--source", first,
              "--marker", f"alpha:{first}:1", "--marker", f"beta:{second}:1"],
        env=env,
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert set(tools) == {"project.info", "project.markers", "code.search"}
            reads = [
                ("code.search", {"query": "alpha", "sourceId": first},
                 {"matches": [{"path": first, "line": 1, "column": 1}], "truncated": False}),
                ("project.markers", {"id": "beta"},
                 {"markers": [{"id": "beta", "path": second, "line": 1}]}),
                ("code.search", {"query": "beta", "sourceId": second},
                 {"matches": [{"path": second, "line": 1, "column": 3}], "truncated": False}),
                ("project.info", {}, {"name": project.name, "sourceCount": 2, "readOnly": True,
                  "access": {"sourceExcerpts": False, "markerMetadata": True, "write": False,
                             "execute": False, "network": False}}),
            ]
            for batch in (reads, reads[::-1]):
                answers = await asyncio.gather(*(session.call_tool(tool, args) for tool, args, _ in batch))
                for answer, (tool, _, expected) in zip(answers, batch, strict=True):
                    assert not answer.isError
                    assert answer.structuredContent == expected
                    assert json.loads(answer.content[0].text) == expected
                    Draft202012Validator(tools[tool].outputSchema).validate(expected)
            # Ordinary schema errors interleaved with valid read requests
            # must not consume another response or change the session grant.
            invalid = [
                ("code.search", {"query": "", "limit": 0}, None),
                ("project.markers", {"id": "alpha", "idPrefix": "a"}, None),
                ("project.info", {"sourceOffset": -1}, None),
            ]
            mixed = [reads[0], invalid[0], reads[1], invalid[1], reads[2], invalid[2], reads[3]]
            for batch in (mixed, mixed[::-1]):
                answers = await asyncio.gather(*(session.call_tool(tool, args) for tool, args, _ in batch))
                for answer, (tool, _, expected) in zip(answers, batch, strict=True):
                    if expected is None:
                        assert answer.isError and answer.structuredContent is None
                        assert len(answer.content) == 1 and answer.content[0].text
                    else:
                        assert not answer.isError and answer.structuredContent == expected
                        assert json.loads(answer.content[0].text) == expected
                        Draft202012Validator(tools[tool].outputSchema).validate(expected)
            await validate_project_info(session, project, 2, markers=True)
            assert {tool.name for tool in (await session.list_tools()).tools} == set(tools)
            print("DM_MCP_MIXED_CONCURRENT_RESPONSES_PASS")
    assert all((project / name).read_bytes() == content for name, content in files.items())
    print("DM_MCP_CONCURRENT_METADATA_RESPONSES_PASS")


async def check_independent_snapshot_generations(binary: Path, root: Path,
                                                 env: dict[str, str]) -> None:
    """A reconnect snapshots current source and never changes an open session."""
    project = root / "обновление снимка"
    project.mkdir()
    name = "пример с пробелом.rs"
    path = project / name
    original = "old label\r\n".encode("utf-8")
    edited = "ёж résumé\r\nnew label\r\n".encode("utf-8")
    path.write_bytes(original)
    args = ["mcp", "serve", "--workspace", str(project), "--source", name]
    old_params = StdioServerParameters(command=str(binary), args=args, env=env)
    newer_params = StdioServerParameters(command=str(binary),
                                        args=[*args, "--allow-source-read"], env=env)

    async def find(session, query, positions):
        result = await session.call_tool("code.search", {"query": query, "sourceId": name})
        expected = {"matches": [{"path": name, "line": line, "column": column}
                                for line, column in positions], "truncated": False}
        assert not result.isError
        assert result.structuredContent == expected
        assert json.loads(result.content[0].text) == expected

    async with stdio_client(old_params) as (old_read, old_write):
        async with ClientSession(old_read, old_write) as old:
            await old.initialize()
            await validate_project_info(old, project, 1)
            await find(old, "old label", [(1, 1)])
            path.write_bytes(edited)
            async with stdio_client(newer_params) as (new_read, new_write):
                async with ClientSession(new_read, new_write) as new:
                    await new.initialize()
                    await validate_project_info(new, project, 1, sources=True)
                    assert {tool.name for tool in (await old.list_tools()).tools} == {
                        "project.info", "code.search",
                    }
                    assert {tool.name for tool in (await new.list_tools()).tools} == {
                        "project.info", "code.search", "code.read",
                    }
                    await asyncio.gather(find(old, "old label", [(1, 1)]),
                                         find(old, "new label", []),
                                         find(new, "old label", []),
                                         find(new, "new label", [(2, 1)]))
                    read = await new.call_tool("code.read", {"path": name, "start": 1, "count": 2})
                    expected = {"path": name, "lines": [
                        {"number": 1, "text": "ёж résumé"}, {"number": 2, "text": "new label"},
                    ]}
                    assert not read.isError
                    assert read.structuredContent == expected
                    assert json.loads(read.content[0].text) == expected
                    assert path.read_bytes() == edited
            await find(old, "old label", [(1, 1)])
            await find(old, "new label", [])
    assert path.read_bytes() == edited
    print("DM_MCP_INDEPENDENT_STARTUP_SNAPSHOTS_PASS")


async def check_marker_id_boundaries(binary: Path, root: Path, env: dict[str, str]) -> None:
    """A 32-byte marker ID is returned and filtered exactly; 33 bytes fail startup."""
    workspace = root / "marker id length"
    workspace.mkdir()
    source_id = "test.rs"
    source = workspace / source_id
    initial = "ёж\r\nmarker\nlast".encode("utf-8")
    source.write_bytes(initial)
    long_id = "a" + "b" * 30 + "9"
    another_id = "a" + "b" * 30 + "8"
    assert len(long_id.encode()) == 32
    base = ["mcp", "serve", "--workspace", str(workspace), "--source", source_id]
    # No excerpts, writes, execution or network are requested for this session.
    params = StdioServerParameters(command=str(binary),
        args=[*base, "--marker", f"{long_id}:{source_id}:2-3",
              "--marker", f"{another_id}:{source_id}:1"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 1, markers=True)
            listing = await session.list_tools()
            schema = next(t.outputSchema for t in listing.tools if t.name == "project.markers")
            validator = Draft202012Validator(schema)
            assert "code.read" not in {t.name for t in listing.tools}
            expected = [{"id": another_id, "path": source_id, "line": 1},
                        {"id": long_id, "path": source_id, "line": 2, "endLine": 3}]
            for request, rows in [({}, expected),
                                  ({"id": long_id}, expected[1:]),
                                  ({"id": another_id}, expected[:1]),
                                  ({"sourceRange": {"sourceId": source_id, "start": 3, "end": 3,
                                                    "idPrefix": long_id}}, expected[1:]),
                                  ({"sourceRange": {"sourceId": source_id, "start": 1, "end": 1,
                                                    "idPrefix": long_id}}, [])]:
                result = await session.call_tool("project.markers", request)
                assert not result.isError
                assert result.structuredContent == {"markers": rows}
                assert json.loads(result.content[0].text) == result.structuredContent
                validator.validate(result.structuredContent)
            invalid = await session.call_tool("project.markers", {"id": long_id + "0"})
            assert invalid.isError
    bad = subprocess.run([str(binary), *base, "--marker", f"{long_id}0:{source_id}:2"],
        input=b"", capture_output=True, env={**os.environ, **env}, timeout=10)
    assert bad.returncode == 1 and bad.stdout == b""
    assert b"ID:SOURCE:START-END" in bad.stderr
    assert source.read_bytes() == initial
    print("DM_MCP_MARKER_ID_BOUNDARY_PASS")


async def check_marker_source_id_byte_boundary(binary: Path, root: Path,
                                               env: dict[str, str]) -> None:
    """Marker-source budget is 256 UTF-8 bytes, unlike source selection."""
    workspace = root / "marker source id bytes"
    (workspace / "src").mkdir(parents=True)
    # Each filename component is below 255 UTF-8 bytes; the path has
    # few enough UTF-16 code units for ordinary Windows runner paths.
    boundary = "src/" + "界" * 83 + ".rs"
    larger = "src/" + "界" * 83 + "a.rs"
    assert (len(boundary.encode()), len(larger.encode())) == (256, 257)
    fixtures = {boundary: b"one needle\r\nlast", larger: b"two needle\nlast"}
    for path, data in fixtures.items():
        (workspace / path).write_bytes(data)
    base = ["mcp", "serve", "--workspace", str(workspace), "--source", boundary,
            "--source", larger]
    marker = ["--marker", f"proof:{boundary}:1-2"]
    params = StdioServerParameters(command=str(binary), args=[*base, *marker], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 2, markers=True)
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {"project.info", "code.search", "project.markers"}
            schema = next(t.outputSchema for t in tools if t.name == "project.markers")
            validator = Draft202012Validator(schema)
            page = await session.call_tool("project.info", {"sourceOffset": 0})
            assert not page.isError
            # Both source IDs are legitimate startup paths.
            assert set(page.structuredContent["sourcePage"]["ids"]) == {boundary, larger}
            for path in (boundary, larger):
                result = await session.call_tool("code.search", {"query": "needle", "sourceId": path})
                assert not result.isError
                assert result.structuredContent == {"matches": [
                    {"path": path, "line": 1, "column": 5}], "truncated": False}
            expected = {"markers": [{"id": "proof", "path": boundary, "line": 1, "endLine": 2}]}
            for request in [
                {"sourceId": boundary},
                {"sourceRange": {"sourceId": boundary, "start": 2, "end": 2}},
            ]:
                result = await session.call_tool("project.markers", request)
                assert not result.isError and result.structuredContent == expected
                assert json.loads(result.content[0].text) == expected
                validator.validate(result.structuredContent)
            for request in [
                {"sourceId": larger},
                {"sourceRange": {"sourceId": larger, "start": 1, "end": 2}},
            ]:
                result = await session.call_tool("project.markers", request)
                assert result.isError and result.structuredContent is None
    rejected = subprocess.run([str(binary), *base, *marker, "--marker", f"too-long:{larger}:1"],
                              input=b"", capture_output=True, env={**os.environ, **env}, timeout=10)
    assert rejected.returncode == 1 and rejected.stdout == b""
    assert b"ID:SOURCE:START-END" in rejected.stderr
    assert all((workspace / path).read_bytes() == data for path, data in fixtures.items())
    print("DM_MCP_MARKER_SOURCE_ID_BYTE_BOUNDARY_PASS")


async def check_source_id_byte_boundary(binary: Path, root: Path,
                                        env: dict[str, str]) -> None:
    """Source selection accepts an exact 512-byte ID, not 513 bytes."""
    workspace = root / "p512"
    # Two Unicode components, each within filesystem component limits.
    # UTF-16 path length is much shorter than the UTF-8 byte budget.
    directory = "界" * 84
    filename = "語" * 84 + ".rs"
    boundary = f"src/{directory}/{filename}"
    larger = f"src/{directory}a/{filename}"
    assert (len(boundary.encode()), len(larger.encode())) == (512, 513)
    fixtures = {boundary: "ёж needle\r\nlast".encode("utf-8"),
                larger: b"outside selection\n"}
    for path, data in fixtures.items():
        target = workspace / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    base = ["mcp", "serve", "--workspace", str(workspace), "--source", boundary]
    params = StdioServerParameters(command=str(binary),
        args=[*base, "--allow-source-read"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, workspace, 1, sources=True)
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert set(tools) == {"project.info", "code.search", "code.read"}
            page = await session.call_tool("project.info", {"sourceOffset": 0})
            assert not page.isError
            assert page.structuredContent["sourcePage"] == {"ids": [boundary], "nextOffset": None}
            assert json.loads(page.content[0].text) == page.structuredContent
            for tool, args, expected in [
                ("code.search", {"query": "needle", "sourceId": boundary},
                 {"matches": [{"path": boundary, "line": 1, "column": 4}], "truncated": False}),
                ("code.read", {"path": boundary, "start": 1, "count": 2},
                 {"path": boundary, "lines": [{"number": 1, "text": "ёж needle"},
                                                {"number": 2, "text": "last"}]}),
            ]:
                result = await session.call_tool(tool, args)
                assert not result.isError and result.structuredContent == expected
                assert json.loads(result.content[0].text) == expected
                Draft202012Validator(tools[tool].outputSchema).validate(expected)
            for tool, args in [
                ("code.search", {"query": "outside", "sourceId": larger}),
                ("code.read", {"path": larger, "start": 1, "count": 1}),
            ]:
                result = await session.call_tool(tool, args)
                assert result.isError and result.structuredContent is None
    rejected = subprocess.run([str(binary), *base, "--source", larger],
        input=b"", capture_output=True, env={**os.environ, **env}, timeout=10)
    assert rejected.returncode == 1 and rejected.stdout == b""
    assert b"source path must be visible and project-relative" in rejected.stderr
    assert all((workspace / path).read_bytes() == data for path, data in fixtures.items())
    print("DM_MCP_SOURCE_ID_BYTE_BOUNDARY_PASS")


async def check_project_name_scalar_boundary(binary: Path, root: Path,
                                             env: dict[str, str]) -> None:
    """Project display name is bounded by Unicode scalars, not UTF-8 bytes."""
    # Below common Windows and Linux path-component limits, including the
    # multibyte characters, while differing by exactly one Unicode scalar.
    boundary = "a" * 126 + "ёж"
    larger = boundary + "b"
    assert (len(boundary), len(larger)) == (128, 129)
    assert len(boundary.encode("utf-8")) > 128
    approved, rejected = root / boundary, root / larger
    fixtures = {approved: "needle ёж\r\nlast".encode("utf-8"), rejected: b"outside session\n"}
    for workspace, content in fixtures.items():
        workspace.mkdir()
        (workspace / "fixture.rs").write_bytes(content)
    args = ["mcp", "serve", "--workspace", str(approved), "--source", "fixture.rs"]
    params = StdioServerParameters(command=str(binary), args=args, env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await validate_project_info(session, approved, 1)
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert set(tools) == {"project.info", "code.search"}
            result = await session.call_tool("project.info", {})
            assert not result.isError and result.structuredContent["name"] == boundary
            schema = Draft202012Validator(tools["project.info"].outputSchema)
            assert not schema.is_valid({**result.structuredContent, "name": larger})
            found = await session.call_tool("code.search", {"query": "needle", "sourceId": "fixture.rs"})
            assert not found.isError and found.structuredContent == {"matches": [
                {"path": "fixture.rs", "line": 1, "column": 1}], "truncated": False}
            assert json.loads(found.content[0].text) == found.structuredContent
    bad_args = ["mcp", "serve", "--workspace", str(rejected), "--source", "fixture.rs"]
    failure = subprocess.run([str(binary), *bad_args], input=b"", capture_output=True,
                             env={**os.environ, **env}, timeout=10)
    assert failure.returncode == 1 and failure.stdout == b""
    assert b"invalid workspace name" in failure.stderr
    assert all((workspace / "fixture.rs").read_bytes() == content
               for workspace, content in fixtures.items())
    print("DM_MCP_PROJECT_NAME_SCALAR_BOUNDARY_PASS")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-mcp-client.py path/to/dm")
    print("DM_MCP_CLIENT_SDK_VERSION=" + version("mcp"), flush=True)
    dm = Path(sys.argv[1]).resolve()
    asyncio.run(asyncio.wait_for(check_documented_cli(dm), 30))
    asyncio.run(asyncio.wait_for(check(dm), 30))
