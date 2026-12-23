# Protocolo y resultados de validación de la fase 2

Este documento reúne la evidencia de desarrollo y cierre técnico de la
PR #4. Se conservan los resultados parciales como antecedentes, separados
de las auditorías definitivas. Ninguno de los diagnósticos constituye
una evaluación de capacidad predictiva. Los informes JSON y las bases
locales se conservan fuera del código versionado. La fecha de referencia
de las mediciones es el 23/12/2026.

## Corpus y plan experimental

| Parámetro | Valor |
| --- | --- |
| Adquisición (entregas inclusivas) | 2023-01-04 a 2026-12-21 (1.448 días) |
| Filas candidatas | 2023-01-18 a 2026-12-21 (1.434 días) |
| Corte | D−1, 12:35 Europe/Madrid |
| Plan inicial | Expansivo; 365 días iniciales, bloques de 28 días, gap 0 |
| Validación | 714 días nominales, 26 folds (último de 14 días) |
| Prueba reservada | 2026-01-01 a 2026-12-21 (355 días) |
| Ajuste final | 1.079 días nominales anteriores a la prueba |

La cobertura del corpus no equivale a elegibilidad de entradas ni etiquetas.
El conjunto reservado de 2026 no se utiliza para elegir modelos o parámetros.
El resumen de adquisición o calidad puede abarcar sus fechas; los diagnósticos
no ejecutan ni puntúan modelos en ese bloque. Véanse [cobertura](coverage.md),
[disponibilidad](temporal-availability.md) y [backtesting](backtesting.md).

## 2.8.1 — Adquisición y cobertura

Desde el entorno instalado, con el token ESIOS ya configurado, se puede
reanudar la adquisición por lotes (Bash y `date` de GNU, `jq`). MIBGAS se
importa separadamente; no hace falta recapturarlo si los libros vigentes
ya se han importado. No ejecutar dos adquisiciones simultáneas.

```bash
# Solo si todavía no se han importado los libros MIBGAS del rango:
guess-omie-price fetch mibgas --from 2023-01-04 --to 2026-12-21

(
    set -euo pipefail
    start=2023-01-04
    end=2026-12-21
    mkdir -p data/audit/monthly
    while [[ "$start" < "$end" || "$start" == "$end" ]]; do
        month=${start:0:7}
        next=$(date -d "${month}-01 +1 month" +%F)
        last=$(date -d "$next -1 day" +%F)
        if [[ "$last" > "$end" ]]; then last=$end; fi
        guess-omie-price fetch omie --from "$start" --to "$last"
        guess-omie-price fetch esios --from "$start" --to "$last"
        report="data/audit/monthly/${month}.json"
        guess-omie-price coverage --from "$start" --to "$last" > "$report"
        jq -e '.required_complete and .unexpected == 0' "$report" >/dev/null
        start=$next
    done
)
```

La descarga se reanuda sin `--refresh`, reconcilia revisiones OMIE y mantiene
las pausas de los adaptadores. Revisar además las discrepancias renovables;
son advertencias, no errores automáticos de adquisición. No rellenar huecos.

Para el cierre, detener la adquisición y conservar una copia coherente,
por ejemplo con el comando `.backup` de SQLite. Usar un nombre nuevo si
se desea conservar una captura previa. Los siguientes comandos usan la ruta
por defecto; adaptar las rutas si se configura `GUESS_OMIE_DB`.

```bash
mkdir -p data/audit
sqlite3 data/guess_omie_price.sqlite3 ".backup data/audit/corpus-final.sqlite3"
export GUESS_OMIE_DB=data/audit/corpus-final.sqlite3
sqlite3 "$GUESS_OMIE_DB" 'PRAGMA integrity_check; PRAGMA user_version;'
guess-omie-price status > data/audit/status-final.json
guess-omie-price coverage --from 2023-01-04 --to 2026-12-21 \
    > data/audit/coverage-final.json
jq 'del(.series, .renewable_check.mismatches)' data/audit/coverage-final.json
jq '.series | map(del(.incomplete_days))' data/audit/coverage-final.json
```

