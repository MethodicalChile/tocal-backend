"""Visión de Dirección: avance, dotación, RDI, EDP, adicionales, prevención y ventas de todas las obras a una fecha de corte."""
from collections import defaultdict
from datetime import date, timedelta

from . import models as m
from .calculations import curve_state, sales_dashboard

# Referencia de dotación: ~1 persona por cada 1.000 UF de contrato.
PERSONAS_POR_UF = 30 / 30000

# Umbral de alerta de incidentes en las últimas 4 semanas.
UMBRAL_INCIDENTES = 3
SEMANAS_VENTANA = 4


def _r(value, places=1):
    return None if value is None else round(float(value), places)


def _curva_principal(obras):
    """La curva de menor orden de cada obra (la general) y sus puntos, en dos consultas."""
    principal = {}
    for c in m.Curva.objects.filter(obra__in=obras).order_by("obra_id", "orden"):
        principal.setdefault(c.obra_id, c)
    puntos = defaultdict(list)
    for p in (
        m.PuntoCurva.objects.filter(curva__in=list(principal.values()))
        .order_by("semana")
        .values("curva_id", "semana", "fecha", "programado", "real", "reprogramado")
    ):
        puntos[p["curva_id"]].append(p)
    return principal, puntos


def _avance(curva, puntos, corte):
    if curva is None:
        return None, None
    hasta = [p for p in puntos if p["fecha"] is None or p["fecha"] <= corte]
    estado = curve_state(hasta, curva.dias_habiles_programa)
    # Lo programado "a hoy" es el último punto programado con fecha <= corte, aunque falte el real.
    prog_hoy = next(
        (p["programado"] for p in reversed(hasta) if p["programado"] is not None), None
    )
    reprog_hoy = next(
        (p["reprogramado"] for p in reversed(hasta) if p.get("reprogramado") is not None), None
    )
    avance = dict(
        real=_r(estado["real"] * 100) if estado else None,
        programado=_r(estado["programado"] * 100) if estado else None,
        programado_al_corte=_r(prog_hoy * 100) if prog_hoy is not None else None,
        reprogramado_al_corte=_r(reprog_hoy * 100) if reprog_hoy is not None else None,
        desvio_pp=_r(estado["variacion"] * 100) if estado else None,
        dias_desvio=estado["dias"] if estado else None,
        semana=estado["semana"] if estado else None,
    )
    serie = dict(
        semanas=[p["semana"] for p in puntos],
        fechas=[p["fecha"].isoformat() if p["fecha"] else None for p in puntos],
        programado=[_r(p["programado"] * 100) if p["programado"] is not None else None for p in puntos],
        real=[_r(p["real"] * 100) if p["real"] is not None and (p["fecha"] is None or p["fecha"] <= corte) else None for p in puntos],
        reprogramado=[_r(p["reprogramado"] * 100) if p.get("reprogramado") is not None else None for p in puntos],
    )
    return avance, serie


def _dotacion(obras, corte):
    """Semanas con fecha_inicio <= corte, con su dotación, agrupadas por obra (una consulta)."""
    filas = defaultdict(list)
    for d in (
        m.Dotacion.objects.filter(semana__obra__in=obras, semana__fecha_inicio__lte=corte)
        .select_related("semana")
        .order_by("semana__numero")
    ):
        filas[d.semana.obra_id].append(d)
    return filas


def _personas(semanas, monto_uf):
    if not semanas:
        return None
    d = semanas[-1]
    tocal = d.personal_operativo + d.personal_adm
    sc = d.personal_sc
    referencia = round(monto_uf * PERSONAS_POR_UF) if monto_uf else None
    return dict(
        semana=d.semana.numero,
        fecha=d.semana.fecha_inicio.isoformat(),
        tocal=tocal,
        subcontrato=sc,
        subcontratos=d.subcontratos,
        total=tocal + sc,
        referencia=referencia,
        brecha=(tocal + sc - referencia) if referencia is not None else None,
        hh_semana=_r(d.hh_operativas + d.hh_adm + d.hh_sc, 0),
    )


