# Modelos predictivos

La fase 3 introduce los primeros algoritmos predictivos de
guess_omie_price v2 y establece las referencias de rendimiento
que deberán superar los modelos de las siguientes fases.

Los modelos implementan el contrato ForecastModel y declaran
sus requisitos mediante ModelSpec. El motor de backtesting
permanece independiente de los algoritmos predictivos.

## Protocolo experimental de referencia

| Parámetro | Valor |
| --- | --- |
| Versión del protocolo | 1 |
| Variable objetivo | Precio medio diario OMIE ES (EUR/MWh) |
| Corpus histórico | 2023-01-04 a 2026-12-21 |
| Dataset experimental | 2023-01-18 a 2026-12-21 |
| Formato del dataset | 5 |
| Variables candidatas | 105 |
| Política principal | reconstructed |
| Política de control | strict |
| Corte de predicción | 12:35 de D-1, Europe/Madrid |
| Estrategia de entrenamiento | Expanding window |
| Entrenamiento inicial nominal | 365 jornadas |
| Ventana de validación | 28 jornadas |
| Separación entre ventanas | 0 jornadas |
| Folds de validación | 26 |
| Jornadas nominales de validación | 714 |
| Periodo de validación | 2024-01-18 a 2025-12-31 |
| Periodo reservado de prueba | 2026-01-01 a 2026-12-21 |
| Jornadas reservadas de prueba | 355 |
| Frecuencia de ajuste | Una vez por fold |
| Métrica principal | MAE |
| Modelo de referencia principal | persistence_d1 |

El corpus de referencia es la copia congelada durante el
cierre de la fase 2:

    data/audit/corpus-final.sqlite3

SHA-256:

    dd645a55d4546337c1d2d9cd9c9c8354dd5e476c17cb6b525b3c2666d5f67ee4

Se fija el snapshot utilizado en la auditoría integral reconstruida:

    2026-12-23T14:23:30.451000+00:00

El mismo snapshot se utilizará para todos los experimentos
del protocolo, incluyendo los controles estrictos.

Se conservarán las versiones y huellas de las reglas de
calendario documentadas durante la auditoría de la fase 2.

## Criterios metodológicos

- Cada modelo declara únicamente las variables que necesita.
- No se exige la disponibilidad de las 105 variables candidatas.
- No se permite obtener información de fuentes externas al modelo.
- Las transformaciones aprendidas se ajustan exclusivamente
  mediante las muestras admitidas durante el entrenamiento.
- Cada fold utiliza una instancia independiente del modelo.
- Las etiquetas de entrenamiento deben ser elegibles en el
  instante de ajuste correspondiente.
- No se imputan valores ausentes salvo que el modelo declare
  y documente explícitamente su estrategia.
- No se descartan ni corrigen automáticamente los precios
  negativos o iguales a cero.
- Las políticas estricta y reconstruida se evalúan por separado.
- La selección de modelos e hiperparámetros utiliza únicamente
  el periodo de validación.
- El conjunto reservado de prueba permanece sin evaluar.

## Evaluación y comparación

La métrica principal de selección es el MAE, expresado en EUR/MWh.

También se analizarán:

- RMSE.
- Sesgo medio.
- Mediana del error absoluto.
- Percentiles 90 y 95 del error absoluto.
- Error absoluto máximo.
- Cobertura de predicción y evaluación.
- Resultados individuales por fold.
- MAE skill score respecto al modelo de referencia.
- Victorias, derrotas y empates por jornada.

Las comparaciones de precisión entre modelos se realizarán
sobre jornadas evaluables comunes, sin ocultar las diferencias
de cobertura.

Una mejora del MAE no constituye por sí sola una mejora
operativa si se obtiene reduciendo significativamente la
cobertura o concentrándose en jornadas más fáciles.

Los resultados de validación son resultados fuera de muestra
de cada fold, pero no constituyen una evaluación independiente
de la selección global de modelos e hiperparámetros.

## Catálogo de modelos

### Persistencia diaria (D-1)

| Parámetro | Valor |
| --- | --- |
| Identificador | persistence_d1 |
| Versión | 1 |
| Clase | PersistenceModel |
| Variables requeridas | omie_es_lag1 |
| Valores ausentes admitidos | Ninguno |
| Muestras mínimas de entrenamiento | 1 |
| Hiperparámetros | Ninguno |
| Aleatoriedad | Ninguna |

La predicción corresponde al precio medio de OMIE ES de
la jornada anterior, utilizando exclusivamente la revisión
elegible en el corte temporal de la predicción.

    P_pred(D) = P(D-1)

El modelo no aprende parámetros durante fit().

Se conserva el requisito de una muestra de entrenamiento
elegible para respetar el contrato común del motor.

La ausencia del precio anterior impide realizar una predicción.
No se aplica ninguna estrategia alternativa ni imputación.

Este modelo constituye la referencia principal de rendimiento.

## Ejecución de experimentos

Los experimentos del protocolo se ejecutan mediante:

    python tools/experiments/run.py

La herramienta verifica el corpus congelado, utiliza el
snapshot fijo y registra la revisión del código y los
metadatos de procedencia.

Por defecto utiliza la política reconstruida y el modelo
de persistencia diaria.

Los artefactos se almacenan en:

    data/experiments/phase3/

La herramienta ejecuta exclusivamente la fase de validación.
No ofrece ninguna opción para evaluar el conjunto reservado.

Los experimentos de referencia se ejecutan desde una revisión
Git limpia y comprometida.

Los resultados se consultan mediante los comandos del registro
de experimentos documentados en backtesting.md.

## Limitaciones

La disponibilidad reconstruida no acredita la publicación
histórica de las versiones utilizadas.

La política estricta puede impedir la ejecución de los
modelos cuando no existan muestras de entrenamiento elegibles.

Las reglas de calendario instaladas no constituyen evidencia
de disponibilidad histórica de dichas reglas.

La reproducibilidad requiere conservar el corpus, el snapshot,
el código y el entorno de ejecución.

Los experimentos de esta fase no deben interpretarse como
resultados de la prueba reservada de 2026.