# momox-client

Client per le quotazioni di riacquisto Momox: un identificatore -> una `Quote`.
Sessione, throttle adattivo e retry sono iniettabili per test offline.

## Uso

```python
from momox import MomoxClient, Quote

client = MomoxClient(api_token="...", min_delay=0.2, max_delay=10.0, retries=3)
quote: Quote = client.lookup("9780306406157")
if quote.status == "offer":
    print(quote.price, quote.title, quote.item_type)
elif quote.status == "no_offer":
    print("nessuna offerta")
else:
    print("errore:", quote.error)
print(quote.raw)  # payload JSON originale di Momox
```

- `lookup(identifier)` restituisce `Quote`; identificatore libero non vuoto.
- `Quote` (dataclass frozen): `identifier`, `price` (Decimal | None), `provider`,
  `title`, `item_type`, `demand_rating`, `warehouse_status`, `description`,
  `currency`, `checked_at`, `error`, `raw`; proprietà `status`
  (`"offer" | "no_offer" | "error"`) e `available`.
- Stati `rejected`, `no_offer`, `product_error`, `not_found` sono `no_offer`, non
  errori. HTTP 403/429/5xx ed errori di rete vengono ritentati con backoff
  adattivo fino a `retries`.
- `BuybackProvider` (ABC) e `ProviderConfigurationError`/`ProviderError` sono
  inclusi per estendere il client con altri provider.

Per i test: `session=...` (oggetto con `get(url, params=..., headers=..., timeout=...)`),
`min_delay=0`, `max_delay=0`, `retries=0`, `sleep=lambda _: None`.

## Variabili d'ambiente

- `MOMOX_API_TOKEN` (obbligatoria se non passi `api_token`): token inviato
  nell'header `X-API-TOKEN`; non viene mai salvato né loggato.
- `MOMOX_CLIENT_VERSION` (opzionale): header `X-CLIENT-VERSION`.

L'endpoint delle offerte è un'API interna non documentata: usalo solo se
autorizzato e interrompi le richieste se Momox nega l'accesso.
