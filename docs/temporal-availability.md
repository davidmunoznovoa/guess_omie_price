# Disponibilidad temporal y metodología experimental

## Objetivo

Predecir el precio medio diario español para la entrega D, antes de las 12:40 (Europe/Madrid) del día D−1. La definición de objetivo propuesta es la media aritmética de los precios marginales publicados por OMIE; habrá que comprobar que coincide con las reglas de GiscePool antes de automatizar la participación.

La fecha de entrega no es la fecha de disponibilidad. Utilizar información que se conoció después del corte en una predicción retrospectiva produce fuga de información (*data leakage*).

## Política implementada

| Campo | Significado |
| --- | --- |
| `delivery_start`, `delivery_end` | Intervalo de entrega en UTC, inicio incluido y fin excluido |
| `published_at` | Fecha acreditada de publicación de la versión exacta |
| `retrieved_at` | Fecha de adquisición o primera importación local registrada |
| `source_updated_at` | Metadato de actualización del proveedor (no necesariamente publicación pública) |
| `available_at` | Fecha efectiva utilizada en consultas de disponibilidad |
| `source_revision`, `source_filename` | Revisión numérica y nombre de fichero OMIE, si conocidos |
| `source_catalog_modified_at` | Fecha «Modificado» del catálogo OMIE, ISO sin zona asignada; no acredita publicación |

```python
available_at = published_at or retrieved_at
```

`SQLiteStore.as_of` solo selecciona versiones con `available_at <= cutoff`, y devuelve la revisión numérica mayor conocida (OMIE) y, a igualdad de revisión, la versión disponible más reciente para cada intervalo y unidad. Ninguno de los tres adaptadores actuales asigna `published_at`. Un histórico descargado ahora no puede aparecer en una consulta estricta con corte anterior a su captura. No se debe falsear `retrieved_at` ni rellenar `published_at` mediante una hora teórica para forzar resultados históricos.

## Evidencia y límites por fuente

| Fuente | Evidencia actual | Pendiente |
| --- | --- | --- |
| OMIE | Ficheros MARGINALPDBC con revisión numérica y fecha «Modificado» del catálogo, cuando se han reconciliado | Publicación de la versión exacta, interpretación de «Modificado» y alcance del catálogo de revisiones; selección del objetivo ya implementada |
| ESIOS | Previsiones D+1 horarias; `values_updated_at` histórico observado en D−1 alrededor de 10:50 | Acreditar si el metadato identifica la versión difundida públicamente antes del corte |
| MIBGAS | Día de entrega, sesión deducible para D+1/D+2/D+3, distinción apertura/referencia/último y captura local del Excel | Horarios efectivos de publicación por producto, revisión de versiones y disponibilidad histórica de cada campo |
| Calendario | Reglas de calendario nacional generadas localmente | Acreditar las reglas históricas de festivos; el dataset ya registra versiones de dependencias y huella de las reglas horarias |

### Ejemplo de predicción

Para una entrega el 23/12/2026 y una predicción el 22/12/2026 a las 12:35 locales:

- La previsión ESIOS D+1 es una candidata natural, siempre que su versión estuviera disponible antes del corte.
- El precio de subasta del producto gasista D+1 negociado esa mañana es candidato si se acredita su disponibilidad; no equivale al cierre de esa sesión.
- El precio medio y último de una sesión que termina después de las 12:35 no pueden emplearse como resultados definitivos de esa sesión en la predicción.
- El precio OMIE del propio día de entrega es la etiqueta que se intenta predecir, no una variable de entrada.
- Un precio de días anteriores solo puede utilizarse si su versión ya era conocida.

## Modalidades de evaluación

| Modalidad | Política |
| --- | --- |
| Strict backtesting | Versiones con publicación acreditada o captura registrada anterior o igual al corte |
| Reconstructed backtesting | Disponibilidad reconstruida con reglas explícitas por fuente, producto y versión; resultados identificados como reconstruidos |
| Live forecasting | Capturas y predicción registradas antes del corte, evaluación después del resultado |

En la reconstrucción debe conservarse el origen de la evidencia, la regla aplicada y su grado de certeza. No se sustituirá la política estricta silenciosamente. Los resultados de distintas modalidades deben presentarse por separado. Las reglas iniciales se implementan en `guess_omie_price.dataset.availability` (`POLICY_VERSION = '2'`). Se devuelven el instante efectivo, el identificador de regla y un indicador de reconstrucción; las decisiones no modifican las observaciones originales. La selección de versiones y su incorporación al [dataset diario](dataset.md) están implementadas; el [motor de backtesting](backtesting.md) reutiliza estas políticas para seleccionar las etiquetas elegibles al ajuste.

## Reglas de reconstrucción (v2)

El corte operativo propuesto es D−1 a las **12:35 Europe/Madrid**, configurable antes de las 12:40. Se convierte a UTC después de calcular la fecha local. La comparación es inclusiva. `snapshot_at` permite excluir versiones capturadas después de un instante de congelación del experimento.

