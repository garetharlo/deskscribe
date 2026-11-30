"""Spanish (European Spanish, es-ES) wording for reports, charts, prompts and the summary sheet.

NOT checked by a native speaker; the internal copy of a Spanish report says so (NOT_CHECKED).

Style: formal address ("usted"), plain short sentences, "el SLA", "tickets pendientes" for tickets still open (so
"abiertos" can keep meaning tickets opened). Numbers: decimal comma, a full stop between thousands from 1.000
upwards, a space before the percent sign (1.416 and 85,3 %), as the number check reads them (numcheck_es.py).
"""
from __future__ import annotations

import re

from servicebrief.wording import num

NOT_CHECKED = "El texto en español de este informe no ha sido revisado por un hablante nativo."

# ----------------------------------------------------------------------------------------------------------------
# Fixed report, chart, prompt and summary-sheet texts (English -> Spanish)

ES: dict[str, str] = {
    " ({num} of {den}, small sample)": " ({num} de {den}, muestra pequeña)",
    " The SLA clock runs {parts}. Time on hold is not taken off.": (
        " El reloj del SLA corre {parts}. El tiempo en espera no se descuenta."
    ),
    " and ": " y ",
    " The SLA clock runs {parts}.": " El reloj del SLA corre {parts}.",
    "Waiting time recorded in the ticket export was taken off the resolution time for {priorities} (around the clock).": (
        "El tiempo de espera registrado en la exportación de tickets se ha descontado del tiempo de resolución de "
        "{priorities} (las 24 horas)."
    ),
    "It was not taken off for {others}: a total waiting time cannot be placed inside or outside business hours.": (
        "No se ha descontado para {others}: un tiempo de espera total no se puede situar dentro o fuera del horario "
        "laboral."
    ),
    "Waiting time in business hours, as recorded in the ticket export, was taken off the resolution time for {priorities}. This assumes the export counts the same business hours and public holidays as above.": (
        "El tiempo de espera en horario laboral, tal como figura en la exportación de tickets, se ha descontado del "
        "tiempo de resolución de {priorities}. Se da por hecho que la exportación cuenta el mismo horario laboral y "
        "los mismos días festivos que se indican arriba."
    ),
    "It was not taken off for {others}, which run around the clock.": (
        "No se ha descontado para {others} (las 24 horas)."
    ),
    "Waiting time was not taken off: its time basis does not match the clock of any priority.": (
        "No se ha descontado ningún tiempo de espera: su base horaria no coincide con el reloj de ninguna prioridad."
    ),
    "Waiting time is never taken off response times.": (
        "El tiempo de espera nunca se descuenta de los tiempos de respuesta."
    ),
    "Resolved tickets: {total}. Waiting value used: {used}. No value, judged on the full time: {blank}. Value longer than the ticket's own time, judged on the full time: {bad}. Priority not adjusted: {other}.": (
        "Tickets resueltos: {total}. Con tiempo de espera aplicado: {used}. Sin dato, evaluados con el tiempo "
        "completo: {blank}. Dato mayor que el tiempo del propio ticket, evaluados con el tiempo completo: {bad}. "
        "Prioridad sin ajuste: {other}."
    ),
    "Resolution SLA results come from the ticket tool; DeskScribe took no waiting time off them.": (
        "Los resultados del SLA de resolución proceden de la herramienta de tickets; DeskScribe no les ha descontado "
        "tiempo de espera."
    ),
    "Not all months shown were worked out with the same waiting-time method; compare them with care.": (
        "No todos los meses mostrados se calcularon con el mismo método de tiempo de espera; compárelos con cautela."
    ),
    " pts": " p. p.",
    "(a file)": "(un archivo)",
    "(no figures)": "(sin cifras)",
    "(not sent; return an empty string)": "(no enviado; devuelva una cadena vacía)",
    "1-3 days": "1-3 días",
    "3-7 days": "3-7 días",
    "7-30 days": "7-30 días",
    "; {blank} without a value left out": "; {blank} sin dato excluidos",
    "Actions": "Acciones",
    'Add an SLA settings file for this client to the SLA folder (start one with python -m servicebrief.sla_settings --client "<name>" --out <file>).': (
        "Añada un archivo de configuración SLA para este cliente en la carpeta SLA (cree uno con python -m "
        'servicebrief.sla_settings --client "<name>" --out <file>).'
    ),
    "All priorities": "Todas las prioridades",
    "Answer with a JSON object with one string per section key: ": (
        "Responda con un objeto JSON con una cadena de texto por cada clave de sección: "
    ),
    "Backlog": "Tickets pendientes",
    "Below target": "Por debajo del objetivo",
    "Booked": "Imputadas",
    "Booked and planned hours per team, {month}": "Horas imputadas y planificadas por equipo, {month}",
    "Booked hours": "Horas imputadas",
    "Booked hours are not provided for this month.": "No se han facilitado las horas imputadas de este mes.",
    "Booked hours total covers {booked} of {n} months.": (
        "El total de horas imputadas abarca {booked} de {n} meses."
    ),
    "Change": "Variación",
    "Channel": "Canal",
    "Check that the ticket export covers this client and month.": (
        "Compruebe que la exportación de tickets incluye este cliente y este mes."
    ),
    "Client": "Cliente",
    "Client copy": "Copia para el cliente",
    "Clock": "Reloj del SLA",
    "Commentary: ": "Comentario: ",
    "Commentary: for the service manager to write.": "Comentario: pendiente de redactar por el responsable del servicio.",
    "Details": "Detalles",
    "Do not send a report for this client. The two ways of working out the figures disagree: this is a fault in the tool, report it.": (
        "No envíe ningún informe a este cliente. Los dos métodos de cálculo de las cifras no coinciden: es un fallo "
        "de la herramienta, comuníquelo."
    ),
    "Draft. Figures checked two ways; commentary drafted automatically, every number in it checked against the figures. Read it before sending.": (
        "Borrador. Cifras comprobadas de dos formas; comentario redactado automáticamente, con todos sus números "
        "contrastados con las cifras. Léalo antes de enviarlo."
    ),
    "Draft. Figures checked two ways; commentary to be written by the service manager.": (
        "Borrador. Cifras comprobadas de dos formas; comentario pendiente de redactar por el responsable del "
        "servicio."
    ),
    "Draft. Figures checked two ways; commentary written from fixed rules, every number in it checked against the figures.": (
        "Borrador. Cifras comprobadas de dos formas; comentario generado con reglas fijas, con todos sus números "
        "contrastados con las cifras."
    ),
    "Every number in the commentary was checked against the figures; {n} sentence(s) were removed because a number did not match.": (
        "Todos los números del comentario se han contrastado con las cifras; frases eliminadas porque un número no "
        "coincidía: {n}."
    ),
    "Figure {n}: ": "Figura {n}: ",
    "First contact resolution": "Resolución en el primer contacto",
    "Fix the client's SLA settings file as the details say, then run again.": (
        "Corrija el archivo de configuración SLA del cliente según indican los detalles y vuelva a ejecutar."
    ),
    "Fix the client's branding file as the details say (or take it out of the branding folder to use the default look), then run again.": (
        "Corrija el archivo de imagen de marca del cliente según indican los detalles (o sáquelo de la carpeta de "
        "imagen de marca para usar el diseño estándar) y vuelva a ejecutar."
    ),
    "Fix the client's notes file as the details say, then run again.": (
        "Corrija el archivo de notas del cliente según indican los detalles y vuelva a ejecutar."
    ),
    "From the service manager": "Del responsable del servicio",
    "From the standard checks": "De las comprobaciones estándar",
    "Holiday days": "Días festivos",
    "Hours": "Horas",
    "Hours and absence by team": "Horas y ausencias por equipo",
    "Hours not provided for this month.": "No se han facilitado las horas de este mes.",
    "Hours were not provided for this month.": "No se han facilitado las horas de este mes.",
    "How the commentary was written": "Cómo se redactó el comentario",
    "How the ticket export was read": "Cómo se leyó la exportación de tickets",
    "What the reader worked out or did not find in the export (technical wording):": (
        "Lo que el lector dedujo o no encontró en la exportación (texto técnico, en inglés):"),
    "The export was read with nothing to note.": "La exportación se leyó sin incidencias que señalar.",
    "How: {how}": "Método: {how}",
    "INTERNAL - ": "INTERNO - ",
    "INTERNAL - not for the client. Includes hours and points to watch.": (
        "INTERNO - no es para el cliente. Incluye horas y puntos que vigilar."
    ),
    "Internal copy": "Copia interna",
    "Last month": "Mes anterior",
    "Major incidents": "Incidentes graves",
    "Measure": "Indicador",
    "Median resolution time": "Tiempo mediano de resolución",
    "Median resolution time (hours)": "Tiempo mediano de resolución (horas)",
    "Month": "Mes",
    "Month by month": "Mes a mes",
    "Month history: {note}": "Historial mensual: {note}",
    "Monthly service review": "Informe mensual del servicio",
    "No SLA settings were given for this client, so SLA targets were not checked.": (
        "No se ha facilitado la configuración SLA de este cliente, por lo que no se han comprobado los objetivos SLA."
    ),
    "No figures for: {months} (shown as gaps, not as 0).": (
        "Sin cifras de: {months} (se muestran como huecos, no como 0)."
    ),
    "No points from the standard checks.": "Las comprobaciones estándar no señalan nada.",
    "No service manager's notes were given for this month.": (
        "No se han facilitado notas del responsable del servicio para este mes."
    ),
    "None recorded.": "Nada registrado.",
    "Not included": "No incluidos",
    "Not provided in the summary: {items}.": "No facilitado en el resumen: {items}.",
    "Not sent to the model, written by the fixed rules instead: {sections}.": (
        "No enviado al modelo y redactado con las reglas fijas: {sections}."
    ),
    "Open at month end": "Pendientes al final del mes",
    "Open at month start {start}, at month end {end} (change {change}).": (
        "Pendientes al inicio del mes: {start}; al final del mes: {end} (variación: {change})."
    ),
    "Open tickets": "Tickets pendientes",
    "Open tickets at each month end": "Tickets pendientes al final de cada mes",
    "Open tickets by age at the end of {month}": "Tickets pendientes por antigüedad al final de {month}",
    "Open tickets grew from {start} to {end}, more than 10% up on month start.": (
        "Los tickets pendientes pasaron de {start} a {end}, más de un 10 % por encima del inicio del mes."
    ),
    "Opened": "Abiertos",
    "Other": "Otros",
    "Overtime hours": "Horas extra",
    "Overtime is {overtime} of {booked} booked hours, more than 5%.": (
        "Las horas extra son {overtime} de {booked} horas imputadas, más del 5 %."
    ),
    "PDF problem": "Problema con el PDF",
    "Planned": "Planificadas",
    "Planned hours": "Horas planificadas",
    "Planned hours are not provided for this month.": (
        "No se han facilitado las horas planificadas de este mes."
    ),
    "Prepared by {provider}": "Elaborado por {provider}",
    "Priority": "Prioridad",
    "Problem": "Problema",
    "Problem - not built": "Problema - no generado",
    "Ready": "Listo",
    "Ready - see remarks": "Listo - ver observaciones",
    "Reassigned": "Reasignados",
    "Remarks": "Observaciones",
    "Remove the name or contact detail shown (masked) from the file the details name. If it is a company or team word, not a person, confirm it with --allow.": (
        "Quite el nombre o dato de contacto mostrado (enmascarado) del archivo que indican los detalles. Si es una "
        "palabra de una empresa o equipo y no de una persona, confírmela con --allow."
    ),
    "Reopened": "Reabiertos",
    "Reports {month}": "Informes {month}",
    "Resolution SLA met": "SLA de resolución cumplido",
    "Resolution SLA met by priority, {month}": "SLA de resolución cumplido por prioridad, {month}",
    "Resolution SLA met per month": "SLA de resolución cumplido por mes",
    "Resolution SLA met: {resolution}. Response SLA met: {response}.": (
        "SLA de resolución cumplido: {resolution}. SLA de respuesta cumplido: {response}."
    ),
    "Resolution and response SLA met: {source}.": "SLA de resolución y de respuesta cumplidos: {source}.",
    "Resolution target": "Objetivo de resolución",
    "Resolve within": "Resolver en",
    "Resolved": "Resueltos",
    "Respond within": "Responder en",
    "Response SLA met": "SLA de respuesta cumplido",
    "Response target": "Objetivo de respuesta",
    "Risks and points to watch": "Riesgos y puntos que vigilar",
    "SLA by priority": "SLA por prioridad",
    "SLA met": "SLA cumplido",
    "SLA settings problem": "Problema con la configuración SLA",
    "SLA targets (from the client's SLA settings)": "Objetivos SLA (según la configuración SLA del cliente)",
    "Service levels": "Niveles de servicio",
    "DeskScribe draft": "Borrador de DeskScribe",
    "Sick days": "Días de enfermedad",
    "Small samples in the SLA by priority table: {items}.": (
        'Muestras pequeñas en la tabla "SLA por prioridad": {items}.'
    ),
    "Something went wrong that the tool does not expect: report it with the details.": (
        "Se ha producido un error inesperado en la herramienta: comuníquelo junto con los detalles."
    ),
    "Status": "Estado",
    "Summary": "Resumen",
    "Summary for {month}": "Resumen de {month}",
    "Table {n}: ": "Tabla {n}: ",
    "Target": "Objetivo",
    "Team": "Equipo",
    "The Word copies were fine but the PDF failed a check; see the details. Nothing was kept for this client: run it again, or without --pdf.": (
        "Las copias en Word estaban bien, pero el PDF no ha superado una comprobación; vea los detalles. No se ha "
        "guardado nada de este cliente: ejecútelo de nuevo, o sin --pdf."
    ),
    "The commentary setting failed (API key, model name or local model address); see the details.": (
        "Ha fallado la configuración del comentario (clave de API, nombre del modelo o dirección del modelo local); "
        "vea los detalles."
    ),
    "The model wrote nothing usable for: {sections} (the box is left for the service manager).": (
        "El modelo no ha escrito nada utilizable para: {sections} (el recuadro queda para el responsable del "
        "servicio)."
    ),
    "The model's answer could not be used ({why}), so the rule sentences are shown.": (
        "No se ha podido usar la respuesta del modelo ({why}), así que se muestran las frases de las reglas."
    ),
    "The month history for this client disagrees with this export; see the details (--replace-month on the single report overwrites a stored month).": (
        "El historial mensual de este cliente no coincide con esta exportación; vea los detalles (--replace-month en "
        "el informe individual sobrescribe un mes guardado)."
    ),
    "This month": "Este mes",
    "Tickets": "Tickets",
    "Tickets opened and resolved per month": "Tickets abiertos y resueltos por mes",
    "Tickets opened by channel": "Tickets abiertos por canal",
    "Tickets opened by priority": "Tickets abiertos por prioridad",
    "Tickets opened by type": "Tickets abiertos por tipo",
    "Total": "Total",
    "Total (1 month)": "Total (1 mes)",
    "Total ({n} months)": "Total ({n} meses)",
    "Totals": "Totales",
    "Two clients give the same file name, or the name has no letters or digits: rename the client in the export, or run them one at a time with --client and a different --out.": (
        "Dos clientes dan el mismo nombre de archivo, o el nombre no tiene letras ni cifras: cambie el nombre del "
        "cliente en la exportación, o ejecútelos de uno en uno con --client y un --out distinto."
    ),
    "Type": "Tipo",
    "Vacation days": "Días de vacaciones",
    "Volumes": "Volumen de tickets",
    "What left this computer: {sent}.": "Lo que ha salido de este ordenador: {sent}.",
    "What to do": "Qué hacer",
    "Where the ticket tool's own SLA flags are used, the times above are the contract as set in the SLA settings; they were not used to work out those figures.": (
        "Cuando se usan las marcas de SLA de la propia herramienta de tickets, los tiempos anteriores reflejan el "
        "contrato según la configuración SLA; no se han usado para calcular esas cifras."
    ),
    "With --commentary cloud, the figures table (figures with their labels, and the ticket type, channel and priority names) is sent to Anthropic's Claude API. The client's name, team names, people and ticket text are never sent, and neither are hours or absence (staff data): that section's commentary is written by the fixed rules on this computer.": (
        "Con --commentary cloud, la tabla de cifras (las cifras con sus etiquetas y los nombres de tipos de ticket, "
        "canales y prioridades) se envía a la API de Claude de Anthropic. El nombre del cliente, los nombres de "
        "equipos, las personas y el texto de los tickets nunca se envían, ni tampoco las horas o las ausencias "
        "(datos del personal): el comentario de esa sección se genera con las reglas fijas en este ordenador."
    ),
    "Write the commentary in English (number format 1,416 and 85.3%). Write every number in digits, as the table shows it.": (
        "Redacte el comentario en español de España (formato numérico 1.416 y 85,3 %). Escriba todos los números en "
        "cifras, tal como aparecen en la tabla."
    ),
    "Year view": "Vista anual",
    "a warning was hidden because it contains a protected word": (
        "se ha ocultado un aviso porque contiene una palabra protegida"
    ),
    "around the clock": "las 24 horas",
    "around the clock for {priorities}": "las 24 horas para {priorities}",
    "as recorded by the ticket tool": "según lo registrado por la herramienta de tickets",
    "below": "por debajo",
    "branding problem": "problema de imagen de marca",
    "business hours": "horario laboral",
    "client name problem": "problema con el nombre del cliente",
    "commentary": "comentario",
    "details hidden here because they contain a protected word; run this client's report on its own (python -m servicebrief.report) to see them masked": (
        "detalles ocultos aquí porque contienen una palabra protegida; genere el informe de este cliente por separado "
        "(python -m servicebrief.report) para verlos enmascarados"
    ),
    "drafted by a cloud model (Claude)": "redactado por un modelo en la nube (Claude)",
    "drafted by a local model": "redactado por un modelo local",
    "figure mismatch": "discrepancia de cifras",
    "fixed rules, no AI": "reglas fijas, sin IA",
    "gives the same file name ({slug}) as {other}; not built, so neither is overwritten": (
        "da el mismo nombre de archivo ({slug}) que {other}; no se ha generado, para no sobrescribir ninguno"
    ),
    "history problem": "problema con el historial",
    "in business hours ({hours}, public holidays excluded) for {priorities}": (
        "en horario laboral ({hours}, sin días festivos) para {priorities}"
    ),
    "leak hit": "hallazgo del control de datos personales",
    "missing SLA settings": "falta la configuración SLA",
    "missing data": "faltan datos",
    "more than one SLA settings file names this client: {files}": (
        "más de un archivo de configuración SLA nombra a este cliente: {files}"
    ),
    "more than one branding file names this client: {files}": (
        "más de un archivo de imagen de marca nombra a este cliente: {files}"
    ),
    "more than one notes file for {month}: {files}": "más de un archivo de notas para {month}: {files}",
    "no SLA folder given (--sla-dir)": "no se ha indicado la carpeta SLA (--sla-dir)",
    "no SLA settings file in the SLA folder names this client": (
        "ningún archivo de configuración SLA de la carpeta SLA nombra a este cliente"
    ),
    "no branding file for this client (the default look is used)": (
        "no hay archivo de imagen de marca para este cliente (se usa el diseño estándar)"
    ),
    "no figures": "sin cifras",
    "no hours for this client in {month} in the hours file": (
        "no hay horas de este cliente en {month} en el archivo de horas"
    ),
    "no service manager's notes for {month}": "no hay notas del responsable del servicio para {month}",
    "no tickets for this client in the export": "no hay tickets de este cliente en la exportación",
    "no tickets opened, resolved or open in {month}": "no hay tickets abiertos, resueltos ni pendientes en {month}",
    "none: the boxes are left for the service manager to fill": (
        "ninguno: los recuadros quedan para que los rellene el responsable del servicio"
    ),
    "not built: the run stopped ({why})": "no generado: la ejecución se ha detenido ({why})",
    "not provided": "no indicado",
    "not provided (the export has no SLA flags and no SLA settings were given to work them out)": (
        "no indicado (la exportación no tiene marcas de SLA y no se ha facilitado una configuración SLA para "
        "calcularlas)"
    ),
    "notes problem": "problema con las notas",
    "nothing left this computer": "nada ha salido de este ordenador",
    "over 30 days": "más de 30 días",
    "sent to Anthropic's Claude API: the figures table (figures with their labels, ticket type, channel and priority names); no client name, team names, people or ticket text": (
        "enviado a la API de Claude de Anthropic: la tabla de cifras (las cifras con sus etiquetas y los nombres de "
        "tipos de ticket, canales y prioridades); ni el nombre del cliente, ni nombres de equipos, ni personas, ni "
        "texto de tickets"
    ),
    "sent to {host}: the figures table only": "enviado a {host}: solo la tabla de cifras",
    "small": "pocos",
    "small sample": "muestra pequeña",
    "small, below": "pocos, por debajo",
    "the client name matches a name on the names list; if it is a company word, not a person, confirm it with --allow": (
        "el nombre del cliente coincide con un nombre de la lista de nombres; si es una palabra de empresa y no una "
        "persona, confírmela con --allow"
    ),
    "the model's commentary could not be used ({why}); fixed sentences used": (
        "no se ha podido usar el comentario del modelo ({why}); se han usado frases fijas"
    ),
    "under 1 day": "menos de 1 día",
    "unexpected fault": "fallo inesperado",
    "worked out from the ticket times and this client's SLA settings": (
        "calculado a partir de los tiempos de los tickets y la configuración SLA de este cliente"
    ),
    "{file}: does not start with 'Client: <name>' and 'Month: YYYY-MM'": (
        "{file}: no empieza por 'Client: <name>' y 'Month: YYYY-MM'"
    ),
    '{file}: has no client = "..." line': '{file}: no tiene ninguna línea client = "..."',
    "{file}: not UTF-8 text": "{file}: no es texto UTF-8",
    "{file}: not a readable branding file ({error})": "{file}: no es un archivo de imagen de marca legible ({error})",
    "{file}: not a readable settings file ({error})": "{file}: no es un archivo de configuración legible ({error})",
    "{n} commentary sentence(s) removed by the number check (listed at the end of the internal copy)": (
        "frases del comentario eliminadas por el control de cifras: {n} (listadas al final de la copia interna)"
    ),
    "{n} open ticket(s) are in the oldest age bucket ({bucket}).": (
        "Tickets pendientes en el grupo de mayor antigüedad ({bucket}): {n}."
    ),
    "{num} of {den}": "{num} de {den}",
    "{num} of {den} (small sample)": "{num} de {den} (muestra pequeña)",
    "{pct} ({num} of {den})": "{pct} ({num} de {den})",
    "{pct} below": "{pct}, por debajo",
    "{rate} of resolved tickets were reassigned (40% or more).": (
        "Se reasignó el {rate} de los tickets resueltos (40 % o más)."
    ),
    '{section}: "{sentence}" - removed: {reasons}': '{section}: "{sentence}" - eliminada: {reasons}',
    # The common format's ticket types and channels (ticket_format.py), shown in tables and commentary
    "incident": "Incidencia",
    "request": "Solicitud",
    "change": "Cambio",
    "problem": "Problema",
    "phone": "Teléfono",
    "email": "Correo electrónico",
    "portal": "Portal",
    "chat": "Chat",
    "walk-in": "En persona",
    "monitoring": "Monitorización",
    "other": "Otro",
    "Resolution SLA met is {rate}, below the target of {target}.": (
        "El SLA de resolución cumplido es del {rate}, por debajo del objetivo del {target}."
    ),
    "Response SLA met is {rate}, below the target of {target}.": (
        "El SLA de respuesta cumplido es del {rate}, por debajo del objetivo del {target}."
    ),
    "{pr} resolution SLA met is {rate}, below the {pr} target of {target}.": (
        "El SLA de resolución cumplido de {pr} es del {rate}, por debajo del objetivo de {pr} del {target}."
    ),
    "{pr} response SLA met is {rate}, below the {pr} target of {target}.": (
        "El SLA de respuesta cumplido de {pr} es del {rate}, por debajo del objetivo de {pr} del {target}."
    ),
    "No figures for {months} (between {before} and {after}).": (
        "Sin cifras de {months} (entre {before} y {after})."
    ),
    "Open tickets at the end of {before} were {end} in that month's figures, but {start} at the start of {after} "
    "(the exports differ: tickets changed or missing between them).": (
        "Tickets pendientes al final de {before}: {end} según las cifras de ese mes, pero {start} al inicio de {after} "
        "(las exportaciones difieren: hay tickets modificados o que faltan entre ambas)."
    ),
    # Where the hours go
    "Where the hours go": "En qué se va el tiempo",
    "Elapsed time is how long tickets stayed open, from opened to resolved, in calendar time including nights and "
    "waiting. It shows how long requesters waited, not how many hours staff worked.": (
        "El tiempo transcurrido es el tiempo que los tickets estuvieron abiertos, desde la apertura hasta la "
        "resolución, en tiempo natural, incluidas las noches y las esperas. Muestra cuánto esperaron los "
        "solicitantes, no cuántas horas trabajó el personal."
    ),
    "No tickets were resolved in {month}, so there is no elapsed time to show.": (
        "En {month} no se resolvió ningún ticket, por lo que no hay tiempo transcurrido que mostrar."
    ),
    "Share of elapsed time and of tickets by category, {month}": (
        "Porcentaje del tiempo transcurrido y de los tickets por categoría, {month}"
    ),
    "The {n} categories with the most elapsed time held {tickets} of the tickets resolved in {month} and {hours} of "
    "their elapsed time.": (
        "Las {n} categorías con más tiempo transcurrido reunieron el {tickets} de los tickets resueltos en {month} y "
        "el {hours} de su tiempo transcurrido."
    ),
    "Elapsed time by category (tickets resolved in {month})": (
        "Tiempo transcurrido por categoría (tickets resueltos en {month})"
    ),
    "Category": "Categoría",
    "Share of tickets": "% de los tickets",
    "Elapsed hours": "Horas transcurridas",
    "Share of elapsed time": "% del tiempo transcurrido",
    "Median (hours)": "Mediana (horas)",
    "All other categories": "Resto de categorías",
    "under {pct}": "menos del {pct}",
    "Quick and long tickets": "Tickets rápidos y largos",
    "Count": "Número",
    "Resolved in under 1 hour": "Resueltos en menos de 1 hora",
    "Open 72 hours or more": "Abiertos 72 horas o más",
    "The cost of reassignment": "El coste de las reasignaciones",
    "Reassignment counts are not provided in the export, so this cannot be shown.": (
        "La exportación no incluye el número de reasignaciones, por lo que esto no se puede mostrar."
    ),
    "Not reassigned": "No reasignados",
    "Median elapsed time (hours)": "Tiempo transcurrido mediano (horas)",
    "Running total of elapsed time": "Tiempo acumulado",
    "Share": "Porcentaje",
    "Median elapsed time and resolution SLA, reassigned or not, {month}": (
        "Tiempo mediano y SLA de resolución, con y sin reasignación, {month}"
    ),
    "Reassigned and not reassigned tickets": "Tickets reasignados y no reasignados",
    "{n} resolved tickets without a reassignment count are left out here.": (
        "Aquí se excluyen {n} tickets resueltos sin dato de reasignaciones."
    ),
    "Automate next (internal)": "Qué automatizar a continuación (interno)",
    "A fixed rule, not AI: a category with at least {min} resolved tickets is a candidate for automation when its "
    "median elapsed time is under {slow} hours and fewer than {breach} of its tickets breached the resolution SLA. "
    "Otherwise it needs a person. Check each candidate before offering it.": (
        "Una regla fija, no IA: una categoría con al menos {min} tickets resueltos es candidata a automatización "
        "cuando su tiempo transcurrido mediano es inferior a {slow} horas y menos del {breach} de sus tickets "
        "incumplieron el SLA de resolución. En caso contrario necesita una persona. Revise cada candidata antes de "
        "ofrecerla."
    ),
    "Automation candidates by category (most elapsed time first)": (
        "Candidatas a automatización por categoría (primero las de más tiempo transcurrido)"
    ),
    "Resolution SLA breached": "SLA de resolución incumplido",
    "Label": "Clasificación",
    "candidate for automation": "candidata a automatización",
    "needs a person (assisted)": "necesita una persona (asistida)",
    "too few to judge": "muy pocos para valorar",
    "fast, but SLA not known": "rápida, pero SLA desconocido",
    "{n} smaller categories are not listed; the totals below include them.": (
        "No se listan {n} categorías más pequeñas; los totales de abajo las incluyen."
    ),
    "No category is a candidate for automation this month.": (
        "Este mes ninguna categoría es candidata a automatización."
    ),
    "Candidates: {tickets} tickets ({tshare} of the month's resolved tickets) and {hshare} of the elapsed time.": (
        "Candidatas: {tickets} tickets ({tshare} de los tickets resueltos del mes) y {hshare} del tiempo transcurrido."
    ),
    "If part of the candidates' tickets were automated": "Si se automatizara una parte de los tickets candidatos",
    "Share automated": "Parte automatizada",
    "Tickets fewer": "Tickets menos",
    "Elapsed hours fewer": "Horas transcurridas menos",
    "Share of all elapsed time": "% de todo el tiempo transcurrido",
    "Elapsed time, not staff hours: the saving in staff time is smaller and has to be checked with the team.": (
        "Es tiempo transcurrido, no horas de personal: el ahorro de tiempo de trabajo es menor y hay que "
        "comprobarlo con el equipo."
    ),
    # PowerPoint copies (slides.py)
    "{title} (continued)": "{title} (continuación)",
    "PowerPoint problem": "Problema con PowerPoint",
    "The Word copies were fine but the PowerPoint copy failed a check; see the details. Nothing was kept for this "
    "client: run it again, or without --pptx.":
        "Las copias en Word estaban bien, pero la copia en PowerPoint no ha superado una comprobación; vea los "
        "detalles. No se ha guardado nada de este cliente: ejecútelo de nuevo, o sin --pptx.",
}


