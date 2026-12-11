"""
Fulfillment adapter layer separating deterministic dialogue receipts from
external dispatch/ONDC/partner webhook delivery.
"""
from __future__ import annotations
import json
import logging
import urllib.request
from typing import Protocol
from .. import config

logger = logging.getLogger(__name__)


class FulfillmentAdapter(Protocol):
    mode: str

    def dispatch(self, receipt: dict) -> dict:
        ...


class FixtureFulfillmentAdapter:
    mode = "fixture_local"

    def dispatch(self, receipt: dict) -> dict:
        return {
            "adapter": self.mode,
            "delivered": True,
            "detail": "Committed to local SQLite fixture ledger",
        }


class WebhookFulfillmentAdapter:
    mode = "webhook_http"

    def __init__(self, webhook_url: str, timeout: float = 3.0):
        self.webhook_url = webhook_url.strip()
        self.timeout = timeout

    def dispatch(self, receipt: dict) -> dict:
        if not self.webhook_url:
            return FixtureFulfillmentAdapter().dispatch(receipt)
        body = json.dumps({
            "event": "bolai.receipt.committed",
            "receipt": receipt,
        }).encode("utf-8")
        req = urllib.request.Request(
            self.webhook_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return {
                    "adapter": self.mode,
                    "delivered": 200 <= resp.status < 300,
                    "status_code": resp.status,
                }
        except Exception as exc:
            logger.warning("Fulfillment webhook failed (%s)", type(exc).__name__)
            return {
                "adapter": self.mode,
                "delivered": False,
                "error": type(exc).__name__,
            }


def get_fulfillment_adapter() -> FulfillmentAdapter:
    url = getattr(config, "FULFILLMENT_WEBHOOK_URL", "")
    if url:
        return WebhookFulfillmentAdapter(url)
    return FixtureFulfillmentAdapter()
