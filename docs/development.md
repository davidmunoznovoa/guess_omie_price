# Desarrollo y pruebas

## Entorno local

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
mamba spec/unit
```

El proyecto declara Python >=3.13 y la CI prueba 3.13. Se utiliza Mamba 0.11.3. La CI (`.github/workflows/python3.13-app.yml`) se ejecuta en pushes a `master` y pull requests hacia `master`; instala dependencias, ejecuta la suite unitaria y comprueba `--version`, `init` y `status` con una base temporal.

La fase 1 se cerró con 41 ejemplos sin errores; la fase 2 cuenta con 178 ejemplos superados localmente en Python 3.13 y Mamba, incluidos cinco ejemplos nuevos de equivalencia de huellas y artefactos tras la optimización. Son 137 ejemplos adicionales respecto a la primera fase. El piloto integral sobre datos reales también se ha superado; esto no acredita cobertura de todo el histórico ni capacidad predictiva. La advertencia HTTP de timeout puede aparecer en la prueba que simula ese fallo. No supone por sí misma un fallo de la suite. No se afirma que la cobertura sea completa.

## Pruebas y fixtures

| Suite | Cobertura principal |
| --- | --- |
| `foundation_spec.py` | Modelo, SQLite, versiones, errores HTTP |
| `omie_spec.py` | Precios, intervalos y cambios de hora, persistencia |
| `esios_spec.py` | Indicadores, geografía, timestamps, migración y descarga |
| `mibgas_spec.py` | Excel, caché, celdas vacías, sesiones entre años |
| `calendar_spec.py` | Festivos, puentes, año bisiesto y duración eléctrica |
| `availability_spec.py` | Políticas estricta/reconstruida y corte temporal |
| `coverage_spec.py` | Cobertura, series obligatorias/opcionales y consistencia renovable |
| `selection_spec.py` | Selección de versiones, evidencia y snapshot |
| `daily_dataset_spec.py` | Alineación, calidad, entradas y etiqueta separada |
| `omie_revision_spec.py` | Revisiones, reconciliación y migración |
| `market_features_spec.py` | Retardos y ventanas, granularidad y revisiones tardías |
| `energy_features_spec.py` | Demanda residual, perfiles y cotizaciones gasistas |
| `seasonality_spec.py` | Calendario, ciclos y metadatos |
| `splits_spec.py` | Ventanas temporales, gap, holdout, cambios de hora y CLI sin SQLite |
| `backtesting_engine_spec.py` | Contrato de modelos, etiquetas elegibles, revisiones, aislamiento, ausencias, prueba reservada y errores |
| `experiment_registry_spec.py` | Identidad, deduplicación, integridad, huellas, separación de fases, fallos y CLI sin SQLite |
| `backtesting_metrics_spec.py` | Errores, cobertura, folds desiguales, revisiones y comparación común; consulta CLI sin SQLite ni ajuste |
| `input_fingerprint_spec.py` | Equivalencia de JSON canónico y huellas de entrada con evidencias compartidas, ausencias y revisiones |

Las fixtures OMIE y ESIOS reproducen las respuestas reales de las fuentes, incluyendo cambios de hora. Los tests MIBGAS construyen libros representativos en memoria. Las pruebas unitarias no requieren tokens ni red. Los tests originales en `spec/integration/` son pruebas de red heredadas, no una suite de integración v2; no se ejecutan en CI y pueden fallar por cambios de formatos. La documentación original se mantiene en `legacy-v1.md`.

Al añadir una fuente: implementar `DataSource`, reutilizar `HttpClient`, validar identificador, zona, unidad, periodos y valores antes de guardar; conservar metadatos de disponibilidad, definir política de errores y recapturas, y añadir pruebas de casos normales, ausencias, errores e idempotencia. Actualizar el catálogo y el changelog. No inventar publicaciones históricas.

## Convenciones y seguridad

- Ramas `feature/*`, commits descriptivos en inglés y documentación en castellano.
- Versionar fixtures pequeñas solo tras verificar condiciones de redistribución, atribución y ausencia de credenciales. Los datos públicos no son necesariamente datos con licencia de redistribución libre.
- No versionar `data/`, `.venv/`, `.env` ni bases locales o Excel completos. Si se usan rutas personalizadas, comprobar que tampoco se añadan al repositorio.
- Usar `ESIOS_TOKEN` como variable de entorno; no imprimirlo ni introducirlo en URLs. Evitar compartir trazas de depuración sin revisarlas.
- Registrar versiones de Python y dependencias en experimentos; los rangos de `pyproject.toml` no son un lockfile reproducible. Utilizar el registro local y declarar commit, estado del árbol, parámetros y semilla. Conservar código y una copia coherente de SQLite; no versionar artefactos con datos externos o secretos.

## Validación del corpus experimental

El [protocolo de validación](validation.md) contiene los comandos reproducibles
para adquirir, congelar y auditar el corpus 2023–2026, medir la disponibilidad
temporal, ejecutar los diagnósticos integrales y conservar los resultados.
Las herramientas auxiliares de `tools/audit/` no necesitan tokens ni red,
pero sí un entorno instalado y una base de datos de esquema 3; la validación
integral utiliza Git y mide RSS en Linux/macOS. No forman parte de la CI unitaria.

Antes de la primera ejecución que migre SQLite a esquema 3, detener las
descargas y realizar una copia de seguridad. Repetir `fetch omie` sobre los
rangos antiguos para identificar las revisiones anunciadas; las capturas ya
reconciliadas se omiten salvo `--refresh`.

## Antes de fusionar

Comprobar el diff, ejecutar las pruebas desde una instalación limpia, comprobar GitHub Actions y validar al menos una adquisición real por fuente. Para cerrar la fase 2, completar los criterios de [validación](validation.md), actualizar versión y changelog, fusionar y etiquetar `v2.0.0.dev2` sin crear una release pública. Las pruebas de red no forman parte del requisito de CI unitaria. No actualizar el recuento de pruebas o marcar auditorías completas sin resultados observados.