def _prevencion(semanas):
    if not semanas:
        return dict(incidentes=0, accidentes=0, dias_perdidos=0, incidentes_ventana=0,
                    accidentes_ventana=0, alerta=False, semanas=[])
    ventana = semanas[-SEMANAS_VENTANA:]
    inc_v = sum(d.incidentes for d in ventana)
    return dict(
        incidentes=sum(d.incidentes for d in semanas),
        accidentes=sum(d.accidentes for d in semanas),
        dias_perdidos=sum(d.dias_perdidos for d in semanas),
        incidentes_ventana=inc_v,
        accidentes_ventana=sum(d.accidentes for d in ventana),
        alerta=inc_v >= UMBRAL_INCIDENTES,
        semanas=[
            dict(semana=d.semana.numero, incidentes=d.incidentes, accidentes=d.accidentes)
            for d in semanas[-12:]
        ],
    )


def _edp(pagos, obra, corte):
    """Solo estados de pago del contrato; los adicionales van aparte."""
    vigentes = [p for p in pagos if (p.fecha is None or p.fecha <= corte) and p.estado != "rechazado"]
    contrato = obra.monto_contractual_uf or 0
    anticipo = obra.anticipo_uf or 0
    cursado = sum(p.monto_uf or 0 for p in vigentes)
    ultimo = max(vigentes, key=lambda p: p.numero, default=None)
    return dict(
        contrato_uf=_r(contrato, 2),
        anticipo_uf=_r(anticipo, 2),
        cursado_uf=_r(cursado, 2),
        por_facturar_uf=_r(max(0.0, contrato - anticipo - cursado), 2),
        pct=_r((anticipo + cursado) / contrato * 100) if contrato else None,
        por_cobrar_uf=_r(sum(p.monto_uf or 0 for p in vigentes if p.estado in ("presentado", "aprobado", "facturado")), 2),
        ultimo=dict(numero=ultimo.numero, periodo=ultimo.periodo, monto_uf=_r(ultimo.monto_uf, 2),
                    estado=ultimo.estado, fecha=ultimo.fecha.isoformat() if ultimo.fecha else None)
        if ultimo else None,
    )


def _adicionales(extras, contrato, corte):
    """Presentados, aprobados (por el monto presentado o por otro), rechazados y su motivo."""
    vigentes = [a for a in extras if a.estado != "borrador" and (a.fecha_presentacion is None or a.fecha_presentacion <= corte)]
    aprobados = [a for a in vigentes if a.estado == "aprobado"]
    rechazados = [a for a in vigentes if a.estado == "rechazado"]
    en_revision = [a for a in vigentes if a.estado == "presentado"]
    recortados = [
        a for a in aprobados
        if a.monto_aprobado_uf is not None and a.monto_uf and abs(a.monto_aprobado_uf - a.monto_uf) > 0.005
    ]
    aprobado_uf = sum((a.monto_aprobado_uf if a.monto_aprobado_uf is not None else a.monto_uf) or 0 for a in aprobados)
    return dict(
        presentados=len(vigentes),
        presentado_uf=_r(sum(a.monto_uf or 0 for a in vigentes), 2),
        aprobados=len(aprobados),
        aprobado_uf=_r(aprobado_uf, 2),
        aprobados_con_otro_monto=len(recortados),
        recorte_uf=_r(sum((a.monto_uf or 0) - (a.monto_aprobado_uf or 0) for a in recortados), 2),
        rechazados=len(rechazados),
        rechazado_uf=_r(sum(a.monto_uf or 0 for a in rechazados), 2),
        en_revision=len(en_revision),
        en_revision_uf=_r(sum(a.monto_uf or 0 for a in en_revision), 2),
        pct_contrato=_r(aprobado_uf / contrato * 100) if contrato else None,
        detalle=[
            dict(
                numero=a.numero,
                descripcion=a.descripcion,
                estado=("aprobado_otro_monto" if a in recortados else a.estado),
                presentado_uf=_r(a.monto_uf, 2),
                aprobado_uf=_r(a.monto_aprobado_uf if a.monto_aprobado_uf is not None else a.monto_uf, 2)
                if a.estado == "aprobado" else None,
                fecha=a.fecha_presentacion.isoformat() if a.fecha_presentacion else None,
                clasificacion=a.clasificacion or None,
                motivo=(a.observaciones or None) if a.estado == "rechazado" or a in recortados else None,
            )
            for a in sorted(vigentes, key=lambda a: a.numero)
        ],
    )


