# Hoja de ruta

Plan incremental del motor experimental `guess_omie_price`. Las numeraciones son fases previstas de pull requests, no identificadores GitHub garantizados.

| Fase | Objetivo | Estado |
| --- | --- | --- |
| 1 | Modernización, SQLite, OMIE, ESIOS, MIBGAS y calendario | Implementada; revisión y fusión pendientes |
| 2 | Dataset histórico, disponibilidad temporal y framework de backtesting | Pendiente |
| 3 | Baselines y modelo de días similares | Pendiente |
| 4 | Regresión y aprendizaje automático | Pendiente |
| 5 | Ensemble, comparación y selección de modelos | Pendiente |
| 6 | Predicción diaria automatizada y GiscePool | Pendiente |
| 7 | Modelos físico-económicos y predicción de curvas cuarto-horarias | Exploratoria |

## Próxima fase

Construir un dataset diario reproducible, empezando por un intervalo histórico validado. Definir etiquetas, fecha de corte y políticas estricta y reconstruida de disponibilidad. Examinar cobertura, revisiones, granularidad y unidades de las fuentes. Crear variables de calendario, demanda residual y otras características de generación y coste del gas. Implementar evaluación cronológica y métricas antes de entrenar modelos.

## Objetivos experimentales

1. Superar de forma consistente el baseline del precio del día anterior en una evaluación temporal fuera de muestra.
2. Superar el rendimiento medio de los participantes humanos de GiscePool, si hay datos comparables.
3. Competir por victorias de GiscePool con regularidad, conservando predicciones realizadas antes del corte.

Estos son objetivos, no resultados conseguidos. No se presupone que un modelo más complejo sea mejor. La fase inicial de modelos comparará persistencia, referencia semanal y días similares; más adelante se experimentará con regresión regularizada, boosting y combinaciones.

## Deuda técnica e investigación

| Prioridad | Pendiente |
| --- | --- |
| Alta | Acreditar disponibilidad histórica y revisiones OMIE `.1` y posteriores |
| Alta | Interpretar `values_updated_at` de ESIOS y acreditar versiones previas al corte |
| Alta | Acreditar publicación de apertura/cierre e índices MIBGAS; evitar mezclar sesión y entrega |
| Alta | Medir cobertura y huecos, y definir reglas de calidad del dataset |
| Alta | Comprobar condiciones de redistribución y atribución de fixtures externas |
| Media | Validar formato MIBGAS 2022 para negociaciones de entregas de enero de 2023 |
| Media | Investigar identidad explícita de sesión, productos de fin de semana y conservación de capturas crudas |
| Media | Fijar dependencias y datos para experimentos reproducibles |
| Media | Revisar ritmo de descarga, `Retry-After` y adquisición de históricos masivos |
| Baja | Festivos autonómicos ponderados, otras variables meteorológicas y fundamentales |
| Baja | Retirar getters heredados y dependencias que queden sin uso |

La investigación metodológica de la fase 2 es un requisito para evaluar modelos con rigor, no una tarea opcional que deba posponerse hasta después de entrenarlos.
