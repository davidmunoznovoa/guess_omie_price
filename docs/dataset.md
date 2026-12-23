# Dataset diario

El constructor `guess_omie_price.dataset.daily.build_daily_dataset` genera
una fila por fecha de entrega D, incluidos los días incompletos. Es la
capa supervisada con grupos opcionales de ingeniería de variables, anterior
al backtesting. La etiqueta es la media aritmética de los precios marginales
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

## Columnas base y grupos opcionales (formato 5)

El catálogo JSON identifica nombre, fuente, indicador, zona, unidad,
desplazamiento de entrega respecto a D, agregación y obligatoriedad.

| Grupo | Entradas | Activación |
| --- | ---: | --- |
| Base (OMIE, ESIOS, MIBGAS) | 21 | Siempre |
| Mercado eléctrico | 32 | `--market-features` |
| Fundamentos energéticos | 33 | `--energy-features` |
| Calendario y estacionalidad | 19 | `--calendar-features` |
| Total ampliado | 105 | Los tres grupos |

Los grupos se pueden combinar independientemente. Las 84 entradas nuevas
son opcionales en la calidad global del dataset. El motor ya permite declarar
requisitos particulares mediante `ModelSpec`: una fila incompleta puede ser
utilizable para un modelo que no necesite sus entradas ausentes.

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
las quince entradas de gas y las 84 entradas derivadas son opcionales. Se conservan las fechas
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
histórico concreto. El [motor de backtesting](backtesting.md) selecciona de nuevo las etiquetas
de entrenamiento al corte de ajuste de cada fold. Para elegir modelos, los
resultados de validación se limitan al corte de ajuste final. Las etiquetas
retrospectivas se utilizan para evaluar la prueba reservada frente al resultado
congelado en el snapshot.

## Ingeniería de variables: mercado eléctrico (2.5.1)