def _rdi(consultas, corte):
    abiertas = [
        q for q in consultas
        if q.fecha_envio and q.fecha_envio <= corte
        and (q.estado != "respondida" or (q.fecha_respuesta and q.fecha_respuesta > corte))
    ]
    dias = [(corte - q.fecha_envio).days for q in abiertas]
    return dict(
        sin_responder=len(abiertas),
        dias_mas_antigua=max(dias, default=0),
        sobre_15_dias=sum(d > 15 for d in dias),
        total=sum(1 for q in consultas if q.fecha_envio and q.fecha_envio <= corte),
    )


def _plazo(obra, curva_puntos, corte):
    termino = obra.termino_contrato
    # Reprogramada si la curva reprogramada se separa de la programada (una copia igual no cuenta).
    reprogramada = any(
        p.get("reprogramado") is not None and p["programado"] is not None
        and abs(p["reprogramado"] - p["programado"]) > 0.001
        for p in curva_puntos
    )
    return dict(
        inicio=obra.inicio_contrato.isoformat() if obra.inicio_contrato else None,
        termino_contrato=termino.isoformat() if termino else None,
        dias_restantes=(termino - corte).days if termino else None,
        reprogramada=reprogramada,
    )


def _semaforo(avance, rdi, prev, adic):
    """Una sola señal por obra, con el motivo en palabras. Rojo manda sobre ámbar."""
    motivos_rojo, motivos_ambar = [], []
    if avance and avance["desvio_pp"] is not None:
        if avance["desvio_pp"] <= -5:
            motivos_rojo.append(f"{abs(avance['desvio_pp']):.1f} pp bajo lo programado")
        elif avance["desvio_pp"] <= -2:
            motivos_ambar.append(f"{abs(avance['desvio_pp']):.1f} pp bajo lo programado")
    if prev["accidentes_ventana"]:
        motivos_rojo.append(f"{prev['accidentes_ventana']} accidente(s) en {SEMANAS_VENTANA} semanas")
    elif prev["alerta"]:
        motivos_ambar.append(f"{prev['incidentes_ventana']} incidentes en {SEMANAS_VENTANA} semanas")
    if rdi["dias_mas_antigua"] > 30:
        motivos_rojo.append(f"RDI sin respuesta hace {rdi['dias_mas_antigua']} días")
    elif rdi["sin_responder"]:
        motivos_ambar.append(f"{rdi['sin_responder']} RDI sin responder")
    if adic["rechazados"]:
        motivos_ambar.append(f"{adic['rechazados']} adicional(es) rechazado(s)")
    if motivos_rojo:
        return dict(nivel="rojo", motivos=motivos_rojo + motivos_ambar)
    if motivos_ambar:
        return dict(nivel="ambar", motivos=motivos_ambar)
    return dict(nivel="verde", motivos=[])


def _ventas(corte):
    filas = list(m.Venta.objects.filter(fecha__year__in=(corte.year, corte.year - 1)).values())
    if not filas:
        return None
    datos = sales_dashboard(filas, corte.year, corte)
    return dict(
        anio=corte.year,
        facturado_uf=_r(datos["total"]["uf"], 0),
        facturado_clp=round(datos["total"]["clp"]),
        mismo_corte_anterior_uf=_r(datos["previous"]["uf"], 0),
        variacion_pct=_r(datos["variation"] * 100) if datos["variation"] is not None else None,
        proyeccion_uf=_r(datos["projection"], 0),
        corte=datos["cutoff"].isoformat(),
    )


