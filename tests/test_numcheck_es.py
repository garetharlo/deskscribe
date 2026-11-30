"""The Spanish number check (numcheck_es.py), made-up figures: wrong, swapped and invented numbers, number words,
points, directions, targets and vague claims must all be removed; what cannot be verified never passes."""
import pytest

from servicebrief import commentary as cm
from servicebrief.numcheck import Fact, check_sentence, check_text, split_sentences
from servicebrief.wording_es import reason_es

F = [
    Fact("opened", 275, "count"), Fact("opened.before", 236, "count"), Fact("opened.change", 39, "count_change"),
    Fact("opened.change_pct", 16.525, "change_pct"),
    Fact("resolved", 296, "count"), Fact("resolved.before", 236, "count"), Fact("resolved.change", 60, "count_change"),
    Fact("resolved.change_pct", 25.42, "change_pct"),
    Fact("backlog_end", 25, "count"), Fact("backlog_end.before", 32, "count"),
    Fact("backlog_end.change", -7, "count_change"),
    Fact("sla_resolution", 86.9, "pct"), Fact("sla_resolution.before", 85.1, "pct"),
    Fact("sla_resolution.change_pts", 1.8, "pts"),
    Fact("sla_response", 81.0, "pct"), Fact("sla_response.before", 86.6, "pct"),
    Fact("sla_response.change_pts", -5.6, "pts"),
    Fact("reopened", 4.6, "pct"), Fact("reopened.num", 13, "count"), Fact("reopened.den", 280, "count"),
    Fact("resolution_hours.median", 21.29, "hours"), Fact("resolution_hours.median.before", 22.97, "hours"),
    Fact("resolution_hours.median.change", -1.68, "hours"),
    Fact("opened.P1", 1, "count"), Fact("opened.P2", 16, "count"),
    Fact("opened.channel.email", 91, "count"), Fact("opened.channel.phone", 60, "count"),
    Fact("opened.type.incident", 1416, "count"),
]


def bad(sentence, facts=F, allowed=()):
    why = check_sentence(sentence, facts, "es", allowed)
    assert why, sentence
    for reason in why:
        assert not reason_es(reason).endswith("(en inglés)"), reason


def ok(sentence, facts=F, allowed=()):
    assert check_sentence(sentence, facts, "es", allowed) == [], (sentence, check_sentence(sentence, facts, "es"))


@pytest.mark.parametrize("s", [
    "Se abrieron 275 tickets y se resolvieron 296.",
    "Se abrieron 39 tickets más que en el mes anterior.",
    "Los tickets abiertos subieron un 16,5 % respecto al mes anterior.",
    "Los tickets abiertos aumentaron en 39.",
    "Los tickets resueltos aumentaron en 60.",
    "Los tickets pendientes bajaron de 32 a 25.",
    "Al final del mes había 25 tickets pendientes.",
    "El SLA de resolución cumplido fue del 86,9 %, 1,8 puntos porcentuales más que el mes anterior.",
    "El SLA de resolución subió 1,8 puntos.",
    "El SLA de respuesta bajó 5,6 puntos porcentuales.",
    "El SLA de respuesta fue del 81,0 %, frente al 86,6 % del mes anterior.",
    "El SLA de resolución mejoró 1,8 puntos.",
    "El SLA de respuesta empeoró 5,6 puntos.",
    "El tiempo mediano de resolución fue de 21,3 horas, 1,7 horas menos que el mes anterior.",
    "El mes anterior se abrieron 236 tickets.",
    "Se reabrieron 13 tickets.",
    "P2 tuvo 16 tickets nuevos.",
    "El canal más utilizado fue Correo electrónico (91 tickets).",
    "Se abrieron 1.416 incidencias.",
    "Se abrieron 1 416 incidencias.",
    "Se abrieron 1416 incidencias.",
    "Se abrieron alrededor de 270 tickets.",
    "Se resolvieron casi 300 tickets.",
])
def test_true_sentences_pass(s):
    ok(s)


