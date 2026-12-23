# Cobertura y calidad de adquisición

```bash
guess-omie-price coverage --from 2025-03-24 --to 2025-04-06
```

El informe JSON examina las 21 series del catálogo, aunque una serie todavía no
exista en SQLite. El rango corresponde a fechas de entrega inclusivas. Se fija
un instante `as_of` al comenzar y se consulta la última versión disponible de
cada intervalo y unidad; para OMIE se prioriza la revisión numérica mayor
disponible. Las recapturas no aumentan el número de periodos válidos.
No se descargan datos ni se modifica ninguna observación.

- OMIE: intervalos UTC de duración real, horarios hasta septiembre de 2025 y
  cuarto-horarios desde el 1 de octubre. Las dos zonas son obligatorias.
- ESIOS: las cuatro previsiones horarias son obligatorias; se comprueban unidades,
  intervalos y valores no negativos.
- MIBGAS: un intervalo por día de gas (06:00 a 06:00 local) e indicador. Las
  ausencias son informativas, no se imputan y no se presume que haya negociación.
  Los 15 indicadores por día son un máximo teórico, no una obligación de publicación.

`required_missing` cuenta huecos de OMIE y ESIOS; `optional_missing` cuenta
precios de gas ausentes. `unexpected` cuenta intervalos, unidades o valores
inválidos entre las filas consultadas. `required_complete` exige que no haya
huecos obligatorios ni filas inesperadas. Cada serie contiene sus recuentos y
fechas incompletas. Una fila que cruce los límites externos del rango no se
selecciona; el intervalo esperado que no cubra se declara ausente.

Se compara la previsión conjunta eólica y fotovoltaica con la suma de las dos
previsiones individuales en sus intervalos comunes. La tolerancia absoluta
inicial de 0,11 MWh permite redondeos independientes a una décima. Los desacuerdos
son advertencias, no se corrigen ni se sustituyen valores originales.

El informe describe la cobertura almacenada, no acredita que una versión
existiera antes del corte de predicción. Tampoco es un snapshot transaccional
frente a importaciones concurrentes: ejecutar el informe sin descargas en curso.
Las políticas estricta y reconstruida se aplican al construir el [dataset](dataset.md).

## Corpus experimental y validaciones iniciales

Rango objetivo: 2023-01-04 a 2026-12-21 (1.448 jornadas). MIBGAS se ha
importado desde los cuatro Excel anuales: 20.727 observaciones sobre un
máximo teórico de 21.720 (95,43 %). Nueve series tienen cobertura completa,
incluido el precio de subasta D+1; 907 de las 993 ausencias corresponden
a las subastas D+2/D+3. Las ausencias no prueban por sí solas falta de negociación.

Las dos muestras de 2025 (24/03–06/04 y 25/09–06/10) y la muestra de enero
de 2023 (04/01–31/01) presentaron cero huecos obligatorios y cero intervalos
inesperados, con 1.295 comparaciones renovables sin discrepancias sobre la
tolerancia. Son resultados parciales registrados antes de completar la
auditoría global; las nuevas capturas y revisiones pueden modificar los
informes posteriores. No certifican elegibilidad histórica ni ausencia de
huecos en todo el corpus.

Tras completar la adquisición y reconciliación de OMIE se repitió el
informe sobre todo el rango. Los resultados definitivos se conservan
junto a los informes temporales e integrales de ambas políticas.

## Recuentos del corpus definitivo

| Año | Jornadas | OMIE por zona | ESIOS por indicador | MIBGAS por indicador |
| --- | ---: | ---: | ---: | ---: |
| 2023 (desde 04/01) | 362 | 8.688 | 8.688 | 362 |
| 2024 | 366 | 8.784 | 8.784 | 366 |
| 2025 | 365 | 15.387 | 8.760 | 365 |
| 2026 (hasta 21/12) | 355 | 34.080 | 8.520 | 355 |
| **Total** | **1.448** | **66.939** | **34.752** | **1.448** |

En conjunto, 133.878 intervalos OMIE, 139.008 ESIOS y un máximo teórico de
21.720 observaciones MIBGAS (272.886 obligatorias y 294.606 en total).
La auditoría definitiva confirma la cobertura completa de las 272.886
observaciones obligatorias. Las 20.727 observaciones MIBGAS completan
un total de 293.613 observaciones únicas válidas. La primera auditoría global parcial
registró 249.664 huecos obligatorios, 993 opcionales, cero inesperados y
3.430 comparaciones renovables sin discrepancias. La adquisición se reanudó.
Los criterios y comandos definitivos están en [validación](validation.md).

## Resultados definitivos (23/12/2026)

| Indicador | Resultado |
| --- | ---: |
| Jornadas adquiridas | 1.448 |
| Observaciones obligatorias ausentes | 0 |
| Observaciones opcionales ausentes | 993 |
| Intervalos inesperados | 0 |
| Comparaciones renovables | 34.752 |
| Intervalos renovables no comparados | 0 |
| Discrepancias sobre 0,11 MWh | 0 |
| `required_complete` | `true` |

La auditoría global de adquisición queda superada. Las ausencias de
MIBGAS permanecen como datos opcionales, sin imputación ni inferencia
automática sobre la existencia de negociación.

Estos resultados no acreditan disponibilidad temporal de las versiones
almacenadas. Véanse [disponibilidad temporal](temporal-availability.md)
y [validación](validation.md).
