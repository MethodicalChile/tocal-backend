"""Motor de reglas normativas laborales para el personal de obra TOCAL.

Implementa las reglas RN-01 a RN-07, calculos de finiquito segun Ley 21.122 y Codigo del Trabajo,
plazos legales de escrituracion (Art. 9) y de pago (Art. 177), alertas de encadenamiento (Art. 159 N 4)
y conversion de montos a palabras en espanol.
"""
from datetime import date, timedelta
from decimal import Decimal
import math

def _round_half_up(val: float) -> int:
    """Redondeo tradicional (half up) coincidente con Math.round de JavaScript y estandares contables."""
    return int(math.floor(float(val) + 0.5))

IMM_DEFAULT = 539000
TASA_SALUD_DEFAULT = 7.0  # Fonasa / Isapre base

# Tasas obligatorias + comision AFP oficiales (vigencia de referencia)
TASAS_AFP = {
    'Capital': 11.44,
    'Cuprum': 11.44,
    'Habitat': 11.27,
    'Modelo': 10.58,
    'PlanVital': 11.16,
    'ProVida': 11.45,
    'Uno': 10.46,
}

# Feriados oficiales en Chile (2026 - 2027) para computo legal
FERIADOS_OFICIALES = {
    date(2026, 1, 1),
    date(2026, 4, 3),
    date(2026, 4, 4),
    date(2026, 5, 1),
    date(2026, 5, 21),
    date(2026, 6, 29),
    date(2026, 7, 16),
    date(2026, 8, 15),
    date(2026, 9, 18),
    date(2026, 9, 19),
    date(2026, 10, 12),
    date(2026, 10, 31),
    date(2026, 11, 1),
    date(2026, 12, 8),
    date(2026, 12, 25),
    date(2027, 1, 1),
    date(2027, 3, 26),
    date(2027, 3, 27),
    date(2027, 5, 1),
    date(2027, 5, 21),
    date(2027, 6, 28),
    date(2027, 7, 16),
    date(2027, 8, 15),
    date(2027, 9, 18),
    date(2027, 9, 19),
    date(2027, 10, 11),
    date(2027, 10, 31),
    date(2027, 11, 1),
    date(2027, 12, 8),
    date(2027, 12, 25),
}


# ==============================================================================
# RN-01: Calculo de Sueldo Base y Gratificacion desde el Liquido
# ==============================================================================

def base_desde_liquido(
    liquido: int,
    afp = 'Habitat',
    salud: str = 'Fonasa',
    imm: int = IMM_DEFAULT,
) -> dict:
    """Calcula el sueldo base y la gratificacion legal a partir del sueldo liquido pactado (RN-01).

    Aplica el tope de gratificacion de 4.75 IMM / 12 (Art. 50 Codigo del Trabajo).
    Permite afp como nombre ('Habitat') o como tasa numerica (11.27).
    """
    if isinstance(afp, (int, float)):
        tasa_afp = float(afp)
        afp_clean = f"{tasa_afp}%"
    else:
        afp_str = str(afp).strip().replace('AFP', '').strip()
        # Busqueda insensible a mayusculas
        tasa_afp = None
        for k, v in TASAS_AFP.items():
            if k.lower() == afp_str.lower():
                tasa_afp = v
                afp_clean = k
                break
        if tasa_afp is None:
            tasa_afp = TASAS_AFP.get('Habitat', 11.27)
            afp_clean = afp_str

    tasa_total = (tasa_afp + TASA_SALUD_DEFAULT) / 100.0

    imponible = float(liquido) / (1.0 - tasa_total)
    tope_gratificacion = 4.75 * float(imm) / 12.0

    base_estimada = imponible / 1.25
    if (base_estimada * 0.25) > tope_gratificacion:
        base_calculada = imponible - tope_gratificacion
    else:
        base_calculada = base_estimada

    sueldo_base = _round_half_up(base_calculada)
    gratificacion = _round_half_up(min(sueldo_base * 0.25, tope_gratificacion))
    imponible_int = sueldo_base + gratificacion
    descuentos = _round_half_up(imponible_int * tasa_total)
    liquido_verificado = imponible_int - descuentos

    return {
        'base': sueldo_base,
        'sueldo_base': sueldo_base,
        'gratificacion': gratificacion,
        'imponible': imponible_int,
        'tope_gratificacion': _round_half_up(tope_gratificacion),
        'descuentos': descuentos,
        'liquido_verificado': liquido_verificado,
        'tasa_descuento_pct': round(tasa_total * 100.0, 2),
        'afp_nombre': afp_clean,
    }


