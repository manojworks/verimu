"""The `youtube_views` adapter (design §14.1): view counts of the videos linked from the
source database, read through the YouTube Data API (public data, API key only).

Counts are fetched first and then written as one snapshot, so no database transaction stays
open while the API is being called. Popularity only: these records never feed field values.
"""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

ADAPTER_VERSION = "youtube_views-1"
SOURCE_NAME = "youtube_views"
API_URL = "https://www.googleapis.com/youtube/v3/videos"
BATCH = 50
"""The API returns at most 50 videos per request; each request costs one quota unit."""
DESCRIPTION_CHARS = 1000

_VIDEO_ID = re.compile(r"(?:youtube\.com/(?:embed/|watch\?(?:.*&)?v=|v/|shorts/)|youtu\.be/)"
                       r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")


class ViewsError(RuntimeError):
    """The API refused the request (bad key, quota exceeded) or kept failing."""


def video_id(url: str | None) -> str | None:
    """The 11-character video id in a YouTube link, or None."""
    if not url:
        return None
    m = _VIDEO_ID.search(url)
    return m.group(1) if m else None


Fetch = Callable[[list[str]], list[dict[str, Any]]]
"""Takes up to 50 video ids, returns the API's `items` for them."""


class QuotaExceeded(ViewsError):
    """Today's API quota is used up; it resets at midnight Pacific time."""


def _call(endpoint: str, params: dict[str, str], key: str, retries: int = 4) -> dict[str, Any]:
    """One API call, retrying transient failures. Never echoes the URL: it carries the key."""
    query = urllib.parse.urlencode({**params, "key": key})
    failure = "no attempt"
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(f"{endpoint}?{query}", timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read() or b"{}").get("error", {})
            except ValueError:
                detail = {}
            reasons = {err.get("reason") for err in detail.get("errors", [])} - {None}
            if reasons & {"quotaExceeded", "dailyLimitExceeded"}:
                raise QuotaExceeded("Today's YouTube API quota is used up.") from None
            if e.code < 500 and e.code != 429:
                why = ", ".join(sorted(reasons)) or "no reason"
                raise ViewsError(f"YouTube API refused the request ({e.code}, {why}): "
                                 f"{detail.get('message', '')[:200]}") from None
            failure = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            failure = type(e).__name__
        if attempt < retries:
            time.sleep(2 ** attempt)
    raise ViewsError(f"YouTube API kept failing ({failure}) after {retries + 1} attempts.")


def api_fetcher(key: str) -> Fetch:
    """A Fetch that reads view counts and titles through the YouTube Data API (1 unit)."""

    def fetch(ids: list[str]) -> list[dict[str, Any]]:
        return _call(API_URL, {
            "part": "statistics,snippet", "id": ",".join(ids),
            "fields": "items(id,snippet(title,channelTitle,publishedAt,description),"
                      "statistics(viewCount))"}, key).get("items", [])

    return fetch


SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
SEARCH_COST = 100
"""Quota units per search request (a view-count request costs 1)."""
SEARCH_SOURCE = "youtube_search"
SEARCH_ADAPTER_VERSION = "youtube_search-1"

Search = Callable[[str], list[str]]
"""Takes a query, returns the ids of up to 50 matching videos."""


def api_searcher(key: str) -> Search:
    def search(query: str) -> list[str]:
        items = _call(SEARCH_URL, {"part": "id", "q": query, "type": "video",
                                   "maxResults": "50", "fields": "items(id/videoId)"},
                      key).get("items", [])
        return [i["id"]["videoId"] for i in items if i.get("id", {}).get("videoId")]

    return search


def record_of(video: str, item: dict[str, Any] | None) -> dict[str, Any]:
    """The snapshot payload for one video. A video the API did not return (removed, private
    or never existed) is kept with available = false, so it is clearly not zero views."""
    if item is None:
        return {"video_id": video, "available": False}
    snippet, stats = item.get("snippet", {}), item.get("statistics", {})
    views = stats.get("viewCount")
    return {"video_id": video, "available": True,
            "views": int(views) if views is not None else None,
            "title": snippet.get("title"), "channel": snippet.get("channelTitle"),
            "published_at": snippet.get("publishedAt"),
            "description": (snippet.get("description") or "")[:DESCRIPTION_CHARS]}


def fetch_records(ids: Iterable[str], fetch: Fetch, workers: int = 4,
                  progress: Callable[[int, int], None] | None = None
                  ) -> Iterator[tuple[str, dict[str, Any]]]:
    """(video id, payload) for every id, in sorted id order (so the snapshot hash is stable)."""
    ordered = sorted(set(ids))
    batches = [ordered[i:i + BATCH] for i in range(0, len(ordered), BATCH)]
    found: dict[str, dict[str, Any]] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for items in pool.map(fetch, batches):
            for item in items:
                found[item["id"]] = item
            done += 1
            if progress:
                progress(done, len(batches))
    for v in ordered:
        yield v, record_of(v, found.get(v))