| Serie | Disponibilidad reconstruida | Regla |
| --- | --- | --- |
| OMIE ES/PT sin revisión identificada | 00:00 local del día de entrega (solo si no hay captura identificada para ese intervalo en el snapshot) | `omie-delivery-midnight` |
| OMIE ES/PT con revisión identificada | Máximo de la medianoche de entrega y la medianoche local posterior a la fecha «Modificado» | `omie-catalog-modified-next-midnight` |
| ESIOS D+1 | Máximo de las 11:00 de D−1 y `source_updated_at`; exige metadato de D−1 anterior a la captura o igual a ella | `esios-d1-schedule-and-update` |
| MIBGAS API/LPI | 00:00 del día de entrega de gas | `mibgas-da-index-delivery-midnight` |
| MIBGAS subasta D+1/D+2/D+3 | 10:00 del día de negociación | `mibgas-session-auction-10` |
| MIBGAS referencia/último D+1/D+2/D+3 | 00:00 del día siguiente a la negociación | `mibgas-session-close-next-midnight` |
| MIBGAS-ES y precios de desbalance | Sin reconstrucción por ahora | — |

Fuentes de los horarios habituales: [OMIE, mercado de electricidad](https://www.omie.es/es/mercado-de-electricidad), [ESIOS, previsiones del operador del sistema](https://www.esios.ree.es/es/previsiones-os), [MIBGAS, preguntas frecuentes](https://www.mibgas.es/es/cccontent/faqs). Los horarios de las reglas son márgenes de trabajo, no marcas de publicación acreditadas. La hipótesis de que las versiones históricas conservadas representan los valores disponibles en esos instantes requiere validación; una revisión posterior no identificada puede sesgar la evaluación reconstruida. ESIOS sin metadato compatible se excluye; los índices agregados y los desbalances de gas solo se admiten con evidencia estricta. Nunca se sustituye una publicación explícita posterior al corte por una regla teórica.

La fecha «Modificado» no acredita publicación ni su zona horaria está confirmada. Para OMIE identificado se usa el día civil del catálogo y la medianoche siguiente en Europe/Madrid como hipótesis prudente (no el instante exacto); puede excluir revisiones que ya estaban disponibles durante esa jornada. Se descartan reconstrucciones sin fecha compatible o cuyo instante efectivo exceda la captura. La hipótesis de que el catálogo representa las versiones efectivamente disponibles sigue pendiente de verificación. Una captura antigua no identificada no puede sustituir retrospectivamente una revisión identificada tardía; su evidencia estricta sí se conserva.

La política comprueba elegibilidad temporal de una observación, no su idoneidad como variable: el precio OMIE del día objetivo nunca se incorporará como entrada, incluso si se conociera antes del corte. El constructor de datasets fija las versiones, controla los huecos y preserva las decisiones por variable. Para evaluar el día anterior como referencia basta con disponer del precio del día D−1 antes del corte.

## Selección de versiones para variables predictivas

`SQLiteStore.versions` recupera **todas** las versiones de una serie y unidad
cuyos intervalos completos estén dentro del rango de entrega solicitado y
cuya captura no sea posterior al `snapshot_at`. La consulta no reduce versiones ni modifica el esquema de almacenamiento. Se evalúa cada candidata antes de reducirlas a una sola
versión por intervalo UTC, ya que el último valor adquirido puede no ser
elegible en el corte histórico.

`select_feature_versions` (módulo `dataset.selection`) recibe el día D que se
quiere predecir, el rango de entrega, un snapshot obligatorio y la política
(`strict` por defecto). Calcula el corte D−1 a las 12:35 locales, configurable
como en la política inicial. Las decisiones son deterministas:

1. Una versión con evidencia estricta tiene prioridad sobre una reconstruida.
2. Entre versiones con la misma clase de evidencia, OMIE prefiere la mayor
   revisión numérica elegible, con las capturas identificadas por delante de
   las no identificadas. Para la misma revisión y para otras fuentes se
   prefiere la disponibilidad efectiva más reciente, anterior o igual al corte.
3. En caso de empate de disponibilidad reconstruida de ESIOS, se prefiere
   el metadato `source_updated_at` más reciente entre las candidatas válidas.
   Si persiste el empate, o la regla no aporta información de revisión,
   se toma la captura más antigua: una recaptura posterior no demuestra
   mayor disponibilidad histórica.

Cada resultado conserva la observación original y su decisión de
disponibilidad, sin modificar los metadatos de origen. Se devuelven únicamente
intervalos elegibles, ordenados por entrega; no se imputan huecos. La
reconstrucción sigue siendo una hipótesis: la captura más antigua conservada
también puede incluir revisiones posteriores al corte.

Por seguridad, se rechazan rangos de precios OMIE ES/PT que alcancen el día
objetivo o posteriores, incluso si alguna versión fuese estrictamente elegible.
El constructor diario selecciona las etiquetas por separado, comprueba la
cobertura esperada, fija un único snapshot para la construcción y preserva
las decisiones de selección. Las variables derivadas utilizan el mismo corte
de cada fila, no las etiquetas retrospectivas.
El snapshot limita las capturas elegibles, pero no sustituye una transacción
de lectura global: construir el dataset definitivo sin importaciones concurrentes.

## Disponibilidad de etiquetas y evaluación (etapas 2.6 y 2.7)

La etiqueta retrospectiva se selecciona por revisión numérica OMIE mayor conocida en el snapshot, y no está limitada por el corte de predicción de su propia fila. El motor selecciona de nuevo la versión de cada etiqueta de entrenamiento elegible al corte de ajuste de la partición, con la misma política y snapshot que las entradas. Una etiqueta retrospectiva completa no garantiza esa disponibilidad. Los resultados de validación se seleccionan al corte de ajuste final para evitar que una revisión posterior guíe la elección de modelos. La prueba reservada se evalúa frente al resultado retrospectivo congelado.

El calendario determinista se calcula en ambas políticas, pero la disponibilidad histórica de las reglas de festivos no está acreditada; consultar `calendar_metadata`. La cobertura de adquisición tampoco certifica elegibilidad temporal.

Las particiones y el motor definen cortes temporales de entrenamiento, validación y prueba. Las transformaciones aprendidas deben ajustarse únicamente con datos de entrenamiento dentro de cada modelo. El registro de experimentos conserva configuración, procedencia, resultados y huellas de entradas y etiquetas; las métricas se calculan sobre sus artefactos sin reentrenar. La imputación, selección de variables y demás transformaciones aprendidas son responsabilidad de los futuros modelos y deberán documentarse en su configuración. No utilizar validación aleatoria que mezcle información futura con el entrenamiento.

La evaluación implementada utiliza MAE en EUR/MWh, RMSE, sesgo, mediana, percentiles 90/95 y máximo del error absoluto, cobertura y comparación emparejada. No se calcula MAPE por precios cero o negativos. La comparación con baselines predictivos se abordará en la fase 3. GiscePool servirá como comparación prospectiva con participantes humanos si se dispone de sus apuestas y reglas.

## Evidencia empírica de la auditoría preliminar

En la copia parcial del 23/12/2026, 158 jornadas tenían todas las entradas
obligatorias almacenadas; 155 eran elegibles por reconstrucción y ninguna
por disponibilidad estricta. Dos fechas (02/04 y 08/05/2023) quedaron
bloqueadas por las modificaciones de OMIE del 01/04 y 07/05, respectivamente.
La tercera (24/02/2023) quedó bloqueada por la actualización ESIOS de los
cuatro indicadores a las 16:27:42 del 23/02/2023, posterior al corte.
En los 174 días ESIOS observados por indicador, 87 tenían actualización a
las 10:50 y 86 a las 10:51, en D−1; solo uno era posterior al corte.
Las horas observadas respaldan el margen de reconstrucción, pero no
acreditan la publicación de la versión exacta. La auditoría y su repetición
se describen en [validación](validation.md).

## Evidencia empírica del corpus completo

La auditoría definitiva del 23/12/2026 comprende 1.448 jornadas de
adquisición, desde el 04/01/2023 hasta el 21/12/2026.

Para cada uno de los cuatro indicadores ESIOS se conservan 34.752
intervalos y 1.448 jornadas completas. Todas las observaciones tienen
metadato de actualización, pero ninguna acredita publicación mediante
`published_at`.

| Indicador temporal ESIOS | Jornadas por serie |
| --- | ---: |
| Actualización D−1 a las 10:50 | 979 |
| Actualización D−1 a las 10:51 | 463 |
| Actualización no posterior al corte | 1.444 |
| Actualización posterior al corte | 4 |

Las cuatro entregas bloqueadas por ESIOS son 24/02/2023, 01/12/2023,
29/05/2026 y 30/05/2026. Las cuatro series coinciden en estas fechas.

Las variables OMIE ES/PT lag1 presentan 52 jornadas bloqueadas por
disponibilidad reconstruida, coincidentes entre ambas zonas. Una de
ellas, 30/05/2026, coincide también con un bloqueo ESIOS. La unión
contiene 55 fechas, no 56.

| Año | Jornadas bloqueadas |
| --- | ---: |
| 2023 | 6 |
| 2024 | 9 |
| 2025 | 28 |
| 2026 | 12 |
| Total | 55 |

La auditoría de etiquetas confirma 365 jornadas almacenadas y elegibles
por reconstrucción al primer ajuste, y 1.079 al ajuste final. Ninguna
resulta elegible bajo la política estricta.

La evidencia observada respalda las hipótesis de reconstrucción, pero
no acredita que las versiones exactas estuvieran publicadas en esos
instantes. No se modifican las reglas de disponibilidad de la versión 2
como consecuencia de esta auditoría.

Véase [validación](validation.md) para los recuentos del dataset y
los resultados experimentales definitivos.
