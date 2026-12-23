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
catálogo de variables, código y configuración del experimento en
el registro de experimentos. Los resultados estrictos y reconstruidos no se mezclarán.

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
identifica mediante `engine_version = '2'` (huellas de evidencia añadidas
en 2.6.3). No se añade un comando de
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
a JSON y puede persistirse mediante el registro (2.6.3); no incluye todas
las observaciones originales ni una copia de las métricas. Se debe utilizar
la misma base sin importaciones concurrentes durante construcción y evaluación.
Las métricas (2.7) se calculan sobre el resultado registrado; los primeros
modelos propios llegarán en la fase 3.

## 2.6.3 — Registro de experimentos y reproducibilidad

`backtesting.registry.run_experiment` envuelve al motor sin cambiar su
protocolo de entrenamiento, predicción, exclusión o selección temporal. La
fase por defecto sigue siendo `validation`. Una ejecución completada (incluso
si algún fold no dispone de suficientes muestras) se registra en un fichero
JSON local; si el modelo falla no se publica ningún artefacto parcial.

```python
from guess_omie_price.backtesting.registry import ExperimentRegistry, run_experiment

# store, data, plan, spec y my_factory: los del ejemplo anterior.
# Los parámetros y la semilla deben corresponder a lo que aplica my_factory.
registry = ExperimentRegistry('data/experiments')
artifact = run_experiment(
    store, data, plan, spec, my_factory,
    registry=registry,
    model_version='1',
    parameters={},
    code_revision='IDENTIFICADOR_DEL_COMMIT',  # git rev-parse HEAD
    code_dirty=False,                         # comprobar git status antes
    random_seed=42,
    extra_packages=(),                        # p. ej., ('scikit-learn',)
)
print(artifact['experiment_id'])
```

La fábrica se configura en el código del llamador. El registro no fija
semillas globales ni inspecciona el código: `model_version`, `parameters`,
`code_revision`, `code_dirty` y `random_seed` son declaraciones del llamador.
`parameters` debe ser un objeto JSON con claves de texto y números finitos.
No incluir credenciales, rutas sensibles ni otros secretos. Para reproducir
un experimento, conservar el commit exacto y el código de la fábrica, y
preferir un árbol de trabajo limpio; si está modificado, conservar el diff.
Se registran automáticamente Python, implementación, sistema y arquitectura,
las versiones instaladas del paquete y sus dependencias directas, así como
los paquetes adicionales declarados (ausencias como `null`). No es un
lockfile ni un inventario completo de dependencias transitivas o del hardware.

### Identidad, integridad y alcance

El artefacto tiene un `experiment_id` (SHA-256 del `payload`), un `created_at`
UTC de primera inscripción y un `payload` con `registry_version = '1'`,
`configuration_sha256`, `provenance` y `result`. La huella de configuración
identifica protocolo, modelo, parámetros, versiones, snapshot, fase y demás
metadatos, sin resultados por fold ni huella de entradas. El identificador de
experimento incluye además todos los resultados y huellas de evidencia. Se
usa JSON canónico (claves ordenadas, UTF-8, sin espacios de separación y sin
NaN/Inf). El timestamp de inscripción queda fuera de ambas huellas.

El formato actual del resultado del motor es `engine_version = '2'`:

- `input_fingerprint` resume mediante SHA-256 las fechas y las entradas
  declaradas que el motor ha inspeccionado en la fase, incluidos los valores
  ausentes, su calidad, las observaciones seleccionadas y evidencia temporal.
  No incluye etiquetas retrospectivas ni características ajenas al modelo.
- `evidence_sha256` identifica las observaciones y decisiones temporales de
  cada etiqueta consultada al ajuste (incluidas las incompletas), o las
  observaciones de la etiqueta retrospectiva para la prueba.
- La validación no incorpora datos de entrada ni etiquetas del bloque de
  prueba a las huellas; conserva solamente el plan y sus fechas reservadas.
  Las etiquetas de validación mantienen la selección al corte de ajuste final.

Dos ejecuciones con idéntico contenido y configuración tienen el mismo ID;
se conserva el primer artefacto. Una configuración igual con otros datos o
resultados puede generar IDs distintos. Una huella identifica contenido, no
acredita la publicación histórica de los datos ni la autenticidad del autor.
Las huellas tampoco permiten recuperar las observaciones originales: para
repetir el experimento hay que conservar SQLite y sus versiones, el snapshot,
el código y el entorno. El snapshot no es una copia inmutable de la base ni
una transacción global: detener adquisiciones concurrentes y conservar una
copia coherente de SQLite para experimentos relevantes. No se guardan pesos de
modelos, bytes originales de proveedores ni fallos de ejecución en el registro.
La reproducibilidad numérica dependerá también de cada algoritmo y su entorno.

### Almacenamiento y consulta

