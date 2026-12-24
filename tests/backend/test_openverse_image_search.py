import asyncio

from backend.app.agent.research.openverse_images import (
    OpenverseImageSearchProvider,
    hydrate_missing_image_sources,
)


class FakeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "results": [
                {
                    "url": "https://images.example/laptop.jpg",
                    "title": "Laptop on desk",
                    "creator": "Photographer",
                    "license": "cc0",
                    "foreign_landing_url": "https://source.example/laptop",
                    "mature": False,
                },
                {
                    "url": "https://images.example/restricted.jpg",
                    "license": "by-nc",
                },
                {
                    "url": "http://images.example/insecure.jpg",
                    "license": "pdm",
                },
                {
                    "url": "https://images.example/headphones.jpg",
                    "title": "Headphones",
                    "license": "pdm",
                    "mature": False,
                },
            ],
        }


class FakeAsyncClient:
    requests = []

    def __init__(self, **kwargs):
        self.timeout = kwargs["timeout"]

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, url, *, params, headers):
        self.requests.append((url, params, headers))
        return FakeResponse()


def test_openverse_search_filters_to_https_cc0_and_public_domain(monkeypatch):
    FakeAsyncClient.requests = []
    monkeypatch.setattr(
        "backend.app.agent.research.openverse_images.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(OpenverseImageSearchProvider().execute("image_search", {
        "query": "  laptop   product  ",
        "limit": 3,
    }))

    assert result["status"] == "success"
    assert result["query"] == "laptop product"
    assert [item["url"] for item in result["results"]] == [
        "https://images.example/laptop.jpg",
        "https://images.example/headphones.jpg",
    ]
    url, params, headers = FakeAsyncClient.requests[0]
    assert url == "https://api.openverse.org/v1/images/"
    assert params == {
        "q": "laptop product",
        "license": "cc0,pdm",
        "page_size": 3,
        "mature": "false",
    }
    assert headers == {"Accept": "application/json"}


def test_openverse_search_validates_query_length_and_result_limit():
    provider = OpenverseImageSearchProvider()
    too_long = asyncio.run(provider.execute("image_search", {
        "query": "x" * 121,
        "limit": 1,
    }))
    full_prompt = asyncio.run(provider.execute("image_search", {
        "query": "Build a website for my store contact me user@example.com",
        "limit": 1,
    }))
    invalid_limit = asyncio.run(provider.execute("image_search", {
        "query": "laptop",
        "limit": True,
    }))

    assert too_long["status"] == "failed"
    assert "2 to 120 characters" in too_long["error"]
    assert full_prompt["status"] == "failed"
    assert "generic terms only" in full_prompt["error"]
    assert invalid_limit["status"] == "failed"
    assert "limit must be from 1 to 3" in invalid_limit["error"]


def test_hydrate_missing_image_sources_runs_after_generation_and_prunes_unavailable_images():
    message = {
        "version": "1.0",
        "createSurface": {
            "components": [
                {"id": "root", "component": "Container", "children": ["found", "missing"]},
                {"id": "found", "component": "Image", "props": {"src": "", "alt": "Laptop"}},
                {"id": "missing", "component": "Image", "props": {"src": "", "alt": "Unlisted object"}},
                {"id": "existing", "component": "Image", "props": {
                    "src": "https://images.example/existing.jpg",
                    "alt": "Existing image",
                }},
            ],
        },
    }

    class Provider:
        calls = []

        async def execute(self, name, arguments):
            self.calls.append((name, arguments))
            if arguments["query"] == "Laptop":
                return {"status": "success", "results": [{
                    "url": "https://images.example/laptop.jpg",
                }]}
            return {"status": "empty", "results": []}

    provider = Provider()
    warnings = asyncio.run(hydrate_missing_image_sources(message, provider))
    components = message["createSurface"]["components"]

    assert components[0]["children"] == ["found"]
    assert components[1]["props"]["src"] == "https://images.example/laptop.jpg"
    assert components[2]["id"] == "existing"
    assert len(provider.calls) == 2
    assert warnings == ["An Image node was omitted because no reusable image was found."]
