# Changelog

Los cambios relevantes se documentan siguiendo las categorías de [Keep a Changelog](https://keepachangelog.com/). La versión del paquete sigue el formato de versiones de desarrollo de Python (PEP 440).

## [2.0.0.dev2]

Segunda fase de la reescritura v2: infraestructura de dataset histórico, disponibilidad temporal, ingeniería de variables, backtesting cronológico, registro de experimentos y métricas. Validación integral superada sobre un corpus de 1.448 días, con 1.379 jornadas completas bajo la política reconstruida y 105 variables candidatas. Se conserva la prueba de 2026 como conjunto reservado para las futuras fases de modelización. Todavía no se atribuye capacidad predictiva a los modelos de diagnóstico.

### Added

- Políticas temporales `strict` y `reconstructed` (versión 2), corte configurable D−1 y congelación de capturas mediante snapshot.
- `SQLiteStore.versions` y selección de versiones elegibles por intervalo, con evidencia y prioridad de disponibilidad estricta.
- Comando `coverage` para auditar 21 series, huecos, intervalos inesperados y coherencia de las previsiones renovables.
- Descubrimiento de revisiones OMIE mediante catálogo, reconciliación de históricos y conservación del nombre, revisión y fecha «Modificado» de los ficheros.
- Comando `dataset`: filas diarias, 21 entradas base, etiqueta retrospectiva separada, calidad y evidencia opcional.
- Ingeniería opcional de 84 variables: 32 de mercado eléctrico, 20 de previsiones eléctricas, 13 de gas y 19 de calendario y estacionalidad; 105 entradas con todos los grupos activos.
- Metadatos de dependencias, unidades, calendario y reglas horarias para reproducibilidad del dataset (formato 5).
- Comando `splits` y API de planificación cronológica: ventanas expansivas o deslizantes, gap opcional, prueba final reservada y corte de ajuste por fold.
- Motor `run_backtest` y contrato `ForecastModel`: ajuste aislado por fold, entradas inmutables y declaradas, selección de etiquetas al corte de ajuste, prueba explícita y registro de exclusiones y predicciones.
- Registro local `run_experiment` y `ExperimentRegistry`, artefactos JSON por SHA-256, metadatos de configuración y entorno, huellas de entradas y etiquetas (motor versión 2) y comandos `experiments list/show`.
- Métricas (formato 1): MAE, RMSE, sesgo, distribución de errores absolutos, cobertura y exclusiones; comparación emparejada por fecha y evidencia, con mejora relativa de MAE. Comandos `experiments metrics/compare`, sin reentrenamiento ni SQLite.
- Documentación consolidada de cobertura, selección temporal, dataset, backtesting y validación; herramientas auxiliares de auditoría temporal y validación integral sin red.
- 178 ejemplos unitarios superados localmente en Python 3.13 con Mamba (137 adicionales respecto a dev1); piloto reconstruido y estricto, comprobaciones offline y repetición con identidad de experimento estable. Véase [validación](docs/validation.md) para las cifras y límites de las pruebas.
- Auditoría definitiva del corpus histórico del 04/01/2023 al 21/12/2026: 1.448 jornadas, cobertura completa de las series obligatorias, ningún intervalo inesperado y 34.752 comparaciones renovables sin discrepancias.
- Validación temporal del dataset v5: 1.434 filas candidatas, 1.379 completas bajo reconstrucción (96,16 %) y 55 exclusiones justificadas. La política estricta no acredita muestras históricas completas.
- Validación integral sobre 26 folds cronológicos: 677 de 714 jornadas evaluadas por ambas sondas de diagnóstico (94,82 %), sin predicciones no evaluables. Reconstrucción del dataset, repetición con identidad estable y comprobaciones offline satisfactorias.
- Conservación del periodo de prueba de 2026 (355 jornadas) sin ejecutar modelos ni calcular métricas predictivas sobre él.
- Conservación del corpus auditado y de los artefactos experimentales mediante un manifiesto local SHA-256, fuera del repositorio.

### Changed

- Migración aditiva de SQLite al esquema 3; las capturas antiguas mantienen los metadatos de revisión desconocidos.
- OMIE consulta una vez el catálogo por ejecución y descarga las revisiones pendientes, con escritura atómica por jornada. `as_of` prioriza la revisión numérica mayor entre las versiones disponibles.
- Las etiquetas OMIE se seleccionan por revisión conocida en el snapshot, de forma independiente de las entradas; el motor selecciona etiquetas de entrenamiento al corte de ajuste de cada fold y resultados de validación al corte de ajuste final. La prueba utiliza las etiquetas retrospectivas congeladas.
- Optimización de huellas de entrada: se reutiliza la serialización canónica de evidencias inmutables compartidas dentro de cada fila, sin alterar los SHA-256 ni el formato del motor.

### Fixed

- Adquisición de jornadas cuyo fichero `.1` ya no aparece en OMIE, como el 28/05/2023; logs HTTP con código de estado cuando está disponible.
- Selección histórica de versiones sin sustituir una revisión identificada tardía por una captura no identificada reconstruida. No se confunde la fecha «Modificado» con publicación acreditada.

## [2.0.0.dev1]

Primera fase de la reescritura v2. Infraestructura de datos; aún no hay motores de predicción ni backtesting.

### Added

- CLI `guess-omie-price` con `init`, `status`, `fetch`, `price` y `calendar`.
- Contrato `DataSource`, modelo `Observation` y cliente HTTP común con tiempos de espera y reintentos acotados.
- Persistencia SQLite, migración automática al esquema 2, transacciones, versiones de observaciones y consultas `as_of`.
- Adaptador OMIE `MARGINALPDBC` para ES/PT, con cálculo de la media diaria de jornadas completas.
- Adaptador ESIOS con cuatro previsiones D+1 (1775, 1777, 1779, 10358), autenticación por entorno y conservación de `values_updated_at`.
- Adaptador MIBGAS para índices PVB, desbalances españoles y precios de subasta, referencia y último de productos D+1/D+2/D+3; caché anual con metadatos de captura SHA-256.
- Variables de calendario nacional ES/PT mediante `holidays`.
- Pruebas unitarias sin red, fixtures OMIE/ESIOS y libros MIBGAS sintéticos en memoria.
- Documentación de arquitectura, catálogo de datos, disponibilidad temporal y hoja de ruta.

### Changed

- Python mínimo 3.13, empaquetado mediante `pyproject.toml` y CI en Python 3.13.
- Uso de `zoneinfo` y representación de intervalos de entrega en UTC.
- Adquisición de OMIE en resolución nativa horaria o cuarto-horaria según fecha y día de mercado.
- Lectura de MIBGAS por nombre de hoja y cabecera en lugar de índices de posición.
- Documentación v1 trasladada a `docs/legacy-v1.md` y pruebas de red antiguas aisladas de la CI unitaria.

### Fixed

- En los adaptadores v2, tratamiento de jornadas de duración variable, valores ausentes, errores HTTP y validación de integridad antes de persistir.
- Distinción entre captura, publicación y actualización del proveedor; no se atribuye disponibilidad histórica a partir de la fecha de entrega.

### Removed

- `setup.py`, `requirements.txt`, `requirements-dev.txt`, dependencia de `pytz` y workflows de Python 3.7–3.10.

### Deprecated

- Getters originales v1 y sus utilidades: conservados provisionalmente, sin garantía de compatibilidad ni de funcionamiento con los formatos actuales.

## [1.1.1] — v1

Versión anterior a la reescritura: descarga de precios horarios OMIE, ajuste del mecanismo ibérico y precios marginales de compra de gas de MIBGAS. Véase [documentación histórica](docs/legacy-v1.md). No se reconstruye aquí un historial detallado de las versiones anteriores.
