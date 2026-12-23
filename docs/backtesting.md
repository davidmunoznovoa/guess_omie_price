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
No se acortan ni desplazan las ventanas al detectar huecos. El motor deberá
informar los recuentos efectivos y los motivos de exclusión.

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
en tiempo real. Antes de ajustar cada modelo, la etapa 2.6.2 deberá:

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
rango operativo. No se generan modelos, predicciones ni métricas todavía.