@pytest.mark.parametrize("s", [
    # wrong and invented numbers
    "Se abrieron 276 tickets.",
    "Se abrieron 999 tickets.",
    "El SLA de resolución fue del 87,9 %.",
    "Se abrieron 275,5 tickets.",
    "Se abrieron 1,416 incidencias.",          # one point four one six
    "El SLA de resolución fue del 86.9 %.",    # the English decimal point
    "Se abrieron 275 tickets, 12 de ellos urgentes.",
    "Se abrieron 14.16 incidencias.",
    # swapped
    "Se abrieron 296 tickets y se resolvieron 275.",
    "Se resolvieron 275 tickets.",
    "Los tickets resueltos aumentaron en 39.",
    "Los tickets resueltos subieron un 16,5 %.",
    "P1 tuvo 16 tickets nuevos.",
    "P1 y P2 tuvieron 16 y 1 tickets nuevos.",
    "El canal más utilizado fue Teléfono (91 tickets).",
    "El canal más utilizado fue Teléfono (60 tickets).",
    "El SLA de resolución fue del 85,1 %, frente al 86,9 % del mes anterior.",
    "El SLA de resolución fue del 81,0 %.",
    "El SLA de respuesta fue del 86,9 %.",
    "El SLA de resolución fue del 86,9 %, y el de respuesta del 86,9 %.",
    "El tiempo mediano de resolución fue de 22,97 horas.",
    "Se abrieron 236 tickets.",
    "Al final del mes había 32 tickets pendientes.",
    "Al final del mes había 275 tickets abiertos.",
    "Se abrieron 25 tickets.",
    "El mes anterior se abrieron 275 tickets.",
    "Se abrieron 275 tickets en el mes anterior.",
    "Los tickets pendientes eran 91.",
    "Hubo 280 tickets reabiertos.",
    "Se abrieron 275 incidencias.",           # incidents are one type, not all tickets
    "Se resolvieron 275 de los tickets abiertos.",
])
def test_wrong_swapped_invented(s):
    bad(s)


@pytest.mark.parametrize("s", [
    # directions: up/down, more/fewer, subió/bajó and their relatives
    "Se abrieron 39 tickets menos que en el mes anterior.",
    "Los tickets abiertos bajaron en 39.",
    "Los tickets abiertos disminuyeron un 16,5 %.",
    "Los tickets abiertos disminuyeron.",
    "Se abrieron menos tickets que el mes anterior.",
    "Hubo una reducción de 39 tickets abiertos.",
    "Los tickets pendientes aumentaron en 7.",
    "Los tickets pendientes subieron.",
    "Los tickets pendientes pasaron de 25 a 32.",
    "Los tickets pendientes subieron de 32 a 25.",
    "El SLA de resolución bajó 1,8 puntos.",
    "El SLA de respuesta subió 5,6 puntos.",
    "El SLA de respuesta mejoró.",
    "El SLA de resolución empeoró.",
    "El SLA de resolución fue del 86,9 %, 1,8 puntos menos que el mes anterior.",
    "El SLA de resolución fue 1,8 puntos inferior al mes anterior.",
    "El tiempo mediano de resolución subió 1,7 horas.",
    "El tiempo mediano de resolución fue de 21,3 horas, 1,7 horas más que el mes anterior.",
    "El SLA de resolución varió 1,8 puntos.",
    "El SLA de resolución se situó en 1,8 puntos.",           # a change without a direction
    "Se abrieron 275 tickets, sin cambios respecto al mes anterior.",
    "Los tickets abiertos no cambiaron.",
    "Los tickets abiertos se mantuvieron estables.",
    "Los tickets reabiertos aumentaron.",                      # no change figure to prove it
    "P2 tuvo más tickets nuevos que el mes anterior.",
    "Hubo un aumento.",
    "La situación mejoró.",
    "Los tickets abiertos no aumentaron.",
    "Los tickets abiertos subieron y bajaron.",
    "El SLA subió.",                                           # which SLA?
    "Se resolvieron más tickets de los que se abrieron.",
])
def test_directions(s):
    bad(s)