# ==============================================================================
# RN-03: Plazo Legal de Escrituracion (Art. 9 Codigo del Trabajo)
# ==============================================================================

def plazo_escrituracion(
    fecha_ingreso: date,
    modalidad: str,
    duracion_dias: int = None,
    fecha_termino: date = None,
) -> dict:
    """Calcula la fecha limite de escrituracion del contrato de trabajo.

    Regla RN-03:
    - Contrato a plazo: si duracion < 30 dias -> 5 dias corridos; si duracion >= 30 dias -> 15 dias corridos.
      (Contando con ambos dias incluidos si se suministran fechas).
    - Contrato por obra o faena: 5 dias corridos.
    """
    if duracion_dias is None:
        if fecha_termino:
            duracion_dias = (fecha_termino - fecha_ingreso).days + 1
        else:
            duracion_dias = 30

    modalidad_clean = modalidad.lower().strip()
    es_obra = modalidad_clean in ('obra', 'por_obra', 'hito')

    if es_obra or duracion_dias < 30:
        dias_plazo = 5
    else:
        dias_plazo = 15

    # La fecha limite legal se cuenta sumando los dias corridos desde la fecha de ingreso
    fecha_limite = fecha_ingreso + timedelta(days=dias_plazo)

    return {
        'dias': dias_plazo,
        'dias_plazo': dias_plazo,
        'limite': fecha_limite,
        'fecha_limite': fecha_limite,
        'es_obra': es_obra,
        'duracion_dias': duracion_dias,
    }


# ==============================================================================
# RN-07: Plazo Legal de Pago de Finiquito (Art. 177 Codigo del Trabajo)
# ==============================================================================

def limite_pago_finiquito_hab10(
    fecha_termino: date,
    feriados: set = None,
) -> date:
    """Calcula la fecha limite de pago y puesta a disposicion del finiquito.

    Regla RN-07 / Art. 177:
    Son 10 dias habiles contados desde la separacion del trabajador.
    Para el pago del finiquito ante la DT, se cuentan lunes a sabado,
    excluyendo domingos y feriados legales.
    """
    fer_set = feriados if feriados is not None else FERIADOS_OFICIALES
    cur = fecha_termino
    habiles_agregados = 0

    while habiles_agregados < 10:
        cur += timedelta(days=1)
        # 6 = domingo en Python weekday (0=lunes, ..., 6=domingo)
        es_domingo = (cur.weekday() == 6)
        es_feriado = (cur in fer_set)
        if not es_domingo and not es_feriado:
            habiles_agregados += 1

    return cur


# ==============================================================================
# RN-06: Calculo Legal de Finiquito (Vacaciones Proporcionales e Indemnizacion)
# ==============================================================================

