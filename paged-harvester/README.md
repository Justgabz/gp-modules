# paged-harvester

Harvester generico per sorgenti paginate, a callback. Nessuna dipendenza
esterna: il chiamante fornisce `fetch_page`, la chiave di deduplicazione e i
callback.

## Uso

```python
from paged_harvester import PagedHarvester

def fetch_page(page: int):
    data = my_client.get(f"https://example.test/items?page={page}")
    return data["items"]          # None = pagina non leggibile, [] = fine

stats = PagedHarvester(
    fetch_page,
    key=lambda item: item["id"],                 # default: l'elemento stesso
    on_item=lambda item: save(item),             # False = elemento rifiutato
    on_page=lambda page, items: print(page, len(items)),
    max_pages=10,                                # 0 = illimitato
    limit=100,                                   # 0 = illimitato (nuovi elementi)
    start_page=1,
    throttle=my_delay.wait,                      # chiamata prima di ogni pagina dopo la prima
    stop_on_repeated_page=True,
    progress=print,
).run()

print(stats.new_items, stats.duplicates, stats.rejected, stats.stopped_reason)
```

`run()` restituisce `HarvestStats`: `pages_fetched`, `items_seen`, `new_items`,
`duplicates`, `rejected`, `elapsed`, `interrupted`, `stopped_reason`
(`"limit" | "max_pages" | "empty_page" | "repeated_page" | "fetch_failed" | "should_stop" | "interrupted"`).
Ctrl+C viene gestito e riportato in `stats.interrupted`.

## Variabili d'ambiente

Nessuna.
