"""Microsoft Graph webhook endpoints for the SharePoint catalog sync
(`openspec/changes/catalog-sharepoint-sync`, Phase 7.4; design.md ADR-10).

Graph cannot log in, so there is no admin or user dependency here. A request
is trusted only when its `clientState` matches the one stored for its
subscription (constant-time comparison). The routes answer fast, as Graph
expects, and do the real work in a background task. Nothing in a log line or
a response ever contains a `clientState`, a token or the client secret.
"""

from __future__ import annotations

import hmac
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Request, Response
from fastapi.responses import PlainTextResponse

from catalog_normalized_sync.config import NormalizedSettings
from catalog_normalized_sync.service import SyncDisabledError as NormalizedSyncDisabledError
from catalog_normalized_sync.service import run_sync_from_sharepoint as run_normalized_sync
from catalog_sync.config import Settings
from catalog_sync.graph import GraphClient
from catalog_sync.service import SyncDisabledError, run_sync_from_sharepoint
from catalog_sync.subscriptions import (
    list_subscriptions,
    recreate_subscription,
    renew_subscription,
)
from db.catalog_repository import CatalogRepository
from entity_scores_sync.service import SyncDisabledError as EntityScoresSyncDisabledError
from entity_scores_sync.service import describe_error as describe_entity_scores_error
from entity_scores_sync.service import run_sync_from_sharepoint as run_entity_scores_sync
from properties_sync.service import SyncDisabledError as PropertiesSyncDisabledError
from properties_sync.service import describe_error as describe_properties_error
from properties_sync.service import run_sync_from_sharepoint as run_properties_sync

logger = logging.getLogger("catalog_sync.webhook")

router = APIRouter(prefix="/webhooks/graph", tags=["webhooks"])


async def _read_items(request: Request) -> list[dict[str, Any]] | None:
    """The notification items in the body, or `None` if the body is not a
    non-empty `{"value": [...]}`."""
    try:
        body = await request.json()
    except ValueError:
        return None
    items = body.get("value") if isinstance(body, dict) else None
    if not isinstance(items, list) or not items:
        return None
    if not all(isinstance(item, dict) for item in items):
        return None
    return items


async def _is_authentic(repo: CatalogRepository, items: list[dict[str, Any]]) -> bool:
    """Every item must carry the `clientState` stored for its subscription.
    An item that names an unknown subscription, or none matching, fails."""
    stored = {s.subscription_id: s.client_state for s in await list_subscriptions(repo.pool)}
    if not stored:
        return False
    for item in items:
        received = item.get("clientState")
        if not isinstance(received, str):
            return False
        subscription_id = item.get("subscriptionId")
        if subscription_id is None:
            candidates = list(stored.values())
        elif subscription_id in stored:
            candidates = [stored[subscription_id]]
        else:
            return False
        received_bytes = received.encode("utf-8")
        # Check every candidate so the time does not depend on which matched.
        matches = [
            hmac.compare_digest(received_bytes, expected.encode("utf-8")) for expected in candidates
        ]
        if not any(matches):
            return False
    return True


async def _sync_in_background(repo: CatalogRepository) -> None:
    try:
        report = await run_sync_from_sharepoint(repo)
    except SyncDisabledError:
        logger.info("SharePoint sync notification ignored: sync is disabled")
    except Exception as exc:  # a background task must never raise
        logger.error("SharePoint sync failed: %s: %s", type(exc).__name__, exc)
    else:
        if report.skipped:
            logger.info("SharePoint sync skipped: content unchanged")
        else:
            changes = report.changeset
            logger.info(
                "SharePoint sync applied: inserts=%d updates=%d adoptions=%d deletes=%d",
                len(changes.inserts),
                len(changes.updates),
                len(changes.adoptions),
                len(changes.soft_deletes),
            )


async def _normalized_sync_in_background(repo: CatalogRepository, trigger: str = "webhook") -> None:
    """Same as `_sync_in_background`, for the normalized catalog. Graph
    notifies per drive, so one notification starts both syncs and each one
    decides by its own flag and its own hash whether there is work. `trigger`
    is stored with the history of what the run applies."""
    try:
        report = await run_normalized_sync(repo.pool, trigger=trigger)
    except NormalizedSyncDisabledError:
        logger.info("Normalized catalog sync notification ignored: sync is disabled")
    except Exception as exc:  # a background task must never raise
        logger.error("Normalized catalog sync failed: %s: %s", type(exc).__name__, exc)
    else:
        if report.skipped:
            logger.info("Normalized catalog sync skipped: content unchanged")
        else:
            changes = report.changeset
            logger.info(
                "Normalized catalog sync applied: inserts=%d updates=%d",
                len(changes.inserts),
                len(changes.updates),
            )