# ----------------------------------------------------------------------------------------------------------------
# Model system instructions in Spanish. The number check is strict for Spanish (numcheck_es.py): it removes any
# sentence with a word or form it cannot verify, so the instructions ask for narrow, plain wording.

SYSTEM_ES = """Usted escribe comentarios breves en español de España para un informe mensual de servicio de TI que un responsable del servicio revisa y envía.
Recibe una tabla de cifras por cada sección del informe. Para cada sección escriba de una a tres frases sencillas en español que digan lo que muestran las cifras. Reglas:
- Escriba en español de España y use el formato numérico 1.416 y 85,3 % (coma decimal, punto de millares).
- Use únicamente números de la tabla, exactamente como aparecen o redondeados a menos decimales. No calcule nunca un número nuevo (ni sumas, ni diferencias, ni porcentajes): toda variación que puede mencionar ya está en la tabla.
- Escriba todos los números en cifras. No use fracciones ni múltiplos (la mitad, un tercio, el doble).
- Si menciona una variación, diga su sentido con palabras (más, menos, subió, bajó, aumentó, disminuyó) y haga que coincida con el signo.
- Una sola magnitud por frase o por cada parte separada con "y". Diga "tickets abiertos" para los tickets nuevos y "tickets pendientes" para los que siguen sin resolver. Diga siempre "SLA de resolución" o "SLA de respuesta".
- Para el mes anterior diga "el mes anterior". Para los objetivos diga "por debajo de su objetivo", "por encima de su objetivo" o "cumplió su objetivo".
- Use frases muy sencillas y vocabulario corriente; un verificador automático elimina las frases que no puede comprobar.
- Sin fechas ni nombres de meses, sin nombres de personas, equipos o del cliente, sin suposiciones sobre las causas, sin recomendaciones.
- Se pueden nombrar las prioridades (P1 a P4), los tipos de ticket y los canales.
- Si una sección no tiene cifras, devuelva una cadena vacía para ella."""


