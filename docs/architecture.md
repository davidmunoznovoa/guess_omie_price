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
             SQLiteStore ──> as_of / status / coverage / media OMIE
                 │
                 ▼
          Selección de versiones + política temporal
                 │
                 ▼
          Dataset diario <── Calendar
                 │
                 ├──> Features de mercado, energía y calendario
                 └──> Etiqueta retrospectiva separada

Plan de particiones cronológicas ──> splits (sin SQLite)

Dataset + plan + SQLite ──> Backtesting engine <── Model factory
                                  │
                                  ▼
                         Resultados por fold (en memoria)
                                  │
                                  ▼
                     ExperimentRegistry ──> JSON por SHA-256
                                                │
                                                ▼
                                       Métricas / comparación

--- Pendiente ---
Modelos propios / GiscePool
```

| Componente | Responsabilidad |
| --- | --- |
| `guess_omie_price/cli.py` | Comandos, selección de adaptadores, orquestación de descargas y salida JSON |
| `sources/base.py` | Contrato `DataSource.fetch(start, end)` y modelo inmutable `Observation` |
| `sources/http.py` | Sesiones HTTP, timeout de conexión/lectura (5/30 s), hasta dos reintentos GET para fallos previstos y `SourceError` |
| `sources/omie.py` | Catálogo de revisiones, precios de mercado y media diaria |
| `sources/esios.py` | Previsiones D+1 |
| `sources/mibgas.py` | Lectura, descarga y caché de Excel anuales |
| `sources/calendar.py` | Variables de calendario sin almacenamiento |
| `storage/sqlite.py` | Esquema 3, migraciones, escritura atómica, `as_of` y candidatos `versions` |
| `dataset/availability.py` | Políticas de disponibilidad, corte y snapshot |
| `dataset/selection.py` | Selección de versiones elegibles y evidencia por intervalo |
| `dataset/coverage.py` | Auditoría de cobertura y consistencia |
| `dataset/daily.py` | Catálogo de entradas, filas diarias, calidad y etiqueta separada |
| `dataset/market.py` | Retardos, ventanas y estadísticas de precios eléctricos |
| `dataset/energy.py` | Fundamentos eléctricos y gasistas |
| `dataset/seasonality.py` | Calendario ES/PT, ciclos y metadatos de reproducibilidad |
| `backtesting/splits.py` | Particiones temporales, rangos nominales, cortes de ajuste y prueba reservada |
| `backtesting/model.py` | Contrato de modelos, catálogo de entradas requeridas y muestras separadas |
| `backtesting/engine.py` | Ejecución por fold, etiquetas elegibles al ajuste, exclusiones, predicciones y huellas de entradas/etiquetas |
| `backtesting/fingerprints.py` | JSON canónico, SHA-256 y reutilización de bytes de evidencias inmutables dentro de cada fila |
| `backtesting/registry.py` | Registro local de ejecuciones, metadatos, identificación por contenido y consulta verificada |
| `backtesting/metrics.py` | Métricas por jornada y fold, cobertura y comparación emparejada de resultados |

`HttpClient` reintenta GET para 429, 500, 502, 503 y 504, con backoff configurado de 0,5 s; no respeta automáticamente `Retry-After`. No registra URLs completas en sus advertencias de adquisición; incluye el código HTTP si existe. Los adaptadores OMIE y ESIOS validan cada jornada antes de guardarla. OMIE consulta el catálogo una vez por ejecución y realiza una pausa de un segundo entre peticiones de ficheros; ESIOS realiza pausas entre peticiones. MIBGAS valida los libros requeridos antes de insertar el lote en SQLite. El caché de ficheros no forma parte de esa transacción SQLite.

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
| `source_revision` | entero opcional | Revisión numérica OMIE |
| `source_filename` | texto opcional | Nombre del fichero OMIE |
| `source_catalog_modified_at` | texto opcional | Fecha «Modificado» del catálogo OMIE, ISO sin zona horaria asignada |
| `available_at` | propiedad datetime | `published_at or retrieved_at` |

Véase [política temporal](temporal-availability.md) para el significado de las distintas fechas. `available_at` es una propiedad calculada en Python y se guarda como columna en SQLite.

## Persistencia

La tabla `observations` utiliza la clave primaria compuesta:

```text
(source, indicator, zone, unit, delivery_start, delivery_end, available_at)
```

Las fechas se almacenan en ISO 8601 UTC con microsegundos, los valores como `REAL`. El índice `observations_as_of` facilita las consultas por serie y disponibilidad.

- `initialize()` crea el esquema 3 o migra de 1 a 2 (`source_updated_at`) y de 2 a 3 (tres campos de revisión OMIE), sin borrar datos. Usa `PRAGMA user_version` y rechaza versiones no soportadas.
- `save()` inserta un lote en una transacción. Una repetición de la misma versión es idempotente; un valor o metadato contradictorio para la misma clave provoca rollback. Para una versión publicada conocida se conserva la captura más temprana registrada.
- `as_of()` selecciona la versión disponible por unidad e intervalo a un corte inclusivo, priorizando la revisión numérica mayor (si existe) y después `available_at` más reciente. Los filtros `delivery_from` y `delivery_to` seleccionan intervalos completamente contenidos en el rango.
- `versions()` recupera todos los candidatos de una serie/unidad en un rango de entrega, limitados por fecha de captura (`snapshot_at`); el selector evalúa su elegibilidad antes de reducir versiones.
- `status()` agrupa por fuente, indicador, zona y unidad; cuenta versiones y muestra extremos de cobertura, no periodos distintos ni huecos.

```python
from datetime import UTC, datetime
from guess_omie_price.storage.sqlite import SQLiteStore