@pytest.mark.parametrize("s", [
    # number words, fractions, multiples, vague quantities
    "Se abrieron doscientos setenta y cinco tickets.",
    "Se abrieron veinte tickets.",
    "Se reabrieron trece tickets.",
    "Se reabrieron veintitrés tickets.",
    "P2 tuvo dieciséis tickets nuevos.",
    "Se abrieron mil tickets.",
    "Se abrieron cientos de tickets.",
    "Se abrieron una docena de tickets.",
    "Se reabrieron tres tickets.",
    "Un solo ticket fue reabierto.",
    "Ningún ticket fue reabierto.",
    "La mitad de los tickets se resolvieron.",
    "Dos tercios de los tickets cumplieron el SLA de resolución.",
    "Los tickets abiertos se duplicaron.",
    "Se abrieron el doble de tickets.",
    "La mayoría de los tickets se resolvieron.",
    "Casi todos los tickets se resolvieron.",
    "Todos los tickets se resolvieron.",
    "La mayor parte de los tickets fueron incidencias.",
    "Se abrieron muchos tickets.",
    "Se abrieron al menos 270 tickets.",
    "Se abrieron 275 tickets o más.",
    "Se abrieron 270-280 tickets.",
    "Se abrieron 275 tickets ↑.",
    "Se abrieron ¾ de los tickets.",
    "Se abrieron 275 tickets, gracias a una migración.",
    "El equipo hizo un trabajo excelente.",
    "El servicio fue estable.",
    "Se abrieron 275 tickets, el máximo histórico.",
    "Se abrirán 275 tickets.",
    "El 15 de octubre se abrieron 275 tickets.",
    "El 15/10 se abrieron 275 tickets.",
    "En 2026 se abrieron 275 tickets.",
    "En septiembre se abrieron 275 tickets.",
    "Se abrieron 275 tickets en la vista anual.",
    "Se imputaron 275 horas.",
    "Hubo 275.",
    "¿Se abrieron 275 tickets?",
])
def test_cannot_verify_means_removed(s):
    bad(s)


@pytest.mark.parametrize("word, number", [("dos", 2), ("tres", 3), ("once", 11), ("doce", 12)])
def test_small_number_words_are_read_and_checked(word, number):
    facts = [Fact("opened", number, "count")]
    ok(f"Se abrieron {word} tickets.", facts)
    bad(f"Se abrieron {word} tickets.", [Fact("opened", number + 1, "count")])


def test_one_ticket_and_no_ticket_are_checked():
    ok("Se abrió un ticket.", [Fact("opened", 1, "count")])
    bad("Se abrió un ticket.", [Fact("opened", 5, "count")])
    levels = [Fact("priorities", 4, "count")]  # the service levels section, with no target set
    ok("No se han indicado objetivos SLA para este cliente.", levels)
    bad("No se han indicado objetivos SLA para este cliente.", levels + [Fact("target.response", 90.0, "pct")])
    # other sections never hold target facts, so their absence there proves nothing
    bad("No se han indicado objetivos SLA para este cliente.", [Fact("opened", 5, "count")])
    bad("No se han indicado objetivos SLA para este cliente.", levels + [Fact("opened.P1", 5, "count")])
    bad("Ningún ticket se reabrió.", [Fact("reopened.num", 13, "count")])


TARGETS = [Fact("sla_resolution", 86.9, "pct"), Fact("target.resolution", 90.0, "pct"),
           Fact("sla_resolution.P2", 75.0, "pct"), Fact("target.resolution.P2", 90.0, "pct"),
           Fact("sla_resolution.P1.num", 0, "count"), Fact("sla_resolution.P1.den", 2, "count"),
           Fact("target.resolution.P1", 95.0, "pct"),
           Fact("sla_resolution.P3", 90.5, "pct"), Fact("target.resolution.P3", 85.0, "pct")]


@pytest.mark.parametrize("s", [
    "El SLA de resolución fue del 86,9 %, por debajo del objetivo del 90 %.",
    "El SLA de resolución de P2 fue del 75,0 %, por debajo de su objetivo del 90 %.",
    "El SLA de resolución de P3 fue del 90,5 %, por encima de su objetivo del 85 %.",
    "P3 cumplió su objetivo de resolución.",
    "P2 no cumplió su objetivo de resolución.",
    "P1 tiene muy pocos tickets con dato de SLA de resolución para compararlo con su objetivo (2).",
])
def test_true_target_claims(s):
    ok(s, TARGETS)