Esperar `ok`, esquema 3, 272.886 observaciones obligatorias válidas,
`required_missing=0`, `unexpected=0`, `required_complete=true`, 34.752
comparaciones renovables y `not_compared=0`. Investigar cualquier discrepancia
sobre 0,11 MWh sin modificar datos originales. Las 993 ausencias gasistas
registradas no son un bloqueo por sí solas.

La auditoría definitiva confirma todos estos criterios: 1.448 jornadas,
cero huecos obligatorios, 993 opcionales, cero intervalos inesperados,
`required_complete=true` y 34.752 comparaciones renovables sin
discrepancias ni intervalos pendientes de comparación.

La base congelada utiliza el esquema 3 y supera la comprobación de
integridad de las auditorías integrales. Véase [cobertura](coverage.md).

## 2.8.2 — Auditoría de disponibilidad temporal

Los scripts auxiliares de `tools/audit/` son las herramientas utilizadas en
las pruebas de desarrollo, conservadas para repetirlas. Ejecutar desde la
raíz del repositorio con instalación editable. No requieren red ni escriben
sobre la base origen: cada ejecución crea y elimina una copia temporal.
La base persistente congelada del apartado anterior permite repetir
comprobaciones sin interferencia de adquisiciones; cada ejecución asigna su
propio instante de snapshot, por lo que IDs entre ejecuciones distintas
pueden diferir.

```bash
python tools/audit/temporal.py > data/audit/temporal-final.json
jq '.summary' data/audit/temporal-final.json
jq '.source_metadata[] | {source, zone, indicator, counts, details}' \
    data/audit/temporal-final.json
jq '.series[] | {feature, stored_complete_days, policies}' \
    data/audit/temporal-final.json
jq '.training_label_checks' data/audit/temporal-final.json
```

El informe emplea el selector real, distingue observaciones ausentes de
versiones no elegibles y audita metadatos OMIE/ESIOS y etiquetas al primer
ajuste de validación y al ajuste final. No cambia ninguna regla.

### Resultados parciales observados

| Indicador | Resultado |
| --- | ---: |
| Jornadas con las seis entradas almacenadas | 158 |
| Elegibles estrictas | 0 |
| Elegibles reconstruidas | 155 (98,10 % de las almacenadas) |
| Bloqueadas por reconstrucción | 3 |
| ESIOS: actualizaciones a las 10:50–10:51 D−1 | 173/174 por indicador |
| ESIOS: actualizaciones posteriores al corte | 1/174 por indicador |
| OMIE: jornadas almacenadas por zona | 207 |
| OMIE: jornadas solo con capturas sin revisión identificada | 29 |
| OMIE: modificaciones del catálogo en o después de la entrega | 3 |

Las fechas bloqueadas son 24/02/2023 (ESIOS) y 02/04/2023 y 08/05/2023
(OMIE lag1). La modificación OMIE del 14/01/2023, fechada 16/01, afecta
una fila anterior al comienzo del rango candidato. La revisión `.2` del
28/05/2023, modificada el 27/05, resulta elegible como lag1 el 29/05 bajo
la regla reconstruida. No se acredita la publicación real de estas versiones.

Las etiquetas completas en los dos cortes examinados fueron 164/365 y
192/1.079; todas ellas elegibles por reconstrucción, ninguna por estricta.
Los recuentos de entrenamiento efectivo dependerán de las entradas que
requiera cada modelo.

Para MIBGAS, sobre las 1.434 filas candidatas, hay 20.541 valores almacenados
(969 ausencias). Las cuatro series sin regla reconstruida aportan 5.736
valores no elegibles; los otros 14.805 son elegibles bajo reconstrucción
(93,86 % de los 15.774 posibles en esas once series). Cinco variables son
completas: API/LPI lag1, subasta D+1, referencia y último D+1 lag1.
La cobertura reconstruida de las subastas D+2/D+3 es 78,94 % y 58,79 %.
No se acredita disponibilidad estricta de ninguna de las capturas gasistas.

