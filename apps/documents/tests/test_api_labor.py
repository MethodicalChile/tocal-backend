import json
from datetime import date
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.authorization.models import (
    Empresa,
    EmpresaObra,
    MembresiaEmpresa,
    Permiso,
    Rol,
    RolPermiso,
)
from apps.authorization.services import assign_role
from apps.documents.models import (
    ContratoTrabajo,
    FichaIngresoPersonal,
    FiniquitoTrabajador,
)
from intranet.models import Cargo, Obra, Trabajador

User = get_user_model()


class ApiLaboralTests(TestCase):
    """Pruebas de integracion para los endpoints del modulo laboral y RRHH de TOCAL."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='rrhh_user',
            email='rrhh@tocal.cl',
            password='Password123!',
            name='Encargado RRHH',
        )
        self.empresa = Empresa.objects.create(nombre='Constructora TOCAL SpA', activa=True)
        MembresiaEmpresa.objects.create(empresa=self.empresa, usuario=self.user)

        rol = Rol.objects.create(empresa=self.empresa, codigo='rrhh_admin', nombre='Administrador RRHH')
        codigos = [
            'documentos.ver', 'documentos.crear', 'documentos.editar', 'documentos.revisar',
            'empleados.ver', 'empleados.crear', 'empleados.editar',
        ]
        for cod in codigos:
            p, _ = Permiso.objects.get_or_create(
                codigo=cod,
                defaults={'modulo': cod.split('.')[0], 'accion': cod.split('.')[1], 'descripcion': cod},
            )
            RolPermiso.objects.create(rol=rol, permiso=p)
        assign_role(usuario=self.user, empresa=self.empresa, rol=rol)

        self.client.force_login(self.user)

        self.obra = Obra.objects.create(
            nombre='Edificio Los Alerces',
            razon_social='Constructora TOCAL SpA',
            rut='76.543.210-K',
            servicio='Edificacion',
            inicio_contrato=date(2026, 1, 1),
            activa=True,
        )
        EmpresaObra.objects.create(empresa=self.empresa, obra=self.obra)

        self.cargo = Cargo.objects.create(
            empresa=self.empresa,
            codigo='carpintero',
            nombre='Carpintero de Terminaciones',
        )

        self.trabajador = Trabajador.objects.create(
            rut='15.678.901-2',
            nombres='Carlos Alberto',
            apellido_paterno='Munoz',
            apellido_materno='Silva',
            empresa=self.empresa,
            activo=True,
        )

    def post_json(self, url, data):
        return self.client.post(url, data=json.dumps(data), content_type='application/json')

    def put_json(self, url, data):
        return self.client.put(url, data=json.dumps(data), content_type='application/json')

    def test_simulacion_sueldo(self):
        url = reverse('documentos-simulacion-sueldo', args=[self.empresa.pk])
        resp = self.post_json(url, {
            'sueldo_liquido': 650000,
            'afp': 'HABITAT',
            'salud_pct': 7.0,
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('sueldo_base', data)
        self.assertIn('gratificacion', data)
        self.assertIn('imponible', data)
        self.assertIn('descuentos', data)
        self.assertGreater(data['sueldo_base'], 0)

    def test_fichas_ingreso_flujo_completo(self):
        url_lista = reverse('documentos-fichas-ingreso', args=[self.empresa.pk])

        payload = {
            'rut': '18.123.456-7',
            'nombres': 'Pedro Antonio',
            'apellidos': 'Gomez Tapia',
            'obra_id': str(self.obra.pk),
            'cargo': 'Carpintero de Terminaciones',
            'fecha_ingreso': '2026-03-01',
            'modalidad': 'plazo',
            'duracion_dias': 30,
            'sueldo_liquido': 600000,
            'firma_trabajador': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
            'vb_administrador': True,
        }

        # Crear ficha
        resp = self.post_json(url_lista, payload)
        self.assertEqual(resp.status_code, 201)
        ficha_data = resp.json()
        ficha_id = ficha_data['id']
        self.assertEqual(ficha_data['estado'], 'enviada')

        # Listar fichas
        resp_list = self.client.get(url_lista)
        self.assertEqual(resp_list.status_code, 200)
        self.assertGreaterEqual(len(resp_list.json()['results']), 1)

        # Devolver ficha con observacion
        url_detalle = reverse('documentos-ficha-ingreso-detalle', args=[self.empresa.pk, ficha_id])
        resp_dev = self.put_json(url_detalle, {
            'accion': 'devolver',
            'observacion': 'Falta indicar telefono de emergencia valido.',
        })
        self.assertEqual(resp_dev.status_code, 200)
        self.assertEqual(resp_dev.json()['estado'], 'devuelta')

        # Aprobar ficha y generar contrato
        resp_apr = self.put_json(url_detalle, {
            'accion': 'aprobar',
            'observacion': 'Aprobado por Recursos Humanos.',
        })
        self.assertEqual(resp_apr.status_code, 200)
        self.assertEqual(resp_apr.json()['estado'], 'aceptada')
        self.assertIsNotNone(resp_apr.json().get('contrato_generado_id'))

        # Verificar que se creo el contrato
        ficha_obj = FichaIngresoPersonal.objects.get(pk=ficha_id)
        self.assertIsNotNone(ficha_obj.contrato_generado)
        self.assertEqual(ficha_obj.contrato_generado.tipo_contrato, 'plazo_fijo')

    def test_finiquito_rndpa_y_pago_controlado(self):
        contrato = ContratoTrabajo.objects.create(
            empresa=self.empresa,
            trabajador=self.trabajador,
            obra=self.obra,
            cargo=self.cargo,
            tipo_contrato='plazo_fijo',
            fecha_ingreso=date(2026, 1, 1),
            fecha_vencimiento=date(2026, 2, 28),
            sueldo_base_clp=500000,
            sueldo_liquido_pactado_clp=650000,
            estado='firmado',
        )

        finiquito = FiniquitoTrabajador.objects.create(
            contrato=contrato,
            empresa=self.empresa,
            trabajador=self.trabajador,
            causal_codigo='159_4',
            fecha_inicio=date(2026, 1, 1),
            fecha_termino=date(2026, 2, 28),
            dias_habiles_feriado_prop=3.5,
            monto_feriado_proporcional_clp=75000,
            total_haberes_clp=75000,
            total_liquido_pagar_clp=75000,
            estado='emitido',
            consulta_registro_deudores_alimentos=False,
        )

        url_pago = reverse('documentos-finiquito-pago', args=[self.empresa.pk, finiquito.pk])
        url_rndpa = reverse('documentos-finiquito-rndpa', args=[self.empresa.pk, finiquito.pk])

        # Intento de pago sin consulta RNDPA debe ser bloqueado (RF-42)
        resp_pago_bloqueado = self.post_json(url_pago, {
            'monto_pagado': 75000,
            'forma_pago': 'transferencia',
        })
        self.assertEqual(resp_pago_bloqueado.status_code, 400)
        self.assertIn('RNDPA', resp_pago_bloqueado.json().get('error', ''))

        # Registrar consulta RNDPA exitosa
        resp_rndpa = self.post_json(url_rndpa, {
            'consulta_registro_deudores_alimentos': True,
            'tiene_deuda': False,
            'observaciones': 'Consulta Registro Civil folio 8821 OK',
        })
        self.assertEqual(resp_rndpa.status_code, 200)
        self.assertTrue(resp_rndpa.json()['consulta_registro_deudores_alimentos'])

        # Ahora registrar pago exitosamente
        resp_pago_ok = self.post_json(url_pago, {
            'monto_pagado': 75000,
            'forma_pago': 'transferencia',
            'comprobante_pago_url': 'https://storage.tocal.cl/comprobantes/fin_001.pdf',
        })
        self.assertEqual(resp_pago_ok.status_code, 200)
        self.assertEqual(resp_pago_ok.json()['estado'], 'pagado')

    def test_registro_personal_list_y_csv(self):
        ContratoTrabajo.objects.create(
            empresa=self.empresa,
            trabajador=self.trabajador,
            obra=self.obra,
            cargo_nombre=self.cargo.nombre,
            obra_nombre=self.obra.nombre,
            tipo_contrato='plazo_fijo',
            fecha_ingreso=date(2026, 1, 1),
            fecha_vencimiento=date(2026, 2, 28),
            sueldo_base_clp=500000,
            sueldo_liquido_pactado_clp=650000,
            estado='vigente',
        )

        url = reverse('documentos-registro-personal', args=[self.empresa.pk])

        # Listado JSON
        resp_json = self.client.get(url)
        self.assertEqual(resp_json.status_code, 200)
        data = resp_json.json()
        self.assertIn('results', data)
        self.assertIn('personal', data)
        self.assertGreaterEqual(len(data['results']), 1)

        # Exportar CSV
        resp_csv = self.client.get(f'{url}?export=csv')
        self.assertEqual(resp_csv.status_code, 200)
        self.assertEqual(resp_csv['Content-Type'], 'text/csv; charset=utf-8')
        content = resp_csv.content.decode('utf-8')
        self.assertIn('RUT', content)
        self.assertIn(self.trabajador.rut, content)

    def test_render_plantilla(self):
        url = reverse('documentos-plantillas-render', args=[self.empresa.pk])
        resp = self.post_json(url, {
            'tipo_documento': 'contrato_plazo',
            'contexto': {
                'nombre': 'CARLOS MUNOZ SILVA',
                'rut': '15.678.901-2',
                'cargo': 'CARPINTERO',
                'obra': 'EDIFICIO LOS ALERCES',
                'fecha_ingreso': '2026-01-01',
                'fecha_termino': '2026-03-31',
                'sueldo_base': 500000,
            }
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('CONTRATO DE TRABAJO A PLAZO FIJO', data['texto_renderizado'])
        self.assertIn('CONSTRUCTORA TOCAL LTDA.', data['texto_renderizado'])
        self.assertIn('CARLOS MUNOZ SILVA', data['texto_renderizado'])
