# guess_omie_price

Motor experimental para predecir el precio del mercado diario ibérico de electricidad.

## v2 — infraestructura de datos (en desarrollo)

Requiere Python 3.13 o posterior. Esta etapa todavía no descarga datos ni genera predicciones mediante la CLI.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
mamba spec/unit
guess-omie-price init
guess-omie-price status
```

La base de datos se guarda por defecto en `data/guess_omie_price.sqlite3`; se puede cambiar mediante `GUESS_OMIE_DB` o `--db` antes del subcomando. El estado muestra rangos y número de versiones, no certifica que no existan huecos.

Cada observación registra el intervalo de entrega `[start, end)`, su unidad, zona, fuente e indicador, en UTC. Se conserva la fecha de publicación de la versión exacta cuando es conocida y la fecha de captura. Si la publicación no se puede acreditar, la disponibilidad comienza en la captura. Las capturas con diferentes fechas de publicación desconocida son versiones diferentes, incluso con el mismo valor; repetir la misma versión es idempotente. Las contradicciones en una misma versión se rechazan. Las consultas `as_of` seleccionan la versión disponible más reciente al instante indicado.

Los getters originales se conservan provisionalmente hasta sustituirlos por los adaptadores v2. Los ejemplos antiguos están en `docs/legacy-v1.md`. Sus tests de red (`spec/integration`) no forman parte de la CI unitaria y pueden fallar por cambios de los proveedores.

Licencia: GPLv3.
