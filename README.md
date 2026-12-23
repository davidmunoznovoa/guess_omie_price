# guess_omie_price

[![Python 3.13](https://img.shields.io/badge/Python-3.13-blue)](https://www.python.org/)
[![CI](https://github.com/davidmunoznovoa/guess_omie_price/actions/workflows/python3.13-app.yml/badge.svg?branch=master)](https://github.com/davidmunoznovoa/guess_omie_price/actions/workflows/python3.13-app.yml)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue)](LICENSE)
[![Version](https://img.shields.io/badge/version-2.0.0.dev2-orange)](CHANGELOG.md)

Motor experimental de predicción del precio del mercado diario ibérico de electricidad. El primer objetivo es estimar el precio medio diario español del día siguiente antes de las 12:40 (hora peninsular) y comparar su rendimiento con referencias estadísticas y las apuestas de GiscePool.

**Estado de desarrollo (fase 2, `2.0.0.dev2`):** infraestructura de datos, dataset diario de hasta 105 variables, disponibilidad temporal, backtesting cronológico, registro reproducible de experimentos y métricas implementados y validados. La auditoría integral sobre un corpus histórico de 1.448 jornadas ha confirmado una cobertura completa de las series obligatorias y 1.379 jornadas completas bajo la política reconstruida (96,16 % de las filas candidatas). La validación cronológica ha evaluado satisfactoriamente 677 de 714 jornadas mediante sondas de diagnóstico, manteniendo intacto el conjunto de prueba reservado de 2026. Todavía no se incluyen modelos predictivos propios; el motor recibe modelos mediante la API Python. La fase 3 introducirá los primeros baselines y modelos de días similares.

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

## Cobertura y dataset diario

```bash
# Auditar la adquisición: 6 series obligatorias y 15 opcionales
guess-omie-price coverage --from 2025-03-24 --to 2025-04-06

# Dataset básico, con disponibilidad estricta por defecto
guess-omie-price dataset --from 2025-03-24 --to 2025-04-06 --summary-only

# Dataset ampliado para investigación retrospectiva
guess-omie-price dataset --from 2025-03-24 --to 2025-04-06 \
    --policy reconstructed --market-features --energy-features \
    --calendar-features --summary-only
```

El dataset contiene una fila por fecha de entrega D, con entradas seleccionadas al corte D−1 a las 12:35 (Europe/Madrid) y la etiqueta OMIE ES separada. Los tres grupos de ingeniería de variables son independientes y opcionales: 32 de mercado eléctrico, 33 de fundamentos energéticos y 19 de calendario, sobre 21 entradas base. No se imputan los valores ausentes ni se entrenan modelos.

`--cutoff HH:MM` permite modificar el corte antes de las 12:40; `--snapshot-at` fija el límite de captura del experimento (ISO 8601 con zona horaria). Sin `--summary-only` se incluyen las filas; `--include-evidence` añade observaciones y decisiones de selección, por lo que conviene usarlo con rangos cortos. Para auditar o construir el corpus definitivo, detener las importaciones concurrentes.

OMIE consulta el catálogo una vez por ejecución de `fetch omie`, descarga las revisiones anunciadas aún no capturadas y conserva las anteriores. Repetir la descarga sobre históricos previos a la migración 2→3 reconcilia sus revisiones sin atribuir identidades retrospectivamente. Véanse [catálogo de fuentes](docs/data-sources.md), [cobertura](docs/coverage.md) y [dataset diario](docs/dataset.md).

## Planificación del backtesting

```bash
guess-omie-price splits --from 2023-01-18 --to 2026-12-21 \
    --test-from 2026-01-01 --strategy expanding \
    --train-days 365 --validation-days 28
```

`splits` genera un plan JSON de ventanas cronológicas de entrenamiento y validación y un bloque final de prueba reservado. No necesita SQLite; las fechas y recuentos son nominales y no certifican cobertura o disponibilidad. El motor `backtesting.engine.run_backtest` ejecuta la validación por defecto y exige solicitar explícitamente la prueba reservada. Las etiquetas de entrenamiento se seleccionan de nuevo al corte de ajuste de cada fold. Véase [backtesting cronológico](docs/backtesting.md).

## Registro de experimentos

La API `backtesting.registry.run_experiment` ejecuta y registra un backtest con su configuración, versión del código, entorno y huellas de las entradas y etiquetas seleccionadas. No se ejecuta la prueba reservada salvo petición explícita. Los artefactos JSON se conservan en `data/experiments/` y se identifican por SHA-256. Se pueden consultar sin abrir SQLite:

```bash
guess-omie-price experiments list --phase validation
guess-omie-price experiments show <experiment_id>
guess-omie-price experiments metrics <experiment_id>
guess-omie-price experiments compare <reference_id> <candidate_id>
```

La comparación empareja únicamente jornadas evaluables comunes con la misma evidencia de etiqueta y protocolo. Se informa también la cobertura de cada modelo; no se mezclan validación, prueba ni políticas temporales.

Las métricas incluyen MAE, RMSE, sesgo, mediana, percentiles 90/95 y máximo del error absoluto, además de cobertura y exclusiones. Véase [backtesting cronológico](docs/backtesting.md) para el contrato de modelos, registro, métricas y limitaciones de reproducibilidad.

## Fuentes de datos

| Fuente | Datos | Resolución |
| --- | --- | --- |
| [OMIE](https://www.omie.es/) | Precios marginales ES/PT | Horaria y cuarto-horaria |
| [ESIOS (Red Eléctrica de España)](https://www.esios.ree.es/) | Demanda, eólica y fotovoltaica D+1 peninsulares | Horaria |
| [MIBGAS](https://www.mibgas.es/) | Índices PVB, precios de sesión y desbalances ES | Día de gas |
| Calendario | Laboralidad, festivos nacionales ES/PT y duración del día eléctrico | Diaria |

**Limitación importante:** almacenar un histórico no demuestra que esa versión estuviera disponible en su fecha original. La política `strict` exige evidencia temporal; `reconstructed` admite hipótesis explícitas y versionadas, sin alterar los metadatos de publicación. Los resultados de ambas políticas deben distinguirse. Véase [disponibilidad temporal](docs/temporal-availability.md).

## Desarrollo y documentación

```bash
python -m pip install -e '.[dev]'
mamba spec/unit
```

- [Arquitectura y persistencia](docs/architecture.md)
- [Catálogo de datos](docs/data-sources.md)
- [Disponibilidad temporal y metodología](docs/temporal-availability.md)
- [Auditoría de cobertura y calidad](docs/coverage.md)
- [Dataset diario e ingeniería de variables](docs/dataset.md)
- [Backtesting cronológico](docs/backtesting.md)
- [Protocolo y resultados de validación](docs/validation.md)
- [Desarrollo y pruebas](docs/development.md)
- [Hoja de ruta y deuda técnica](docs/roadmap.md)
- [Historial de cambios](CHANGELOG.md)
- [Archivo histórico v1 (no aplicable a v2)](docs/legacy-v1.md)

## Licencia

Código bajo [GPL-3.0-only](LICENSE). Los datos de proveedores externos están sujetos a sus propias condiciones de uso y atribución.