def calcular_finiquito_exacto(
    fecha_inicio: date,
    fecha_termino: date,
    modalidad: str,
    sueldo_base: int,
    gratificacion: int = None,
    causal: str = None,
    dias_vacaciones_tomados: float = 0.0,
    feriados: set = None,
    imm: int = IMM_DEFAULT,
) -> dict:
    """Calcula vacaciones proporcionales e indemnizacion por termino de obra con la regla exacta TOCAL.

    Regla RN-06:
    - Feriado proporcional:
      * dias_corridos = (fecha_termino - fecha_inicio).days + 1
      * meses = dias_corridos / 30.0
      * vac_habiles = meses * 1.25
      * Se proyecta dia a dia desde fecha_termino + 1 para contar los dias inhabiles intermedios
        (sabados, domingos y festivos) hasta agotar los dias habiles devengados.
      * Se podan los dias inhabiles que queden al final del calendario proyectado.
      * vac_totales = vac_habiles + vac_inhabiles
      * monto_vacaciones = round(vac_totales * valor_dia)
    - Indemnizacion por obra (Ley 21.122 / Art. 163 inc. 3):
      * Solo aplica para modalidad 'obra' / 'hito' / 'por_obra' si dias_corridos >= 30.
      * meses_indemnizacion = floor(dias / 30) + (1 si resto > 15 sino 0).
      * monto_indemnizacion = round(2.5 * meses_indemnizacion * valor_dia).
    """
    fer_set = feriados if feriados is not None else FERIADOS_OFICIALES
    dias_corridos = max(1, (fecha_termino - fecha_inicio).days + 1)

    if gratificacion is None:
        tope_gratificacion = 4.75 * float(imm) / 12.0
        gratificacion = int(round(min(sueldo_base * 0.25, tope_gratificacion)))

    renta_mensual = sueldo_base + gratificacion
    valor_dia = float(renta_mensual) / 30.0

    meses_dec = dias_corridos / 30.0
    vac_habiles_total = meses_dec * 1.25
    vac_habiles = max(0.0, vac_habiles_total - float(dias_vacaciones_tomados or 0))

    # Proyeccion de calendario para sumar dias inhabiles
    cal = []
    t = fecha_termino
    k = 0
    inh = 0
    full = math.floor(vac_habiles)
    frac = vac_habiles - full

    while k < full or (frac > 0 and k == full):
        t += timedelta(days=1)
        w = t.weekday()  # 5=sabado, 6=domingo
        inhab = (w == 5 or w == 6 or t in fer_set)
        if inhab:
            inh += 1
            cal.append((t, 'i'))
        else:
            if k < full:
                cal.append((t, 'h'))
            else:
                cal.append((t, 'p'))
                break
            k += 1

    # Podar dias inhabiles que caigan al final
    while cal and cal[-1][1] == 'i':
        cal.pop()
        inh -= 1

    vac_totales = vac_habiles + inh
    monto_vacaciones = _round_half_up(vac_totales * valor_dia)

    # Indemnizacion por obra o faena
    modalidad_clean = modalidad.lower().strip()
    es_obra = modalidad_clean in ('obra', 'por_obra', 'hito')
    meses_indemnizacion = 0
    monto_indemnizacion = 0

    if es_obra and dias_corridos >= 30:
        meses_indemnizacion = (dias_corridos // 30) + (1 if (dias_corridos % 30) > 15 else 0)
        monto_indemnizacion = _round_half_up(2.5 * meses_indemnizacion * valor_dia)

    total = monto_vacaciones + monto_indemnizacion
    limite_pago = limite_pago_finiquito_hab10(fecha_termino, fer_set)

    return {
        'dias_trabajados': dias_corridos,
        'renta_mensual': renta_mensual,
        'valor_dia': round(valor_dia, 4),
        'vac_habiles': round(vac_habiles, 3),
        'vac_inhabiles': inh,
        'vac_totales': round(vac_totales, 3),
        'monto_vacaciones': monto_vacaciones,
        'meses_indemnizacion': meses_indemnizacion,
        'monto_indemnizacion': monto_indemnizacion,
        'total': total,
        'total_finiquito': total,
        'fecha_limite_pago': limite_pago,
        'limite_pago': limite_pago,
        'feriado_proporcional': {
            'dias_habiles': round(vac_habiles, 2),
            'dias_inhabiles': inh,
            'dias_totales': round(vac_totales, 2),
            'monto': monto_vacaciones,
        },
        'indemnizacion_obra': {
            'meses_computados': meses_indemnizacion,
            'dias_indemnizacion': round(2.5 * meses_indemnizacion, 1),
            'monto': monto_indemnizacion,
        },
        'causal': causal,
        'calendario_proyectado': [{'fecha': c[0].isoformat(), 'tipo': c[1]} for c in cal],
    }


# ==============================================================================
# RN-05: Alertas de Encadenamiento por RUT (Art. 159 N 4)
# ==============================================================================

def evaluar_alertas_rut(
    contratos_previos: list,
    fecha_referencia: date = None,
) -> list:
    """Evalua alertas de encadenamiento contractual y riesgo de indefinido por RUT en los ultimos 15 meses.

    Retorna una lista de tuplas (nivel, mensaje), donde nivel es 'bad' (critico) o 'warn' (advertencia).
    """
    ref = fecha_referencia or date.today()
    desde_15_meses = ref - timedelta(days=456)

    # Filtrar contratos relevantes de los ultimos 15 meses
    recientes = [
        c for c in contratos_previos
        if c.get('fecha_inicio') and c.get('fecha_inicio') >= desde_15_meses
    ]

    n_plazo = sum(1 for c in recientes if c.get('modalidad') in ('plazo', 'plazo_fijo'))
    n_obra = sum(1 for c in recientes if c.get('modalidad') in ('obra', 'por_obra', 'hito'))
    n_cambio_hito = sum(c.get('num_anexos_hito', 0) for c in recientes)

    obras_vistas = {c.get('obra_id') or c.get('obra_nombre') for c in contratos_previos if c.get('obra_id') or c.get('obra_nombre')}

    alertas = []
    if n_plazo >= 2:
        alertas.append(('bad', f'{n_plazo} contratos a plazo en los ultimos 15 meses (Riesgo legal de contrato indefinido Art. 159 N 4)'))

    if n_obra >= 2:
        alertas.append(('warn', f'{n_obra} contratos por obra sucesivos'))

    if n_cambio_hito > 0:
        alertas.append(('warn', f'{n_cambio_hito} anexo(s) de cambio de hito'))

    if len(obras_vistas) > 1:
        alertas.append(('warn', f'Trabajo previamente en {len(obras_vistas)} obras distintas de TOCAL'))

    return alertas


# ==============================================================================
# Conversion de Montos en Palabras (Espanol chileno)
# ==============================================================================

_UNIDADES = ['', 'un', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve']
_DECENAS_10 = ['diez', 'once', 'doce', 'trece', 'catorce', 'quince', 'dieciseis', 'diecisiete', 'dieciocho', 'diecinueve']
_DECENAS_20 = ['veinte', 'veintiun', 'veintidos', 'veintitres', 'veinticuatro', 'veinticinco', 'veintiseis', 'veintisiete', 'veintiocho', 'veintinueve']
_DECENAS = ['', '', '', 'treinta', 'cuarenta', 'cincuenta', 'sesenta', 'setenta', 'ochenta', 'noventa']
_CENTENAS = ['', 'ciento', 'doscientos', 'trescientos', 'cuatrocientos', 'quinientos', 'seiscientos', 'setecientos', 'ochocientos', 'novecientos']


def _menor_que_mil(n: int) -> str:
    if n == 0:
        return ''
    if n == 100:
        return 'cien'

    c = n // 100
    resto = n % 100
    partes = []

    if c > 0:
        partes.append(_CENTENAS[c])

    if resto > 0:
        if resto < 10:
            partes.append(_UNIDADES[resto])
        elif resto < 20:
            partes.append(_DECENAS_10[resto - 10])
        elif resto < 30:
            partes.append(_DECENAS_20[resto - 20])
        else:
            d = resto // 10
            u = resto % 10
            if u == 0:
                partes.append(_DECENAS[d])
            else:
                partes.append(f'{_DECENAS[d]} y {_UNIDADES[u]}')

    return ' '.join(p for p in partes if p)


def monto_en_palabras(n: int) -> str:
    """Convierte un numero entero en su representacion en palabras en espanol chileno.

    Ejemplos:
    1 -> 'un'
    21 -> 'veintiun'
    100 -> 'cien'
    101 -> 'ciento un'
    1000 -> 'mil'
    21000 -> 'veintiun mil'
    1000000 -> 'un millon'
    1250321 -> 'un millon doscientos cincuenta mil trescientos veintiun'
    505810 -> 'quinientos cinco mil ochocientos diez'
    """
    n = int(round(abs(n)))
    if n == 0:
        return 'cero'

    millones = n // 1000000
    resto_millones = n % 1000000
    miles = resto_millones // 1000
    unidades = resto_millones % 1000

    partes = []

    if millones > 0:
        if millones == 1:
            partes.append('un millon')
        else:
            partes.append(f'{_menor_que_mil(millones)} millones')

    if miles > 0:
        if miles == 1:
            partes.append('mil')
        else:
            partes.append(f'{_menor_que_mil(miles)} mil')

    if unidades > 0:
        partes.append(_menor_que_mil(unidades))

    return ' '.join(p for p in partes if p).strip()