# ----------------------------------------------------------------------------------------------------------------
# Fact labels (facts.py) built from stems, suffixes and patterns

_LABEL_STEMS: dict[str, str] = {
    "Tickets opened": "Tickets abiertos",
    "Tickets resolved": "Tickets resueltos",
    "Open tickets at month end": "Tickets pendientes al final del mes",
    "Open tickets at month start": "Tickets pendientes al inicio del mes",
    "Resolution SLA met": "SLA de resolución cumplido",
    "Response SLA met": "SLA de respuesta cumplido",
    "First contact resolution": "Resolución en el primer contacto",
    "Reopened": "Tickets reabiertos",
    "Reassigned": "Tickets reasignados",
    "Median resolution time": "Tiempo mediano de resolución",
    "Booked hours": "Horas imputadas",
    "Planned hours": "Horas planificadas",
    "Overtime hours": "Horas extra",
    "Vacation days": "Días de vacaciones",
    "Sick days": "Días de enfermedad",
    "Public holiday days": "Días festivos",
}

# Longest suffixes first so a shorter suffix never matches inside a longer one.
_LABEL_SUFFIXES: tuple[tuple[str, str], ...] = (
    (", change on last month (percentage points)", ", variación respecto al mes anterior (puntos porcentuales)"),
    (", this month: tickets it is worked out from", ", este mes: tickets sobre los que se calcula"),
    (", this month: tickets that count", ", este mes: tickets que cuentan"),
    (", percent change on last month", ", variación porcentual respecto al mes anterior"),
    (", change on last month (hours)", ", variación respecto al mes anterior (horas)"),
    (", year view total (percent)", ", total de la vista anual (porcentaje)"),
    (", this month (percent)", ", este mes (porcentaje)"),
    (", last month (percent)", ", mes anterior (porcentaje)"),
    (", change on last month", ", variación respecto al mes anterior"),
    (", this month (hours)", ", este mes (horas)"),
    (", last month (hours)", ", mes anterior (horas)"),
    (", year view total", ", total de la vista anual"),
    (", this month", ", este mes"),
    (", last month", ", mes anterior"),
    (", all teams", ", todos los equipos"),
)

