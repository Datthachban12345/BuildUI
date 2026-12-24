"""Query Openverse for reusable image assets after A2UI generation."""
import asyncio
import re
from typing import Any, Dict, List
from urllib.parse import urlsplit

import httpx


_OPENVERSE_IMAGES_URL = "https://api.openverse.org/v1/images/"
_MAX_QUERY_LENGTH = 120
_MAX_QUERY_WORDS = 8
_MAX_RESULTS = 3
_ALLOWED_LICENSES = {"cc0", "pdm"}
_EMAIL_PATTERN = re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
_PHONE_PATTERN = re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)")

_TOOL_DEFINITION = {
    "type": "function",
    "function": {
        "name": "image_search",
        "description": (
            "Search Openverse for reusable CC0/Public Domain photos matching a visual subject. "
            "Send only short generic object or scene terms, never the full user prompt, names, "
            "or personal data. Use returned HTTPS image URLs in A2UI Image.props.src."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 2, "maxLength": _MAX_QUERY_LENGTH},
                "limit": {"type": "integer", "minimum": 1, "maximum": _MAX_RESULTS},
            },
            "required": ["query", "limit"],
            "additionalProperties": False,
        },
    },
}


def _is_https_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(parsed.hostname)


async def hydrate_missing_image_sources(
    message: Dict[str, Any],
    provider: "OpenverseImageSearchProvider",
    max_images: int = 3,
) -> List[str]:
    """Retrieve sources for unbound Image nodes after the model has chosen an operation."""
    action = "createSurface" if "createSurface" in message else "updateComponents"
    payload = message.get(action)
    components = payload.get("components") if isinstance(payload, dict) else None
    if not isinstance(components, list):
        return []

    warnings: List[str] = []
    removed_ids = set()
    retrieved = 0
    query_results: Dict[str, str] = {}

    for component in components:
        if not isinstance(component, dict) or component.get("component") != "Image":
            continue
        props = component.get("props")
        if not isinstance(props, dict) or (isinstance(props.get("src"), str) and props["src"].strip()):
            continue

        component_id = component.get("id")
        alt = props.get("alt")
        if not isinstance(alt, str) or len(alt.split()) > _MAX_QUERY_WORDS:
            warnings.append("An Image node was omitted because its alt text is not a short search query.")
            if isinstance(component_id, str):
                removed_ids.add(component_id)
            continue

        query = " ".join(alt.split())
        if query not in query_results:
            if retrieved >= max_images:
                warnings.append("Additional Image nodes were omitted because the per-request search limit was reached.")
                if isinstance(component_id, str):
                    removed_ids.add(component_id)
                continue
            retrieved += 1
            try:
                result = await provider.execute("image_search", {"query": query, "limit": 1})
            except (httpx.HTTPError, OSError, RuntimeError, asyncio.TimeoutError, ValueError):
                result = {"status": "failed", "results": []}
            results = result.get("results") if isinstance(result, dict) else None
            first_result = results[0] if isinstance(results, list) and results else None
            image_url = first_result.get("url") if isinstance(first_result, dict) else None
            query_results[query] = image_url if _is_https_url(image_url) else ""
            if not query_results[query]:
                if isinstance(result, dict) and result.get("status") == "failed":
                    warnings.append("An Image node was omitted because image retrieval failed.")
                else:
                    warnings.append("An Image node was omitted because no reusable image was found.")

        image_url = query_results[query]
        if image_url:
            props["src"] = image_url
        elif isinstance(component_id, str):
            removed_ids.add(component_id)

    if removed_ids:
        payload["components"] = [
            component for component in components
            if not isinstance(component, dict) or component.get("id") not in removed_ids
        ]
        for component in payload["components"]:
            if not isinstance(component, dict):
                continue
            children = component.get("children")
            if isinstance(children, list):
                component["children"] = [
                    child for child in children
                    if not isinstance(child, str) or child not in removed_ids
                ]
    return warnings


class OpenverseImageSearchProvider:
    """Search Openverse and return a small, license-filtered retrieval context."""

    @staticmethod
    def tool_definitions() -> List[Dict[str, Any]]:
        return [_TOOL_DEFINITION]

    async def execute(self, tool_name: str, arguments: Any) -> Dict[str, Any]:
        if tool_name != "image_search":
            return {"status": "failed", "error": "Unsupported image search tool."}
        if not isinstance(arguments, dict):
            return {"status": "failed", "error": "Image search arguments must be an object."}

        query = arguments.get("query")
        limit = arguments.get("limit")
        if not isinstance(query, str):
            return {"status": "failed", "error": "Image search query must be a string."}
        query = " ".join(query.split())
        if len(query) < 2 or len(query) > _MAX_QUERY_LENGTH:
            return {
                "status": "failed",
                "error": f"Image search query must be 2 to {_MAX_QUERY_LENGTH} characters.",
            }
        if (
            len(query.split()) > _MAX_QUERY_WORDS
            or _EMAIL_PATTERN.search(query)
            or _PHONE_PATTERN.search(query)
        ):
            return {
                "status": "failed",
                "error": "Image search accepts short generic terms only, not full prompts or personal data.",
            }
        if isinstance(limit, bool) or not isinstance(limit, int) or limit not in range(1, _MAX_RESULTS + 1):
            return {"status": "failed", "error": f"Image search limit must be from 1 to {_MAX_RESULTS}."}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    _OPENVERSE_IMAGES_URL,
                    params={
                        "q": query,
                        "license": "cc0,pdm",
                        "page_size": limit,
                        "mature": "false",
                    },
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {
                "status": "failed",
                "provider": "Openverse",
                "error": f"Image search failed: {type(exc).__name__}.",
            }

        raw_results = payload.get("results") if isinstance(payload, dict) else None
        results: List[Dict[str, str]] = []
        if isinstance(raw_results, list):
            for item in raw_results:
                if not isinstance(item, dict):
                    continue
                license_code = item.get("license")
                image_url = item.get("url")
                if (
                    not isinstance(license_code, str)
                    or license_code.lower() not in _ALLOWED_LICENSES
                    or not _is_https_url(image_url)
                    or item.get("mature") is True
                ):
                    continue
                title = item.get("title")
                creator = item.get("creator")
                source_url = item.get("foreign_landing_url")
                result = {
                    "url": image_url[:1000],
                    "alt": (title.strip() if isinstance(title, str) else query)[:160],
                    "license": license_code.lower(),
                }
                if isinstance(creator, str) and creator.strip():
                    result["creator"] = creator.strip()[:120]
                if _is_https_url(source_url):
                    result["source_url"] = source_url[:1000]
                results.append(result)
                if len(results) >= limit:
                    break

        return {
            "status": "success" if results else "empty",
            "provider": "Openverse",
            "query": query,
            "results": results,
        }