@pytest.mark.parametrize("s", [
    "El SLA de resolución fue del 86,9 %, por encima del objetivo del 90 %.",
    "El SLA de resolución cumplió el objetivo.",
    "El SLA de resolución alcanzó su objetivo.",
    "P2 cumplió su objetivo de resolución.",
    "P3 no cumplió su objetivo de resolución.",
    "P3 incumplió su objetivo de resolución.",
    "P1 cumplió su objetivo de resolución.",                  # too few tickets to say
    "P4 cumplió su objetivo de resolución.",                  # no target
    "P2 y P3 cumplieron su objetivo de resolución.",
    "Todas las prioridades con objetivo cumplieron su objetivo de resolución.",
    "Las demás prioridades con objetivo cumplieron su objetivo de resolución.",
    "P3 cumplió su objetivo.",                                # resolution or response?
    "El SLA de resolución de P3 fue del 85 %, por encima de su objetivo.",   # 85 % is the target, not the figure
    "El SLA de resolución de P2 fue del 90 %.",
    "El SLA de resolución fue del 90 %.",
    "El SLA de resolución de P3 no está por encima de su objetivo.",
    "El SLA de resolución de P3 quedó por encima de lo previsto.",
    "P3 superó las expectativas.",
    "P1 tiene muy pocos tickets con dato de SLA de resolución para compararlo con su objetivo (3).",
    "P3 tiene muy pocos tickets con dato de SLA de resolución para compararlo con su objetivo (2).",
    "El SLA de respuesta fue del 86,9 %, por debajo del objetivo del 90 %.",
])
def test_false_target_claims(s):
    bad(s, TARGETS)


def test_equal_is_met_but_not_above():
    facts = [Fact("sla_resolution", 90.0, "pct"), Fact("target.resolution", 90.0, "pct")]
    ok("El SLA de resolución cumplió su objetivo.", facts)
    bad("El SLA de resolución superó su objetivo.", facts)


HOURS = [Fact("booked_hours", 1416.25, "hours"), Fact("planned_hours", 1400.0, "hours"),
         Fact("overtime_hours", 5.0, "hours"), Fact("overtime_share", 4.2, "pct"), Fact("vacation_days", 3.0, "days"),
         Fact("sick_days", 1.0, "days"), Fact("holiday_days", 2.0, "days")]


@pytest.mark.parametrize("s, true", [
    ("Horas imputadas: 1.416,25 horas. ", True),
    ("Horas extra: 5,00 horas (4,2 % de las horas imputadas).", True),
    ("Ausencia: 3 días de vacaciones, 1 día de enfermedad y 2 días festivos.", True),
    ("Horas imputadas: 1.400,00 horas.", False),
    ("Horas planificadas: 1.416,25 horas.", False),
    ("Ausencia: 1 día de vacaciones, 3 días de enfermedad y 2 días festivos.", False),
    ("Se imputaron 1.416 horas, menos de las planificadas.", False),
    ("Hubo 3 días de ausencia.", False),
])
def test_hours(s, true):
    (ok if true else bad)(s.strip(), HOURS)


def test_age_group_must_be_the_one_named():
    facts = [Fact("ageing.over 30 days", 4, "count"), Fact("ageing.under 1 day", 9, "count"),
             Fact("backlog_end", 27, "count")]
    allowed = cm.allowed_phrases(None, "es")
    ok("Tickets pendientes en el grupo de mayor antigüedad (más de 30 días): 4.", facts, allowed)
    bad("Tickets pendientes en el grupo de mayor antigüedad (más de 30 días): 9.", facts, allowed)
    bad("Tickets pendientes en el grupo de mayor antigüedad (menos de 1 día): 9.", facts, allowed)
    bad("Tickets pendientes en el grupo de mayor antigüedad: 27.", facts, allowed)


