"""The fixed-rule commentary sentences in Spanish (the Spanish side of commentary._rules_section).

Every sentence here must pass the Spanish number check (numcheck_es.py); one that does not stops the run.
"""
from __future__ import annotations

import re

from servicebrief.commentary import _get, _pct_against, fmt_dec, fmt_int, fmt_pct, fmt_target
from servicebrief.figures import AGEING_BUCKETS, PRIORITIES
from servicebrief.numcheck import Fact
from servicebrief.wording import data_name, tr


def _tickets(v: float) -> str:
    return f"{fmt_int(v, 'es')} {'ticket' if abs(v) == 1 else 'tickets'}"


def _days(v: float) -> str:
    return f"{fmt_dec(v, 0 if float(v).is_integer() else 1, 'es')} {'día' if v == 1 else 'días'}"


def _only_largest(items: list[Fact]) -> Fact | None:
    """The one largest figure; None on a tie or when all are 0 (no "most" is said then)."""
    best = max((f.value for f in items), default=0)
    top = [f for f in items if f.value == best]
    return top[0] if best > 0 and len(top) == 1 else None


def rules_section(section: str, facts: list[Fact]) -> str:
    g = lambda k: _get(facts, k)  # noqa: E731
    d2 = lambda v: fmt_dec(v, 2, "es")  # noqa: E731
    out: list[str] = []
    if section == "summary":
        o, r = g("opened"), g("resolved")
        if o and r:
            out.append(f"Tickets abiertos: {fmt_int(o.value, 'es')}. Tickets resueltos: {fmt_int(r.value, 'es')}.")
        ch, pc = g("opened.change"), g("opened.change_pct")
        if ch:
            if ch.value == 0:
                out.append("Tickets abiertos: los mismos que el mes anterior.")
            else:
                pct = f" ({'+' if ch.value > 0 else '-'}{fmt_pct(pc.value, 'es')})" if pc else ""
                out.append(f"Se {'abrió' if abs(ch.value) == 1 else 'abrieron'} {_tickets(ch.value)} "
                           f"{'más' if ch.value > 0 else 'menos'} que en el mes anterior{pct}.")
        for key, name in (("sla_resolution", "resolución"), ("sla_response", "respuesta")):
            p, pts = g(key), g(key + ".change_pts")
            if not p:
                continue
            tail = ""
            if pts:
                if round(pts.value, 1) == 0:
                    tail = ", sin cambios respecto al mes anterior"
                else:
                    tail = (f", {fmt_dec(pts.value, 1, 'es')} puntos porcentuales "
                            f"{'más' if pts.value > 0 else 'menos'} que el mes anterior")
            out.append(f"El SLA de {name} cumplido fue del {fmt_pct(p.value, 'es')}{tail}.")
        m = g("resolution_hours.median")
        if m:
            out.append(f"El tiempo mediano de resolución fue de {fmt_dec(m.value, 1, 'es')} horas.")
        e = g("backlog_end")
        if e:
            out.append(f"Tickets pendientes al final del mes: {fmt_int(e.value, 'es')}.")
    elif section == "volumes":
        pri = [f for f in facts if re.fullmatch(r"opened\.P[1-4]", f.key)]
        top = _only_largest(pri)
        if top:
            out.append(f"{top.key.split('.')[1]} fue la prioridad con más tickets nuevos "
                       f"({fmt_int(top.value, 'es')}).")
        for kind, start in (("type", "El tipo de ticket más frecuente fue"), ("channel", "El canal más utilizado fue")):
            items = [f for f in facts if f.key.startswith(f"opened.{kind}.")]
            top = _only_largest(items)
            if top:
                out.append(f"{start} {data_name(top.key.split('.', 2)[2], 'es')} ({_tickets(top.value)}).")
    elif section == "service_levels":
        out += _service_levels(facts)
    elif section == "backlog":
        s, e = g("backlog_start"), g("backlog_end")
        if s and e:
            out.append(f"Tickets pendientes al inicio del mes: {fmt_int(s.value, 'es')}. "
                       f"Tickets pendientes al final del mes: {fmt_int(e.value, 'es')}.")
        oldest = AGEING_BUCKETS[-1][0]
        old = g(f"ageing.{oldest}")
        if old and old.value > 0:
            out.append(f"Tickets pendientes en el grupo de mayor antigüedad ({tr(oldest, 'es')}): "
                       f"{fmt_int(old.value, 'es')}.")
    elif section == "year":
        n, o, r = g("year.months"), g("year.opened"), g("year.resolved")
        if n and o and r:
            if n.value == 1:
                out.append("Este es por ahora el único mes con cifras.")
            else:
                out.append(f"En los {fmt_int(n.value, 'es')} meses de la vista anual se abrieron "
                           f"{fmt_int(o.value, 'es')} tickets y se resolvieron {fmt_int(r.value, 'es')}.")
        p = g("year.sla_resolution")
        if p:
            out.append(f"El SLA de resolución cumplido en la vista anual fue del {fmt_pct(p.value, 'es')}.")
        w = g("year.months_without")
        if w:
            out.append(f"Meses sin cifras: {fmt_int(w.value, 'es')}; se muestran como huecos.")
    elif section == "hours":
        b, p = g("booked_hours"), g("planned_hours")
        if b and p:
            out.append(f"Horas imputadas: {d2(b.value)} horas. Horas planificadas: {d2(p.value)} horas.")
        ot, share = g("overtime_hours"), g("overtime_share")
        if ot and share:
            out.append(f"Horas extra: {d2(ot.value)} horas ({fmt_pct(share.value, 'es')} de las horas imputadas).")
        days = [g("vacation_days"), g("sick_days"), g("holiday_days")]
        if all(days):
            v, s, h = days
            out.append(f"Ausencia: {_days(v.value)} de vacaciones, {_days(s.value)} de enfermedad y "
                       f"{_days(h.value)} {'festivo' if h.value == 1 else 'festivos'}.")
    return " ".join(out)


