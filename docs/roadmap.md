# Hoja de ruta

Plan incremental del motor experimental `guess_omie_price`. Las numeraciones son fases previstas de pull requests, no identificadores GitHub garantizados.

| Fase | Objetivo | Estado |
| --- | --- | --- |
| 1 | Modernización, SQLite, OMIE, ESIOS, MIBGAS y calendario | Completada y fusionada (`v2.0.0.dev1`) |
| 2 | Dataset histórico, disponibilidad temporal y framework de backtesting | Completada y fusionada (`v2.0.0.dev2`) |
| 3 | Baselines y modelo de días similares | En desarrollo (`2.0.0.dev3`) |
| 4 | Regresión y aprendizaje automático | Pendiente |
| 5 | Ensemble, comparación y selección de modelos | Pendiente |
| 6 | Predicción diaria automatizada y GiscePool | Pendiente |
| 7 | Modelos físico-económicos y predicción de curvas cuarto-horarias | Exploratoria |

## Fase 2: resultados del cierre técnico

| Etapa | Estado |
| --- | --- |
| 2.1 — Disponibilidad temporal | Completada (política v2) |
| 2.2 — Adquisición histórica | Completada: 1.448 jornadas, adquisición OMIE/ESIOS/MIBGAS y reconciliación OMIE |
| 2.3 — Cobertura, calidad y consistencia | Completada: cobertura obligatoria íntegra y ninguna discrepancia renovable |
| 2.4 — Dataset diario | Completada (formato v5) |
| 2.5 — Ingeniería de variables | Completada: 105 entradas candidatas (21 base + 84 derivadas) |
| 2.6 — Backtesting cronológico | Completada y validada sobre el corpus completo: planificación (2.6.1), motor (2.6.2) y registro (2.6.3) |
| 2.7 — Métricas de evaluación | Completada y validada mediante sondas de diagnóstico |
| 2.8.1 — Auditoría del corpus | Superada: 1.448 jornadas y cobertura obligatoria íntegra |
| 2.8.2 — Disponibilidad temporal | Superada: 55 exclusiones temporales justificadas |
| 2.8.3 — Validación integral y rendimiento | Superada sobre el rango completo bajo ambas políticas |
| 2.8.4 — Consolidación documental | Completada: protocolo, resultados definitivos y limitaciones documentados |
| 2.8.5 — Versionado y cierre | Completada: CI satisfactoria, merge y tag `v2.0.0.dev2` |

La etapa 2.6 dispone del plan de particiones expansivas/deslizantes con prueba reservada y un motor independiente de los modelos. El registro local conserva configuraciones, resultados y huellas de los datos utilizados. Véase [backtesting cronológico](backtesting.md). El motor selecciona las etiquetas de entrenamiento según el corte de entrenamiento, sin reutilizar revisiones futuras del resultado retrospectivo; la validación utiliza etiquetas elegibles antes del ajuste final. Las transformaciones aprendidas, imputaciones y selección de variables se ajustarán exclusivamente con datos de entrenamiento. Las métricas se calculan sin reentrenamiento y comparan modelos sobre fechas evaluables comunes con etiquetas idénticas. No se atribuye todavía utilidad predictiva a las 105 entradas.

Versión de cierre de la fase: `2.0.0.dev2`, sin release pública. La fase 3 introducirá las primeras predicciones y comparaciones con baselines.

## Fase 3: primeros modelos predictivos

| Etapa | Descripción | Estado |
| --- | --- | --- |
| 3.1.1 | Definición y documentación del protocolo experimental | Completada |
| 3.1.2 | Herramienta de ejecución de experimentos | Completada y validada bajo ambas políticas, con reproducibilidad verificada |
| 3.2 | Baseline de persistencia diaria (D-1) | Completada: MAE de 15,3679 EUR/MWh y cobertura del 94,82 % |
| 3.3 | Baseline de referencia semanal (D-7) | Pendiente |
| 3.4 | Baselines estadísticos | Pendiente |
| 3.5 | Modelo de días similares | Pendiente |
| 3.6 | Normalización, distancias y ponderación de vecinos | Pendiente |
| 3.7 | Evaluación comparativa y sensibilidad a hiperparámetros | Pendiente |
| 3.8 | Validación integral, documentación y versionado | Pendiente |

La fase utiliza el corpus congelado durante el cierre de la fase 2
y mantiene el protocolo de evaluación cronológica de referencia.

La selección de modelos se realizará exclusivamente mediante
el conjunto de validación, manteniendo intacta la prueba
reservada de 2026.

Véase [modelos predictivos](models.md) para consultar el protocolo
experimental y el catálogo de modelos.

Versión objetivo: `2.0.0.dev3`.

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
| Alta | Comprobar condiciones de redistribución y atribución de fixtures externas |
| Media | Validar formato MIBGAS 2022 para negociaciones de entregas de enero de 2023 |
| Media | Investigar identidad explícita de sesión, productos de fin de semana y conservación de capturas crudas |
| Media | Fijar dependencias y datos para experimentos reproducibles |
| Media | Revisar ritmo de descarga, `Retry-After` y adquisición de históricos masivos |
| Baja | Festivos autonómicos ponderados y meteorología histórica de previsión (no observaciones futuras), según la iniciativa abierta en el repositorio; variables fundamentales adicionales |
| Baja | Retirar getters heredados y dependencias que queden sin uso |
| Media | Evaluar DuckDB como motor de procesamiento analítico sobre el corpus SQLite congelado, verificando rendimiento y equivalencia temporal y semántica |

Para una aproximación físico-económica futura, investigar derechos de CO₂, eficiencias y costes de generación, hidráulica, disponibilidad nuclear e interconexiones. La demanda residual actual solo descuenta eólica y fotovoltaica.

La infraestructura metodológica de la fase 2 constituye la base para evaluar modelos con rigor. Las hipótesis que no se puedan acreditar deben seguir explícitas en los experimentos reconstruidos; no se confunden con evidencia estricta. El [protocolo de validación](validation.md) recoge los resultados definitivos, las evidencias conservadas y las limitaciones abiertas.
