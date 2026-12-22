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

```python
available_at = published_at or retrieved_at
```

`SQLiteStore.as_of` solo selecciona versiones con `available_at <= cutoff`, y devuelve la más reciente para cada intervalo y unidad. Ninguno de los tres adaptadores actuales asigna `published_at`. Un histórico descargado ahora no puede aparecer en una consulta estricta con corte anterior a su captura. No se debe falsear `retrieved_at` ni rellenar `published_at` mediante una hora teórica para forzar resultados históricos.

## Evidencia y límites por fuente

| Fuente | Evidencia actual | Pendiente |
| --- | --- | --- |
| OMIE | Ficheros `.1` con precios históricos y fecha de entrega | Publicación de la versión exacta, revisiones posteriores y política de precio objetivo |
| ESIOS | Previsiones D+1 horarias; `values_updated_at` histórico observado en D−1 alrededor de 10:50 | Acreditar si el metadato identifica la versión difundida públicamente antes del corte |
| MIBGAS | Día de entrega, sesión deducible para D+1/D+2/D+3, distinción apertura/referencia/último y captura local del Excel | Horarios efectivos de publicación por producto, revisión de versiones y disponibilidad histórica de cada campo |
| Calendario | Reglas de calendario nacional generadas localmente | Versiones de dependencias y reglas históricas de publicación de festivos si son relevantes |

### Ejemplo de predicción

Para una entrega el 23/12/2026 y una predicción el 22/12/2026 a las 12:35 locales:

- La previsión ESIOS D+1 es una candidata natural, siempre que su versión estuviera disponible antes del corte.
- El precio de subasta del producto gasista D+1 negociado esa mañana es candidato si se acredita su disponibilidad; no equivale al cierre de esa sesión.
- El precio medio y último de una sesión que termina después de las 12:35 no pueden emplearse como resultados definitivos de esa sesión en la predicción.
- El precio OMIE del propio día de entrega es la etiqueta que se intenta predecir, no una variable de entrada.
- Un precio de días anteriores solo puede utilizarse si su versión ya era conocida.

## Modalidades de evaluación propuestas (pendientes)

| Modalidad | Política |
| --- | --- |
| Strict backtesting | Versiones con publicación acreditada o captura registrada anterior o igual al corte |
| Reconstructed backtesting | Disponibilidad reconstruida con reglas explícitas por fuente, producto y versión; resultados identificados como reconstruidos |
| Live forecasting | Capturas y predicción registradas antes del corte, evaluación después del resultado |

En la reconstrucción debe conservarse el origen de la evidencia, la regla aplicada y su grado de certeza. No se sustituirá la política estricta silenciosamente. Los resultados de distintas modalidades deben presentarse por separado. La reconstrucción y el almacenamiento de esas reglas todavía no están implementados.

## Requisitos para la siguiente PR

Separar variables de entrada y etiquetas; alinear intervalos reales y unidades sin introducir información futura; identificar huecos y excluir o tratar de forma explícita los días incompletos. Definir cortes temporales de entrenamiento, validación y prueba; ajustar transformaciones únicamente con datos disponibles para el entrenamiento. Registrar configuración, versiones de datos y dependencias, métricas y decisiones de imputación. No utilizar validación aleatoria que mezcle información futura con el entrenamiento.

La evaluación principal propuesta es el error absoluto medio en EUR/MWh, acompañado por RMSE, sesgo y comparación con baselines. Evitar MAPE como métrica principal por precios cero o negativos. GiscePool servirá como comparación prospectiva con participantes humanos si se dispone de sus apuestas y reglas.
