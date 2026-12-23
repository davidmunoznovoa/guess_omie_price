# Backtesting cronológico

## 2.6.1 — Planificación de particiones

El comando `splits` y la API `backtesting.splits.build_split_plan` generan
un plan determinista de fechas de entrega inclusivas. No consultan SQLite,
no construyen el dataset ni utilizan precios, previsiones o etiquetas para
escoger las fechas. El formato del plan se identifica mediante
`split_plan_version = '1'`, independiente de la versión del dataset y de
la política de disponibilidad temporal.

```bash
guess-omie-price splits --from 2023-01-18 --to 2026-12-21 \
    --test-from 2026-01-01 --strategy expanding \
    --train-days 365 --validation-days 28 > split-plan.json
```

| Parámetro | Significado |
| --- | --- |
| `--from`, `--to` | Límites inclusivos del rango de filas candidatas |
| `--test-from` | Primera entrega del bloque reservado de prueba; obligatorio |
| `--strategy` | `expanding` (por defecto) o `sliding` |
| `--train-days` | Mínimo nominal de entrenamiento expansivo o longitud fija deslizante (365 por defecto) |
| `--validation-days` | Longitud nominal de cada bloque de validación (28 por defecto) |
| `--gap-days` | Días excluidos entre entrenamiento y evaluación en cada fold (0 por defecto) |
| `--cutoff` | Hora local D−1, anterior a las 12:40 (12:35 por defecto) |

### Ventanas y prueba reservada

- La primera validación comienza tras los `train_days` iniciales y el gap.
- Los bloques de validación avanzan consecutivamente, sin solaparse en sus
  fechas de evaluación. El último puede ser más corto para no invadir la prueba.
- `expanding` mantiene el inicio del entrenamiento y amplía su final;
  `sliding` desplaza ambos límites, conservando su longitud nominal.
- La prueba abarca desde `test-from` hasta `to`, incluidos. Es un único fold
  reservado, que nunca forma parte de los rangos de entrenamiento o evaluación
  de validación. El ajuste final utiliza solo el rango previo definido por la
  estrategia y el gap. Los resultados de la prueba no se utilizan para escoger
  variables, modelos, hiperparámetros ni transformaciones.
- El gap excluye fechas de entrenamiento respecto a ese fold, no observaciones
  de entrada válidas de esas fechas para construir características. Tampoco
  sustituye la comprobación de disponibilidad de cada etiqueta. Un mismo día
  puede ser evaluado en validación y entrar más tarde en otro entrenamiento.

Todas las longitudes son días naturales, incluidos fines de semana, festivos,
29 de febrero y cambios de hora; no son recuentos de muestras utilizables.
No se acortan ni desplazan las ventanas al detectar huecos. El motor informa
los recuentos efectivos y los motivos de exclusión.

### Corte de ajuste frente a corte de predicción

Cada fold registra `fit_cutoff` (UTC), que es el corte D−1 de su primera
fecha de evaluación. Se reutiliza `prediction_cutoff` de la política temporal,
con las reglas de Europe/Madrid. El plan presupone un ajuste por fold
(`fit_schedule = 'once_per_fold'`): el modelo y las transformaciones aprendidas
quedarán fijos durante su bloque de evaluación. Cada predicción utilizará
las entradas elegibles en el corte D−1 de su propia fecha de entrega.
Por ejemplo, una entrada de precio de ayer durante la prueba es admisible
si era conocida en ese corte, aunque ayer también perteneciese al bloque de
prueba. No se utilizará para reajustar el modelo durante ese bloque.
Un protocolo de reajuste periódico dentro de la prueba podría añadirse en
el futuro, fijándolo antes de evaluar y sin cambiar decisiones a partir de
sus métricas.

El corte de ajuste es una restricción de disponibilidad, no una prueba de
que los datos ya estén presentes o de que el entrenamiento pueda ejecutarse
en tiempo real. Antes de ajustar cada modelo, el motor aplica este protocolo:

1. Construir o reutilizar entradas de entrenamiento seleccionadas al corte
   de predicción de cada fila, con un snapshot y política temporal comunes.
