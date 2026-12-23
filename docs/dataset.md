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

## Columnas iniciales (versión 2)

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

No se realizan aún imputaciones, escalado, cálculo de demanda residual,
tendencias, variables de calendario ni selección de variables. Tampoco se
mezclan los resultados estrictos y reconstruidos.
