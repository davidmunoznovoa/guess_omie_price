# guess_omie_price

[![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)](https://www.python.org/)
[![CI](https://github.com/davidmunoznovoa/guess_omie_price/actions/workflows/python3.13-app.yml/badge.svg?branch=master)](https://github.com/davidmunoznovoa/guess_omie_price/actions/workflows/python3.13-app.yml)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue)](LICENSE)
[![Version](https://img.shields.io/badge/version-2.0.0.dev1-orange)](CHANGELOG.md)

Motor experimental de predicción del precio del mercado diario ibérico de electricidad. El primer objetivo es estimar el precio medio diario español del día siguiente antes de las 12:40 (hora peninsular) y comparar su rendimiento con referencias estadísticas y las apuestas de GiscePool.

**Estado actual (2.0.0.dev1):** infraestructura de datos implementada. Permite adquirir, validar y almacenar históricos de OMIE, previsiones D+1 de ESIOS y precios de MIBGAS, así como generar variables de calendario. Todavía no genera predicciones ni ejecuta backtests.

## Instalación

Requiere Python 3.13 o posterior (CI en 3.13).

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Para desarrollar y ejecutar las pruebas, instalar `.[dev]` en su lugar.

## Guía rápida

```bash
guess-omie-price --version
guess-omie-price init
guess-omie-price fetch omie --from 2025-03-29 --to 2025-03-30
guess-omie-price price --date 2025-03-30 --zone ES
guess-omie-price status
```

Para ESIOS, configurar `ESIOS_TOKEN` en el entorno antes de ejecutar la descarga. No guardar el token en el código, el historial de shell ni el repositorio.

```bash
read -rs -p 'ESIOS token: ' ESIOS_TOKEN; echo
export ESIOS_TOKEN
guess-omie-price fetch esios --from 2025-03-29 --to 2025-03-30
```

```bash
# Descargar/importar Excel anuales de MIBGAS
guess-omie-price fetch mibgas --from 2025-12-29 --to 2025-12-31
# Alternativa: usar exclusivamente los Excel que ya existan en caché
guess-omie-price fetch mibgas --from 2025-12-29 --to 2025-12-31 --local-only
# Calendario nacional, sin descargar datos ni utilizar SQLite
guess-omie-price calendar --date 2025-12-26 --country ES
```

Los rangos `--from` y `--to` son fechas de entrega inclusivas. `price` consulta una media aritmética de precios observados, no una predicción. `status` muestra rangos y recuentos de versiones, no certifica que las series estén libres de huecos.

La base de datos se guarda en `data/guess_omie_price.sqlite3`; se puede cambiar mediante `GUESS_OMIE_DB` o `--db` antes del subcomando. MIBGAS usa `data/mibgas/` por defecto (`--cache-dir` en `fetch`). `--refresh` permite recapturar datos; su comportamiento depende de la fuente. Consultar `guess-omie-price --help` y `guess-omie-price fetch --help`.

## Fuentes de datos

| Fuente | Datos | Resolución |
| --- | --- | --- |
| [OMIE](https://www.omie.es/) | Precios marginales ES/PT | Horaria y cuarto-horaria |
| [ESIOS (Red Eléctrica de España)](https://www.esios.ree.es/) | Demanda, eólica y fotovoltaica D+1 peninsulares | Horaria |
| [MIBGAS](https://www.mibgas.es/) | Índices PVB, precios de sesión y desbalances ES | Día de gas |
| Calendario | Laboralidad, festivos nacionales ES/PT y duración del día eléctrico | Diaria |

**Limitación importante:** almacenar un histórico no demuestra que esa versión estuviera disponible en su fecha original. La política temporal actual no atribuye fechas de publicación retrospectivas sin evidencia. Véase [disponibilidad temporal](docs/temporal-availability.md).

## Desarrollo y documentación

```bash
python -m pip install -e '.[dev]'
mamba spec/unit
```

- [Arquitectura y persistencia](docs/architecture.md)
- [Catálogo de datos](docs/data-sources.md)
- [Disponibilidad temporal y metodología](docs/temporal-availability.md)
- [Desarrollo y pruebas](docs/development.md)
- [Hoja de ruta y deuda técnica](docs/roadmap.md)
- [Historial de cambios](CHANGELOG.md)
- [Documentación original v1](docs/legacy-v1.md)

## Licencia

Código bajo [GPL-3.0-only](LICENSE). Los datos de proveedores externos están sujetos a sus propias condiciones de uso y atribución.
