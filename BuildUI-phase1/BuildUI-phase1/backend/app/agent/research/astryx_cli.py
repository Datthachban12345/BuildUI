"""Size-limited access to the repository-pinned Astryx CLI."""
import asyncio
import json
import logging
import shutil
import subprocess
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple


logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[4]
_MAX_CLI_STDOUT_BYTES = 256_000
_MAX_TOOL_RESULT_BYTES = 8_000
_MAX_STDERR_BYTES = 2_000
_CACHE_TTL_SECONDS = 300
_CACHE_SIZE = 128

_DETAILS = {"brief", "compact", "full"}
_SEARCH_TYPES = ("component", "hook", "doc", "template", "theme")
_NON_REFERENCE_FIELDS = {"source", "sourcecode", "tsx", "code", "files", "scaffold"}
_TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "astryx_search",
            "description": "Search Astryx design-system docs, components, templates, hooks, and themes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "type": {"type": ["string", "null"], "enum": [*_SEARCH_TYPES, None]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                "required": ["query", "type", "limit"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "astryx_component",
            "description": "Read the documented props, variants, and usage of an Astryx component.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "detail": {"type": "string", "enum": ["compact", "full"]},
                },
                "required": ["name", "detail"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "astryx_docs",
            "description": "Read an Astryx documentation topic, such as tokens or principles.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "detail": {"type": "string", "enum": ["brief", "full"]},
                },
                "required": ["topic", "detail"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "astryx_template",
            "description": "List or read an Astryx template. This tool never writes files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": ["string", "null"]},
                },
                "required": ["name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "astryx_build",
            "description": (
                "Read Astryx's page-building workflow or find matching template, "
                "component, and block references. This command never writes files."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": ["string", "null"]},
                    "type": {
                        "type": ["string", "null"],
                        "enum": ["component", "hook", "template", None],
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 5},
                },
                "required": ["query", "type", "limit"],
                "additionalProperties": False,
            },
        },
    },
]

CommandRunner = Callable[
    [List[str], Path, Optional[float], int],
    Awaitable[Tuple[int, bytes, bytes]],
]


def _sanitize_reference(value: Any) -> Any:
    if isinstance(value, str):
        return value[:800]
    if isinstance(value, list):
        return [_sanitize_reference(item) for item in value[:15]]
    if isinstance(value, dict):
        return {
            key: _sanitize_reference(item)
            for key, item in list(value.items())[:50]
            if isinstance(key, str) and key.lower() not in _NON_REFERENCE_FIELDS
        }
    return value