2. Seleccionar nuevamente las etiquetas OMIE de entrenamiento elegibles al
   `fit_cutoff`, comprobando la jornada completa y sus versiones. No basta
   filtrar las fechas de las etiquetas retrospectivas del dataset.
3. Ajustar imputación, escalado, selección de variables y demás transformaciones
   aprendidas solo con las muestras de entrenamiento admitidas.
4. Separar las etiquetas retrospectivas de evaluación de las entradas de
   predicción. Para simular una selección de hiperparámetros operativa,
   comprobar también la disponibilidad de los resultados de validación al
   corte de ajuste final; una revisión posterior no debe guiar esa decisión.

El plan no certifica por sí mismo la disponibilidad estricta o reconstruida,
ni la reproducibilidad completa: deberán registrarse snapshot, política,
catálogo de variables, código y configuración del experimento en etapas
posteriores. Los resultados estrictos y reconstruidos no se mezclarán.

### Ejemplo de planificación del corpus 2023–2026

El ejemplo anterior empieza el 18/01/2023 para dejar 14 días de histórico
previo a las ventanas de precios (desde el 04/01/2023). Se trata de un punto
de partida experimental, no de una garantía de cobertura ni una configuración
optimizada. Las fechas anteriores pueden utilizarse como dependencias de las
variables, pero no como filas de entrenamiento en este plan.

- Rango de filas candidatas: 1.434 días.
- Primer entrenamiento: 18/01/2023–17/01/2024 (365 días nominales).
- Primera validación: 18/01/2024–14/02/2024 (28 días).
- 26 folds de validación, con 714 días de evaluación en total; el último
  contiene 14 días (18/12/2025–31/12/2025).
- Ajuste final expansivo: 18/01/2023–31/12/2025 (1.079 días nominales).
- Prueba reservada: 01/01/2026–21/12/2026 (355 días).

El ajuste final tendría corte 31/12/2025 a las 12:35 locales
(11:35 UTC). El plan no presupone que todas las etiquetas de entrenamiento
sean elegibles a esa hora ni que todos los datos del corpus estén descargados.
Con `--strategy sliding --train-days 365`, el rango final de entrenamiento
se limita a los 365 días anteriores a la prueba (si no hay gap).

La salida JSON incluye rangos `train`, `evaluation` y `gap` (`null` si no
se aplica), identificador, rol y `fit_cutoff` por fold, estrategia, parámetros,
recuentos nominales y versión del formato. Se rechazan configuraciones sin
entrenamiento, validación o prueba, longitudes no válidas y cortes fuera del
rango operativo. El comando `splits` no genera modelos, predicciones ni métricas.

## 2.6.2 — Motor independiente de los modelos

La API Python `backtesting.engine.run_backtest` ejecuta un `SplitPlan` con
un `DailyDataset` construido desde la misma SQLite, una especificación de
entradas y una fábrica de modelos. El formato del resultado en memoria se
identifica mediante `engine_version = '1'`. No se añade un comando de
backtesting hasta disponer de modelos registrados; `splits` sigue siendo
la herramienta de planificación sin SQLite.

### Contrato del modelo

`backtesting.model.ModelSpec` declara el nombre, `features` (tupla ordenada
no vacía de columnas del catálogo), `allow_missing` (subconjunto explícito
que acepta `None`, vacío por defecto) y `min_train_samples` (entero positivo,
1 por defecto). No se exige que todas las entradas base del dataset estén
presentes: cada algoritmo declara sus requisitos. Las columnas ajenas al
modelo no se le entregan. No hay imputación, escalado ni selección automática.

La fábrica, sin argumentos, debe devolver una instancia nueva con:

- `fit(samples: tuple[TrainingSample, ...]) -> None`: recibe entradas
  inmutables (`InputSample`, fecha y mapping de valores) más su etiqueta
  de entrenamiento. Ajusta aquí el modelo y todo preprocesamiento aprendido.
- `predict(sample: InputSample) -> float`: recibe exclusivamente las entradas
  de una fecha, nunca su etiqueta ni SQLite. Devuelve un precio finito
  en EUR/MWh; no reajusta los parámetros durante el fold.

