# Changelog

Los cambios relevantes se documentan siguiendo las categorías de [Keep a Changelog](https://keepachangelog.com/). La versión del paquete sigue el formato de versiones de desarrollo de Python (PEP 440).

## [Unreleased] — 2.0.0.dev1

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