### Resultados definitivos

La auditoría global confirma 1.448 jornadas almacenadas por cada
indicador ESIOS, con 34.752 intervalos por serie y metadatos de
actualización completos. No existe evidencia de publicación acreditada.

De las 1.448 jornadas, 1.444 presentan actualización no posterior al
corte y cuatro posterior. En 1.442 jornadas la actualización se
concentra a las 10:50 o 10:51 de D−1.

| Causa de exclusión | Jornadas |
| --- | ---: |
| OMIE ES/PT lag1 | 52 |
| ESIOS (cuatro indicadores coincidentes) | 4 |
| Coincidencia OMIE y ESIOS | 1 |
| Unión de fechas bloqueadas | 55 |

La distribución anual de las 55 exclusiones es 6, 9, 28 y 12 jornadas
para 2023, 2024, 2025 y 2026, respectivamente.

| Corte de ajuste | Etiquetas almacenadas | Elegibles reconstruidas | Elegibles estrictas |
| --- | ---: | ---: | ---: |
| Primer fold de validación | 365 | 365 | 0 |
| Ajuste final | 1.079 | 1.079 | 0 |

Las etiquetas elegibles reconstruidas utilizan las reglas explícitas
de disponibilidad. No se acredita publicación histórica ni se cambian
las políticas a partir de estos resultados.

## 2.8.3 — Validación integral y rendimiento

La herramienta ejecuta dos sondas constantes (0 y 1 EUR/MWh), con 105
entradas (99 opcionales) y solo `omie_es_lag1`, respectivamente. No son
baselines predictivos. Comprueba construcción, cobertura, validación,
registro, repetición, comparación y consultas offline tras eliminar su
copia temporal. `--rebuild` reconstruye el dataset dentro de la misma
copia y snapshot. `--pilot-test` permite probar el fold de julio de 2023,
pero rechaza la evaluación de la prueba reservada de 2026. La medición RSS
requiere Linux/macOS; es el máximo acumulado del proceso, no memoria por etapa.

```bash
python tools/audit/integral.py --pilot-test --rebuild \
    > data/audit/integral-pilot-reconstructed.json
python tools/audit/integral.py --policy strict \
    > data/audit/integral-pilot-strict.json
python tools/audit/integral.py --from 2023-01-18 --to 2026-12-21 \
    --test-from 2026-01-01 --train-days 365 --validation-days 28 --rebuild \
    > data/audit/integral-full-reconstructed.json
python tools/audit/integral.py --from 2023-01-18 --to 2026-12-21 \
    --test-from 2026-01-01 --train-days 365 --validation-days 28 --policy strict --rebuild \
    > data/audit/integral-full-strict.json
```

Los experimentos de diagnóstico se guardan en `data/audit/integral-experiments/`
(o `--registry`), no en el registro habitual. Los mensajes de progreso salen
por stderr; el JSON se escribe en stdout. No usar `--pilot-test` con el rango
completo. Para consultar resultados:

```bash
report=data/audit/integral-full-reconstructed.json
jq '{status, policy, dataset: .dataset.summary, replay, model_execution_exercised}' "$report"
jq '.dataset.features[] | select(.coverage_pct < 100) | {feature, present_days, missing_days, coverage_pct}' "$report"
jq '{timings, process_peak_rss_mib}' "$report"
jq '.experiments.validation | {all_features: .all_features.overall, lag1_only: .lag1_only.overall, paired_comparison}' "$report"
```

### Piloto sobre datos reales (18/01–31/07/2023)

