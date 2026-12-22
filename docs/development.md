# Desarrollo y pruebas

## Entorno local

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
mamba spec/unit
```

El proyecto declara Python >=3.13 y la CI prueba 3.13. Se utiliza Mamba 0.11.3. La CI (`.github/workflows/python3.13-app.yml`) se ejecuta en pushes a `master` y pull requests hacia `master`; instala dependencias, ejecuta la suite unitaria y comprueba `--version`, `init` y `status` con una base temporal.

La validación local de las cuatro etapas iniciales obtuvo 41 ejemplos sin errores. La advertencia HTTP de timeout puede aparecer en la prueba que simula ese fallo. No supone por sí misma un fallo de la suite. No se afirma que la cobertura sea completa.

## Pruebas y fixtures

| Suite | Cobertura principal |
| --- | --- |
| `foundation_spec.py` | Modelo, SQLite, versiones, errores HTTP |
| `omie_spec.py` | Precios, intervalos y cambios de hora, persistencia |
| `esios_spec.py` | Indicadores, geografía, timestamps, migración y descarga |
| `mibgas_spec.py` | Excel, caché, celdas vacías, sesiones entre años |
| `calendar_spec.py` | Festivos, puentes, año bisiesto y duración eléctrica |

Las fixtures OMIE y ESIOS reproducen las respuestas reales de las fuentes, incluyendo cambios de hora. Los tests MIBGAS construyen libros representativos en memoria. Las pruebas unitarias no requieren tokens ni red. Los tests originales en `spec/integration/` son pruebas de red heredadas, no una suite de integración v2; no se ejecutan en CI y pueden fallar por cambios de formatos. La documentación original se mantiene en `legacy-v1.md`.

Al añadir una fuente: implementar `DataSource`, reutilizar `HttpClient`, validar identificador, zona, unidad, periodos y valores antes de guardar; conservar metadatos de disponibilidad, definir política de errores y recapturas, y añadir pruebas de casos normales, ausencias, errores e idempotencia. Actualizar el catálogo y el changelog. No inventar publicaciones históricas.

## Convenciones y seguridad

- Ramas `feature/*`, commits descriptivos en inglés y documentación en castellano.
- Versionar fixtures pequeñas solo tras verificar condiciones de redistribución, atribución y ausencia de credenciales. Los datos públicos no son necesariamente datos con licencia de redistribución libre.
- No versionar `data/`, `.venv/`, `.env` ni bases locales o Excel completos. Si se usan rutas personalizadas, comprobar que tampoco se añadan al repositorio.
- Usar `ESIOS_TOKEN` como variable de entorno; no imprimirlo ni introducirlo en URLs. Evitar compartir trazas de depuración sin revisarlas.
- Registrar versiones de Python y dependencias en experimentos; los rangos de `pyproject.toml` no son un lockfile reproducible.

## Antes de fusionar

Comprobar el diff, ejecutar las pruebas desde una instalación limpia, comprobar GitHub Actions y validar al menos una adquisición real por fuente. Revisar cambios de esquema, datos versionados y documentación. Las fuentes y pruebas de red pueden requerir credenciales y disponibilidad del proveedor; no forman parte del requisito de CI unitaria.
