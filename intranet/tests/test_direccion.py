from datetime import date

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.authorization.models import (AsignacionRol, Empresa, EmpresaObra, MembresiaEmpresa,
                                       Permiso, Rol, RolPermiso)
from intranet import models as m

User = get_user_model()
PASSWORD = 'TestPassword-123!'


class DireccionApiTests(TestCase):
    def setUp(self):
        self.director = User.objects.create_user(
            username='gerencia', email='gerencia@tocal.cl', password=PASSWORD, rol='gerencia', name='Gerencia General')
        self.obra = m.Obra.objects.create(
            nombre='EDS Prueba', razon_social='Copec S.A.', rut='1-9', servicio='EDS', mandante='Copec S.A.',
            inicio_contrato=date(2026, 1, 5), termino_contrato=date(2026, 12, 31),
            monto_contractual_uf=30000, anticipo_uf=3000, activa=True)
        curva = m.Curva.objects.create(obra=self.obra, variante='general', nombre='General', orden=0)
        for semana, fecha, prog, real in [(1, date(2026, 11, 2), 0.40, 0.38), (2, date(2026, 11, 9), 0.50, 0.42),
                                          (3, date(2026, 11, 16), 0.60, None)]:
            m.PuntoCurva.objects.create(curva=curva, semana=semana, fecha=fecha, programado=prog, real=real)
        for n, ini in [(1, date(2026, 11, 2)), (2, date(2026, 11, 9))]:
            s = m.Semana.objects.create(obra=self.obra, numero=n, fecha_inicio=ini, fecha_fin=ini.replace(day=ini.day + 6))
            m.Dotacion.objects.create(semana=s, personal_operativo=10, personal_adm=2, personal_sc=6, incidentes=2)
        m.EstadoPago.objects.create(obra=self.obra, numero=1, monto_uf=5000, estado='pagado', fecha=date(2026, 10, 1))
        m.EstadoPago.objects.create(obra=self.obra, numero=2, monto_uf=4000, estado='rechazado', fecha=date(2026, 11, 1))
        m.Adicional.objects.create(obra=self.obra, numero=1, descripcion='Pozo', estado='aprobado',
                                   monto_uf=100, monto_aprobado_uf=80, fecha_presentacion=date(2026, 10, 1),
                                   observaciones='Partida mal cubicada en la oferta')
        m.Adicional.objects.create(obra=self.obra, numero=2, descripcion='Canal', estado='rechazado',
                                   monto_uf=50, fecha_presentacion=date(2026, 10, 2), observaciones='Incluido en contrato')
        m.Rdi.objects.create(obra=self.obra, numero=1, materia='Interferencia', estado='pendiente',
                             fecha_envio=date(2026, 11, 1))
        m.Rdi.objects.create(obra=self.obra, numero=2, materia='Cota', estado='respondida',
                             fecha_envio=date(2026, 11, 1), fecha_respuesta=date(2026, 11, 12))

    def get(self, user, query=''):
        self.client.force_login(user)
        return self.client.get('/api/direccion' + query)

    def test_requires_login(self):
        self.assertEqual(self.client.get('/api/direccion').status_code, 401)

    def test_only_direccion_profile(self):
        admin = User.objects.create_user(username='adm', email='adm@tocal.cl', password=PASSWORD, rol='admin_obra')
        self.assertEqual(self.get(admin).status_code, 403)
        self.client.force_login(admin)
        self.assertFalse(self.client.get('/api/session').json()['direccion'])
        self.client.force_login(self.director)
        self.assertTrue(self.client.get('/api/session').json()['direccion'])

    def test_rbac_direccion_needs_sales_and_report_approval(self):
        u = User.objects.create_user(username='rbac', email='rbac@tocal.cl', password=PASSWORD, rol='lectura')
        empresa = Empresa.objects.create(nombre='Tocal')
        EmpresaObra.objects.create(empresa=empresa, obra=self.obra)
        member = MembresiaEmpresa.objects.create(usuario=u, empresa=empresa)
        rol = Rol.objects.create(empresa=empresa, codigo='direccion', nombre='Dirección')
        AsignacionRol.objects.create(membresia=member, rol=rol)
        for codigo in ('obras.ver', 'ventas.ver'):
            p, _ = Permiso.objects.get_or_create(codigo=codigo, defaults={'modulo': codigo.split('.')[0], 'accion': 'ver', 'nombre': codigo})
            RolPermiso.objects.create(rol=rol, permiso=p)
        self.assertEqual(self.get(u).status_code, 403)
        p, _ = Permiso.objects.get_or_create(codigo='informes.aprobar', defaults={'modulo': 'informes', 'accion': 'aprobar', 'nombre': 'Aprobar informes'})
        RolPermiso.objects.create(rol=rol, permiso=p)
        res = self.get(u)
        self.assertEqual(res.status_code, 200)
        self.assertEqual([o['nombre'] for o in res.json()['obras']], ['EDS Prueba'])

    def test_payload_at_cutoff(self):
        data = self.get(self.director, '?corte=2026-11-12').json()
        o = data['obras'][0]
        self.assertEqual(data['corte'], '2026-11-12')
        # Avance: dónde debería estar y dónde está, por obra.
        self.assertEqual(o['avance']['real'], 42.0)
        self.assertEqual(o['avance']['programado'], 50.0)
        self.assertEqual(o['avance']['desvio_pp'], -8.0)
        self.assertEqual(o['semaforo']['nivel'], 'rojo')
        # Personas: Tocal y subcontrato por separado, contra la referencia de ~1 persona por 1.000 UF.
        self.assertEqual((o['personas']['tocal'], o['personas']['subcontrato'], o['personas']['referencia']), (12, 6, 30))
        # EDP solo del contrato, sin el rechazado.
        self.assertEqual(o['edp']['cursado_uf'], 5000)
        self.assertEqual(o['edp']['por_facturar_uf'], 22000)
        # Adicionales: aprobado por otro monto y rechazado, con su motivo.
        a = o['adicionales']
        self.assertEqual((a['presentados'], a['aprobados_con_otro_monto'], a['recorte_uf'], a['rechazados']), (2, 1, 20, 1))
        self.assertEqual(a['detalle'][0]['estado'], 'aprobado_otro_monto')
        self.assertEqual(a['detalle'][1]['motivo'], 'Incluido en contrato')
        # RDI: al 12-11 la segunda ya estaba respondida.
        self.assertEqual(o['rdi']['sin_responder'], 1)
        # Prevención: 4 incidentes en la ventana disparan la alerta.
        self.assertTrue(o['prevencion']['alerta'])

    def test_previous_week_view(self):
        o = self.get(self.director, '?corte=2026-11-05').json()['obras'][0]
        self.assertEqual(o['avance']['real'], 38.0)
        self.assertEqual(o['rdi']['sin_responder'], 2)
        self.assertEqual(o['personas']['semana'], 1)

    def test_invalid_cutoff(self):
        self.assertEqual(self.get(self.director, '?corte=ayer').status_code, 400)

    def test_queries_do_not_grow_with_obras(self):
        for i in range(5):
            m.Obra.objects.create(nombre=f'Obra {i}', razon_social='X', rut='X', servicio='X',
                                  inicio_contrato=date(2026, 1, 1), monto_contractual_uf=1000, activa=True)
        self.client.force_login(self.director)
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(self.client.get('/api/direccion').status_code, 200)
        self.assertLess(len(q), 25)
