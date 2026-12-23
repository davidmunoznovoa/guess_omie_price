# Protocolo y resultados de validación de la fase 2

Este documento reúne la evidencia de desarrollo de la PR #4. Los resultados
parciales son mediciones de copias concretas, no recuentos definitivos ni
resultados predictivos. Los informes JSON y las bases locales se conservan
fuera del código versionado. La fecha de referencia de las mediciones aquí
recogidas es el 23/12/2026.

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
registradas no son un bloqueo por sí solas. El informe definitivo todavía
no está disponible; los recuentos teóricos están en [cobertura](coverage.md).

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
    --test-from 2026-01-01 --train-days 365 --validation-days 28 --policy strict \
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

## 2.8.4–2.8.5 — Criterios de cierre

- [x] Implementación y pruebas unitarias (178 ejemplos locales).
- [x] Auditoría temporal preliminar con causas de exclusión identificadas.
- [x] Piloto integral reconstruido y ejecución estricta sin errores.
- [x] Profiling, optimización de huellas y repetición del piloto.
- [x] Documentación y herramientas de diagnóstico consolidadas.
- [ ] Completar adquisición, reconciliación y auditoría global de SQLite.
- [ ] Repetir auditoría temporal y validación integral optimizada sobre la
  captura completa; registrar métricas de cobertura, rendimiento y causas
  de exclusión. Comprobar `status`, repetición y cobertura de validación;
  en estricto pueden no existir muestras. No ejecutar la prueba de 2026.
- [ ] Incorporar los resultados definitivos a este documento y a la PR.
- [ ] Actualizar versión a `2.0.0.dev2`, changelog, README y comprobaciones
  de versión; ejecutar tests y CI. Fusionar y etiquetar sin release pública.

No se exige que todas las características candidatas tengan cobertura total;
las ausencias opcionales y las exclusiones temporales deben estar justificadas.
Al terminar, restaurar la configuración habitual de `GUESS_OMIE_DB` antes
de reanudar adquisiciones (por ejemplo, `unset GUESS_OMIE_DB` si se usaba la
ruta por defecto). No adquirir sobre la copia destinada a la auditoría.

No se da por acreditada la publicación histórica de una versión por superar
estas pruebas. La investigación de publicación, calendario histórico y
reproducibilidad de entornos sigue abierta.