_FIXED_LABELS: dict[str, str] = {
    "Number of priorities": "Número de prioridades",
    "Open tickets at month end": "Tickets pendientes al final del mes",
    "Open tickets, month end compared with month start": (
        "Tickets pendientes, final del mes comparado con el inicio del mes"
    ),
    "Open tickets, percent change from month start to month end": (
        "Tickets pendientes, variación porcentual del inicio al final del mes"
    ),
    "Resolution SLA target, all priorities (percent)": (
        "Objetivo del SLA de resolución, todas las prioridades (porcentaje)"
    ),
    "Response SLA target, all priorities (percent)": (
        "Objetivo del SLA de respuesta, todas las prioridades (porcentaje)"
    ),
    "Months with figures in the year view": "Meses con cifras en la vista anual",
    "Months without figures": "Meses sin cifras",
    "Overtime as a share of booked hours (percent)": "Horas extra como parte de las horas imputadas (porcentaje)",
}

_RE_PRIO_STEM = re.compile(r"^(.+), priority (P[1-4])$")
_RE_TYPE_CHANNEL = re.compile(r"^Tickets opened, (type|channel) (.+)$")
_RE_SLA_TARGET_PRIO = re.compile(r"^(Resolution|Response) SLA target, priority (P[1-4]) \(percent\)$")
_RE_TIME_TARGET_PRIO = re.compile(r"^(Respond|Resolve) within, priority (P[1-4]) \(hours\)$")
_RE_AGED = re.compile(r"^Open tickets aged (.+)$")
_RE_YEAR_MONTH_COUNT = re.compile(r"^(Tickets opened|Tickets resolved) in (\d{4}-\d{2})$")
_RE_YEAR_MONTH_SLA = re.compile(r"^Resolution SLA met in (\d{4}-\d{2}) \(percent\)$")
_AGEING = ("under 1 day", "1-3 days", "3-7 days", "7-30 days", "over 30 days")