Por defecto se utiliza `data/experiments/<experiment_id>.json`, fuera del
código versionado. Los artefactos se escriben primero en un fichero temporal
en el mismo directorio y se publican atómicamente mediante un enlace duro,
sin sobrescribir otros artefactos; el sistema de ficheros debe admitirlo.
La lectura verifica la huella del contenido y la versión de registro; no es
una firma digital. El timestamp de primera inscripción no está firmado ni
cubierto por la huella. No se necesita SQLite para listar o consultar:

```bash
guess-omie-price experiments list
guess-omie-price experiments list --phase validation
guess-omie-price experiments show <experiment_id>
guess-omie-price experiments --directory /ruta/local/experiments list
```

`show` exige el identificador completo. `list` proporciona resúmenes de cada
artefacto verificado (fase, política, modelo, fecha, folds y cobertura);
los artefactos dañados provocan un error, no se ocultan. Consultar resultados
de prueba únicamente después de fijar el protocolo y el modelo final: el
registro no es un sistema de permisos. No hay un comando para entrenar modelos
hasta la fase 3. Las métricas de 2.7 se calculan sobre los resultados ya
registrados, sin necesidad de reentrenar para calcularlas.

## 2.7 — Métricas y comparación de experimentos

`backtesting.metrics.calculate_metrics(result)` calcula métricas de una
fase del motor (formato 2). `compare_results(reference, candidate)` permite
comparar dos resultados. Ambos son funciones de solo lectura y devuelven
JSON con `metrics_version = '1'`. No modifican el registro, la identidad
SHA-256, el dataset ni SQLite. No ejecutan modelos. Desde CLI, el registro
verifica la integridad de cada artefacto antes de calcular el informe:

```bash
guess-omie-price experiments metrics <experiment_id>
guess-omie-price experiments compare <reference_id> <candidate_id>
```

El primer argumento de `compare` es la referencia; el segundo, el candidato.
El directorio se puede indicar antes del subcomando mediante `--directory`.
La consulta explícita de un artefacto de prueba no vuelve a ejecutarlo;
no utilizar sus métricas para escoger configuraciones.

### Precisión

El error diario es `predicción - resultado`, en EUR/MWh. Solo se puntúan
predicciones con etiqueta disponible. No se redondean precios ni errores.

| Campo en `errors_eur_mwh` | Definición |
| --- | --- |
| `scored_days` | Número de errores diarios incluidos |
| `mae` | Media de errores absolutos |
| `rmse` | Raíz de la media de errores al cuadrado |
| `bias` | Media de errores con signo (positivo: sobreestimación) |
| `median_absolute_error` | Mediana de errores absolutos |
| `p90_absolute_error`, `p95_absolute_error` | Cuantiles de error absoluto (interpolación lineal en el índice (n−1)p) |
| `max_absolute_error` | Mayor error absoluto |

Se generan resultados globales (`overall`) y por fold (`folds`). Cada
jornada tiene el mismo peso. El resultado global se calcula sobre todos
los errores diarios, no promediando las métricas de folds de tamaños
nominales o efectivos diferentes. MAE y RMSE conservan la unidad original;
MAE será una referencia inicial, sin afirmar equivalencia con las reglas
de GiscePool hasta verificarlas. Se evita MAPE por la existencia de precios
cero y negativos. Si no existen jornadas puntuables, las métricas de error
son `null`, no cero. No se estiman intervalos de confianza en esta etapa.

### Cobertura operativa y de evaluación

| Campo | Definición |
| --- | --- |
| `nominal_days` | Jornadas previstas por el plan |
| `predicted_days` | Jornadas con predicción |
| `scored_days` | Jornadas con predicción y resultado |
| `unscorable_days` | Predicciones sin resultado disponible |
| `excluded_days` | Jornadas sin predicción, desglosadas por motivo en `excluded_by_reason` |
| `prediction_coverage` | Predichas / nominales |
| `scoring_coverage` | Puntuadas / nominales |
| `scored_prediction_share` | Puntuadas / predichas |

Las coberturas son fracciones entre cero y uno; un denominador cero da
`null`. Se comprueba que cada fecha de evaluación aparezca una sola vez,
sea predicha o excluida, y que los recuentos concuerden con el plan. Se
informan por separado las predicciones y etiquetas puntuadas con evidencia
reconstruida según los indicadores del motor. Estos indicadores no acreditan
la disponibilidad histórica de las reglas de calendario. Una predicción
sin etiqueta no se considera un acierto ni un error.

### Comparación emparejada

Se exige coincidencia de fase, política, snapshot, versiones de motor,
dataset y política temporal, plan de particiones y base de las etiquetas
de evaluación. Si ambos experimentos incorporan calendario, sus metadatos
deben coincidir. Las fechas predichas por ambos deben coincidir en corte,
resultado y evidencia de etiqueta, incluso cuando los precios son iguales
pero la revisión difiere. Se permiten distintos modelos, características,
semillas y parámetros; no se exige igualdad de huellas de entradas porque
es posible comparar distintas familias de variables.