195 jornadas, 90 de entrenamiento inicial, 74 de validación y 31 de prueba
piloto; 105 variables, 191 jornadas completas y 195 etiquetas retrospectivas.
101 variables tienen al menos un valor, 34 cobertura completa, 67 parcial y
4 cobertura nula (series MIBGAS sin reconstrucción). En validación los dos
modelos puntuaron 73/74 fechas; una exclusión por entradas ausentes y ninguna
predicción sin etiqueta. El candidato constante ganó las 73 comparaciones
comunes; esto comprueba la aritmética del comparador, no una ventaja predictiva.
La prueba piloto y la repetición tras reconstruir el dataset se ejecutaron
correctamente, con el mismo ID en la repetición. El piloto estricto finalizó
sin errores de ejecución y sin acreditar ajuste con muestras históricas.

### Profiling y optimización

El perfil del piloto registró 519.570.975 llamadas, 249,543 s acumulados en
`run_backtest`, 224,549 s en `dataclasses.asdict` y 175,637 s en `deepcopy`.
Los tiempos acumulados se solapan. Se optimizó la serialización canónica
reutilizando los bytes de evidencia inmutable dentro de cada fila, sin
cambiar las huellas ni el motor v2. Los 178 ejemplos unitarios superados
incluyen cinco nuevos de equivalencia de huellas y artefactos.

| Etapa | Antes (s) | Después (s) | Aceleración |
| --- | ---: | ---: | ---: |
| Validación, 105 entradas | 34,396 | 4,452 | 7,73× |
| Prueba piloto, 105 entradas | 40,901 | 4,806 | 8,51× |
| Repetición, 105 entradas | 35,550 | 4,301 | 8,27× |
| Validación, una entrada | 0,896 | 0,905 | 0,99× |
| Suma de tiempos de todas las etapas | 124,847 | 31,061 | 4,02× |

La reducción del tiempo total medido es 75,12 %. Las capturas SQLite no
eran idénticas entre las dos ejecuciones, pues continuaba la adquisición;
no se atribuyen al cambio de código las diferencias en las otras etapas.
El piloto optimizado confirmó `status=ok`, `same_experiment_id=true`,
`dataset_rebuilt=true` y ejecución de validación y prueba piloto. Las
pruebas de equivalencia con procedencia idéntica complementan estas medidas.
La ejecución anterior a la optimización sobre el rango completo (todavía
con adquisición parcial) consumió 335,343 s sumados y 250,46 MiB de pico;
no se considera benchmark del corpus completo optimizado.

Para repetir profiling si se detecta una regresión:

```bash
python -m cProfile -o data/audit/integral-pilot.prof \
    tools/audit/integral.py --registry data/audit/profile-experiments \
    > data/audit/integral-pilot-profile.json
python - <<'PY'
import pstats
pstats.Stats('data/audit/integral-pilot.prof').strip_dirs().sort_stats('cumulative').print_stats(30)
PY
```

### Validación integral definitiva (18/01/2023–21/12/2026)

Ambas ejecuciones utilizan el corpus congelado completo, sin
`--pilot-test` y con `--rebuild`.

| Indicador | Reconstruido | Estricto |
| --- | ---: | ---: |
| Filas candidatas | 1.434 | 1.434 |
| Variables candidatas | 105 | 105 |
| Etiquetas retrospectivas completas | 1.434 | 1.434 |
| Filas completas | 1.379 | 0 |
| Filas incompletas | 55 | 1.434 |
| Cobertura de filas completas | 96,16 % | 0 % |
| Folds de validación por experimento | 26 | 26 |
| Jornadas nominales de validación | 714 | 714 |
| Jornadas evaluadas por cada sonda | 677 | 0 |
| Jornadas excluidas por cada sonda | 37 | 714 |
| Predicciones no evaluables | 0 | 0 |
| Cobertura de evaluación | 94,82 % | 0 % |
| `status` | `ok` | `ok` |
| `dataset_rebuilt` | `true` | `true` |
| `same_experiment_id` | `true` | `true` |
| `offline_registry_and_cli` | `true` | `true` |
| Ejecución efectiva de modelos | Sí | No |

En reconstruido, las 37 exclusiones de validación corresponden a
`missing_features`. En estricto, las 714 exclusiones corresponden a
`insufficient_training_samples`.

