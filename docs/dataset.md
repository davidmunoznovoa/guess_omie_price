# Dataset diario

El constructor `guess_omie_price.dataset.daily.build_daily_dataset` genera
una fila por fecha de entrega D, incluidos los días incompletos. Es la
primera capa supervisada, anterior a la ingeniería de variables y al
backtesting. La etiqueta es la media aritmética de los precios marginales
OMIE ES de D, sin redondear.

## Comando

```bash
guess-omie-price dataset --from 2025-03-24 --to 2025-04-06 \
    --policy reconstructed --summary-only
```

Por defecto se emplea la política `strict`. El corte se sitúa a las 12:35
(Europe/Madrid) de D−1 y puede cambiarse mediante `--cutoff HH:MM` (antes de
12:40). El snapshot se fija una sola vez al inicio de la ejecución y se
registra en el JSON. Para reproducir la selección, reutilizar ese instante
con `--snapshot-at`, en formato ISO 8601 con zona horaria:

```bash
guess-omie-price dataset --from 2025-03-24 --to 2025-04-06 \
    --policy reconstructed --snapshot-at 2026-12-23T12:00:00+00:00
```

Sin `--summary-only` se incluyen las filas, los valores y la calidad por
columna. `--include-evidence` incluye además las observaciones originales
y las decisiones de disponibilidad por intervalo, así como las versiones
exactas de la etiqueta. Se recomienda acotar el rango al inspeccionar la
evidencia, que puede producir JSON de gran tamaño. La selección no es una
transacción global de lectura: construir el corpus definitivo sin
importaciones concurrentes.

## Columnas iniciales (versión 3)

El catálogo JSON identifica nombre, fuente, indicador, zona, unidad,
desplazamiento de entrega respecto a D, agregación y obligatoriedad.

| Variables | Entrega | Agregación | Obligatorias |
| --- | --- | --- | --- |
| `omie_es_lag1`, `omie_pt_lag1` | D−1 | Media aritmética, EUR/MWh | Sí |
| Previsiones ESIOS de demanda, eólica, fotovoltaica y conjunta | D | Suma de energía horaria, MWh | Sí |
| Índices MIBGAS y precios de desbalance | D−1 | Valor diario, EUR/MWh | No |
| Subasta PVB D+1 | D (sesión D−1) | Valor diario | No |
| Referencia y último PVB D+1 | D−1 (sesión D−2) | Valor diario | No |
| Subasta, referencia y último PVB D+2/D+3 | D (sesiones D−2/D−3) | Valor diario | No |

Los sufijos `_lag1` identifican la entrega D−1, no el día de captura.
Los productos gasistas conservan la frontera del día de gas a las 06:00
locales. No se presupone que los índices agregados o los precios de
desbalance estén disponibles: las reglas de disponibilidad deciden su
elegibilidad, sin reconstrucción cuando no exista una regla.

Los días de electricidad respetan los cambios de hora y el cambio de
resolución de OMIE a 15 minutos. No se divide la energía ESIOS por 24:
las sumas corresponden a las 23, 24 o 25 horas reales.

## Calidad y ausencia de datos

`features` contiene exclusivamente variables predictivas. La etiqueta
`target_eur_mwh` es un campo separado. Cada valor se obtiene solo si
todos sus intervalos esperados están presentes, sin intervalos inesperados
ni energía negativa. El valor de una serie incompleta es `null`, nunca
cero, y no se agrega parcialmente. Los precios eléctricos negativos son
válidos. El informe de cobertura sigue siendo necesario para auditar
otras unidades e intervalos fuera de los rangos seleccionados.

`complete` indica que existen las seis entradas obligatorias y la etiqueta;
las quince entradas de gas son opcionales. Se conservan las fechas
incompletas para contabilizarlas explícitamente. Para que el primer día de
un rango tenga sus retardos, debe existir también el día anterior en la
base de datos. `reconstructed` indica que al menos un valor de entrada
no nulo utiliza evidencia reconstruida. El resumen cuenta las jornadas
completas e incompletas, las ausencias de entradas y etiquetas, y las
jornadas completas con alguna entrada reconstruida.

## Separación de etiquetas y evaluación

La etiqueta selecciona por intervalo la revisión numérica OMIE ES mayor
entre las capturadas hasta el snapshot, y a igualdad de revisión la versión
con `available_at` más reciente. Las capturas antiguas no identificadas solo
se usan si no existe una revisión identificada para ese intervalo. Esto
representa la última revisión conocida en el snapshot, no una garantía de
que sea la definitiva del mercado.
Es un resultado retrospectivo, no una variable de entrada; el selector
de variables sigue prohibiendo el precio OMIE de D o posterior.

