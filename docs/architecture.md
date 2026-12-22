# Arquitectura v2

## Componentes

```text
CLI ──> adaptador de fuente ──> HttpClient ──> proveedor
                 │                    (cuando hay red)
                 │  validación y normalización
                 ▼
             Observation
                 │
                 ▼
             SQLiteStore ──> as_of / status / media OMIE

Calendar ──> variables generadas localmente

--- Evolución prevista, aún no implementada ---
SQLiteStore + Calendar ──> Dataset / Features ──> Models
                                    │                │
                                    └──> Backtesting / Evaluation
                                                     │
                                                     ▼
                                                 GiscePool
```

| Componente | Responsabilidad |
| --- | --- |
| `guess_omie_price/cli.py` | Comandos, selección de adaptadores, orquestación de descargas y salida JSON |
| `sources/base.py` | Contrato `DataSource.fetch(start, end)` y modelo inmutable `Observation` |
| `sources/http.py` | Sesiones HTTP, timeout de conexión/lectura (5/30 s), hasta dos reintentos GET para fallos previstos y `SourceError` |
| `sources/omie.py` | Precios de mercado y media diaria |
| `sources/esios.py` | Previsiones D+1 |
| `sources/mibgas.py` | Lectura, descarga y caché de Excel anuales |
| `sources/calendar.py` | Variables de calendario sin almacenamiento |
| `storage/sqlite.py` | Esquema, migraciones, escritura atómica y consultas por disponibilidad |

`HttpClient` reintenta GET para 429, 500, 502, 503 y 504, con backoff configurado de 0,5 s; no respeta automáticamente `Retry-After`. No registra URLs completas en sus advertencias de adquisición. Los adaptadores OMIE y ESIOS validan cada jornada antes de guardarla. OMIE realiza una pausa de un segundo entre días descargados y ESIOS entre peticiones. MIBGAS valida los libros requeridos antes de insertar el lote en SQLite. El caché de ficheros no forma parte de esa transacción SQLite.

## Modelo de observación

`Observation` es una dataclass inmutable que describe un valor para un intervalo de entrega `[delivery_start, delivery_end)` y una versión. El intervalo debe ser positivo, el valor finito y las fechas con zona horaria. Los instantes se convierten a UTC.

| Campo | Tipo lógico | Descripción |
| --- | --- | --- |
| `source` | texto | Proveedor |
| `indicator` | texto | Serie |
| `zone` | texto | Zona de mercado o geográfica |
| `unit` | texto | Unidad original |
| `delivery_start`, `delivery_end` | datetime | Inicio incluido y fin excluido |
| `value` | float | Valor normalizado |
| `retrieved_at` | datetime | Captura/importación local |
| `published_at` | datetime opcional | Publicación acreditada de esta versión |
| `source_updated_at` | datetime opcional | Actualización indicada por el proveedor |
| `available_at` | propiedad datetime | `published_at or retrieved_at` |

Véase [política temporal](temporal-availability.md) para el significado de las distintas fechas. `available_at` es una propiedad calculada en Python y se guarda como columna en SQLite.

## Persistencia

La tabla `observations` utiliza la clave primaria compuesta:

```text
(source, indicator, zone, unit, delivery_start, delivery_end, available_at)
```

Las fechas se almacenan en ISO 8601 UTC con microsegundos, los valores como `REAL`. El índice `observations_as_of` facilita las consultas por serie y disponibilidad.

- `initialize()` crea el esquema o migra de 1 a 2 añadiendo `source_updated_at`, sin borrar datos. Usa `PRAGMA user_version` y rechaza versiones no soportadas.
- `save()` inserta un lote en una transacción. Una repetición de la misma versión es idempotente; un valor o metadato contradictorio para la misma clave provoca rollback. Para una versión publicada conocida se conserva la captura más temprana registrada.
- `as_of()` selecciona la última versión disponible por unidad e intervalo a un corte inclusivo. Los filtros `delivery_from` y `delivery_to` seleccionan intervalos completamente contenidos en el rango.
- `status()` agrupa por fuente, indicador, zona y unidad; cuenta versiones y muestra extremos de cobertura, no periodos distintos ni huecos.

```python
from datetime import UTC, datetime
from guess_omie_price.storage.sqlite import SQLiteStore

store = SQLiteStore('data/guess_omie_price.sqlite3')
store.initialize()
rows = store.as_of('OMIE', 'day_ahead_price', 'ES', datetime.now(UTC))
```

Una recaptura OMIE/ESIOS sin publicación acreditada crea otra versión aunque el valor no cambie. MIBGAS reutiliza la fecha de captura del contenido exacto mientras coincida el SHA-256 con el metadato de caché vigente. No se conserva automáticamente un archivo histórico de todos los Excel sustituidos; las versiones importadas permanecen en SQLite.

## Alcance

El esquema conserva valores normalizados y sus referencias temporales, no todos los bytes de respuesta de los proveedores. No existe aún registro independiente de ejecuciones de adquisición, artefactos de modelos, predicciones ni datasets. La arquitectura futura queda descrita en la [hoja de ruta](roadmap.md).