La cobertura completa del dataset se distribuye en 359/365 jornadas
de entrenamiento inicial, 677/714 de validación y 343/355 del bloque
reservado. Este último recuento describe exclusivamente cobertura:
no se ejecuta ni evalúa ningún modelo sobre el bloque de 2026.

#### Entrenamiento efectivo

| Indicador | `all_features` | `lag1_only` |
| --- | ---: | ---: |
| Primer fold: muestras utilizadas | 359/365 | 361/365 |
| Último fold: muestras utilizadas | 1.024/1.065 | 1.026/1.065 |
| Primer fold: evaluaciones | 27/28 | 27/28 |
| Último fold: evaluaciones | 12/14 | 12/14 |

La diferencia de muestras de entrenamiento refleja los requisitos
particulares de cada especificación de entradas.

#### Métricas de diagnóstico

Las sondas constantes predicen 0 y 1 EUR/MWh, respectivamente.
Los errores siguientes comprueban la infraestructura de evaluación;
no constituyen resultados de modelos predictivos ni baselines.

| Métrica (EUR/MWh) | `all_features` | `lag1_only` |
| --- | ---: | ---: |
| MAE | 63,980507 | 62,989131 |
| RMSE | 74,043826 | 73,181467 |
| Bias | -63,980507 | -62,980507 |
| Mediana del error absoluto | 63,703750 | 62,703750 |
| Percentil 90 | 111,962500 | 110,962500 |
| Percentil 95 | 132,361000 | 131,361000 |
| Error absoluto máximo | 146,672917 | 145,672917 |

La comparación pareada utiliza 677 fechas comunes; ninguna fecha
es evaluada exclusivamente por una de las sondas. Hay 37 fechas
no evaluadas por ninguna. El candidato registra 676 victorias,
una derrota y cero empates, con un delta MAE de -0,991375 EUR/MWh
y `mae_skill` de 0,015494958.

Todas las predicciones y etiquetas puntuadas utilizan evidencia
reconstruida. La base temporal de las etiquetas de validación es
`final_fit_cutoff`.

En estricto no existen fechas evaluables comunes: MAE, RMSE, bias,
cuantiles, deltas, skill y proporción de victorias son `null`.
Los recuentos de victorias, derrotas y empates son cero.

#### Rendimiento del rango completo

| Etapa | Reconstruido (s) | Estricto (s) |
| --- | ---: | ---: |
| Backup SQLite e integridad | 0,557 | 0,588 |
| SHA-256 del backup | 0,099 | 0,110 |
| Construcción del dataset | 86,794 | 73,746 |
| Cobertura del dataset | 0,187 | 0,108 |
| Validación, 105 entradas | 62,259 | 2,170 |
| Validación, una entrada | 22,896 | 0,437 |
| Reconstrucción del dataset | 92,626 | 93,350 |
| Repetición, 105 entradas | 56,562 | 7,297 |
| Comprobaciones offline | 1,900 | 3,108 |
| **Suma de etapas** | **323,880** | **180,914** |

El máximo RSS acumulado del proceso es 514,07 MiB en reconstruido
y 187,76 MiB en estricto. La ejecución estricta no ajusta modelos,
por lo que los tiempos de ambas políticas no representan cargas
de trabajo equivalentes.

No se dispone de una medición anterior a la optimización sobre
este mismo corpus completo; no se calcula una aceleración global
a partir de las ejecuciones parciales.

### Procedencia y conservación de evidencias

| Metadato | Valor |
| --- | --- |
| Revisión Git auditada | `faac4a7f12996b4efd72ef7c05db69d51f88be37` |
| Árbol de trabajo auditado modificado | No |
| Versión de auditoría integral | 1 |
| SHA-256 del script integral | `5702c7129fb70a49be5a0fc947939f499ed88d8b663f06b445b0ee0b45d2f99d` |
| SHA-256 del corpus | `dd645a55d4546337c1d2d9cd9c9c8354dd5e476c17cb6b525b3c2666d5f67ee4` |
| Snapshot reconstruido (UTC) | `2026-12-23T14:23:30.451000+00:00` |
| Snapshot estricto (UTC) | `2026-12-23T14:28:59.573001+00:00` |
| `holidays` | 0.111 |
| `tzdata` | 2026.6 |
| SHA-256 de las reglas Europe/Madrid | `9a42d7d37ad6dedd2d9b328120f7bf9e852f6850c4af00baff964f659b161cea` |