async def _properties_sync_in_background(repo: CatalogRepository, trigger: str = "webhook") -> None:
    """Same as `_normalized_sync_in_background`, for the properties sheet. It runs
    when the normalized sync is enabled and decides by its own hash whether there
    is work. It never raises, and it logs counts and the type of an error, never a
    client name or a value."""
    try:
        report = await run_properties_sync(repo.pool, trigger=trigger)
    except PropertiesSyncDisabledError:
        logger.info("Properties sync notification ignored: sync is disabled")
    except Exception as exc:  # a background task must never raise
        logger.error("Properties sync failed: %s", describe_properties_error(exc))
    else:
        if report.skipped:
            logger.info("Properties sync skipped: content unchanged")
        else:
            changes = report.changeset
            logger.info(
                "Properties sync applied: inserts=%d updates=%d deletes=%d restores=%d",
                len(changes.inserts),
                len(changes.updates),
                len(changes.soft_deletes),
                len(changes.restores),
            )


async def _entity_scores_sync_in_background(repo: CatalogRepository) -> None:
    """Same as `_normalized_sync_in_background`, for the administrator and manager sheets.
    It runs when the normalized sync is enabled and decides by its own hash whether there is
    work. It never raises, and it logs counts and the type of an error, never a name or a
    value."""
    try:
        report = await run_entity_scores_sync(repo.pool)
    except EntityScoresSyncDisabledError:
        logger.info("Entity scores sync notification ignored: sync is disabled")
    except Exception as exc:  # a background task must never raise
        logger.error("Entity scores sync failed: %s", describe_entity_scores_error(exc))
    else:
        if report.skipped:
            logger.info("Entity scores sync skipped: content unchanged")
        else:
            changes = report.changes.values()
            logger.info(
                "Entity scores sync applied: inserts=%d updates=%d deletes=%d restores=%d",
                sum(len(c.inserts) for c in changes),
                sum(len(c.updates) for c in changes),
                sum(len(c.soft_deletes) for c in changes),
                sum(len(c.restores) for c in changes),
            )


@router.post("/notifications")
async def graph_notifications(
    request: Request, background_tasks: BackgroundTasks, validationToken: str | None = None
) -> Response:
    """Change notifications: answers the validation handshake, otherwise
    checks every `clientState`, replies `202` at once and syncs in the
    background (one run per request, however many items it carries)."""
    if validationToken is not None:
        return PlainTextResponse(validationToken)

    items = await _read_items(request)
    if items is None:
        return Response(status_code=400)

    repo: CatalogRepository = request.app.state.catalog_repo
    if not await _is_authentic(repo, items):
        return Response(status_code=401)

    background_tasks.add_task(_sync_in_background, repo)
    background_tasks.add_task(_normalized_sync_in_background, repo)
    background_tasks.add_task(_properties_sync_in_background, repo)
    background_tasks.add_task(_entity_scores_sync_in_background, repo)
    return Response(status_code=202)


async def _handle_lifecycle_event(repo: CatalogRepository, item: dict[str, Any]) -> None:
    event = item.get("lifecycleEvent")
    subscription_id = item.get("subscriptionId")
    settings = Settings.from_env()
    # The subscription is shared, so either sync being on keeps it alive.
    if not (settings.sync_enabled or NormalizedSettings.from_env().sync_enabled):
        logger.info("Lifecycle event ignored: sync is disabled")
        return

    try:
        if event == "reauthorizationRequired" and isinstance(subscription_id, str):
            async with GraphClient(settings) as client:
                await renew_subscription(repo.pool, client, subscription_id)
            logger.info("Graph subscription renewed")
        elif event == "subscriptionRemoved" and isinstance(subscription_id, str):
            async with GraphClient(settings) as client:
                await recreate_subscription(repo.pool, client, settings, subscription_id)
            logger.info("Graph subscription recreated")
        elif event == "missed":
            # Notifications were lost: catch up from the workbook itself.
            await _sync_in_background(repo)
            await _normalized_sync_in_background(repo, trigger="lifecycle")
            await _properties_sync_in_background(repo, trigger="lifecycle")
            await _entity_scores_sync_in_background(repo)
        else:
            logger.info("Lifecycle event ignored: %s", event)
    except Exception as exc:  # a background task must never raise
        logger.error("Lifecycle event %s failed: %s: %s", event, type(exc).__name__, exc)


async def _handle_lifecycle_events(repo: CatalogRepository, items: list[dict[str, Any]]) -> None:
    for item in items:
        await _handle_lifecycle_event(repo, item)


@router.post("/lifecycle")
async def graph_lifecycle(
    request: Request, background_tasks: BackgroundTasks, validationToken: str | None = None
) -> Response:
    """Lifecycle events: renews a subscription Graph asks to reauthorize,
    recreates one it removed and re-syncs after missed notifications. Same
    handshake and `clientState` check as the notification endpoint; once
    authenticated it always answers `200` and works in the background."""
    if validationToken is not None:
        return PlainTextResponse(validationToken)

    items = await _read_items(request)
    if items is None:
        return Response(status_code=400)

    repo: CatalogRepository = request.app.state.catalog_repo
    if not await _is_authentic(repo, items):
        return Response(status_code=401)

    background_tasks.add_task(_handle_lifecycle_events, repo, items)
    return Response(status_code=200)
