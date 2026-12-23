# Hoja de ruta

Plan incremental del motor experimental `guess_omie_price`. Las numeraciones son fases previstas de pull requests, no identificadores GitHub garantizados.

| Fase | Objetivo | Estado |
| --- | --- | --- |
| 1 | Modernización, SQLite, OMIE, ESIOS, MIBGAS y calendario | Completada y fusionada (`v2.0.0.dev1`) |
| 2 | Dataset histórico, disponibilidad temporal y framework de backtesting | Implementación y piloto completados (PR #4); auditoría global y cierre pendientes |
| 3 | Baselines y modelo de días similares | Pendiente |
| 4 | Regresión y aprendizaje automático | Pendiente |
| 5 | Ensemble, comparación y selección de modelos | Pendiente |
| 6 | Predicción diaria automatizada y GiscePool | Pendiente |
| 7 | Modelos físico-económicos y predicción de curvas cuarto-horarias | Exploratoria |

## Fase 2: estado previo al cierre

| Etapa | Estado |
| --- | --- |
| 2.1 — Disponibilidad temporal | Implementada (política v2) |
| 2.2 — Adquisición histórica | Adquisición implementada; MIBGAS importado; completar OMIE/ESIOS y reconciliación |
| 2.3 — Cobertura, calidad y consistencia | Implementada y validada con muestras reales |
| 2.4 — Dataset diario | Implementado (formato v5) |
| 2.5 — Ingeniería de variables | Completada: 105 entradas candidatas (21 base + 84 derivadas) |
| 2.6 — Backtesting cronológico | Completada y validada localmente: planificación (2.6.1), motor (2.6.2) y registro (2.6.3) |
| 2.7 — Métricas de evaluación | Implementada y validada localmente |
| 2.8.1 — Auditoría del corpus | Parcial satisfactoria; cobertura global pendiente |
| 2.8.2 — Disponibilidad temporal | Auditoría preliminar satisfactoria; repetir con corpus completo |
| 2.8.3 — Validación integral y rendimiento | Pilotos superados, 178 tests y optimización validada; repetir rango completo tras adquisición |
| 2.8.4 — Consolidación documental | Documentación y protocolo consolidados; incorporar resultados definitivos |
| 2.8.5 — Versionado y cierre | Pendiente: auditorías definitivas, versión, CI, merge y tag |

La etapa 2.6 dispone del plan de particiones expansivas/deslizantes con prueba reservada y un motor independiente de los modelos. El registro local conserva configuraciones, resultados y huellas de los datos utilizados. Véase [backtesting cronológico](backtesting.md). El motor selecciona las etiquetas de entrenamiento según el corte de entrenamiento, sin reutilizar revisiones futuras del resultado retrospectivo; la validación utiliza etiquetas elegibles antes del ajuste final. Las transformaciones aprendidas, imputaciones y selección de variables se ajustarán exclusivamente con datos de entrenamiento. Las métricas se calculan sin reentrenamiento y comparan modelos sobre fechas evaluables comunes con etiquetas idénticas. No se atribuye todavía utilidad predictiva a las 105 entradas.

Objetivo de versión de la fase: `2.0.0.dev2`, sin release pública. La fase 3 introducirá las primeras predicciones y comparaciones con baselines.

## Objetivos experimentales

1. Superar de forma consistente el baseline del precio del día anterior en una evaluación temporal fuera de muestra.
2. Superar el rendimiento medio de los participantes humanos de GiscePool, si hay datos comparables.
3. Competir por victorias de GiscePool con regularidad, conservando predicciones realizadas antes del corte.

Estos son objetivos, no resultados conseguidos. No se presupone que un modelo más complejo sea mejor. La fase inicial de modelos comparará persistencia, referencia semanal y días similares; más adelante se experimentará con regresión regularizada, boosting y combinaciones.

## Deuda técnica e investigación

| Prioridad | Pendiente |
| --- | --- |
| Alta | Acreditar la publicación exacta de revisiones OMIE y el significado/zona horaria de «Modificado» (descubrimiento y persistencia ya implementados) |
| Alta | Interpretar `values_updated_at` de ESIOS y acreditar versiones previas al corte |
| Alta | Acreditar publicación de apertura/cierre e índices MIBGAS; evitar mezclar sesión y entrega |
| Alta | Auditar el corpus completo y cuantificar elegibilidad histórica de ESIOS y OMIE; las reglas e informes de cobertura ya están implementados |
| Alta | Comprobar condiciones de redistribución y atribución de fixtures externas |
| Media | Validar formato MIBGAS 2022 para negociaciones de entregas de enero de 2023 |
| Media | Investigar identidad explícita de sesión, productos de fin de semana y conservación de capturas crudas |
| Media | Fijar dependencias y datos para experimentos reproducibles |
| Media | Revisar ritmo de descarga, `Retry-After` y adquisición de históricos masivos |
| Baja | Festivos autonómicos ponderados y meteorología histórica de previsión (no observaciones futuras), según la iniciativa abierta en el repositorio; variables fundamentales adicionales |
| Baja | Retirar getters heredados y dependencias que queden sin uso |

Para una aproximación físico-económica futura, investigar derechos de CO₂, eficiencias y costes de generación, hidráulica, disponibilidad nuclear e interconexiones. La demanda residual actual solo descuenta eólica y fotovoltaica.

La investigación metodológica de la fase 2 es un requisito para evaluar modelos con rigor. Las hipótesis que no se puedan acreditar deben seguir explícitas en los experimentos reconstruidos; no se confunden con evidencia estricta. El [protocolo de validación](validation.md) recoge los resultados observados y los criterios pendientes de cierre.