class AstryxCLIProvider:
    """Runs only read-oriented Astryx commands and returns typed JSON results."""

    def __init__(
        self,
        *,
        repo_root: Path = _REPO_ROOT,
        cache_ttl_seconds: float = _CACHE_TTL_SECONDS,
        cache_size: int = _CACHE_SIZE,
        command_runner: Optional[CommandRunner] = None,
    ) -> None:
        self.repo_root = repo_root
        self.cache_ttl_seconds = cache_ttl_seconds
        self.cache_size = cache_size
        self.command_runner = command_runner or self._run_command
        self._cache: OrderedDict[str, Tuple[float, Dict[str, Any]]] = OrderedDict()
        self._cache_lock = asyncio.Lock()

    @staticmethod
    def tool_definitions() -> List[Dict[str, Any]]:
        return json.loads(json.dumps(_TOOL_DEFINITIONS))

    def _installed_cli(self) -> Tuple[str, Path, str]:
        root_package_file = self.repo_root / "package.json"
        package_file = self.repo_root / "node_modules" / "@astryxdesign" / "cli" / "package.json"
        root_package = json.loads(root_package_file.read_text(encoding="utf-8"))
        package = json.loads(package_file.read_text(encoding="utf-8"))
        if not isinstance(root_package, dict) or not isinstance(package, dict):
            raise ValueError("Package metadata must contain JSON objects")
        root_dependencies = root_package.get("devDependencies")
        package_bin = package.get("bin")
        if not isinstance(root_dependencies, dict) or not isinstance(package_bin, dict):
            raise FileNotFoundError("Pinned Astryx CLI package metadata is incomplete")
        version = package.get("version")
        expected_version = root_dependencies.get("@astryxdesign/cli")
        entry = package_bin.get("astryx")
        node = shutil.which("node")
        if not isinstance(expected_version, str):
            raise FileNotFoundError("The repository does not pin @astryxdesign/cli")
        if version != expected_version:
            raise ValueError(f"Installed Astryx CLI {version!r} does not match pinned {expected_version!r}")
        if not isinstance(version, str) or not isinstance(entry, str) or not node:
            raise FileNotFoundError("Pinned Astryx CLI package or Node.js executable is unavailable")
        entry_path = (package_file.parent / entry).resolve()
        if not entry_path.is_file():
            raise FileNotFoundError("Astryx CLI entry point is missing from the installed package")
        return node, entry_path, version

    async def execute(self, tool_name: str, arguments: Any) -> Dict[str, Any]:
        """Validate one model tool call, run its local CLI command, and cache success."""
        try:
            argv = self._arguments_to_argv(tool_name, arguments)
            node, entry, version = self._installed_cli()
        except (ValueError, FileNotFoundError, OSError, json.JSONDecodeError) as exc:
            status = "unavailable" if isinstance(exc, (FileNotFoundError, OSError)) else "failed"
            return {"status": status, "tool": tool_name, "error": str(exc)}

        cache_key = json.dumps(
            [version, tool_name, argv],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        async with self._cache_lock:
            cached = self._cache.get(cache_key)
            if cached and cached[0] > time.monotonic():
                self._cache.move_to_end(cache_key)
                return dict(cached[1], cached=True)
            if cached:
                del self._cache[cache_key]

        try:
            return_code, stdout, stderr = await self.command_runner(
                [node, str(entry), *argv, "--json"],
                self.repo_root,
                None,
                _MAX_CLI_STDOUT_BYTES,
            )
        except asyncio.TimeoutError:
            return {"status": "timeout", "tool": tool_name, "cli_version": version}
        except FileNotFoundError as exc:
            return {"status": "unavailable", "tool": tool_name, "error": str(exc)}
        except (OSError, RuntimeError) as exc:
            error_type = type(exc).__name__
            logger.warning("Astryx CLI invocation failed (%s): %r", error_type, exc)
            return {
                "status": "failed",
                "tool": tool_name,
                "code": "ERR_CLI_INVOCATION",
                "error_type": error_type,
            }

        search_fallback: Optional[Dict[str, Any]] = None
        if tool_name == "astryx_search" and arguments.get("type") in {"component", "hook", "template"}:
            try:
                initial_envelope = json.loads(stdout.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                initial_envelope = None
            if (
                isinstance(initial_envelope, dict)
                and initial_envelope.get("code") == "ERR_CORE_NOT_FOUND"
            ):
                fallback_arguments = dict(arguments, type=None)
                fallback_argv = self._arguments_to_argv(tool_name, fallback_arguments)
                try:
                    return_code, stdout, stderr = await self.command_runner(
                        [node, str(entry), *fallback_argv, "--json"],
                        self.repo_root,
                        None,
                        _MAX_CLI_STDOUT_BYTES,
                    )
                except asyncio.TimeoutError:
                    return {"status": "timeout", "tool": tool_name, "cli_version": version}
                except FileNotFoundError as exc:
                    return {"status": "unavailable", "tool": tool_name, "error": str(exc)}
                except (OSError, RuntimeError) as exc:
                    error_type = type(exc).__name__
                    logger.warning("Astryx fallback search failed (%s): %r", error_type, exc)
                    return {
                        "status": "failed",
                        "tool": tool_name,
                        "code": "ERR_CLI_FALLBACK_INVOCATION",
                        "error_type": error_type,
                    }
                search_fallback = {
                    "reason": "ERR_CORE_NOT_FOUND",
                    "requested_type": arguments.get("type"),
                    "used_type": None,
                }

        if len(stdout) > _MAX_CLI_STDOUT_BYTES or len(stderr) > _MAX_STDERR_BYTES:
            return {"status": "failed", "tool": tool_name, "error": "Astryx CLI output exceeded its limit"}
        try:
            envelope = json.loads(stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {"status": "invalid_json", "tool": tool_name, "cli_version": version}
        if not isinstance(envelope, dict) or envelope.get("apiVersion") != 1:
            return {"status": "invalid_json", "tool": tool_name, "cli_version": version}

        if isinstance(envelope.get("error"), str):
            return {
                "status": "failed",
                "tool": tool_name,
                "cli_version": version,
                "code": envelope.get("code", "ERR_UNKNOWN"),
                "error": envelope["error"][:500],
                "suggestions": envelope.get("suggestions", [])[:5]
                if isinstance(envelope.get("suggestions"), list) else [],
            }
        response_type = envelope.get("type")
        expected_prefix = {
            "astryx_search": "search",
            "astryx_component": "component.",
            "astryx_docs": "docs.",
            "astryx_template": "template.",
            "astryx_build": "build.",
        }[tool_name]
        if (
            not isinstance(response_type, str)
            or not response_type.startswith(expected_prefix)
            or not isinstance(envelope.get("data"), (dict, list))
            or not self._answered_by_expected_cli(envelope, version)
            or return_code != 0
        ):
            logger.warning(
                "Astryx response did not match the pinned CLI contract: tool=%s exit=%s type=%r stderr=%s",
                tool_name,
                return_code,
                response_type,
                stderr.decode("utf-8", errors="replace")[:_MAX_STDERR_BYTES],
            )
            return {"status": "failed", "tool": tool_name, "cli_version": version, "code": "ERR_INVALID_RESPONSE"}

        safe_envelope = dict(envelope)
        safe_envelope["data"] = _sanitize_reference(envelope["data"])
        meta = envelope.get("meta")
        cli_partial = isinstance(meta, dict) and bool(meta.get("partial"))
        result = {
            "status": "partial" if search_fallback or cli_partial else "success",
            "tool": tool_name,
            "cli_version": version,
            "response": safe_envelope,
        }
        if search_fallback:
            result["fallback"] = search_fallback
        if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > _MAX_TOOL_RESULT_BYTES:
            return {
                "status": "failed",
                "tool": tool_name,
                "cli_version": version,
                "code": "ERR_RESEARCH_RESULT_TOO_LARGE",
            }
        async with self._cache_lock:
            self._cache[cache_key] = (time.monotonic() + self.cache_ttl_seconds, result)
            self._cache.move_to_end(cache_key)
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return dict(result, cached=False)

    @staticmethod
    def _answered_by_expected_cli(envelope: Dict[str, Any], version: str) -> bool:
        meta = envelope.get("meta")
        answered_by = meta.get("answeredBy") if isinstance(meta, dict) else None
        return isinstance(answered_by, dict) and answered_by.get("cli") == version

    @staticmethod
    def _arguments_to_argv(tool_name: str, arguments: Any) -> List[str]:
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be a JSON object")

        def exact_keys(*names: str) -> None:
            if set(arguments) != set(names):
                raise ValueError("Tool arguments do not match the declared schema")

        def text(value: Any, name: str, maximum: int = 160) -> str:
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > maximum
                or "\x00" in value
            ):
                raise ValueError(f"{name} must be a non-empty string of at most {maximum} characters")
            return value.strip()

        if tool_name == "astryx_search":
            exact_keys("query", "type", "limit")
            query = text(arguments.get("query"), "query")
            if query.startswith("-"):
                raise ValueError("query cannot start with an option marker")
            limit = arguments.get("limit")
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
                raise ValueError("limit must be an integer between 1 and 5")
            argv = ["search", query]
            search_type = arguments.get("type")
            if search_type is not None:
                if not isinstance(search_type, str) or search_type not in _SEARCH_TYPES:
                    raise ValueError("type is not an allowed Astryx search domain")
                argv.extend(["--type", search_type])
            return [*argv, "--limit", str(limit)]

        if tool_name == "astryx_component":
            exact_keys("name", "detail")
            name = text(arguments.get("name"), "name", 100)
            if name.startswith("-"):
                raise ValueError("component name cannot start with an option marker")
            detail = arguments.get("detail")
            if not isinstance(detail, str) or detail not in {"compact", "full"}:
                raise ValueError("detail is not an allowed value")
            return ["component", name, "--detail", detail]

        if tool_name == "astryx_docs":
            exact_keys("topic", "detail")
            topic = text(arguments.get("topic"), "topic", 120)
            if topic.startswith("-") or ".." in topic:
                raise ValueError("topic contains a forbidden path or option marker")
            detail = arguments.get("detail")
            if not isinstance(detail, str) or detail not in {"brief", "full"}:
                raise ValueError("detail is not an allowed value")
            return ["docs", topic, *(["--full"] if detail == "full" else [])]

        if tool_name == "astryx_template":
            exact_keys("name")
            name = arguments.get("name")
            if name is None:
                return ["template", "--list"]
            template_name = text(name, "name", 100)
            if template_name.startswith("-") or ".." in template_name:
                raise ValueError("template name contains a forbidden path or option marker")
            return ["template", template_name]

        if tool_name == "astryx_build":
            exact_keys("query", "type", "limit")
            query_value = arguments.get("query")
            argv = ["build"]
            if query_value is not None:
                query = text(query_value, "query")
                if query.startswith("-"):
                    raise ValueError("query cannot start with an option marker")
                argv.append(query)
            build_type = arguments.get("type")
            if build_type is not None:
                if not isinstance(build_type, str) or build_type not in {"component", "hook", "template"}:
                    raise ValueError("type is not an allowed Astryx build domain")
                if query_value is None:
                    raise ValueError("type requires a build query")
                argv.extend(["--type", build_type])
            limit = arguments.get("limit")
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5:
                raise ValueError("limit must be an integer between 1 and 5")
            if query_value is not None:
                argv.extend(["--limit", str(limit)])
            return argv

        raise ValueError(f"Unknown Astryx tool: {tool_name}")

    @staticmethod
    async def _read_limited(stream: asyncio.StreamReader, limit: int) -> bytes:
        chunks: List[bytes] = []
        total = 0
        while True:
            chunk = await stream.read(8192)
            if not chunk:
                return b"".join(chunks)
            total += len(chunk)
            if total > limit:
                raise RuntimeError("Astryx CLI output exceeded its limit")
            chunks.append(chunk)

    @staticmethod
    def _read_limited_blocking(
        stream: Any,
        limit: int,
        process: subprocess.Popen,
    ) -> bytes:
        chunks: List[bytes] = []
        total = 0
        while True:
            chunk = stream.read(8192)
            if not chunk:
                return b"".join(chunks)
            total += len(chunk)
            if total > limit:
                try:
                    process.kill()
                except OSError:
                    pass
                raise RuntimeError("Astryx CLI output exceeded its limit")
            chunks.append(chunk)

    @classmethod
    async def _run_blocking_command(
        cls,
        command: List[str],
        cwd: Path,
        timeout: Optional[float],
        stdout_limit: int,
    ) -> Tuple[int, bytes, bytes]:
        process = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert process.stdout is not None
        assert process.stderr is not None
        stdout_task = asyncio.create_task(asyncio.to_thread(
            cls._read_limited_blocking,
            process.stdout,
            stdout_limit,
            process,
        ))
        stderr_task = asyncio.create_task(asyncio.to_thread(
            cls._read_limited_blocking,
            process.stderr,
            _MAX_STDERR_BYTES,
            process,
        ))
        wait_task = asyncio.create_task(asyncio.to_thread(process.wait))
        try:
            return_code, stdout, stderr = await asyncio.wait_for(
                asyncio.gather(wait_task, stdout_task, stderr_task),
                timeout=timeout,
            )
            return return_code, stdout, stderr
        except (asyncio.TimeoutError, RuntimeError, asyncio.CancelledError):
            try:
                process.kill()
            except OSError:
                pass
            await asyncio.to_thread(process.wait)
            stdout_task.cancel()
            stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise

    @classmethod
    async def _run_command(
        cls,
        command: List[str],
        cwd: Path,
        timeout: Optional[float],
        stdout_limit: int,
    ) -> Tuple[int, bytes, bytes]:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=str(cwd),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except NotImplementedError:
            return await cls._run_blocking_command(command, cwd, timeout, stdout_limit)

        assert process.stdout is not None
        assert process.stderr is not None
        stdout_task = asyncio.create_task(cls._read_limited(process.stdout, stdout_limit))
        stderr_task = asyncio.create_task(cls._read_limited(process.stderr, _MAX_STDERR_BYTES))
        try:
            wait_task = asyncio.create_task(process.wait())
            return_code, stdout, stderr = await asyncio.wait_for(
                asyncio.gather(wait_task, stdout_task, stderr_task),
                timeout=timeout,
            )
            return return_code, stdout, stderr
        except (asyncio.TimeoutError, RuntimeError, asyncio.CancelledError):
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
            stdout_task.cancel()
            stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise


_provider: Optional[AstryxCLIProvider] = None


def get_astryx_cli_provider() -> AstryxCLIProvider:
    global _provider
    if _provider is None:
        _provider = AstryxCLIProvider()
    return _provider