def test_year_view_and_month_start():
    facts = [Fact("year.months", 3, "count"), Fact("year.opened", 85, "count"), Fact("year.resolved", 78, "count")]
    ok("En los 3 meses de la vista anual se abrieron 85 tickets y se resolvieron 78.", facts)
    bad("En los 3 meses de la vista anual se abrieron 78 tickets y se resolvieron 85.", facts)
    bad("En los 2 meses de la vista anual se abrieron 85 tickets y se resolvieron 78.", facts)
    bad("Este es por ahora el único mes con cifras.", facts)
    backlog = [Fact("backlog_start", 20, "count"), Fact("backlog_end", 25, "count"),
               Fact("backlog_end.change", 5, "count_change")]
    ok("Tickets pendientes al inicio del mes: 20.", backlog)
    ok("Los tickets pendientes pasaron de 20 a 25.", backlog)
    bad("Tickets pendientes al inicio del mes: 25.", backlog)
    bad("Tickets pendientes al final del mes: 20.", backlog)
    # this section's change is against month start, not against last month
    bad("Los tickets pendientes aumentaron en 5 respecto al mes anterior.", backlog)


@pytest.mark.parametrize("s", [
    # this month's figures or changes said of last month
    "El mes anterior el SLA de resolución subió 1,8 puntos.",
    "El mes anterior se abrieron 39 tickets más.",
    "En el mes anterior, los tickets abiertos aumentaron.",
    "Al final del mes anterior había 25 tickets pendientes.",
    "El SLA de resolución del mes anterior fue del 86,9 %.",
    "Se abrieron 275 tickets, como el mes anterior.",
    "El mes anterior el canal más utilizado fue Correo electrónico (91 tickets).",
    "En la vista anual el canal más utilizado fue Correo electrónico.",
    # "met the target" slipped in as the rate's name
    "El objetivo de resolución del 90 % se ha cumplido.",
    "El objetivo de resolución del 90 % fue cumplido.",
    "El cumplimiento del objetivo fue del 90 %.",
    # a rate's base said as a count of its own
    "Se reabrió un total de 280 tickets.",
    "El SLA de resolución se mantuvo estable respecto al inicio del mes.",
    "P1 fue la prioridad con menos tickets nuevos (1).",
    "P1 fue la prioridad con más tickets resueltos (1).",
    "Correo electrónico fue el canal con menos tickets (91).",
    "P2 tuvo 16 tickets nuevos, más que P1.",
    "Se abrieron más tickets que en septiembre.",
    "Se abrieron más tickets que lo habitual.",
    "Los tickets abiertos aumentaron respecto a la vista anual.",
    "El objetivo del SLA de resolución subió 1,8 puntos.",
    "El objetivo de resolución mejoró.",
    "Los tickets abiertos subieron poco.",
    "En el primer mes se abrieron 275 tickets.",
    "Solo se abrieron 275 tickets.",
    "Se abrieron 275 tickets, ligeramente más que el mes anterior.",
    "El SLA de resolución es el mejor.",
])
def test_review_cases(s):
    bad(s, F + [Fact("target.resolution", 90.0, "pct")])


@pytest.mark.parametrize("s", [
    "El SLA de resolución del mes anterior fue del 85,1 %.",
    "El SLA de resolución se cumplió en el 86,9 % de los casos.",
    "El cumplimiento del SLA de resolución fue del 86,9 %.",
    "Se reabrieron 13 de 280 tickets.",
    "Se abrieron 275 tickets, más que los 236 del mes anterior.",
    "Se abrieron algo más de 270 tickets.",
])
def test_review_cases_that_are_true(s):
    ok(s)


TIE_OR_NOT = [Fact("opened.P1", 7, "count"), Fact("opened.P2", 7, "count"), Fact("opened.type.incident", 5, "count"),
              Fact("opened.type.request", 5, "count"), Fact("opened.channel.phone", 4, "count"),
              Fact("opened.channel.email", 4, "count")]
MET = [Fact("sla_resolution", 86.0, "pct"), Fact("sla_resolution.P1", 95.0, "pct"),
       Fact("target.resolution.P1", 90.0, "pct"), Fact("sla_resolution.P4", 10.0, "pct")]