def _translate_stem(stem: str) -> str | None:
    if stem in _LABEL_STEMS:
        return _LABEL_STEMS[stem]
    m = _RE_PRIO_STEM.fullmatch(stem)
    if m and m.group(1) in _LABEL_STEMS:
        return f"{_LABEL_STEMS[m.group(1)]}, prioridad {m.group(2)}"
    return None


def label_es(label: str) -> str:
    """Spanish form of any fact label produced by facts.py; raises KeyError on an unknown label."""
    if label in _FIXED_LABELS:
        return _FIXED_LABELS[label]

    for suffix_en, suffix_es in _LABEL_SUFFIXES:
        if label.endswith(suffix_en):
            stem = _translate_stem(label[: -len(suffix_en)])
            if stem is not None:
                return stem + suffix_es
            break

    m = _RE_TYPE_CHANNEL.fullmatch(label)
    if m:
        kind = "tipo" if m.group(1) == "type" else "canal"
        value = ES.get(m.group(2), m.group(2)) if m.group(2) in _data_words() else m.group(2)
        return f"Tickets abiertos, {kind} {value}"

    m = _RE_SLA_TARGET_PRIO.fullmatch(label)
    if m:
        kind = "resolución" if m.group(1) == "Resolution" else "respuesta"
        return f"Objetivo del SLA de {kind}, prioridad {m.group(2)} (porcentaje)"

    m = _RE_TIME_TARGET_PRIO.fullmatch(label)
    if m:
        kind = "Responder en" if m.group(1) == "Respond" else "Resolver en"
        return f"{kind}, prioridad {m.group(2)} (horas)"

    m = _RE_AGED.fullmatch(label)
    if m and m.group(1) in _AGEING:
        return f"Tickets pendientes, antigüedad {ES[m.group(1)]}"

    m = _RE_YEAR_MONTH_COUNT.fullmatch(label)
    if m:
        return f"{_LABEL_STEMS[m.group(1)]} en {m.group(2)}"

    m = _RE_YEAR_MONTH_SLA.fullmatch(label)
    if m:
        return f"SLA de resolución cumplido en {m.group(1)} (porcentaje)"

    raise KeyError(f"no Spanish fact label for {label!r}")