store = SQLiteStore('data/guess_omie_price.sqlite3')
store.initialize()
rows = store.as_of('OMIE', 'day_ahead_price', 'ES', datetime.now(UTC))
```

Una recaptura OMIE/ESIOS sin publicación acreditada crea otra versión aunque el valor no cambie. La adquisición ordinaria de OMIE evita recapturar revisiones completas con el mismo nombre y metadato de modificación; las capturas previas a la reconciliación mantienen su identidad desconocida. MIBGAS reutiliza la fecha de captura del contenido exacto mientras coincida el SHA-256 con el metadato de caché vigente. No se conserva automáticamente un archivo histórico de todos los Excel sustituidos; las versiones importadas permanecen en SQLite.

## Dataset y límites de la capa experimental

El [dataset diario](dataset.md) selecciona cada entrada al corte de la fila y conserva la evidencia. La etiqueta retrospectiva selecciona la revisión OMIE ES mayor conocida hasta el snapshot; no es una entrada. Las ventanas históricas se calculan sobre candidatos elegibles, no sobre las etiquetas retrospectivas. El catálogo incluye dependencias, unidades y obligatoriedad; los grupos opcionales amplían de 21 a 105 entradas. Las ausencias permanecen como `null`. El calendario se genera localmente y conserva sus metadatos aparte de las observaciones.

El snapshot limita las capturas, pero no es una transacción global de lectura. El motor selecciona nuevamente las etiquetas de entrenamiento disponibles al corte de cada partición. La fábrica crea un modelo por fold; recibe muestras de entrenamiento con etiqueta y muestras de predicción sin etiqueta ni acceso a SQLite mediante la interfaz. La validación utiliza etiquetas elegibles al ajuste final y la prueba las retrospectivas del snapshot. El registro local persiste el resultado, configuración y huellas sin modificar SQLite. No guarda pesos de modelos ni sustituye una copia coherente de la base.

## Alcance

El esquema conserva valores normalizados y sus referencias temporales, no todos los bytes de respuesta de los proveedores. El dataset se genera en JSON, sin persistencia independiente de sus ejecuciones. Las ejecuciones de backtesting y sus predicciones se pueden registrar en JSON; no existe aún registro independiente de adquisiciones ni pesos de modelos. Las métricas se derivan de los resultados inmutables, sin almacenar una copia redundante en SQLite ni alterar el ID del experimento. La arquitectura futura queda descrita en la [hoja de ruta](roadmap.md).

## Versiones de los contratos

| Contrato | Versión |
| --- | ---: |
| SQLite | 3 |
| Política temporal | 2 |
| Dataset | 5 |
| Plan de particiones | 1 |
| Motor de backtesting | 2 |
| Registro de experimentos | 1 |
| Métricas | 1 |

Estas versiones son independientes de la versión del paquete. La optimización
de huellas no altera los contratos ni la representación canónica. Las
herramientas auxiliares de `tools/audit/` usan las APIs públicas del proyecto
y copias temporales coherentes de SQLite, sin formar parte del motor instalado.
Véase [validación](validation.md).