MISSED = [Fact("sla_resolution", 95.0, "pct"), Fact("target.resolution", 90.0, "pct"),
          Fact("sla_resolution.P1", 99.0, "pct"), Fact("target.resolution.P1", 95.0, "pct"),
          Fact("sla_resolution.P2", 50.0, "pct"), Fact("target.resolution.P2", 90.0, "pct")]
RATES = [Fact("reopened", 6.0, "pct"), Fact("reopened.num", 6, "count"), Fact("reopened.den", 100, "count"),
         Fact("reopened.before", 4.0, "pct"), Fact("reopened.change_pts", 2.0, "pts"),
         Fact("reassigned", 6.0, "pct"), Fact("reassigned.change_pts", 2.0, "pts"),
         Fact("fcr", 6.0, "pct"), Fact("fcr.change_pts", 2.0, "pts")]
CROSS = [Fact("opened.P1", 3, "count"), Fact("opened.P2", 9, "count"), Fact("opened.channel.email", 9, "count"),
         Fact("opened.channel.phone", 2, "count")]


@pytest.mark.parametrize("s, facts", [
    ("Todos los tickets cumplieron su objetivo de resolución.", MET),
    ("Todas las prioridades cumplieron su objetivo de resolución.", MET),
    ("Las 4 prioridades cumplieron su objetivo de resolución.", MISSED + [Fact("priorities", 4, "count")]),
    ("Las prioridades cumplieron su objetivo de resolución.", MISSED),
    ("Todas las prioridades con objetivo cumplieron su objetivo de resolución.", MISSED),
    ("El pasado mes se abrieron 275 tickets.", F),
    ("En el anterior mes se abrieron 275 tickets.", F),
    ("El mes anterior P2 no cumplió su objetivo de resolución.", MISSED),
    ("El mes anterior P1 cumplió su objetivo de resolución.", MISSED),
    ("En el mes pasado P1 cumplió su objetivo de resolución.", MISSED),
    ("Se reabrieron más tickets que el mes anterior.", RATES),
    ("Se reasignaron más tickets que el mes anterior.", RATES),
    ("Se resolvieron más tickets en el primer contacto que el mes anterior.", RATES),
    ("Los tickets reabiertos aumentaron.", RATES),
    ("El canal más utilizado de P1 fue Correo electrónico (9 tickets).", CROSS),
    ("El canal más utilizado de P1 fue Correo electrónico.", CROSS),
    ("P2 fue la prioridad con más tickets nuevos por Teléfono.", CROSS),
    ("P2 fue la prioridad con más tickets nuevos por Teléfono (9).", CROSS),
    ("El año pasado se abrieron 85 tickets.", [Fact("year.opened", 85, "count"), Fact("opened", 85, "count")]),
    ("Los tickets pendientes bajaron de 32 a 25 y los abiertos de 236 a 275.", F),
    ("Se abrieron 400 tickets, y se resolvieron aún más.",
     [Fact("opened", 400, "count"), Fact("resolved", 296, "count")]),
    ("P1 fue la prioridad con más tickets nuevos (7).", TIE_OR_NOT),
    ("El tipo de ticket más frecuente fue Incidencia (5 tickets).", TIE_OR_NOT),
    ("El canal más utilizado fue Teléfono (4 tickets).", TIE_OR_NOT),
])
def test_independent_check_false_passes(s, facts):
    bad(s, facts)


def test_rules_say_no_most_on_a_tie():
    assert cm.rules_texts({"volumes": TIE_OR_NOT}, "es")["volumes"] == ""


def test_report_sentence_split_and_text():
    assert split_sentences("Fue del 85 %. Índice estable. ¿Y ahora?", "es") == \
        ["Fue del 85 %.", "Índice estable.", "¿Y ahora?"]
    res = check_text("Se abrieron 275 tickets. Se resolvieron 999.", F, "es")
    assert res.kept == "Se abrieron 275 tickets." and len(res.removed) == 1


def test_unknown_reason_is_marked():
    assert reason_es("some new diagnostic") == "some new diagnostic (en inglés)"
