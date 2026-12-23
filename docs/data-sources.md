# Catálogo de fuentes de datos

Las fechas de `fetch --from/--to` son fechas locales de entrega inclusivas. Las observaciones conservan la resolución y unidad de origen. Se almacenan 21 combinaciones fuente/indicador/zona/unidad: dos OMIE, cuatro ESIOS y quince MIBGAS. El comando `calendar` genera diez variables por país, no persistidas; el dataset combina ambos calendarios en 19 variables opcionales (incluidas las cíclicas). Véase [dataset diario](dataset.md).

## OMIE

Fuente: [repositorio público de ficheros OMIE](https://www.omie.es/es/file-access-list). Se utilizan ficheros `marginalpdbc_aaaammdd.n`, con columnas año, mes, día, periodo, precio PT y precio ES. Se consulta una sola vez por ejecución el catálogo público de MARGINALPDBC y se indexan todas las revisiones por fecha, en orden numérico. No se presupone que `.1` exista ni que sea la última. Se descargan todas las revisiones anunciadas que no tengan una captura completa con el mismo nombre y metadato de modificación; `--refresh` fuerza una nueva captura. Una fecha ausente, una descarga fallida o un fichero inválido interrumpen la adquisición, sin omitir la jornada. Se valida cabecera, terminador, fecha, secuencia, número de periodos y precios finitos (incluidos negativos).

Cada observación OMIE registra `source_revision`, `source_filename` y `source_catalog_modified_at` (columna «Modificado», normalizada a ISO sin zona horaria asignada). No se utiliza esta columna como publicación acreditada ni se cambia `retrieved_at`. La migración SQLite 2→3 añade tres columnas anulables; las capturas antiguas conservan los metadatos desconocidos como `NULL`. Para reconciliar el histórico basta repetir `fetch omie` sobre el rango: se descargan una vez las revisiones que todavía no estén identificadas. No se atribuye una revisión retrospectivamente a una captura antigua aunque coincidan sus precios. Se conservan las capturas anteriores aunque el proveedor retire un fichero del catálogo. No se archivan los bytes originales; un cambio de contenido sin cambio de nombre ni fecha de modificación requiere `--refresh` para detectarse.

| Indicador | Zona | Unidad | Resolución |
| --- | --- | --- | --- |
| `day_ahead_price` | ES | EUR/MWh | 60/15 minutos |
| `day_ahead_price` | PT | EUR/MWh | 60/15 minutos |

| Jornada eléctrica (Europe/Madrid) | Hasta 30/09/2025 | Desde 01/10/2025 |
| --- | ---: | ---: |
| Normal | 24 | 96 |
| Cambio a verano | 23 | 92 |
| Cambio a invierno | 25 | 100 |

Los intervalos se construyen entre medianoches locales convertidas a UTC. La media diaria es aritmética para periodos de igual duración y solo se calcula para un día completo; la CLI redondea a dos decimales. No se guarda una media redundante. La descarga guarda ambas zonas y todas las nuevas revisiones atómicamente por día; se omiten días con todas las revisiones anunciadas ya capturadas salvo `--refresh`. Una interrupción conserva jornadas anteriores.

## ESIOS

Fuente: Red Eléctrica de España, [ESIOS](https://www.esios.ree.es/), [previsiones del operador del sistema](https://www.esios.ree.es/es/previsiones-os). API `https://api.esios.ree.es/indicators/{id}`, autenticada mediante `ESIOS_TOKEN`. Se consulta por día, conservando el identificador de zona peninsular 8741 (`ES-PEN`), magnitud energía 13 y resolución hora 4.

| Indicador interno | ID ESIOS | Unidad | Resolución |
| --- | ---: | --- | --- |
| `demand_forecast_d1` | 1775 | MWh | 60 minutos |
| `wind_forecast_d1` | 1777 | MWh | 60 minutos |
| `pv_forecast_d1` | 1779 | MWh | 60 minutos |
| `wind_pv_forecast_d1` | 10358 | MWh | 60 minutos |

Se exige cobertura completa de 23/24/25 horas en UTC, timestamps consistentes y valores finitos no negativos. Se guarda un día con sus cuatro indicadores en una sola transacción. Se omiten días completos salvo `--refresh`. No se remuestrean los datos a 15 minutos. `values_updated_at` se conserva como `source_updated_at`, sin inferir publicación.

### Evidencia empírica inicial

Las 24 fixtures cubren seis jornadas: 2023-01-15, 2025-03-29, 2025-03-30, 2025-10-01, 2025-10-26 y 2026-03-29. Cada indicador suma 143 periodos. Se observó resolución horaria incluso tras octubre de 2025 y actualizaciones históricas en D−1 alrededor de las 10:50–10:51. En esos 143 periodos se comprobó `10358 = 1777 + 1779` con diferencia máxima cero redondeada a seis decimales. No se presupone que la identidad sea universal ni se bloquea la adquisición por discrepancias. La cobertura continua desde 2023 no está acreditada por esta muestra. Una auditoría posterior de 174 jornadas por indicador observó 173 actualizaciones en D−1 a las 10:50–10:51 y una actualización posterior al corte (entrega 24/02/2023); véase [disponibilidad temporal](temporal-availability.md).

## MIBGAS

Fuente: [MIBGAS](https://www.mibgas.es/), libros anuales `MIBGAS_Data_YYYY.xlsx`. Las cabeceras se normalizan por espacios y mayúsculas/minúsculas; no se depende del número de hoja. Las definiciones de cada libro son la referencia para interpretar las series.

Todos los indicadores actuales son de la zona ES (PVB) y se expresan en EUR/MWh por día de gas.

| Indicador | Hoja | Significado |
| --- | --- | --- |
| `pvb_api_day_ahead` | MIBGAS Indexes | Índice medio ponderado Day-Ahead |
| `pvb_lpi_day_ahead` | MIBGAS Indexes | Índice de precio último Day-Ahead |
| `mibgas_es_index` | MIBGAS Indexes | Índice agregado de operaciones para el día de gas |
| `pvb_weighted_average_price` | Prices PVB&VTP Imbalances Rates | Precio medio de desbalance |
| `pvb_marginal_purchase_price` | Prices PVB&VTP Imbalances Rates | Marginal de compra |
| `pvb_marginal_sales_price` | Prices PVB&VTP Imbalances Rates | Marginal de venta |
| `pvb_d1_auction_price` | Trading Data PVB&VTP | Precio de subasta D+1 |
| `pvb_d1_reference_price` | Trading Data PVB&VTP | Precio medio ponderado de sesión D+1 |
| `pvb_d1_last_price` | Trading Data PVB&VTP | Precio último de sesión D+1 |
| `pvb_d2_auction_price` | Trading Data PVB&VTP | Precio de subasta D+2 |
| `pvb_d2_reference_price` | Trading Data PVB&VTP | Precio medio ponderado de sesión D+2 |
| `pvb_d2_last_price` | Trading Data PVB&VTP | Precio último de sesión D+2 |
| `pvb_d3_auction_price` | Trading Data PVB&VTP | Precio de subasta D+3 |
| `pvb_d3_reference_price` | Trading Data PVB&VTP | Precio medio ponderado de sesión D+3 |
| `pvb_d3_last_price` | Trading Data PVB&VTP | Precio último de sesión D+3 |

Para `GDAES_D+1`, `GDAES_D+2`, `GDAES_D+3`, la fecha de negociación es la fecha local de inicio de entrega menos el plazo del producto. Se valida esta relación con la columna `Trading day`, y que la entrega sea de un solo día. No se almacena todavía una identidad de sesión independiente. Los productos de fin de semana quedan fuera de las series por sesión; los índices API/LPI sí reflejan los productos pertinentes según su metodología. El índice MIBGAS-ES incluye operaciones de sesiones concluidas para la misma entrega, por lo que no equivale al índice API.

Una celda sin precio no genera observación. No se exige cobertura completa: puede no haber negociación, las series pueden comenzar en fechas diferentes y los precios de cierre pueden faltar en una sesión abierta. Una ausencia no equivale a cero.

### Día de gas y caché

El intervalo de gas comienza a las 06:00 locales y termina a las 06:00 del día siguiente (Europe/Madrid). Por tanto, en una jornada eléctrica normal las primeras seis horas coinciden con el día de gas anterior. En los cambios de hora se deben calcular solapes reales en UTC.

| Fecha | Horas eléctricas | Horas de gas |
| --- | ---: | ---: |
| 2025-03-29 | 24 | 23 |
| 2025-03-30 | 23 | 24 |
| 2025-10-25 | 24 | 25 |
| 2025-10-26 | 25 | 24 |

La caché `data/mibgas/` almacena un Excel vigente por año y un `.capture.json` con SHA-256 y fecha de primera captura/importación local registrada de ese contenido. Se reutilizan históricos; el año en curso se actualiza por defecto. `--local-only` exige libros locales, `--refresh` fuerza descarga (son incompatibles). Se valida el contenido antes de sustituir un Excel descargado. Para entregas del 1 al 3 de enero se consulta también el año anterior por las negociaciones previas. Se soportan entregas desde 2023; el formato de negociación de 2022 aún no está validado. Se han importado los cuatro Excel de 2023–2026 para entregas del 04/01/2023 al 21/12/2026: 20.727 observaciones, 95,43 % del máximo teórico, con nueve series completas. Véase [auditoría de cobertura](coverage.md) para el alcance y las limitaciones.

## Calendario

Generación local mediante `holidays`, festivos nacionales de España o Portugal (sin autonómicos ni municipales). No se guarda en SQLite. El calendario de duración eléctrica usa Europe/Madrid para ambos países, coherente con los intervalos del mercado.

| Variable | Definición |
| --- | --- |
| `day_of_week` | Lunes=0, domingo=6 |
| `day_of_year` | 1–365/366 |
| `month` | 1–12 |
| `is_weekend` | Sábado o domingo (0/1) |
| `is_holiday` | Festivo nacional (0/1) |
| `is_working_day` | No es fin de semana ni festivo (0/1) |
| `is_before_holiday` | El día siguiente es festivo (0/1) |
| `is_after_holiday` | El día anterior es festivo (0/1) |
| `is_bridge_day` | Laborable entre dos días no laborables (0/1) |
| `day_duration_hours` | Duración real de la jornada eléctrica (23/24/25) |

El dataset con `--calendar-features` registra versiones de `holidays` y `tzdata` (si existe), así como la huella SHA-256 de las reglas Europe/Madrid localizadas. Para las fechas futuras o históricas, no se presupone que el calendario actual reproduzca exactamente lo que se conocía en cada fecha pasada.