def _data_words() -> set[str]:
    """The tool's own ticket types and channels: shown in Spanish; any other value is data and stays as it is."""
    from servicebrief.ticket_format import CHANNELS, TYPES
    return TYPES | CHANNELS | {"not provided"}


# ----------------------------------------------------------------------------------------------------------------
# Number-check and model-fallback reasons (numcheck.py, numcheck_es.py, commentary.py)

_MEASURE_ES: dict[str, str] = {
    "opened": "los tickets abiertos",
    "resolved": "los tickets resueltos",
    "backlog": "los tickets pendientes",
    "sla resolution": "el SLA de resolución",
    "sla response": "el SLA de respuesta",
    "resolution time": "el tiempo de resolución",
    "fcr": "la resolución en el primer contacto",
    "reopened": "los tickets reabiertos",
    "reassigned": "los tickets reasignados",
}


def _kind_es(kind: str) -> str:
    return "resolución" if kind == "resolution" else "respuesta"


def _claim_es(word: str) -> str:
    return "cumplido" if word == "met" else "incumplido"


def _who_es(who: str) -> str:
    return "en conjunto" if who == "overall" else f"para {who}"


def _measure_es(name: str) -> str:
    return _MEASURE_ES.get(name, name)


_REASON_RULES: tuple[tuple[re.Pattern[str], object], ...] = tuple((re.compile(p), f) for p, f in (
    # numcheck_es.py reasons (the first ones are shared with numcheck.py)
    (r"^names a date \((.+)\); dates are not in the figures$",
     lambda m: f"menciona una fecha ({m[1]}); las fechas no están en las cifras"),
    (r"^(.+): a number written in words \(only two to twelve are read\); write it as digits$",
     lambda m: f"{m[1]}: número escrito con letras (solo se leen del dos al doce); escríbalo en cifras"),
    (r"^(.+): a fraction or multiple; write the figure as digits$",
     lambda m: f"{m[1]}: fracción o múltiplo; escriba la cifra en números"),
    (r"^(.+): a word the check cannot verify$", lambda m: f"{m[1]}: palabra que el control no puede verificar"),
    (r"^(.+): a form the check cannot read$", lambda m: f"{m[1]}: forma que el control no puede leer"),
    (r"^(.+): a negation the check cannot verify$", lambda m: f"{m[1]}: negación que el control no puede verificar"),
    (r"^(.+): a target or comparison claim the check cannot read$",
     lambda m: f"{m[1]}: afirmación sobre un objetivo o comparación que el control no puede leer"),
    (r"^(.+): a claim about all or other items that cannot be verified$",
     lambda m: f"{m[1]}: afirmación sobre todos o los demás que no se puede verificar"),
    (r"^more than one measure in one part, so the figures cannot be told apart$",
     lambda m: "más de una magnitud en una misma parte, así que no se puede saber a cuál va cada cifra"),
    (r"^more than one priority, type or channel in one part, so the figures cannot be told apart$",
     lambda m: "más de una prioridad, tipo o canal en una misma parte, así que no se puede saber a cuál va cada cifra"),
    (r"^nothing in this sentence can be checked against the figures$",
     lambda m: "nada de esta frase se puede contrastar con las cifras"),
    (r"^says which way something went, but the check cannot verify it$",
     lambda m: "indica el sentido de una variación que el control no puede verificar"),
    (r"^points both up and down in one part$", lambda m: "indica subida y bajada en una misma parte"),
    (r"^a claim about a target without saying which one \(resolution or response\)$",
     lambda m: "afirma algo sobre un objetivo sin decir cuál (resolución o respuesta)"),
    (r"^says something is the most common, but the figures do not show that$",
     lambda m: "afirma que algo es lo más frecuente, pero las cifras no lo muestran"),
    (r"^says there are no targets, but targets are set$",
     lambda m: "dice que no hay objetivos, pero sí hay objetivos fijados"),
    (r"^says there are too few tickets, but the figures do not show that$",
     lambda m: "dice que hay muy pocos tickets, pero las cifras no lo muestran"),
    (r"^says this is the only month with figures, but it is not$",
     lambda m: "dice que es el único mes con cifras, pero no lo es"),
    (r"^(.+) is not backed by the figures$", lambda m: f"{m[1]} no está respaldado por las cifras"),
    (r"^(.+): a number written in a form that cannot be read$",
     lambda m: f"{m[1]}: número escrito de una forma que no se puede leer"),
    (r"^(.+) is in the figures, but not for what this sentence says$",
     lambda m: f"{m[1]} está en las cifras, pero no para lo que dice esta frase"),
    (r"^(.+) is not in the figures$", lambda m: f"{m[1]} no está en las cifras"),
    (r"^(.+): a change in the wrong direction$", lambda m: f"{m[1]}: variación en sentido contrario"),
    (r"^(.+): a change without saying which way it went$",
     lambda m: f"{m[1]}: variación sin indicar su sentido"),
    (r"^says it went up, but it went from (.+) to (.+)$",
     lambda m: f"dice que subió, pero pasó de {num(m[1], 'es')} a {num(m[2], 'es')}"),
    (r"^says it went down, but it went from (.+) to (.+)$",
     lambda m: f"dice que bajó, pero pasó de {num(m[1], 'es')} a {num(m[2], 'es')}"),
    (r"^says (.+) did not change, but it did$",
     lambda m: f"dice que {_measure_es(m[1])} no ha variado, pero sí ha variado"),
    (r"^says (.+) went up, but it did not$", lambda m: f"dice que {_measure_es(m[1])} ha subido, y no es así"),
    (r"^says (.+) went down, but it did not$", lambda m: f"dice que {_measure_es(m[1])} ha bajado, y no es así"),
    (r"^says the other priorities met their (resolution|response) target, but (.+) did not$",
     lambda m: f"dice que las demás prioridades cumplieron su objetivo de {_kind_es(m[1])}, pero {m[2]} no"),
    (r"^says every priority met its (resolution|response) target, but (.+) did not or had too few tickets to say$",
     lambda m: f"dice que todas las prioridades cumplieron su objetivo de {_kind_es(m[1])}, pero {m[2]} no lo "
               "cumplió o tenía muy pocos tickets para saberlo"),
    (r"^says (.+) (met|missed) its (resolution|response) target, but there are too few tickets to say$",
     lambda m: f"dice que {_who_es(m[1])} el objetivo de {_kind_es(m[3])} se ha {_claim_es(m[2])}, pero hay muy pocos "
               "tickets para saberlo"),
    (r"^says (.+) (met|missed) a (resolution|response) target, but no such target is set$",
     lambda m: f"dice que {_who_es(m[1])} un objetivo de {_kind_es(m[3])} se ha {_claim_es(m[2])}, pero no hay tal "
               "objetivo"),
    (r"^says (.+) (met|missed) its (resolution|response) target, but it (met|missed) it$",
     lambda m: f"dice que {_who_es(m[1])} el objetivo de {_kind_es(m[3])} se ha {_claim_es(m[2])}, pero en realidad "
               f"se ha {_claim_es(m[4])}"),
    (r"^says (.+) is above its (resolution|response) target, but it is not$",
     lambda m: f"dice que {_who_es(m[1])} se está por encima del objetivo de {_kind_es(m[2])}, y no es así"),
    # commentary.py DraftFailed reasons
    (r"^the answer was not readable JSON \((.+)\)$", lambda m: f"la respuesta no era un JSON legible ({m[1]})"),
    (r"^the answer did not have one text per section$", lambda m: "la respuesta no tenía un texto por sección"),
    (r"^the Claude API call failed \((.+)\)$", lambda m: f"la llamada a la API de Claude ha fallado ({m[1]})"),
    (r"^the model declined to answer$", lambda m: "el modelo se ha negado a responder"),
    (r"^the answer was cut off$", lambda m: "la respuesta se ha cortado"),
    (r"^the answer had no text$", lambda m: "la respuesta no tenía texto"),
    (r"^the local model's answer was not in the expected form$",
     lambda m: "la respuesta del modelo local no tenía la forma esperada"),
))


def reason_es(reason: str) -> str:
    """Spanish form of a number-check or model-fallback reason; unknown reasons get ' (en inglés)' added."""
    for pattern, render in _REASON_RULES:
        m = pattern.fullmatch(reason)
        if m is not None:
            return render(m)
    return f"{reason} (en inglés)"