La etiqueta no se somete al corte de predicción de D−1, pues precisamente
es lo que se quiere estimar. Una jornada completa **no garantiza** que
esa versión de etiqueta fuese conocida para entrenar en un instante
histórico concreto. El backtesting deberá revalidar o seleccionar las
versiones de las etiquetas de entrenamiento según el corte de cada
experimento, sin utilizar revisiones futuras. Las etiquetas retrospectivas
pueden utilizarse para evaluar frente al resultado congelado en el snapshot.

## Ingeniería de variables: mercado eléctrico (2.5.1)

Activar el conjunto ampliado mediante `--market-features` (API:
`include_market=True`). Sin esta opción se conservan las 21 columnas
originales. La versión 3 del formato incorpora `delivery_offsets` (días
naturales respecto a D) y `output_unit` para identificar las dependencias
exactas y las unidades de las variables derivadas. `unit` sigue describiendo
la unidad de la fuente; cuando `output_unit` es nulo coincide con ella.

```bash
guess-omie-price dataset --from 2023-02-01 --to 2023-02-28 \
    --policy reconstructed --market-features --summary-only
```

Para cada zona (`omie_es_` y `omie_pt_`) se añaden 16 variables (32 en total):

| Sufijo | Definición |
| --- | --- |
| `lag2`, `lag7` | Precio medio diario de D−2 y D−7 |
| `rolling_mean_3d`, `rolling_mean_7d`, `rolling_mean_14d` | Media de los precios medios diarios de D−n a D−1 |
| `rolling_std_3d`, `rolling_std_7d`, `rolling_std_14d` | Desviación típica poblacional de esos precios medios diarios |
| `change_1d` | Precio medio D−1 menos D−2 |
| `change_7d` | Precio medio D−1 menos D−8 (cambio en siete días) |
| `lag1_min`, `lag1_max`, `lag1_range` | Mínimo, máximo y máximo menos mínimo de los periodos de D−1 |
| `lag1_std` | Desviación típica poblacional de los precios por periodo de D−1 |
| `lag1_negative_share`, `lag1_zero_share` | Fracción de periodos de D−1 con precio estrictamente negativo o igual a cero (0–1) |

Cada media móvil da el mismo peso a cada jornada, independientemente de
la duración real o resolución de los periodos. Las estadísticas
intradiarias usan los 23/24/25 o 92/96/100 periodos reales de una jornada
completa. Las fracciones son adimensionales; las demás variables se
expresan en EUR/MWh. No se redondean los valores.

Cada curva histórica se selecciona con el corte de la fila que se está
construyendo y con el snapshot fijado para el experimento. No se calcula
un `shift` de las etiquetas retrospectivas. Solo se reutilizan candidatos
brutos de SQLite y objetos de evidencia inmutables dentro de la misma
construcción; se reevalúa la elegibilidad en cada corte. La evidencia de
cada variable derivada conserva todos los intervalos seleccionados de
sus días dependientes. Sus contadores de calidad suman los intervalos
esperados, presentes, inesperados y reconstruidos de dichos días.

Si falta un día o un periodo esperado de cualquiera de sus dependencias,
la variable afectada vale `null`. No se desplaza la ventana para saltarse
huecos ni se agregan periodos parciales. Las 32 variables nuevas son
opcionales en esta fase: no cambian la definición de `complete` ni
obligan a descartar automáticamente los primeros días del histórico.
Los modelos deberán declarar qué variables requieren. Para disponer de
todas las ventanas desde la primera fecha hacen falta 14 jornadas de
histórico anteriores a esa fecha, sin necesidad de incluirlas como filas
del dataset exportado. En el corpus que comienza el 4 de enero de 2023,
la primera fecha con 14 días anteriores potencialmente completos es el
18 de enero de 2023.

El conjunto ampliado contiene 53 columnas antes de las próximas etapas.
Usar `--summary-only` para auditar ausencias y un rango corto con
`--include-evidence` para inspeccionar revisiones y reglas de selección:
la evidencia se repite por variable en el JSON y puede ocupar mucho espacio.
La construcción definitiva sigue requiriendo detener las importaciones
concurrentes. No se han seleccionado las variables por correlación ni se
ha establecido su capacidad predictiva; esto corresponde al entrenamiento
y la evaluación cronológicos.

No se realizan aún imputaciones, escalado, cálculo de demanda residual,
variables de calendario ni selección de variables. Tampoco se mezclan los
resultados estrictos y reconstruidos.
