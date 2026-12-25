"""
Pruebas unitarias para reglas de calculo laboral de TOCAL segun casos_prueba.md.
"""

from datetime import date
from django.test import SimpleTestCase

from apps.documents.labor_rules import (
    base_desde_liquido,
    calcular_finiquito_exacto,
    evaluar_alertas_rut,
    limite_pago_finiquito_hab10,
    monto_en_palabras,
    plazo_escrituracion,
)
from apps.documents.template_engine import (
    fecha_corta,
    fecha_larga,
    formato_pesos,
    render_documento,
)


class TestReglasCalculoLaboral(SimpleTestCase):
    """
    Verificacion de RN-01, RN-03, RN-05, RN-06, RN-07 y utilitarios de texto.
    """

    def test_c1_sueldo_base_desde_liquido(self):
        # C1: ProVida, Fonasa, Liquido $650.000 -> Base $637.646, Grat $159.412
        res = base_desde_liquido(650000, 'ProVida', 'Fonasa')
        self.assertEqual(res["base"], 637646)
        self.assertEqual(res["gratificacion"], 159412)
        self.assertEqual(res["imponible"], 797058)

    def test_c2_sueldo_base_desde_liquido(self):
        # C2: Habitat, Fonasa, Liquido $560.000 -> Base $548.146, Grat $137.037
        res = base_desde_liquido(560000, 'Habitat', 'Fonasa')
        self.assertEqual(res["base"], 548146)
        self.assertEqual(res["gratificacion"], 137037)
        self.assertEqual(res["imponible"], 685183)

    def test_c3_sueldo_base_desde_liquido(self):
        # C3: Modelo, Fonasa, Liquido $640.000 -> Base $621.208, Grat $155.302
        res = base_desde_liquido(640000, 'Modelo', 'Fonasa')
        self.assertEqual(res["base"], 621208)
        self.assertEqual(res["gratificacion"], 155302)
        self.assertEqual(res["imponible"], 776510)

    def test_c4_sueldo_base_desde_liquido(self):
        # C4: Capital, Fonasa, Liquido $900.000 -> Base $890.128, Grat $213.354 (tope 4.75 IMM / 12)
        res = base_desde_liquido(900000, 'Capital', 'Fonasa')
        self.assertEqual(res["base"], 890128)
        self.assertEqual(res["gratificacion"], 213354)
        self.assertEqual(res["imponible"], 1103482)

    def test_c5_sueldo_base_desde_liquido(self):
        # C5: Uno, Fonasa, Liquido $480.000 -> Base $465.229, Grat $116.307
        res = base_desde_liquido(480000, 'Uno', 'Fonasa')
        self.assertEqual(res["base"], 465229)
        self.assertEqual(res["gratificacion"], 116307)
        self.assertEqual(res["imponible"], 581536)

    def test_plazos_escrituracion_rn03(self):
        # E1: Plazo, Ingreso 16-12-2026, Duracion 30 dias -> Limite 31-12-2026 (15 dias)
        res_e1 = plazo_escrituracion(date(2026, 12, 16), "plazo", 30)
        self.assertEqual(res_e1["dias"], 15)
        self.assertEqual(res_e1["limite"], date(2026, 12, 31))

        # E2: Plazo, Ingreso 16-12-2026, Duracion 20 dias -> Limite 21-12-2026 (5 dias)
        res_e2 = plazo_escrituracion(date(2026, 12, 16), "plazo", 20)
        self.assertEqual(res_e2["dias"], 5)
        self.assertEqual(res_e2["limite"], date(2026, 12, 21))

        # E3: Obra, Ingreso 14-12-2026, Duracion hito -> Limite 19-12-2026 (5 dias)
        res_e3 = plazo_escrituracion(date(2026, 12, 14), "obra")
        self.assertEqual(res_e3["dias"], 5)
        self.assertEqual(res_e3["limite"], date(2026, 12, 19))

    def test_c1_finiquito_plazo(self):
        # C1: Plazo, 13-11-2026 al 12-12-2026, 30 dias, ProVida $650.000
        sueldo = base_desde_liquido(650000, 'ProVida', 'Fonasa')
        res = calcular_finiquito_exacto(
            fecha_inicio=date(2026, 11, 13),
            fecha_termino=date(2026, 12, 12),
            modalidad="plazo",
            sueldo_base=sueldo["base"],
            gratificacion=sueldo["gratificacion"],
        )
        self.assertEqual(res["dias_trabajados"], 30)
        self.assertEqual(res["feriado_proporcional"]["dias_habiles"], 1.25)
        self.assertEqual(res["feriado_proporcional"]["dias_inhabiles"], 1)
        self.assertEqual(res["feriado_proporcional"]["monto"], 59779)
        self.assertEqual(res["total_finiquito"], 59779)
        self.assertEqual(res["limite_pago"], date(2026, 12, 24))

    def test_c2_finiquito_plazo_con_prorroga(self):
        # C2: Plazo (con prorroga), 20-10-2026 al 21-12-2026, 63 dias, Habitat $560.000
        sueldo = base_desde_liquido(560000, 'Habitat', 'Fonasa')
        res = calcular_finiquito_exacto(
            fecha_inicio=date(2026, 10, 20),
            fecha_termino=date(2026, 12, 21),
            modalidad="plazo",
            sueldo_base=sueldo["base"],
            gratificacion=sueldo["gratificacion"],
        )
        self.assertEqual(res["dias_trabajados"], 63)
        self.assertEqual(res["vac_habiles"], 2.625)
        self.assertEqual(res["feriado_proporcional"]["dias_inhabiles"], 0)
        self.assertEqual(res["feriado_proporcional"]["monto"], 59954)
        self.assertEqual(res["total_finiquito"], 59954)
        self.assertEqual(res["limite_pago"], date(2027, 1, 4))

    def test_c3_finiquito_obra(self):
        # C3: Obra, 01-09-2026 al 18-12-2026, 109 dias, Modelo $640.000
        sueldo = base_desde_liquido(640000, 'Modelo', 'Fonasa')
        res = calcular_finiquito_exacto(
            fecha_inicio=date(2026, 9, 1),
            fecha_termino=date(2026, 12, 18),
            modalidad="obra",
            sueldo_base=sueldo["base"],
            gratificacion=sueldo["gratificacion"],
        )
        self.assertEqual(res["dias_trabajados"], 109)
        self.assertEqual(res["vac_habiles"], 4.542)
        self.assertEqual(res["feriado_proporcional"]["dias_inhabiles"], 5)
        self.assertEqual(res["feriado_proporcional"]["monto"], 246973)
        self.assertEqual(res["indemnizacion_obra"]["meses_computados"], 4)
        self.assertEqual(res["indemnizacion_obra"]["monto"], 258837)
        self.assertEqual(res["total_finiquito"], 505810)
        self.assertEqual(res["limite_pago"], date(2026, 12, 31))

    def test_c4_finiquito_obra_menos_30_dias(self):
        # C4: Obra, menos de 30 dias, 03-08-2026 al 20-08-2026 (18 dias), Capital $900.000
        sueldo = base_desde_liquido(900000, 'Capital', 'Fonasa')
        res = calcular_finiquito_exacto(
            fecha_inicio=date(2026, 8, 3),
            fecha_termino=date(2026, 8, 20),
            modalidad="obra",
            sueldo_base=sueldo["base"],
            gratificacion=sueldo["gratificacion"],
        )
        self.assertEqual(res["dias_trabajados"], 18)
        self.assertEqual(res["vac_habiles"], 0.75)
        self.assertEqual(res["feriado_proporcional"]["monto"], 27587)
        self.assertEqual(res["indemnizacion_obra"]["meses_computados"], 0)
        self.assertEqual(res["indemnizacion_obra"]["monto"], 0)
        self.assertEqual(res["total_finiquito"], 27587)
        self.assertEqual(res["limite_pago"], date(2026, 9, 1))

    def test_c5_finiquito_obra_fraccion_mayor_15_dias(self):
        # C5: Obra, 02-03-2026 al 18-05-2026 (78 dias = 2 meses + 18 dias -> 3 meses)
        # Segun casos_prueba.md, con feriados del prototipo
        feriados_proto = {
            date(2026, 9, 18), date(2026, 9, 19), date(2026, 12, 8),
            date(2026, 12, 25), date(2027, 1, 1), date(2027, 5, 1), date(2027, 5, 21)
        }
        sueldo = base_desde_liquido(480000, 'Uno', 'Fonasa')
        res = calcular_finiquito_exacto(
            fecha_inicio=date(2026, 3, 2),
            fecha_termino=date(2026, 5, 18),
            modalidad="obra",
            sueldo_base=sueldo["base"],
            gratificacion=sueldo["gratificacion"],
            feriados=feriados_proto,
        )
        self.assertEqual(res["dias_trabajados"], 78)
        self.assertEqual(res["vac_habiles"], 3.25)
        self.assertEqual(res["feriado_proporcional"]["monto"], 63000)
        self.assertEqual(res["indemnizacion_obra"]["meses_computados"], 3)
        self.assertEqual(res["indemnizacion_obra"]["monto"], 145384)
        self.assertEqual(res["total_finiquito"], 208384)
        self.assertEqual(res["limite_pago"], date(2026, 5, 29))

    def test_alertas_encadenamiento_rn05(self):
        # A1: 3 contratos a plazo en 15 meses
        historial_a1 = [
            {"fecha_inicio": date(2026, 3, 2), "modalidad": "plazo_fijo", "obra_id": "O1"},
            {"fecha_inicio": date(2026, 5, 4), "modalidad": "plazo_fijo", "obra_id": "O1"},
            {"fecha_inicio": date(2026, 12, 16), "modalidad": "plazo_fijo", "obra_id": "O2"},
        ]
        alertas = evaluar_alertas_rut(historial_a1, fecha_referencia=date(2026, 12, 17))
        niveles = [a[0] for a in alertas]
        self.assertIn("bad", niveles)

    def test_montos_en_palabras(self):
        self.assertEqual(monto_en_palabras(1), "un")
        self.assertEqual(monto_en_palabras(21), "veintiun")
        self.assertEqual(monto_en_palabras(100), "cien")
        self.assertEqual(monto_en_palabras(101), "ciento un")
        self.assertEqual(monto_en_palabras(1000), "mil")
        self.assertEqual(monto_en_palabras(21000), "veintiun mil")
        self.assertEqual(monto_en_palabras(1000000), "un millon")
        self.assertEqual(monto_en_palabras(1250321), "un millon doscientos cincuenta mil trescientos veintiun")
        self.assertEqual(monto_en_palabras(505810), "quinientos cinco mil ochocientos diez")

    def test_plantillas_render(self):
        doc = render_documento('contrato_plazo', {
            'nombre': 'Juan Perez',
            'rut': '12.345.678-9',
            'ciudad': 'Temuco',
            'cargo': 'Maestro 1',
            'obra': 'Edificio Central',
            'sueldo_base': 637646,
            'fecha_ingreso': date(2026, 12, 1),
            'fecha_termino': date(2026, 12, 31),
        })
        self.assertIn("CONTRATO DE TRABAJO A PLAZO FIJO", doc)
        self.assertIn("JUAN PEREZ", doc)
        self.assertIn("$637.646", doc)
        self.assertIn("seiscientos treinta y siete mil seiscientos cuarenta y seis", doc)

