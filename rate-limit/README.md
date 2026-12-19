# rate-limit

Throttle adattivo per chiamate di rete. Nessuna dipendenza esterna.

## Uso

```python
from rate_limit import AdaptiveDelay

delay = AdaptiveDelay(min_delay=0.2, max_delay=10.0)
delay.wait()        # prima chiamata: nessuna attesa
try:
    ...             # chiamata di rete
    delay.speed_up()
except Exception:
    delay.slow_down()
delay.wait()        # chiamata successiva: dorme current + jitter
```

## Parametri

- `min_delay`, `max_delay`: limiti del ritardo corrente; `max_delay >= min_delay`.
- `factor`: moltiplicatore di `slow_down()` (default 2.0, deve essere > 1).
- `recover`: moltiplicatore di `speed_up()` (default 0.9).
- `jitter`: ampiezza massima del rumore casuale aggiunto all'attesa (default 0.1).
- `sleep`, `rng`: iniettabili per test offline.

Metodi: `wait() -> float` (dorme e restituisce il ritardo applicato),
`slow_down() -> float`, `speed_up() -> float` (restituiscono il nuovo ritardo).

## Variabili d'ambiente

Nessuna.