def direccion_payload(obras, corte=None, ventas=True):
    corte = corte or date.today()
    obras = list(obras)
    principal, puntos = _curva_principal(obras)
    dot = _dotacion(obras, corte)
    pagos, extras, consultas = defaultdict(list), defaultdict(list), defaultdict(list)
    for p in m.EstadoPago.objects.filter(obra__in=obras):
        pagos[p.obra_id].append(p)
    for a in m.Adicional.objects.filter(obra__in=obras):
        extras[a.obra_id].append(a)
    for q in m.Rdi.objects.filter(obra__in=obras):
        consultas[q.obra_id].append(q)
    informes = defaultdict(list)
    for i in m.Informe.objects.filter(obra__in=obras, estado="borrador").order_by("-fecha_corte"):
        informes[i.obra_id].append(i)

    filas = []
    for o in obras:
        curva = principal.get(o.pk)
        pts = puntos.get(curva.pk, []) if curva else []
        avance, serie = _avance(curva, pts, corte)
        prev = _prevencion(dot.get(o.pk, []))
        rdi = _rdi(consultas.get(o.pk, []), corte)
        adic = _adicionales(extras.get(o.pk, []), o.monto_contractual_uf or 0, corte)
        filas.append(dict(
            id=str(o.pk),
            nombre=o.nombre,
            mandante=o.mandante or o.razon_social or None,
            activa=o.activa,
            plazo=_plazo(o, pts, corte),
            avance=avance,
            curva=serie,
            personas=_personas(dot.get(o.pk, []), o.monto_contractual_uf or 0),
            edp=_edp(pagos.get(o.pk, []), o, corte),
            adicionales=adic,
            rdi=rdi,
            prevencion=prev,
            informes_borrador=[
                dict(id=str(i.pk), titulo=i.titulo, fecha_corte=i.fecha_corte.isoformat() if i.fecha_corte else None)
                for i in informes.get(o.pk, [])[:3]
            ],
            semaforo=_semaforo(avance, rdi, prev, adic),
        ))

    activas = [f for f in filas if f["activa"]]
    personas = [f["personas"] for f in activas if f["personas"]]
    totales = dict(
        obras_activas=len(activas),
        obras_rojo=sum(f["semaforo"]["nivel"] == "rojo" for f in activas),
        obras_ambar=sum(f["semaforo"]["nivel"] == "ambar" for f in activas),
        obras_atrasadas=sum(1 for f in activas if f["avance"] and (f["avance"]["desvio_pp"] or 0) < 0),
        personas_tocal=sum(p["tocal"] for p in personas),
        personas_subcontrato=sum(p["subcontrato"] for p in personas),
        rdi_sin_responder=sum(f["rdi"]["sin_responder"] for f in activas),
        contrato_uf=_r(sum(f["edp"]["contrato_uf"] or 0 for f in activas), 0),
        por_facturar_uf=_r(sum(f["edp"]["por_facturar_uf"] or 0 for f in activas), 0),
        adicionales_presentado_uf=_r(sum(f["adicionales"]["presentado_uf"] or 0 for f in activas), 0),
        adicionales_aprobado_uf=_r(sum(f["adicionales"]["aprobado_uf"] or 0 for f in activas), 0),
        adicionales_rechazados=sum(f["adicionales"]["rechazados"] for f in activas),
        incidentes_ventana=sum(f["prevencion"]["incidentes_ventana"] for f in activas),
        accidentes_ventana=sum(f["prevencion"]["accidentes_ventana"] for f in activas),
        informes_borrador=sum(len(f["informes_borrador"]) for f in activas),
    )
    orden = {"rojo": 0, "ambar": 1, "verde": 2}
    filas.sort(key=lambda f: (not f["activa"], orden[f["semaforo"]["nivel"]], f["nombre"]))
    return dict(
        corte=corte.isoformat(),
        corte_anterior=(corte - timedelta(days=7)).isoformat(),
        referencias=dict(
            personas_por_1000_uf=round(PERSONAS_POR_UF * 1000, 2),
            umbral_incidentes=UMBRAL_INCIDENTES,
            semanas_ventana=SEMANAS_VENTANA,
        ),
        totales=totales,
        obras=filas,
        ventas=_ventas(corte) if ventas else None,
        sin_datos=dict(
            resultado_obra="Costo directo, gastos generales y utilidad por obra: aún no se cargan en el sistema.",
        ),
    )