Activar el conjunto ampliado mediante `--market-features` (API:
`include_market=True`). Sin esta opción y sin los otros grupos se conservan las 21 columnas
originales. El formato actual (v5) conserva `delivery_offsets` (días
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

El conjunto ampliado con `--market-features` contiene 53 columnas.
Usar `--summary-only` para auditar ausencias y un rango corto con
`--include-evidence` para inspeccionar revisiones y reglas de selección:
la evidencia se repite por variable en el JSON y puede ocupar mucho espacio.
La construcción definitiva sigue requiriendo detener las importaciones
concurrentes. No se han seleccionado las variables por correlación ni se
ha establecido su capacidad predictiva; esto corresponde al entrenamiento
y la evaluación cronológicos.

## Ingeniería de variables: fundamentos energéticos (2.5.2)

Activar con `--energy-features` (API: `include_energy=True`), de forma
independiente de `--market-features`. Se añaden 33 columnas opcionales:
20 de ESIOS y 13 de MIBGAS. Ambos grupos activados producen 86 entradas
predictivas, frente a las 21 originales. El catálogo del formato actual conserva
`dependencies`: lista ordenada de pares `indicator` y `delivery_offset`
para las variables que combinan varias series o entregas de una misma
fuente. `source`, `zone` y `unit` identifican la fuente y unidad originales;
`indicator` identifica la primera dependencia y `output_unit` la unidad
del resultado. `delivery_offsets` contiene los desplazamientos distintos.

```bash
guess-omie-price dataset --from 2023-02-01 --to 2023-02-28 \
    --policy reconstructed --market-features --energy-features --summary-only
```

### Previsiones ESIOS del día D

Todas las dependencias corresponden a las previsiones D+1 disponibles en
el corte de la fila. Se utilizan los periodos horarios reales en UTC.
La potencia media de cada intervalo es su energía dividida por su duración
real (una hora). Las medias de potencia normalizan las jornadas de 23,
24 y 25 horas sin alterar las sumas de energía originales.

| Variable | Definición | Unidad |
| --- | --- | --- |
| `esios_{demand,wind,pv,wind_pv}_mean_mw` | Media de potencia horaria prevista | MW |
| `esios_residual_energy_mwh` | Suma de demanda menos eólica+fotovoltaica por intervalo | MWh |
| `esios_residual_mean_mw` | Media horaria de demanda menos eólica+fotovoltaica | MW |
| `esios_{wind,pv,wind_pv}_share` | Energía prevista de la tecnología dividida por la demanda total prevista | 1 |
| `esios_{demand,residual}_{min,max,std}` | Mínimo, máximo y desviación típica poblacional de potencia horaria | MW |
| `esios_{demand,residual}_ramp_up` | Mayor incremento positivo entre horas UTC consecutivas, cero si no hay ninguno | MW/h |
| `esios_{demand,residual}_ramp_down` | Magnitud de la mayor disminución entre horas UTC consecutivas, cero si no hay ninguna | MW/h |
| `esios_residual_evening_minus_midday_mw` | Media residual de 18:00–22:00 menos media de 12:00–16:00 (hora local, extremos superiores excluidos) | MW |

Se emplea directamente el indicador conjunto 10358 para la demanda
residual, sin sustituirlo por una suma de series individuales. Las cuotas
individuales utilizan 1777 y 1779. La consistencia de las tres series se
audita en `coverage`; aquí no se inventan ni corrigen previsiones. La
residual solo descuenta eólica y fotovoltaica: no es una estimación de
generación térmica, no incluye otras tecnologías ni flujos transfronterizos.
Se conservan residuales negativos y cuotas superiores a uno si se producen.
Si la demanda total es cero, las cuotas son `null` aunque sus datos estén
completos (la calidad describe cobertura, no la definición matemática).
Las rampas no se calculan entre jornadas, ni se fusiona la hora repetida
de otoño. Las franjas locales se definen como hipótesis de trabajo, no
como periodos tarifarios ni horas oficiales de punta.

### MIBGAS

Los retardos y ventanas se calculan sobre el precio de subasta PVB D+1,
por fecha de entrega de gas (cada día empieza a las 06:00 locales). Para
la entrega D la sesión D+1 corresponde a D−1; se mantiene su política de
disponibilidad existente. Las ventanas incluyen D, porque su subasta es
candidata antes del corte, y no sustituyen precios de subasta por cierres.

| Variable | Definición (EUR/MWh) |
| --- | --- |
| `pvb_d1_auction_price_lag1`, `..._lag7` | Precio de subasta D+1 de las entregas D−1 y D−7 |
| `pvb_d1_auction_price_rolling_{mean,std}_{3,7}d` | Media y desviación típica poblacional de 3/7 entregas consecutivas hasta D inclusive |
| `pvb_d1_auction_price_change_1d` | Subasta D+1 de D menos la de D−1 |
| `pvb_d1_auction_minus_d{2,3}_{auction,reference}` | Subasta D+1 menos subasta o referencia D+2/D+3 para la misma entrega D |
| `pvb_d2_reference_minus_d3_reference` | Referencia D+2 menos referencia D+3 para D |
| `pvb_d1_auction_minus_api_lag1` | Subasta D+1 para D menos índice API Day-Ahead de D−1 (entregas distintas) |

Las ventanas no saltan días sin precio. Los diferenciales entre sesiones
miden cambios en cotizaciones para la misma entrega; no son una curva
forward de una única sesión. No se usa el cierre D+1 de D, que aún no
estaría disponible. Las variables de gas permanecen opcionales y sujetas
a las hipótesis de reconstrucción existentes. No se estima un coste
marginal térmico sin datos de CO2, eficiencias y otros costes.

### Calidad y trazabilidad

Se reutilizan los valores base seleccionados en el mismo corte y se
selecciona cada retardo adicional con ese mismo corte y snapshot. Solo
se cachean candidatos brutos de gas durante una construcción. Cada
variable conserva todas las observaciones y decisiones de sus dependencias;
la calidad suma los contadores por serie e intervalo. Si falta un
intervalo requerido por una transformación, su valor es `null`. No se
modifica la definición de `complete` ni se descartan filas por ausencias
opcionales. La primera entrega con retardos gasistas de siete días en
un corpus iniciado el 4 de enero es el 11 de enero, si están disponibles.

Este bloque no realiza imputaciones, escalado ni selección de variables
por su capacidad predictiva; el calendario pertenece a un grupo independiente. No se mezclan resultados
estrictos y reconstruidos. La evaluación cronológica deberá establecer
la utilidad real de cada grupo de variables.

## Ingeniería de variables: calendario y estacionalidad (2.5.3)

Activar con `--calendar-features` (API: `include_calendar=True`), de forma
independiente de los otros dos grupos. Se añaden 19 columnas opcionales:
cinco comunes, cinco por país y cuatro codificaciones cíclicas. Los tres
grupos activados producen 105 variables predictivas. El formato del dataset
pasa a la versión 5; la política de disponibilidad continúa en la versión 2.

```bash
guess-omie-price dataset --from 2023-02-01 --to 2023-02-28 \
    --policy reconstructed --market-features --energy-features \
    --calendar-features --summary-only
```

Se reutiliza `sources/calendar.py` y se calcula todo para la fecha local de
entrega D (no para el día D−1 en que se predice). Las variables comunes se
expresan una sola vez; la duración corresponde a Europe/Madrid para las dos
zonas del mercado. Los festivos son nacionales, sin ponderaciones autonómicas,
municipales o regionales.

| Variable | Definición |
| --- | --- |
| `calendar_day_of_week` | Lunes=0, domingo=6 |
| `calendar_day_of_year` | 1–365/366 |
| `calendar_month` | 1–12 |
| `calendar_is_weekend` | Sábado o domingo (0/1) |
| `calendar_day_duration_hours` | Duración real de D (23/24/25 h) |
| `calendar_{es,pt}_is_holiday` | Festivo nacional (0/1) |
| `calendar_{es,pt}_is_working_day` | No es fin de semana ni festivo (0/1) |
| `calendar_{es,pt}_is_before_holiday` | D+1 es festivo (0/1) |
| `calendar_{es,pt}_is_after_holiday` | D−1 es festivo (0/1) |
| `calendar_{es,pt}_is_bridge_day` | Laborable entre dos días no laborables (0/1) |
| `calendar_week_sin`, `calendar_week_cos` | Seno/coseno de 2π × día de semana / 7 |
| `calendar_year_sin`, `calendar_year_cos` | Seno/coseno de 2π × (día del año − 1) / días del año |

Los ciclos semanal y anual conservan sus dos componentes, sin redondeo.
La fase anual comienza en cero el 1 de enero y utiliza 365 o 366 días según
el año. Se mantienen también los campos discretos para que los futuros
modelos puedan comparar ambas representaciones.

### Disponibilidad y reproducibilidad

La fuente `CALENDAR` es local y determinista; no se guarda en SQLite ni se
somete a la selección de versiones de las observaciones. Su calidad tiene
cero intervalos esperados, presentes, inesperados y reconstruidos; la
lista de evidencia está vacía porque no hay observaciones asociadas. No
se altera `complete`, ni se marcan filas reconstruidas exclusivamente por
contener estas variables. Los valores son iguales en ambas políticas.

Esto **no** demuestra que el calendario de festivos instalado reproduzca
exactamente el conocido en cada fecha histórica: cambios legales y reglas
excepcionales pueden introducir diferencias. El objeto `calendar_metadata`
identifica esta limitación (`historical_holiday_availability_verified: false`),
los países, el ámbito nacional, las versiones instaladas de `holidays` y
`tzdata` (si existe), y la huella SHA-256 del fichero de reglas Europe/Madrid
localizado mediante el orden de búsqueda habitual de ZoneInfo. No se
presenta ese hash como prueba de disponibilidad histórica. Conservar el
entorno y el JSON resultante si se necesita reproducir un experimento.

Las reglas se calculan a partir de D, incluso cuando incluyen información
calendárica sobre D+1. No se utilizan resultados del mercado ni previsiones
posteriores al corte. La disponibilidad histórica de festivos deberá
verificarse por separado si se pretende certificar un backtest estricto.
No se imputan variables ni se seleccionan por correlación con la etiqueta.

## Rango experimental y validación

Para el corpus inicial desde el 04/01/2023, se fija el 18/01/2023 como
primera fila candidata para permitir la ventana eléctrica de 14 días. El
rango candidato hasta el 21/12/2026 comprende 1.434 jornadas. El piloto
18/01–31/07/2023 produjo 195 filas, 105 entradas, 195 etiquetas completas
retrospectivas y 191 filas completas reconstruidas. Las cuatro incompletas
no implican pérdida de sus etiquetas. Las variables derivadas pueden
recuperar una revisión elegible en cortes posteriores; sus ausencias no
se propagan necesariamente a toda la ventana. Véase [validación](validation.md)
para cobertura, rendimiento y límites de estos resultados.

### Resultados definitivos del dataset v5

| Indicador | Reconstruido | Estricto |
| --- | ---: | ---: |
| Filas candidatas | 1.434 | 1.434 |
| Variables candidatas | 105 | 105 |
| Etiquetas retrospectivas completas | 1.434 | 1.434 |
| Filas completas | 1.379 | 0 |
| Filas incompletas | 55 | 1.434 |
| Cobertura de filas completas | 96,16 % | 0 % |

Las 55 filas incompletas reconstruidas se explican por 52 bloqueos OMIE
lag1 y cuatro bloqueos ESIOS, con una fecha común. Ninguna fila pierde
su etiqueta retrospectiva por estas exclusiones.

Las cuatro entradas gasistas sin regla de reconstrucción
(`mibgas_es_index_lag1`, `pvb_weighted_average_price_lag1`,
`pvb_marginal_purchase_price_lag1` y `pvb_marginal_sales_price_lag1`)
carecen de valores elegibles en todo el rango. No se eliminan del
catálogo ni se imputan. Las 19 variables de calendario tienen cobertura
completa en ambas políticas, sin acreditar disponibilidad histórica de
las reglas de festivos.

La cobertura global de una fila no garantiza su utilidad para todos
los modelos: las variables opcionales pueden faltar y cada modelo
declara sus propios requisitos. Tampoco garantiza disponibilidad de
la etiqueta al corte de ajuste.

Los resultados detallados se conservan en los informes integrales
descritos en [validación](validation.md).
