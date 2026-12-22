# Fixtures de datos externos

Este directorio contiene muestras históricas utilizadas exclusivamente para las
pruebas unitarias reproducibles y sin acceso a la red de `guess_omie_price`.
El proyecto es experimental y las muestras de ESIOS se incluyen con finalidad
no comercial. No se pretende ofrecer un servicio de redistribución de históricos.

## OMIE

**Fuente:** OMI-Polo Español, S.A. (OMIE), [www.omie.es](https://www.omie.es/).

Los seis ficheros de `omie/` corresponden a `MARGINALPDBC`, versión `.1`,
descargados del [repositorio público de ficheros de OMIE](https://www.omie.es/es/file-access-list).
Contienen los precios marginales del mercado diario de las zonas española y
portuguesa, expresados en EUR/MWh. Se conservan en su formato de origen para
comprobar el parser y los cambios de resolución y de hora.

| Fecha de entrega | Periodos | Caso de prueba |
|---|---:|---|
| 2024-10-27 | 25 | Cambio al horario de invierno |
| 2025-03-29 | 24 | Día horario ordinario |
| 2025-03-30 | 23 | Cambio al horario de verano |
| 2025-10-01 | 96 | Inicio de la resolución cuarto-horaria |
| 2025-10-26 | 100 | Cambio al horario de invierno |
| 2026-03-29 | 92 | Cambio al horario de verano |

El [aviso legal de OMIE](https://www.omie.es/index.php/es/aviso-legal) permite
utilizar la información pública y gratuita respetando íntegramente su contenido
original y exige citar la fuente cuando se utiliza en su formato original.
La versión `.1` no implica que sea la última revisión disponible.

## ESIOS — Red Eléctrica de España

**Fuente de información:** Red Eléctrica de España, S.A.U. (REE),
[www.esios.ree.es](https://www.esios.ree.es/).

Los 24 ficheros JSON de `esios/` proceden de la
[API de ESIOS](https://api.esios.ree.es/) (`/indicators/{id}`), mediante la
consulta de seis fechas para cada uno de estos cuatro indicadores D+1 de la
Península (`geo_id=8741`), con resolución horaria y unidad MWh:

| Indicador | Descripción |
|---|---|
| 1775 | Previsión de demanda |
| 1777 | Previsión de generación eólica |
| 1779 | Previsión de generación fotovoltaica |
| 10358 | Previsión conjunta eólica y fotovoltaica |

### Última actualización indicada por la fuente

Los JSON conservan el campo original `indicator.values_updated_at`. Los cuatro
indicadores coinciden en este metadato para cada fecha de entrega:

| Fecha de entrega | `values_updated_at` (ISO 8601) |
|---|---|
| 2023-01-15 | `2023-01-14T10:50:48.000+01:00` |
| 2025-03-29 | `2025-03-28T10:51:05.000+01:00` |
| 2025-03-30 | `2025-03-29T10:50:17.000+01:00` |
| 2025-10-01 | `2025-09-30T10:50:23.000+02:00` |
| 2025-10-26 | `2025-10-25T10:50:38.000+02:00` |
| 2026-03-29 | `2026-03-28T10:50:26.000+01:00` |

Estos valores son los metadatos de actualización de las respuestas conservadas,
no las fechas de descarga ni una acreditación de la publicación de cada versión.
Los datos no deben interpretarse como una reconstrucción verificada de lo que
estaba disponible en un instante histórico determinado.

El [aviso legal de ESIOS](https://www.esios.ree.es/es/aviso-legal-y-politica-de-privacidad),
apartados 6.1 y 6.2, exige atribuir expresamente la información a Red Eléctrica,
conservar su significado, mencionar la última actualización y no insinuar su
respaldo a la reutilización. Asimismo, prohíbe el uso comercial de sus datos y
servicios. No se autoriza el uso de los logotipos o marcas de los proveedores.
No se incluyen credenciales de acceso a la API.

## Licencia y uso de las muestras

La licencia GPL-3.0 del [código del proyecto](../../LICENSE) no se extiende a
estos datos de terceros. Sus derechos corresponden a sus respectivos titulares
y su reutilización queda sujeta a las condiciones de cada proveedor. El proyecto
no concede permisos adicionales sobre ellos ni está patrocinado, avalado o
respaldado por OMIE o Red Eléctrica.

Las pruebas de MIBGAS emplean libros Excel sintéticos generados en memoria; los
históricos completos descargados para uso local no se incluyen en el repositorio.

Antes de añadir nuevas muestras, compruébense las condiciones de reutilización,
consérvense los metadatos pertinentes, documéntese la fuente y verifíquese que no
se incluyen credenciales ni datos de carácter personal. Para otros usos, en
particular comerciales, deben consultarse las condiciones aplicables y obtenerse
los permisos necesarios cuando proceda.

Avisos legales consultados el 22 de diciembre de 2026.