def _service_levels(facts: list[Fact]) -> list[str]:
    """As commentary._service_level_rules: the overall rate against its target, then each priority; a priority with
    too few tickets for a percent is named, never counted as having met its target."""
    g = lambda k: _get(facts, k)  # noqa: E731
    per = [pr for pr in PRIORITIES if g(f"target.resolution.{pr}")]
    overall_t = g("target.resolution")
    if not per and not overall_t:
        return ["No se han indicado objetivos de SLA de resolución para este cliente."]
    out = []
    p = g("sla_resolution")
    if overall_t and p and p.value < overall_t.value:
        out.append(f"El SLA de resolución general fue del {_pct_against(p.value, overall_t.value, 'es')}, por debajo "
                   f"del objetivo del {fmt_target(overall_t.value, 'es')}.")
    below, small = [], []
    for pr in per:
        t, v, den = g(f"target.resolution.{pr}"), g(f"sla_resolution.{pr}"), g(f"sla_resolution.{pr}.den")
        if v is None:
            if den is not None:
                small.append((pr, den))
            continue
        if v.value < t.value:
            below.append(f"El SLA de resolución de {pr} fue del {_pct_against(v.value, t.value, 'es')}, por debajo de "
                         f"su objetivo del {fmt_target(t.value, 'es')}.")
    out += below
    for pr, den in small:
        out.append(f"{pr} tiene muy pocos tickets con dato de SLA de resolución para compararlo con su objetivo "
                   f"({fmt_int(den.value, 'es')}).")
    met = [pr for pr in per if g(f"sla_resolution.{pr}")]
    if met and not below:
        if len(met) == len(per):
            out.append("Todas las prioridades con objetivo cumplieron su objetivo de resolución.")
        elif len(met) + len(small) == len(per):
            out.append("Las demás prioridades con objetivo cumplieron su objetivo de resolución.")
        elif len(met) == 1:  # a priority with no ticket at all: only those with a figure are named
            out.append(f"{met[0]} cumplió su objetivo de resolución.")
        else:
            out.append(f"{', '.join(met[:-1])} y {met[-1]} cumplieron su objetivo de resolución.")
    return out