La copia persistente `data/audit/corpus-final.sqlite3` tiene el mismo
SHA-256 que los backups temporales de ambas auditorías integrales.
Aunque estos backups temporales se eliminan al terminar, se conserva
localmente un fichero binariamente idéntico.

Se conservan fuera de Git la base congelada, `status-final.json`,
`coverage-final.json`, `temporal-final.json`, los dos informes
integrales definitivos y sus cuatro artefactos experimentales:

| Política | Experimento | ID |
| --- | --- | --- |
| Reconstruida | `all_features` | `0834181abbeb9997ff77967b7fac65e36104498c9548130d7fbbe94917d70dae` |
| Reconstruida | `lag1_only` | `a61073c55701cc09e669e8c7521107b10322341bae470b38cd2d53f10b82d70f` |
| Estricta | `all_features` | `76650b4576d228c559e26118a500508b93ab26fc9d459c9c65712045cf0338b9` |
| Estricta | `lag1_only` | `b1eb8d094e2e1cafee393decea1b1cb27ae88a7084ebbfaf4eabf4bd8eb4905b` |

El manifiesto local `SHA256SUMS` permite verificar la integridad de
los artefactos conservados:

```bash
(cd data/audit && sha256sum -c SHA256SUMS)
```

Se guardan también `python-version.txt`, `python-environment.txt`
y `code-revision.txt`. El inventario de paquetes no constituye
por sí solo un lockfile ni garantiza reproducibilidad en otros
sistemas.

La identidad estable se verifica dentro de cada ejecución, sobre
la misma copia, snapshot, configuración y entorno. Los snapshots
de ambas políticas son distintos. Una nueva ejecución con otro
snapshot, revisión de código o entorno puede producir otro ID.

## 2.8.4–2.8.5 — Criterios de cierre

- [x] Implementación y pruebas unitarias (178 ejemplos locales).
- [x] Auditoría temporal preliminar con causas de exclusión identificadas.
- [x] Piloto integral reconstruido y ejecución estricta sin errores.
- [x] Profiling, optimización de huellas y repetición del piloto.
- [x] Documentación y herramientas de diagnóstico consolidadas.
- [x] Completar adquisición, reconciliación y auditoría global de SQLite.
- [x] Repetir auditoría temporal y validación integral optimizada sobre la
  captura completa; registrar cobertura, rendimiento y exclusiones.
- [x] Comprobar `status`, repetición, cobertura y consultas offline.
- [x] Validar el control negativo bajo la política estricta.
- [x] Preservar el bloque de prueba de 2026 sin ejecutar modelos.
- [x] Conservar el corpus auditado y los artefactos con SHA-256.
- [x] Incorporar los resultados definitivos a este documento.
- [x] Actualizar versión a `2.0.0.dev2`, changelog y README.

El cierre de publicación requiere la batería final de tests, la
actualización de la PR, CI satisfactoria, merge y tag sin release pública.

No se exige que todas las características candidatas tengan cobertura total;
las ausencias opcionales y las exclusiones temporales deben estar justificadas.
Al terminar, restaurar la configuración habitual de `GUESS_OMIE_DB` antes
de reanudar adquisiciones (por ejemplo, `unset GUESS_OMIE_DB` si se usaba la
ruta por defecto). No adquirir sobre la copia destinada a la auditoría.

No se da por acreditada la publicación histórica de una versión por superar
estas pruebas. La investigación de publicación, calendario histórico y
reproducibilidad de entornos sigue abierta.