Se comprueba que no se reutilice una instancia entre folds de una ejecución.
La interfaz no es una sandbox: el código del modelo debe respetar el contrato
(no consultar datos externos, compartir estado aprendido ni reajustarse durante
`predict`). La API presupone un dataset generado por el constructor oficial,
no un dataset externo arbitrario. Se verifican alineación, cortes, catálogo,
calidad de valores usados y evidencia temporal de las entradas seleccionadas.

Ejemplo de uso desde Python, una vez se disponga de una fábrica de modelos
(`my_factory` es el punto de extensión, no un modelo incluido en esta fase):

```python
from guess_omie_price.backtesting.engine import run_backtest
from guess_omie_price.backtesting.model import ModelSpec
from guess_omie_price.backtesting.splits import build_split_plan
from guess_omie_price.dataset.daily import build_daily_dataset

# store: SQLiteStore inicializado; start, end, test_start: fechas de entrega.
# snapshot: datetime con zona horaria, fijado para el experimento.
plan = build_split_plan(start, end, test_start=test_start)
data = build_daily_dataset(store, start, end, snapshot_at=snapshot,
                           policy='reconstructed', include_market=True)
spec = ModelSpec('example', ('omie_es_lag1', 'omie_es_lag7'),
                 min_train_samples=30)
result = run_backtest(store, data, plan, spec, my_factory)
# Cuando el modelo y su configuración estén decididos:
# final = run_backtest(store, data, plan, spec, my_factory, phase='test')
```

### Tres selecciones distintas de etiquetas

| Finalidad | Selección |
| --- | --- |
| Ajuste de cada fold | Nueva consulta de versiones OMIE ES, elegibles a su `fit_cutoff` |
| Resultado de validación | Versiones elegibles al `fit_cutoff` del fold de prueba reservado |
| Resultado de prueba | Etiqueta retrospectiva del dataset, congelada en el snapshot |

Se utiliza la misma política temporal (`strict` o `reconstructed`) y snapshot
para las etiquetas elegibles y las entradas. El selector existente prioriza
evidencia estricta, revisión numérica y disponibilidad según sus reglas;
una etiqueta completa requiere todos los periodos OMIE de la jornada. Los
candidatos brutos se cachean durante la ejecución, pero la selección se
repite en cada corte. La validación puede utilizar una versión distinta de
la conocida cuando se hizo la predicción: es la que habría podido utilizarse
al elegir el modelo antes de la prueba, no una revisión posterior. En prueba,
la etiqueta retrospectiva sirve exclusivamente para evaluar, no para ajustar.

El parámetro `phase` vale `validation` por defecto. `phase='test'` ejecuta
solo el fold reservado; no es necesario ni conveniente ejecutar la prueba
al explorar características o hiperparámetros. Esta separación es un
protocolo experimental, no un control de acceso a los datos del usuario.

### Resultados y exclusiones

Cada fold registra su rango y corte, estado, fechas de entrenamiento usadas
y excluidas, fechas predichas y excluidas, predicción, resultado disponible
(si existe), evidencia resumida de la etiqueta (base temporal, revisiones,
periodos, reconstrucción y último instante efectivo si corresponde) e
indicador de reconstrucción de las entradas utilizadas. No se descarta una
predicción por ausencia de su resultado: se informa como no evaluable. Las
etiquetas incompletas no entran al entrenamiento; la ausencia de entradas
requeridas excluye la muestra. Si no se alcanza `min_train_samples`, no se
instancia ni ajusta el modelo y el fold registra el motivo. Los errores del
modelo y las predicciones no numéricas o no finitas interrumpen la ejecución.

El resultado incluye especificación y catálogo de entradas, plan, política,
snapshot, metadatos de calendario y versiones de formatos. Es serializable
a JSON, pero aún no es un registro persistente de experimentos ni incluye
métricas o evidencia completa de todas las versiones utilizadas. Se debe
utilizar la misma base sin importaciones concurrentes durante construcción y
evaluación. El registro reproducible (2.6.3) y las métricas (2.7) completarán
esta infraestructura; los primeros modelos propios llegarán en la fase 3.