El informe conserva las métricas globales propias de cada modelo y calcula
`common_errors_eur_mwh` sobre la intersección exacta de fechas puntuadas.
Devuelve las fechas comunes, cobertura común y recuentos de fechas puntuadas
solo por la referencia, solo por el candidato o por ninguno. Los deltas
`candidate_minus_reference` de MAE, RMSE y sesgo se calculan sobre fechas
comunes (un delta negativo de MAE/RMSE favorece al candidato). El índice
`mae_skill = 1 - MAE_candidato / MAE_referencia` es una fracción: positivo
es mejora, cero empate y negativo deterioro. Es `null` si no hay fechas
comunes o la referencia tiene MAE cero. Las victorias, derrotas y empates
comparan errores absolutos diarios sin tolerancia ni redondeo; no son las
victorias de GiscePool ni pruebas de significación estadística.

La cobertura común puede ser pequeña o sesgada hacia fechas fáciles. No
se considera automáticamente superior un modelo por obtener menor MAE en
pocas jornadas; revisar coberturas, fechas, exclusiones y errores extremos.
Para comparar más de dos candidatos en una única clasificación futura
convendrá fijar un conjunto común a todos, no ordenar comparaciones de
pares con intersecciones diferentes. El protocolo y los modelos se fijan
antes de consultar el bloque de prueba reservado.


## Rendimiento de las huellas de procedencia

La validación piloto de 195 jornadas con las 105 entradas identificó las
copias profundas de `dataclasses.asdict` como el principal coste de la
preparación de huellas. `input_row_fingerprint` serializa los registros
inmutables de evidencia y reutiliza sus bytes dentro de una misma fila.
Cada aparición de una observación sigue formando parte del JSON canónico,
con el mismo orden, valores, campos y metadatos que antes. La caché por
identidad se descarta al terminar la fila; no se reutilizan selecciones
entre cortes ni fases.

Las pruebas contrastan las huellas con la implementación previa y verifican
la identidad de artefactos completos para validación y prueba con idénticos
datos, configuración y procedencia. No cambia `engine_version` (2) ni el
formato de los experimentos. Un nuevo commit, snapshot o entorno sigue
pudiendo producir otro identificador de experimento aunque sus resultados
predictivos coincidan. No se eliminan campos de evidencia ni se cambian las
reglas de disponibilidad temporal.

## Validación integral de la fase 2

El piloto de 195 jornadas usa 90 días iniciales, 74 de validación y 31 de
prueba diagnóstica en julio de 2023; no utiliza el bloque reservado de 2026.
Los dos modelos constantes ejercitan el contrato, no constituyen una
comparación de estrategias predictivas. En validación ambos puntuaron 73
jornadas de 74; la reproducción tras reconstruir el dataset obtuvo el mismo
ID de experimento. La ejecución estricta ejercita el caso de ausencia de
muestras históricas elegibles, no el ajuste de un modelo estricto.

En la máquina de desarrollo, las tres ejecuciones de 105 entradas del
piloto pasaron de 34,396/40,901/35,550 s a 4,452/4,806/4,301 s
(validación/prueba/repetición), aproximadamente 8 veces más rápidas.
No se compararon copias idénticas de SQLite: la adquisición seguía en curso.
Las pruebas de equivalencia controladas son independientes de esas medidas.
El [protocolo de validación](validation.md) incluye comandos y criterios de
cierre; los modelos propios y la evaluación predictiva quedan para la fase 3.

### Resultados definitivos sobre el corpus completo

La validación integral del 23/12/2026 utiliza el plan expansivo de
26 folds, con 365 días iniciales y 714 jornadas nominales de validación.
Las dos sondas constantes utilizan las especificaciones `all_features`
y `lag1_only`, respectivamente.

| Indicador | `all_features` | `lag1_only` |
| --- | ---: | ---: |
| Entrenamiento efectivo del primer fold | 359/365 | 361/365 |
| Entrenamiento efectivo del último fold | 1.024/1.065 | 1.026/1.065 |
| Jornadas predichas | 677 | 677 |
| Jornadas evaluadas | 677 | 677 |
| Predicciones no evaluables | 0 | 0 |
| Exclusiones por entradas ausentes | 37 | 37 |
| Cobertura de evaluación | 94,82 % | 94,82 % |

Las cifras corresponden a la política reconstruida. Las 677 jornadas
evaluadas son comunes a ambos experimentos. Todas las predicciones y
etiquetas evaluadas utilizan evidencia reconstruida.

Bajo la política estricta se registran los mismos 26 folds por
experimento, sin predicciones ni evaluaciones. Las 714 jornadas se
excluyen por `insufficient_training_samples`; las métricas de error y
la mejora relativa de MAE son `null`.

Ambas ejecuciones completan satisfactoriamente la reconstrucción del
dataset, la repetición con identidad de experimento estable y las
consultas offline al registro y CLI.

Las sondas constantes no constituyen baselines predictivos. El bloque
reservado de 2026 permanece sin ejecutar. Véase [validación](validation.md)
para las métricas de diagnóstico, procedencia y rendimiento.
