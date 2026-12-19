"""Client Momox per il riacquisto: un identificatore -> una quotazione.

L'endpoint delle offerte è un'API interna non documentata, non un'API pubblica
supportata. Usalo solo se autorizzato e interrompi le richieste se Momox nega
l'accesso. Il token resta in ``MOMOX_API_TOKEN`` (o nel costruttore) e non viene
mai salvato né loggato.

Modulo generico: nessun vincolo ISBN/EAN, nessun database, nessun margine.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from curl_cffi.requests import RequestsError, Session

logger = logging.getLogger(__name__)

__all__ = [
    "BuybackProvider",
    "DEFAULT_ENDPOINT",
    "DEFAULT_MARKETPLACE_ID",
    "MomoxClient",
    "NO_OFFER_STATUSES",
    "ProviderConfigurationError",
    "ProviderError",
    "Quote",
]

# Stati con cui Momox dichiara che non c'è un'offerta di riacquisto. Non sono
# errori di rete e non vanno ritentati come tali.
NO_OFFER_STATUSES = {"rejected", "no_offer", "product_error", "not_found"}

DEFAULT_ENDPOINT = "https://www.momox.it/api/v4/media/offer/"
DEFAULT_MARKETPLACE_ID = "momox_it"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Quote:
    """Quotazione minimale di riacquisto; il payload originale vive in ``raw``."""

    identifier: str
    price: Decimal | None = None
    provider: str = "Momox"
    title: str | None = None
    item_type: str | None = None
    demand_rating: int | None = None
    warehouse_status: int | None = None
    description: str | None = None
    currency: str = "EUR"
    checked_at: datetime = field(default_factory=_utc_now)
    error: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @property
    def status(self) -> str:
        if self.error:
            return "error"
        return "offer" if self.price is not None else "no_offer"

    @property
    def available(self) -> bool:
        return self.status == "offer"


class ProviderError(RuntimeError):
    """Errore generico di un provider di riacquisto."""


class ProviderConfigurationError(ProviderError):
    """Il provider è configurato in modo incompleto (endpoint o credenziali)."""


class BuybackProvider(ABC):
    provider_name = "unknown"

    @abstractmethod
    def lookup(self, identifier: str) -> Quote:
        """Restituisce la quotazione corrente per un identificatore."""

    @staticmethod
    def _optional_str(value: Any) -> str | None:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return None

    @staticmethod
    def _optional_int(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        return None


class _AdaptiveDelay:
    """Throttle adattivo locale: cresce dopo un errore, cala dopo un successo."""

    def __init__(
        self,
        min_delay: float = 0.2,
        max_delay: float = 10.0,
        *,
        factor: float = 2.0,
        recover: float = 0.9,
        jitter: float = 0.1,
        sleep: Any = time.sleep,
        rng: Any = random,
    ) -> None:
        if min_delay < 0:
            raise ValueError("min_delay non può essere negativo")
        if max_delay < min_delay:
            raise ValueError("max_delay deve essere >= min_delay")
        if factor <= 1:
            raise ValueError("factor deve essere > 1")
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.factor = factor
        self.recover = recover
        self.jitter = jitter
        self.current = min_delay
        self._sleep = sleep
        self._rng = rng
        self._started = False

    def wait(self) -> float:
        if not self._started:
            self._started = True
            return 0.0
        delay = self.current + self._rng.uniform(0, self.jitter)
        self._sleep(delay)
        return delay

    def slow_down(self) -> float:
        self.current = min(self.max_delay, max(self.min_delay, self.current * self.factor))
        return self.current

    def speed_up(self) -> float:
        self.current = max(self.min_delay, self.current * self.recover)
        return self.current


class MomoxClient(BuybackProvider):
    provider_name = "Momox"

    def __init__(
        self,
        *,
        endpoint: str = DEFAULT_ENDPOINT,
        api_token: str | None = None,
        marketplace_id: str = DEFAULT_MARKETPLACE_ID,
        client_version: str | None = None,
        session: Any | None = None,
        min_delay: float = 0.2,
        max_delay: float = 10.0,
        retries: int = 3,
        sleep: Any | None = None,
        rng: Any | None = None,
    ) -> None:
        if retries < 0:
            raise ValueError("retries non può essere negativo")
        if not endpoint:
            raise ProviderConfigurationError("L'endpoint Momox non è configurato")
        self.endpoint = endpoint
        self.marketplace_id = marketplace_id
        self.retries = retries
        self.session = session or Session(impersonate="chrome")
        self.api_token = (
            os.getenv("MOMOX_API_TOKEN", "") if api_token is None else api_token
        ).strip()
        self.client_version = (
            client_version or os.getenv("MOMOX_CLIENT_VERSION", "")
        ).strip()
        self._sleep = sleep
        self._rng = rng
        self.throttle = _AdaptiveDelay(
            min_delay=min_delay,
            max_delay=max_delay,
            **({"sleep": sleep} if sleep is not None else {}),
            **({"rng": rng} if rng is not None else {}),
        )

    def lookup(self, identifier: str) -> Quote:
        target = str(identifier or "").strip()
        if not target:
            raise ValueError(f"Identificatore non valido: {identifier!r}")
        if not self.api_token:
            raise ProviderConfigurationError(
                "Momox API token non configurato. Imposta MOMOX_API_TOKEN o passa api_token."
            )

        headers = {
            "Accept": "application/json",
            "X-MARKETPLACE-ID": self.marketplace_id,
            "X-API-TOKEN": self.api_token,
        }
        if self.client_version:
            headers["X-CLIENT-VERSION"] = self.client_version

        response = None
        for attempt in range(self.retries + 1):
            self.throttle.wait()
            try:
                response = self.session.get(
                    self.endpoint,
                    params={"ean": target},
                    headers=headers,
                    timeout=10,
                )
            except RequestsError as exc:
                if attempt < self.retries:
                    self.throttle.slow_down()
                    logger.warning(
                        "Momox: errore di rete per %s, riprovo tra poco: %s",
                        target,
                        exc,
                    )
                    continue
                return self._failure(target, f"network error: {exc}")

            if response.status_code in (403, 429) or response.status_code >= 500:
                if attempt < self.retries:
                    self.throttle.slow_down()
                    logger.warning(
                        "Momox: HTTP %s per %s, rallento e riprovo.",
                        response.status_code,
                        target,
                    )
                    continue
                return self._failure(
                    target,
                    f"HTTP {response.status_code} (access denied or rate limited); request stopped",
                )
            break

        self.throttle.speed_up()
        try:
            response.raise_for_status()
            data = response.json()
        except (RequestsError, ValueError, json.JSONDecodeError) as exc:
            return self._failure(target, f"Momox response error: {exc}")

        if not isinstance(data, dict):
            return self._failure(
                target, "Momox returned an unexpected response format"
            )

        product_info = data.get("product")
        product = product_info if isinstance(product_info, dict) else {}
        title = self._optional_str(product.get("title"))
        common = {
            "provider": self.provider_name,
            "identifier": target,
            "title": title,
            "item_type": self._optional_str(product.get("type")),
            "demand_rating": self._optional_int(data.get("demand_rating")),
            "warehouse_status": self._optional_int(data.get("warehouse_status")),
            "description": self._optional_str(product.get("description")),
            "raw": dict(data),
        }

        status = str(data.get("status", "")).lower()
        if status in NO_OFFER_STATUSES:
            return Quote(**common, price=None)

        raw_price = data.get("price")
        if raw_price is None:
            return self._failure(target, "Momox response contains no price", raw=common["raw"])
        try:
            price = Decimal(str(raw_price)).quantize(Decimal("0.01"))
            if not price.is_finite() or price < 0:
                raise InvalidOperation
        except (InvalidOperation, ValueError):
            return self._failure(target, "Momox returned an invalid price", raw=common["raw"])

        return Quote(**common, price=price)

    def _failure(
        self, identifier: str, message: str, *, raw: dict[str, Any] | None = None
    ) -> Quote:
        return Quote(
            provider=self.provider_name,
            identifier=identifier,
            price=None,
            checked_at=_utc_now(),
            error=message,
            raw=raw or {},
        )
