# Cobertura y calidad de adquisición

```bash
guess-omie-price coverage --from 2025-03-24 --to 2025-04-06
```

El informe JSON examina las 21 series del catálogo, aunque una serie todavía no
exista en SQLite. El rango corresponde a fechas de entrega inclusivas. Se fija
un instante `as_of` al comenzar y se consulta la última versión disponible de
cada intervalo y unidad. Las recapturas no aumentan el número de periodos válidos.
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
Las políticas estricta y reconstruida se aplicarán al construir el dataset.
