# guess_omie_price

Motor experimental para predecir el precio del mercado diario ibérico de electricidad.

## v2 — infraestructura de datos (en desarrollo)

Requiere Python 3.13 o posterior. La CLI permite descargar precios de OMIE, consultar su media diaria y descargar previsiones D+1 de ESIOS, importar precios de MIBGAS y generar variables de calendario. Todavía no genera predicciones.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
mamba spec/unit
guess-omie-price init
guess-omie-price status
```

La base de datos se guarda por defecto en `data/guess_omie_price.sqlite3`; se puede cambiar mediante `GUESS_OMIE_DB` o `--db` antes del subcomando. El estado muestra rangos y número de versiones, no certifica que no existan huecos.

Cada observación registra el intervalo de entrega `[start, end)`, su unidad, zona, fuente e indicador, en UTC. Se conserva la fecha de publicación de la versión exacta cuando es conocida y la fecha de captura. Si la publicación no se puede acreditar, la disponibilidad comienza en la captura. Las capturas con diferentes fechas de publicación desconocida son versiones diferentes, incluso con el mismo valor; repetir la misma versión es idempotente. Las contradicciones en una misma versión se rechazan. Las consultas `as_of` seleccionan la versión disponible más reciente al instante indicado.

### OMIE: precios del mercado diario

```bash
guess-omie-price fetch omie --from 2025-03-29 --to 2025-03-30
guess-omie-price price --date 2025-03-30 --zone ES
guess-omie-price status
```

El adaptador usa `marginalpdbc_aaaammdd.1` del repositorio público (versión 1, no se buscan revisiones superiores), con precios ES y PT en EUR/MWh. Los periodos son de 60 minutos hasta el 30/09/2025 y de 15 minutos desde el 01/10/2025; el calendario de entrega se basa en Europe/Madrid y los intervalos se guardan en UTC. Se valida el fichero completo (cabecera, cierre, fechas, secuencia, número de periodos y valores finitos). La media aritmética se calcula solo con un día completo y se muestra redondeada a dos decimales, sin persistir una agregación redundante.

Cada día se guarda en una transacción independiente. Ante un error se interrumpe la descarga, conservando los días anteriores; al reanudar, se omiten los días completos de ambas zonas. `--refresh` vuelve a capturar todos los días solicitados y conserva nuevas versiones con fecha de captura distinta. No se afirma que la versión .1 sea la última. No inferimos `published_at` a partir del fichero o su fecha de entrega: los históricos descargados hoy no estarán disponibles para un backtest con corte anterior a hoy, salvo que se obtenga evidencia de publicación de la versión exacta. La consulta `price` muestra el último dato conocido, no un pronóstico.

### ESIOS: previsiones D+1

Fuente de información: Red Eléctrica de España, [www.esios.ree.es](https://www.esios.ree.es).

Con `ESIOS_TOKEN` configurado en el entorno (no guardarlo en el repositorio):

```bash
guess-omie-price fetch esios --from 2025-03-29 --to 2025-03-30
guess-omie-price status
```

Se descargan por día los indicadores 1775 (demanda), 1777 (eólica), 1779 (fotovoltaica) y 10358 (eólica + fotovoltaica), en MWh por hora, zona `ES-PEN` (geo_id 8741). No se remuestrean a cuarto de hora. Cada día de los cuatro indicadores se guarda atómicamente; se omiten días completos salvo `--refresh`. Hay una pausa de un segundo entre peticiones. Se conserva `values_updated_at` como `source_updated_at`, metadato de respuesta, sin usarlo como fecha de publicación ni como disponibilidad. La base de datos migra automáticamente de esquema 1 a 2 conservando las observaciones existentes. Las series históricas capturadas ahora siguen teniendo disponibilidad desde su captura; la reconstrucción retrospectiva requerirá una política explícita y evidencia adicional.

### MIBGAS: índices y precios por sesión

```bash
guess-omie-price fetch mibgas --from 2025-12-29 --to 2025-12-31 --local-only
guess-omie-price fetch mibgas --from 2025-03-29 --to 2025-03-30
guess-omie-price calendar --date 2025-12-26 --country ES
```

Se leen por nombre de hoja y cabecera los índices API y LPI PVB, MIBGAS-ES Index, los tres precios de desbalance ES y los precios de subasta, referencia y último de los productos diarios PVB D+1/D+2/D+3. Las celdas sin precio no generan observaciones. Se preserva el día de gas de 06:00 a 06:00 (Europe/Madrid), en EUR/MWh; el día de negociación de los productos diarios se deduce restando su plazo a la fecha local de inicio de entrega (se valida contra el Excel). Los productos de fin de semana quedan fuera de las series por sesión; los índices API/LPI sí reflejan dichos productos según la metodología de MIBGAS. No se asignan fechas de publicación a partir de horarios teóricos. Los índices finales y precios de cierre no deben emplearse en un backtest antes de estar disponibles.

La caché por defecto es `data/mibgas/` (`--cache-dir` permite cambiarla). Se reutilizan Excel históricos; para el año actual se descarga por defecto una copia actualizada. `--local-only` usa exclusivamente los Excel existentes y `--refresh` fuerza descarga de todos los años necesarios. Al consultar entregas del 1 al 3 de enero se incluye el año anterior para sus sesiones de negociación. Se soportan entregas desde 2023; para esas tres fechas de enero de 2023 será necesario disponer también del Excel de 2022 (formato de negociación pendiente de comprobación). Se guarda un fichero `.capture.json` con SHA-256 y primera captura/importación local del contenido exacto. No se usa la fecha de modificación del fichero como evidencia histórica. Repetir una captura idéntica no genera versiones adicionales; contenido distinto se importa como nueva captura. No se exige cobertura completa porque hay productos sin negociación y series que empiezan en fechas diferentes. La CLI devuelve el número de observaciones encontradas, incluso si es cero. Los Excel completos y sus metadatos no se versionan.

El calendario se genera bajo demanda con `holidays` (festivos nacionales ES/PT), sin persistencia. Los días laborables excluyen fines de semana y festivos; un puente es un día laborable entre dos días no laborables. La duración del día eléctrico sigue Europe/Madrid incluso para PT, coherente con los intervalos del mercado. Registrar la versión de `holidays` al construir datasets reproducibles; no se incluyen festivos autonómicos ni municipales.

Los getters originales se conservan provisionalmente hasta sustituirlos por los adaptadores v2. Los ejemplos antiguos están en `docs/legacy-v1.md`. Sus tests de red (`spec/integration`) no forman parte de la CI unitaria y pueden fallar por cambios de los proveedores.

Licencia: GPLv3.
