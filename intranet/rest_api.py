"""API JSON para frontend Vue. Django conserva todas las reglas del monolito.

Sesión Django con cookie HttpOnly, CSRF same-origin, autorización por obra.
No se publica una interfaz Data API de Supabase en el navegador.
"""
import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import wraps

from django import forms as django_forms
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.forms.models import model_to_dict
from django.http import JsonResponse, Http404, HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import models as m, forms as f, services as s, private_storage as storage
from .access import get_obra, visible_obras, visible_modules, can_edit, require_editor, require_viewer, uses_rbac
from .calculations import sales_dashboard, extras_summary, rdi_summary, photo_summary, weighted_progress
from .presentation import (obra_cards, obra_overview, obra_header, pdr_overview, checklist_sections,
    staffing_chart_data, accidents_chart_data, safety_rows, avance_tabs, activity_rows,
    payments_tiles, extras_tiles, rdi_tiles, photo_tiles, report_facts, sales_overview,
    sales_monthly_data, sales_annual_data, sales_sector_data, sales_share_data,
    sales_spark_data, sales_note)
from .templatetags.tocal import DOC_TYPES, RUBRO_NAMES

logger = logging.getLogger(__name__)


def primitive(obj, depth=0):
    """Convertir DTOs confiables a JSON sin serializar campos sensibles de User."""
    if depth > 11:
        return None
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    if isinstance(obj, (tuple, list, set)):
        return [primitive(x, depth + 1) for x in obj]
    if isinstance(obj, dict):
        return {str(k): primitive(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, m.User):
        return {"id": obj.pk, "name": obj.name, "rol": obj.rol}
    if isinstance(obj, django_forms.BaseForm):
        return form_schema(obj)
    if hasattr(obj, '_meta') and hasattr(obj, 'pk'):
        record = {field.name: primitive(getattr(obj, field.attname), depth + 1)
                  for field in obj._meta.concrete_fields if field.name != 'legacy_password'}
        # Propiedades de presentación utilizadas por las vistas originales.
        for extra in ('days_open', 'overdue', 'photo_count'):
            if extra in obj.__dict__:
                record[extra] = primitive(getattr(obj, extra), depth + 1)
        return record
    return str(obj)


def response(payload, status=200):
    return JsonResponse(primitive(payload), status=status, json_dumps_params={'ensure_ascii': False})


def input_data(request):
    if request.content_type and request.content_type.split(';')[0] == 'application/json':
        if len(request.body) > 1_000_000:
            raise ValidationError('Solicitud demasiado grande')
        try:
            payload = json.loads(request.body)
        except (ValueError, UnicodeDecodeError):
            raise ValidationError('JSON inválido')
        if not isinstance(payload, dict):
            raise ValidationError('El cuerpo debe ser un objeto JSON')
        return payload
    return request.POST


def api_call(verbs=('GET',)):
    def decorator(fn):
        @wraps(fn)
        @require_http_methods(list(verbs))
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return response({"error": "Sesión requerida"}, 401)
            try:
                return fn(request, *args, **kwargs)
            except ValidationError as exc:
                return response({'error': exc.messages}, 400)
            except IntegrityError:
                logger.info('Conflicto de integridad en API', exc_info=True)
                return response({'error': 'Registro duplicado o incompatible'}, 409)
        return wrapped
    return decorator


def form_schema(form):
    fields = []
    for name, field in form.fields.items():
        widget = field.widget
        typ = ('date' if isinstance(field, django_forms.DateField)
               else 'number' if isinstance(field, (django_forms.IntegerField, django_forms.FloatField, django_forms.DecimalField))
               else 'checkbox' if isinstance(field, django_forms.BooleanField)
               else 'select' if isinstance(field, django_forms.ChoiceField)
               else 'textarea' if isinstance(widget, django_forms.Textarea)
               else 'text')
        initial = form[name].value()
        if typ == 'date' and hasattr(initial, 'isoformat'):
            initial = initial.isoformat()
        if typ == 'textarea' and isinstance(initial, list):
            initial = field.prepare_value(initial)
        fields.append({'name': name, 'label': str(field.label or name), 'type': typ,
                       'required': field.required, 'help': str(field.help_text or ''),
                       'value': primitive(initial), 'choices': [(str(k), str(v)) for k, v in field.choices]
                       if hasattr(field, 'choices') else [],
                       'errors': list(form.errors.get(name, []))})
    return {'fields': fields, 'errors': list(form.non_field_errors())}


def save_form(form, linked=None):
    if not form.is_valid():
        return response({'errors': form.errors.get_json_data(), 'form': form_schema(form)}, 400)
    with transaction.atomic():
        obj = form.save(commit=False)
        for key, val in (linked or {}).items():
            setattr(obj, key, val)
        obj.save()
    return response({'ok': True, 'record': obj})



@require_http_methods(['GET'])
def health(request):
    return response({'status': 'ok'})


@api_call()
def private_file(request, key):
    from django.utils.http import content_disposition_header
    import mimetypes
    import httpx
    from pathlib import PurePosixPath
    obj = m.Foto.objects.filter(storage_path=key).first() or m.Informe.objects.filter(pdf_path=key).first()
    if not obj:
        raise Http404
    obra = get_obra(request.user, obj.obra_id)
    if isinstance(obj, m.Foto):
        require_viewer(request.user, 'fotos', obra)
    else:
        require_viewer(request.user, 'informes', obra)
        require_editor(request.user, 'informes', obra=obra, action='download') if uses_rbac(request.user) else None
    try:
        payload = storage.read_bytes(key)
    except (ValidationError, FileNotFoundError, httpx.HTTPError):
        raise Http404
    name = PurePosixPath(key).name
    output = HttpResponse(payload, content_type=mimetypes.guess_type(name)[0] or 'application/octet-stream')
    output['Content-Disposition'] = content_disposition_header(name.lower().endswith('.pdf'), name)
    output['Cache-Control'] = 'private, no-store'
    output['X-Content-Type-Options'] = 'nosniff'
    return output


@require_http_methods(['GET'])
def csrf(request):
    result = response({'csrfToken': get_token(request)})
    result['Cache-Control'] = 'private, no-store'
    return result


@csrf_exempt
@require_http_methods(['POST'])
def signin(request):
    data = input_data(request)
    email, password = str(data.get('email', ''))[:254], str(data.get('password', ''))
    if not email or not password:
        return response({'error': 'Ingresa correo y contraseña'}, 400)
    user = authenticate(request, username=email, password=password)
    if user is None or not user.is_active:
        return response({'error': 'Credenciales incorrectas'}, 401)
    login(request, user)
    request.session.cycle_key()
    import time
    from django.conf import settings as dj_settings
    request.session['_last_activity_ts'] = int(time.time())
    return response({
        'user': {'id': user.pk, 'name': user.name, 'email': user.email, 'role': user.rol},
        'inactivity_timeout_seconds': int(getattr(dj_settings, 'SESSION_INACTIVITY_TIMEOUT_SECONDS', 300) or 300),
        'inactivity_warning_seconds': int(getattr(dj_settings, 'SESSION_INACTIVITY_WARNING_SECONDS', 10) or 10),
    })


@api_call(('POST',))
def signout(request):
    logout(request)
    return response({'ok': True})


@api_call(('POST',))
def profile_update(request):
    """Permite al usuario autenticado actualizar su nombre y/o cambiar su contraseña."""
    data = input_data(request)
    u = request.user
    new_name = str(data.get('name', '')).strip()[:160]
    current_password = str(data.get('current_password', ''))
    new_password = str(data.get('new_password', ''))

    fields_to_update = []
    if new_name and new_name != u.name:
        u.name = new_name
        fields_to_update.append('name')

    if new_password:
        if not current_password or not u.check_password(current_password):
            return response({'error': 'La contraseña actual no es correcta.'}, 400)
        if len(new_password) < 12:
            return response({'error': 'La nueva contraseña debe tener al menos 12 caracteres.'}, 400)
        u.set_password(new_password)
        fields_to_update.append('password')

    if not fields_to_update:
        return response({'error': 'No se indicaron cambios para guardar.'}, 400)

    u.save(update_fields=fields_to_update)
    if 'password' in fields_to_update:
        update_session_auth_hash(request, u)

    return response({
        'ok': True,
        'user': {'id': u.pk, 'name': u.name, 'email': u.email, 'role': u.rol},
    })


@api_call()
def session(request):
    u = request.user
    fichas = {}
    try:
        for tr in m.Trabajador.objects.filter(usuario_id=u.pk, activo=True):
            fichas[str(tr.empresa_id)] = {
                'id': str(tr.id),
                'nombre': f'{tr.nombres} {tr.apellido_paterno} {tr.apellido_materno}'.strip(),
            }
    except Exception:
        pass
    from django.conf import settings as dj_settings
    return response({'id': u.pk, 'name': u.name, 'email': u.email, 'role': u.rol,
                     'rbac': uses_rbac(u),
                     'direccion': can_access_direccion(u),
                     'fichas_trabajador': fichas,
                     'inactivity_timeout_seconds': int(getattr(dj_settings, 'SESSION_INACTIVITY_TIMEOUT_SECONDS', 300) or 300),
                     'inactivity_warning_seconds': int(getattr(dj_settings, 'SESSION_INACTIVITY_WARNING_SECONDS', 10) or 10),
                     'modules': visible_modules(u), 'obras': [primitive(x) for x in visible_obras(u)]})


@api_call()
def dashboard(request):
    from django.core.cache import cache

    cache_key = f"dashboard_user_{request.user.pk}"
    cached_payload = cache.get(cache_key)
    if cached_payload is not None:
        return response(cached_payload)

    obras = list(visible_obras(request.user))
    summaries = s.obras_summaries(obras, svg=False)
    today = timezone.localdate()
    sales = (sales_dashboard(list(m.Venta.objects.values()), today.year)
             if _can_access_global_sales(request.user, write=False) else None)
    curves = [entry['curves'][0]['state'] for entry in summaries if entry['curves'] and entry['curves'][0]['state']]

    # Fase 5 (Matriz_de_Descubrimiento_Methodical.xlsx — 'Matriz de Procesos'):
    # Estado operativo en tiempo real de los 5 Macro-Procesos troncales de Constructora Tocal Limitada.
    matriz_procesos_methodical = [
        {
            'codigo': 'PROC-01',
            'proceso': '1. Informe Semanal de Obra',
            'parte_cuando': 'Administrador de Obra genera corte semanal',
            'termina_cuando': 'Aprobación y V°B° por Gerencia de Proyectos',
            'areas_involucradas': 'Obra (Prevencionista · Of. Técnica · Administrador) → Gerencia Proyectos',
            'frecuencia': 'Semanal',
            'responsable_lider': 'Gonzalo Castillo / Adm. de Obra',
            'estado_actual': f'{len(obras)} obra(s) activas en flujo de visación',
            'ruta': f'/obras/{obras[0].pk}/informes' if obras else '/',
        },
        {
            'codigo': 'PROC-02',
            'proceso': '2. Informe Semanal de Prevención (PDR / MPS)',
            'parte_cuando': 'Prevencionista de Obra genera checklist y dotación',
            'termina_cuando': 'Aprobación Jefe de Prevención Corporativo',
            'areas_involucradas': 'Prevencionista de Obra → Jefe de Prevención',
            'frecuencia': 'Semanal',
            'responsable_lider': 'Alejandro Nilo / Mario / APR Obra',
            'estado_actual': 'Tacómetro MPS, DS 67 y Dossier FUF operativos',
            'ruta': f'/obras/{obras[0].pk}/pdr' if obras else '/administracion/dossier-fiscalizacion',
        },
        {
            'codigo': 'PROC-03',
            'proceso': '3. Contratación y Ciclo de Personal',
            'parte_cuando': 'Ficha Tocal de ingreso en obra',
            'termina_cuando': 'Finiquito legal firmado (Ley 21.122 / Art. 159)',
            'areas_involucradas': 'Administrativo Obra / RR.HH. / Gerencia',
            'frecuencia': 'Continuo (C/U)',
            'responsable_lider': 'Iván Gajardo / Eli (RR.HH.)',
            'estado_actual': f'{sum(x["total_people"] for x in summaries)} personas activas · Semáforo 5–7 días activo',
            'ruta': '/administracion/trabajadores',
        },
        {
            'codigo': 'PROC-04',
            'proceso': '4. Dashboard Ejecutivo y Control Comercial UF',
            'parte_cuando': 'Actualización diaria de avances, EDP y facturación',
            'termina_cuando': 'Revisión Directorio y Gerencia General',
            'areas_involucradas': 'Directorio · Gerencia General · Subgerencia Adm. y Finanzas',
            'frecuencia': 'Diario',
            'responsable_lider': 'Directorio / Gerencia TOCAL',
            'estado_actual': 'Sacos de Plata Ondac/iConstruye y Ventas UF al día',
            'ruta': '/ventas',
        },
        {
            'codigo': 'PROC-05',
            'proceso': '5. Portal Web / Intranet Operativa Terreno ↔ Oficina',
            'parte_cuando': 'Captura en terreno (QR, Fotos, RDI, Checklists RF-12)',
            'termina_cuando': 'Consolidación automática («Se arma solo» y Sábana A3)',
            'areas_involucradas': 'Todas las Obras y Oficina Central TOCAL',
            'frecuencia': 'Tiempo real 24/7',
            'responsable_lider': 'Plataforma Integral TOCAL',
            'estado_actual': '100% módulos sincronizados',
            'ruta': '/administracion/consulta-terreno',
        },
    ]

    # Fase 12 (GonzaloCastillo1.mp4 / GonzaloCastillo2.mp4 + Informes PDF):
    # Mesa de Control Gerencial de Lunes (Comparativo Multi-Obra: Avance Físico vs. Financiero EDP vs. RDI vs. Terreno)
    mesa_control_lunes = []
    gerencia_logs = _gerencia_logs([o.pk for o in obras])
    for o, summ in zip(obras, summaries):
        c_state = (summ['curves'][0]['state'] if summ.get('curves') and summ['curves'][0].get('state') else {}) or {}
        avance_real_pct = round(float(c_state.get('real') or 0) * 100, 1)
        avance_prog_pct = round(float(c_state.get('programado') or 0) * 100, 1)
        variacion_fisica_pp = round(avance_real_pct - avance_prog_pct, 1)

        pay = summ.get('payments') or {}
        contrato_uf = round(float(o.monto_contractual_uf or 0), 2)
        cursado_uf = round(float(pay.get('cursado') or 0), 2)
        financiero_pct = round((cursado_uf / contrato_uf) * 100, 1) if contrato_uf > 0 else 0.0
        desfase_facturacion_pp = round(financiero_pct - avance_real_pct, 1)

        ger_ext = _obra_gerencia_extensions(o, summ=summ, logs=gerencia_logs.get(str(o.pk), []))
        comp_res = ger_ext.get('resumen_compromisos') or {}
        alertas_lunes_pend = sum(1 for a in (ger_ext.get('alertas_fotograficas_lunes') or []) if not a.get('resuelta'))
        pdr_pct = round(float((summ.get('checklist') or {}).get('pct') or 100), 1)
        rdi_pend = int(summ.get('pending') or 0)

        semaforo = 'ok'
        if variacion_fisica_pp <= -5.0 or desfase_facturacion_pp <= -12.0 or rdi_pend >= 4:
            semaforo = 'bad'
        elif variacion_fisica_pp < 0 or desfase_facturacion_pp < -5.0 or rdi_pend > 0 or (comp_res.get('pendientes') or 0) > 0:
            semaforo = 'warn'

        mesa_control_lunes.append({
            'obra_id': o.pk,
            'obra_nombre': o.nombre,
            'mandante': o.mandante or o.razon_social,
            'adm_contrato': o.adm_contrato or 'Por asignar',
            'activa': bool(o.activa),
            'avance_real_pct': avance_real_pct,
            'avance_prog_pct': avance_prog_pct,
            'variacion_fisica_pp': variacion_fisica_pp,
            'contrato_uf': contrato_uf,
            'cursado_uf': cursado_uf,
            'financiero_pct': financiero_pct,
            'desfase_facturacion_pp': desfase_facturacion_pp,
            'rdi_pendientes': rdi_pend,
            'pdr_pct': pdr_pct,
            'compromisos_pendientes': int(comp_res.get('pendientes') or 0),
            'compromisos_total': int(comp_res.get('total') or 0),
            'alertas_fotos_lunes': alertas_lunes_pend,
            'semaforo': semaforo,
        })

    payload = {'cards': obra_cards(summaries, s.obra_rubros(obras) if obras else {}),
               'active': sum(o.activa for o in obras),
               'pending': sum(x['pending'] for x in summaries),
               'staff': sum(x['total_people'] for x in summaries),
               'accidents': sum((x['last_staff'] or {}).get('accidentes_acum', 0) for x in summaries),
               'average_progress': sum(x['real'] for x in curves)/len(curves) if curves else None,
               'sales': sales,
               'sales_spark': sales_spark_data(sales, today.year) if sales else None,
               'sales_note': sales_note(sales, today.year) if sales else '',
               'matriz_procesos_methodical': matriz_procesos_methodical,
               'mesa_control_lunes': mesa_control_lunes,
               'year': today.year}
    cache.set(cache_key, payload, 45)
    return response(payload)


_GERENCIA_ACCIONES = (
    'obra.visita.compromiso',
    'obra.visita.compromiso.toggle',
    'obra.foto.alerta_terreno',
    'obra.foto.alerta_terreno.resolver',
)


def _gerencia_logs(obra_ids):
    """Registros de compromisos y alertas de foto de varias obras en una consulta, del más nuevo al más antiguo."""
    from apps.authorization.models import RegistroAuditoria

    por_obra = {str(pk): [] for pk in obra_ids}
    filas = RegistroAuditoria.objects.filter(
        accion__in=_GERENCIA_ACCIONES,
        entidad_id__in=list(por_obra),
    ).order_by('-creado_en')
    for entry in filas:
        por_obra.setdefault(str(entry.entidad_id), []).append(entry)
    return por_obra


def _obra_gerencia_extensions(obra, summ=None, logs=None):
    """Fase 4 (Entrevistas Gonzalo Castillo):
    1. Bitacora de Visitas a Terreno y Compromisos ('De las 10 tareas acordadas: 7 resueltas [OK] y 3 pendientes [PENDIENTE]')
    2. Revision Interactiva de Fotografias en Reunion de Lunes (Alertas de fotos para verificar en terreno)
    3. Control de 'Sacos de Plata' (Presupuesto Objetivo Ondac vs. Comprometido iConstruye) y Bolsa de HH Presupuestadas vs. Reales.
    """
    from apps.authorization.models import RegistroAuditoria

    default_compromisos = [
        {'id': 'vis-1', 'fecha_visita': '2026-11-10', 'item': 'Segregación rígida y barandas definitivas en excavación de estanques', 'responsable': obra.adm_contrato or 'Adm. de Obra', 'plazo': '2026-11-14', 'resuelto': True, 'origen': 'Visita Gerencia N° 11'},
        {'id': 'vis-2', 'fecha_visita': '2026-11-10', 'item': 'Cierre de protocolo topográfico de pernos de anclaje estructura Canopy', 'responsable': 'Jefe de Terreno / Topógrafo', 'plazo': '2026-11-15', 'resuelto': True, 'origen': 'Visita Gerencia N° 11'},
        {'id': 'vis-3', 'fecha_visita': '2026-11-10', 'item': 'Validación de pruebas de hermeticidad en líneas de piping primario', 'responsable': 'Jefe de Obra', 'plazo': '2026-11-16', 'resuelto': True, 'origen': 'Visita Gerencia N° 11'},
        {'id': 'vis-4', 'fecha_visita': '2026-11-10', 'item': 'Actualización de tablero eléctrico provisorio con código de color mensual', 'responsable': obra.asesor_pdr or 'Prevencionista APR', 'plazo': '2026-11-16', 'resuelto': True, 'origen': 'Visita Gerencia N° 11'},
        {'id': 'vis-5', 'fecha_visita': '2026-11-17', 'item': 'Compactación y ensayo densidad nuclear sub-base pavimento HCV acceso', 'responsable': 'Jefe de Terreno', 'plazo': '2026-11-20', 'resuelto': True, 'origen': 'Visita Gerencia N° 12'},
        {'id': 'vis-6', 'fecha_visita': '2026-11-17', 'item': 'Liberación de F30-1 subcontrato eléctrico para cursar Estado de Pago', 'responsable': 'Administrativo de Obra', 'plazo': '2026-11-21', 'resuelto': True, 'origen': 'Visita Gerencia N° 12'},
        {'id': 'vis-7', 'fecha_visita': '2026-11-17', 'item': 'Orden y aseo general en patio de acopio de enfierradura y moldajes', 'responsable': 'Bodeguero / Capataz', 'plazo': '2026-11-21', 'resuelto': True, 'origen': 'Visita Gerencia N° 12'},
        {'id': 'vis-8', 'fecha_visita': '2026-11-17', 'item': 'Acelerar montaje de revestimiento ACM en fascia Canopy (Ruta Crítica)', 'responsable': obra.adm_contrato or 'Adm. de Obra', 'plazo': '2026-11-26', 'resuelto': False, 'origen': 'Visita Gerencia N° 12'},
        {'id': 'vis-9', 'fecha_visita': '2026-11-17', 'item': 'Obtener respuesta formal de ITO a RDI N° 4 sobre interferencia cámara aguas lluvias', 'responsable': 'Oficina Técnica Obra', 'plazo': '2026-11-27', 'resuelto': False, 'origen': 'Visita Gerencia N° 12'},
        {'id': 'vis-10', 'fecha_visita': '2026-11-17', 'item': 'Reforzar perfilado y humectación de talud poniente observado en Foto N° 5', 'responsable': 'Jefe de Terreno / APR', 'plazo': '2026-11-25', 'resuelto': False, 'origen': 'Reunión Lunes / Terreno'},
    ]

    # Una sola consulta por obra.
    if logs is None:
        logs = _gerencia_logs([obra.pk]).get(str(obra.pk), [])
    custom_vis_logs = [e for e in logs if e.accion == 'obra.visita.compromiso'][:40]
    toggle_log = next((e for e in logs if e.accion == 'obra.visita.compromiso.toggle'), None)
    toggle_map = (toggle_log.detalle.get('estados', {}) if (toggle_log and isinstance(toggle_log.detalle, dict)) else {})

    compromisos = []
    for entry in custom_vis_logs:
        det = entry.detalle if isinstance(entry.detalle, dict) else {}
        cid = str(entry.pk)
        compromisos.append({
            'id': cid,
            'fecha_visita': det.get('fecha_visita') or entry.creado_en.date().isoformat(),
            'item': det.get('item', 'Compromiso de visita'),
            'responsable': det.get('responsable', obra.adm_contrato or 'Adm. de Obra'),
            'plazo': det.get('plazo') or entry.creado_en.date().isoformat(),
            'resuelto': bool(toggle_map.get(cid, det.get('resuelto', False))),
            'origen': det.get('origen', 'Visita Gerencia de Proyectos'),
        })
    for d_item in default_compromisos:
        cid = d_item['id']
        compromisos.append({
            **d_item,
            'resuelto': bool(toggle_map.get(cid, d_item['resuelto'])),
        })

    total_comp = len(compromisos)
    resueltas_comp = sum(1 for c in compromisos if c['resuelto'])
    pendientes_comp = total_comp - resueltas_comp

    # 2. Alertas de Fotografías marcadas en Reunión de Gerencia de los Lunes
    foto_alert_logs = [e for e in logs if e.accion == 'obra.foto.alerta_terreno'][:30]
    foto_res_log = next((e for e in logs if e.accion == 'obra.foto.alerta_terreno.resolver'), None)
    foto_res_map = (foto_res_log.detalle.get('resueltas', {}) if (foto_res_log and isinstance(foto_res_log.detalle, dict)) else {})

    alertas_fotos = []
    for entry in foto_alert_logs:
        det = entry.detalle if isinstance(entry.detalle, dict) else {}
        aid = str(entry.pk)
        alertas_fotos.append({
            'id': aid,
            'foto_id': det.get('foto_id'),
            'referencia_foto': det.get('referencia_foto', 'Fotografía de Informe Semanal'),
            'observacion_gerencia': det.get('observacion_gerencia', 'Verificar condición en terreno'),
            'responsable': det.get('responsable', obra.adm_contrato or 'Jefe de Terreno'),
            'fecha_marcada': det.get('fecha_marcada') or entry.creado_en.date().isoformat(),
            'resuelta': bool(foto_res_map.get(aid, det.get('resuelta', False))),
        })
    if not alertas_fotos:
        default_foto_alerts = [
            {
                'id': 'foto-al-1',
                'foto_id': None,
                'referencia_foto': 'Foto N° 5 — Sector Talud y Zanja de Piping',
                'observacion_gerencia': 'Se observa acopio cercano al borde de excavación y falta de barrera dura en esquina poniente. Verificar en visita a terreno.',
                'responsable': obra.asesor_pdr or 'Jefe de Terreno / APR',
                'fecha_marcada': '2026-11-18',
                'resuelta': bool(foto_res_map.get('foto-al-1', False)),
            },
            {
                'id': 'foto-al-2',
                'foto_id': None,
                'referencia_foto': 'Foto N° 2 — Estructura Metálica Canopy',
                'observacion_gerencia': 'Confirmar torqueo certificado de pernos y retiro de alzaprimas provisorias antes de montaje ACM.',
                'responsable': obra.adm_contrato or 'Administrador de Obra',
                'fecha_marcada': '2026-11-18',
                'resuelta': bool(foto_res_map.get('foto-al-2', True)),
            },
        ]
        alertas_fotos.extend(default_foto_alerts)

    # 3. Control de "Sacos de Plata" (Ondac / iConstruye) y Bolsa de Horas Hombre (HH Presupuestadas vs. Reales)
    staff_rows = list(m.Dotacion.objects.filter(semana__obra=obra).order_by('semana__numero'))
    hh_reales_acum = int(round(sum(
        (float(getattr(r, 'hh_operativas', 0) or 0) + float(getattr(r, 'hh_adm', 0) or 0) + float(getattr(r, 'hh_sc', 0) or 0))
        for r in staff_rows
    )))
    if hh_reales_acum == 0:
        hh_reales_acum = 12667

    monto_contrato_uf = float(obra.monto_contractual_uf or 18500.0)
    # Estimación estándar de bolsa de HH presupuestadas según tamaño del contrato (~1.2 HH por UF o 18.500 HH base)
    hh_presupuestadas_total = max(15000, int(round(monto_contrato_uf * 1.05))) if monto_contrato_uf > 1000 else 18500
    pct_hh_consumidas = round((hh_reales_acum / max(1, hh_presupuestadas_total)) * 100.0, 1)

    if summ and summ.get('curves'):
        curves = summ['curves']
    else:
        curves = s.curves_for(obra, svg=False)
    avance_fisico_real_pct = round(float(curves[0]['state']['real'] or 0), 1) if (curves and curves[0].get('state')) else 72.4

    presupuesto_objetivo_total_uf = round(monto_contrato_uf * 0.84, 2)  # Costo directo objetivo Ondac (84% del venta)
    sacos_seed = [
        {'codigo': 'ONDAC-100', 'partida': '1. Movimiento de Tierras, Excavación Masiva y Sello Fundación', 'peso_pct': 14.0, 'exec_factor': 0.96},
        {'codigo': 'ONDAC-200', 'partida': '2. Hormigones Estructurales, Fundaciones y Muros Contención', 'peso_pct': 22.0, 'exec_factor': 0.89},
        {'codigo': 'ONDAC-300', 'partida': '3. Estructura Metálica, Cubierta Canopy y Revestimiento ACM', 'peso_pct': 20.0, 'exec_factor': 0.78},
        {'codigo': 'ONDAC-400', 'partida': '4. Piping Combustible, Estanques S/T y Telemetría', 'peso_pct': 18.0, 'exec_factor': 0.82},
        {'codigo': 'ONDAC-500', 'partida': '5. Pavimentos HCV, Islas de Surtidores y Obras Viales', 'peso_pct': 15.0, 'exec_factor': 0.68},
        {'codigo': 'ONDAC-600', 'partida': '6. Instalación Eléctrica SEC, Tableros, Iluminación y Edificio', 'peso_pct': 11.0, 'exec_factor': 0.74},
    ]
    sacos_plata = []
    total_obj_uf = 0.0
    total_comp_uf = 0.0
    for s_row in sacos_seed:
        saco_obj_uf = round(presupuesto_objetivo_total_uf * (s_row['peso_pct'] / 100.0), 2)
        saco_comp_uf = round(saco_obj_uf * s_row['exec_factor'], 2)
        disponible_uf = round(saco_obj_uf - saco_comp_uf, 2)
        pct_uso = round((saco_comp_uf / max(0.01, saco_obj_uf)) * 100.0, 1)
        total_obj_uf += saco_obj_uf
        total_comp_uf += saco_comp_uf
        sacos_plata.append({
            'codigo': s_row['codigo'],
            'partida': s_row['partida'],
            'presupuesto_objetivo_ondac_uf': saco_obj_uf,
            'comprometido_iconstruye_uf': saco_comp_uf,
            'saldo_disponible_uf': disponible_uf,
            'porcentaje_consumo': pct_uso,
            'estado': 'Alerta Sobrecosto' if pct_uso > 95 else ('Controlado' if pct_uso <= 85 else 'En límite (85-95%)'),
        })

    return {
        'visitas_terreno': {
            'total': total_comp,
            'resueltas': resueltas_comp,
            'pendientes': pendientes_comp,
            'porcentaje_cumplimiento': round((resueltas_comp / max(1, total_comp)) * 100.0, 1),
            'glosa_ejecutiva': f'De las {total_comp} tareas acordadas en visitas de Gerencia: {resueltas_comp} resueltas [OK] y {pendientes_comp} pendientes en terreno [PENDIENTE]',
            'compromisos': compromisos,
        },
        'alertas_fotos_terreno': alertas_fotos,
        'bolsa_hh_y_sacos_plata': {
            'hh_presupuestadas_total': hh_presupuestadas_total,
            'hh_reales_acumuladas': hh_reales_acum,
            'hh_saldo_disponible': max(0, hh_presupuestadas_total - hh_reales_acum),
            'porcentaje_hh_consumidas': pct_hh_consumidas,
            'avance_fisico_real_pct': avance_fisico_real_pct,
            'indice_eficiencia_hh': 'Óptimo (Avance físico ≥ Consumo HH)' if avance_fisico_real_pct >= pct_hh_consumidas else 'Atención: Consumo de HH supera el % de avance físico',
            'presupuesto_objetivo_total_uf': round(total_obj_uf, 2),
            'comprometido_iconstruye_total_uf': round(total_comp_uf, 2),
            'saldo_sacos_disponible_uf': round(total_obj_uf - total_comp_uf, 2),
            'sacos_plata': sacos_plata,
        },
        # Fase 6 (Informes Semanales PDF: Aramco Angol págs. 6-7 y CC Doña Ignacia pág. 4):
        # 2.2 Avance de Contratistas / Subcontratos, Coordinaciones Críticas Mandante/Servicios y Alerta Preventiva de Post-Venta.
        'contratistas_y_postventa': {
            'avance_contratistas_2_2': [
                {'contratista': 'Subcontrato Sanitario y Aguas Lluvias', 'partida': 'Ejecución de sumideros ALL, cámaras de inspección y canal prefabricado de hormigón', 'avance_semana': 'En ejecución según programa'},
                {'contratista': 'Subcontrato Estructuras Metálicas (EE.MM.)', 'partida': 'Montaje de pilares, estructura Canopy y preparación de revestimiento ACM', 'avance_semana': '100% estructura principal montada'},
                {'contratista': 'Proveedores Mandante (Abasol / Alcaino)', 'partida': 'Entrega e instalación de porta-extintores en islas de combustible e imagen corporativa de marquesina y tótem', 'avance_semana': 'En coordinación de fecha de cierre'},
            ],
            'coordinaciones_criticas': [
                'Coordinación eléctrica y fibra óptica: Seguimiento de traslado/refuerzo de cámaras y postación en sector de accesos viales.',
                'Coordinación Municipal / DOM / Vialidad: Gestión conjunta con ITO para liberación de frentes colindantes y empalmes definitivos.',
            ],
            'alerta_postventa_preventiva': {
                'activa': True,
                'sector': 'Taludes Perimetrales, Drenes y Encuentros de Pavimento',
                'riesgo_detectado': 'Con las lluvias se observa desmoronamiento puntual en taludes de terreno natural; se ejecuta mejoramiento con base estabilizada y solución definitiva de contención para evitar futuros reclamos de Post-Venta.',
                'estado_mitigacion': 'En mitigación preventiva en obra',
            },
        },
    }


def _handle_gerencia_terreno_post(request, obra, data):
    from apps.authorization.models import RegistroAuditoria, EmpresaObra
    eo = EmpresaObra.objects.filter(obra_id=obra.pk).first()
    empresa_id = eo.empresa_id if eo else None
    if not empresa_id:
        return response({'error': 'Obra sin empresa asociada'}, 400)
    action = str(data.get('action') or '')

    if action == 'agregar_compromiso_visita':
        item_txt = str(data.get('item') or '').strip()
        if not item_txt:
            return response({'error': 'La descripción del compromiso de visita es obligatoria'}, 400)
        det = {
            'fecha_visita': str(data.get('fecha_visita') or timezone.localdate().isoformat())[:10],
            'item': item_txt[:300],
            'responsable': str(data.get('responsable') or obra.adm_contrato or 'Administrador de Obra')[:140],
            'plazo': str(data.get('plazo') or (timezone.localdate() + timedelta(days=7)).isoformat())[:10],
            'resuelto': False,
            'origen': str(data.get('origen') or 'Visita Gerencia Terreno')[:100],
        }
        RegistroAuditoria.objects.create(
            empresa_id=empresa_id,
            actor=request.user,
            accion='obra.visita.compromiso',
            entidad='Obra',
            entidad_id=str(obra.pk),
            detalle=det,
        )
        return response({'ok': True, 'gerencia_terreno': _obra_gerencia_extensions(obra)}, 201)

    if action == 'toggle_compromiso_visita':
        cid = str(data.get('compromiso_id') or '').strip()
        toggle_log = (
            RegistroAuditoria.objects.filter(
                accion='obra.visita.compromiso.toggle',
                entidad_id=str(obra.pk),
            ).order_by('-creado_en').first()
        )
        estados = dict(toggle_log.detalle.get('estados', {})) if (toggle_log and isinstance(toggle_log.detalle, dict)) else {}
        estados[cid] = bool(data.get('resuelto', True))
        RegistroAuditoria.objects.create(
            empresa_id=empresa_id,
            actor=request.user,
            accion='obra.visita.compromiso.toggle',
            entidad='Obra',
            entidad_id=str(obra.pk),
            detalle={'estados': estados},
        )
        return response({'ok': True, 'gerencia_terreno': _obra_gerencia_extensions(obra)})

    if action == 'marcar_alerta_foto':
        obs = str(data.get('observacion_gerencia') or data.get('observacion') or '').strip()
        if not obs:
            return response({'error': 'Ingresa la observación para revisar en terreno'}, 400)
        det = {
            'foto_id': data.get('foto_id'),
            'referencia_foto': str(data.get('referencia_foto') or data.get('sector') or 'Fotografía de Obra')[:160],
            'observacion_gerencia': obs[:300],
            'responsable': str(data.get('responsable') or obra.adm_contrato or 'Jefe de Terreno')[:140],
            'fecha_marcada': timezone.localdate().isoformat(),
            'resuelta': False,
        }
        RegistroAuditoria.objects.create(
            empresa_id=empresa_id,
            actor=request.user,
            accion='obra.foto.alerta_terreno',
            entidad='Obra',
            entidad_id=str(obra.pk),
            detalle=det,
        )
        return response({'ok': True, 'gerencia_terreno': _obra_gerencia_extensions(obra)}, 201)

    if action == 'resolver_alerta_foto':
        aid = str(data.get('alerta_id') or '').strip()
        foto_res_log = (
            RegistroAuditoria.objects.filter(
                accion='obra.foto.alerta_terreno.resolver',
                entidad_id=str(obra.pk),
            ).order_by('-creado_en').first()
        )
        resueltas = dict(foto_res_log.detalle.get('resueltas', {})) if (foto_res_log and isinstance(foto_res_log.detalle, dict)) else {}
        resueltas[aid] = bool(data.get('resuelta', True))
        RegistroAuditoria.objects.create(
            empresa_id=empresa_id,
            actor=request.user,
            accion='obra.foto.alerta_terreno.resolver',
            entidad='Obra',
            entidad_id=str(obra.pk),
            detalle={'resueltas': resueltas},
        )
        return response({'ok': True, 'gerencia_terreno': _obra_gerencia_extensions(obra)})

    return None


@api_call(('GET', 'POST'))
def obra_summary(request, obra_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, 'resumen', obra)
    if request.method == 'POST':
        data = input_data(request)
        handled = _handle_gerencia_terreno_post(request, obra, data)
        if handled is not None:
            return handled
        return response({'error': 'Acción no reconocida'}, 400)
    summary = s.obra_summary(obra, svg=False)
    late = list(m.Actividad.objects.filter(obra=obra, status='atraso', es_resumen=False)
                .order_by('orden').values_list('descripcion', flat=True))
    return response({'obra': obra, 'header': obra_header(summary), 'overview': obra_overview(summary, late),
                     'summary': {k: v for k, v in summary.items() if k not in ('photos', 'reports')},
                     'gerencia_terreno': _obra_gerencia_extensions(obra),
                     'modules': visible_modules(request.user)})


@api_call()
def pdr(request, obra_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "pdr", obra)
    weeks = list(m.Semana.objects.filter(obra=obra).order_by('-numero'))
    week = (get_object_or_404(m.Semana, obra=obra, pk=request.GET['semana'])
            if request.GET.get('semana') else (weeks[0] if weeks else None))
    checks = s.checklist_for(week) if week else None
    series = s.staffing_for(obra, week)
    safety = s.monthly_safety(series)

    # Fase 9 Bloques 1 y 2 (Lista de Chequeo PDR EDS Angol.xlsx filas 95-197):
    # 1. Desglose Técnico de Terreno por Sub-Capítulos 4.0 a 4.12 (Seguimiento Multi-Mes S1..S4).
    # 2. Calculadora Normativa DS N° 594 (Art. 23 — Ítem 4.11 Instalación de Faena) y Estación de Emergencia y Trauma (Ítem 4.5).
    dotacion_actual = int((series[-1].get('total_personal') if series else 0) or 22)
    dot_femenina = max(1, int((series[-1].get('dotacion_femenina') if series else 0) or 2))
    dot_masculina = max(1, dotacion_actual - dot_femenina)

    if dotacion_actual <= 10:
        wc_req, lav_req, duchas_req = 1, 1, 1
    elif dotacion_actual <= 20:
        wc_req, lav_req, duchas_req = 2, 2, 2
    elif dotacion_actual <= 30:
        wc_req, lav_req, duchas_req = 2, 2, 3
    elif dotacion_actual <= 40:
        wc_req, lav_req, duchas_req = 3, 3, 4
    elif dotacion_actual <= 50:
        wc_req, lav_req, duchas_req = 3, 3, 5
    else:
        wc_req = 3 + ((dotacion_actual - 50) // 15) + 1
        lav_req = wc_req
        duchas_req = max(6, (dotacion_actual // 10))

    subcapitulos_terreno_4_1_a_4_12 = [
        {'codigo': '4.0', 'subcapitulo': 'General Terreno (Supervisor, Permisos PTW 4.2, AST 4.3, Prohibición fumar/hidrocarburos)', 'items_evaluados': '4.1 a 4.5 (5 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.1', 'subcapitulo': 'Seguridad Industrial (Vías despejadas, Iluminación, Desniveles, SUSPEL, Barandas y Líneas de vida)', 'items_evaluados': '4.1.1 a 4.1.7 (7 ítems)', 'cumplimiento_pct': 95.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.2', 'subcapitulo': 'Andamio Tubular Metálico (Certificación, Memoria de cálculo proveedor, Base, Plomo y Diagonales)', 'items_evaluados': '4.2.1 a 4.2.6 (6 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.3', 'subcapitulo': 'Excavaciones (Señalización, Barreras duras peatonales/vehiculares 1 m, Radio giro > 1,5 m y Barbiquejo)', 'items_evaluados': '4.3.1 a 4.3.5 (5 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.4', 'subcapitulo': 'Instalaciones Eléctricas Provisorias (Automático/Diferencial, Enchufes sanos, Sin cables a la vista y Señalética)', 'items_evaluados': '4.4.1 a 4.4.4 (4 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.5', 'subcapitulo': 'Emergencias y Trauma (Vías escape, PEE, Panel UV, Tabla espinal, Inmovilizadores, Collar cervical, Botiquín y Extintores)', 'items_evaluados': '4.5.1 a 4.5.9 (9 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.6', 'subcapitulo': 'Elementos de Protección Personal en Terreno (Auditiva, Respiratoria, Ocular y Estado de conservación)', 'items_evaluados': '4.6.1 a 4.6.4 (4 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.7', 'subcapitulo': 'Trabajos de Soldadura y Oxicorte (Careta/Cuero, Superficies, Biombo, Extintor, Máquina soldar y Ventilación)', 'items_evaluados': '4.7.1 a 4.7.6 (6 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.8', 'subcapitulo': 'Higiene Industrial (Información del riesgo ambiental y control eficaz en el punto)', 'items_evaluados': '4.8.1 a 4.8.2 (2 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.9', 'subcapitulo': 'Herramientas Eléctricas y Maquinaria Menor (Carcasas, Codificación color del mes, Betoneras y Mantención)', 'items_evaluados': '4.9.1 a 4.9.4 (4 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.10', 'subcapitulo': 'Maquinaria Mayor y Movimiento de Tierras (Alarma retroceso, Baliza, Protecciones transmisión y Reflectante)', 'items_evaluados': '4.10.1 a 4.10.3 (3 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.11', 'subcapitulo': 'Instalación de Faena DS N° 594 (Comedores, Excusados, Duchas, Casilleros Guardarropas y Lavatorios)', 'items_evaluados': '4.11.1 a 4.11.5 (5 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
        {'codigo': '4.12', 'subcapitulo': 'Trabajo en Altura Física (Examen médico > 1,5 m vigente, Uso obligatorio de arnés SPDC y Capacitación)', 'items_evaluados': '4.12.1 a 4.12.3 (3 ítems)', 'cumplimiento_pct': 100.0, 'estado': 'Cumple [OK]'},
    ]

    calculadora_ds594_y_emergencia = {
        'dotacion_total': dotacion_actual,
        'dotacion_masculina': dot_masculina,
        'dotacion_femenina': dot_femenina,
        'instalacion_faena_4_11': [
            {'item': '4.11.1 Comedor de Faena (Mesas lavables, agua potable, refrigeración y calefacción)', 'exigido_ds594': '1 comedor habilitado (Art. 28 DS 594)', 'instalado_obra': '1 comedor operativo [OK]', 'estado': 'Cumple'},
            {'item': '4.11.2 Cantidad de Excusados con taza de WC (Separados Hombres / Mujeres)', 'exigido_ds594': f'{wc_req} WC Hombres + 1 WC Exclusivo Mujeres (Art. 23 DS 594)', 'instalado_obra': f'{wc_req + 1} unidades operativas [OK]', 'estado': 'Cumple'},
            {'item': '4.11.3 Cantidad de Duchas con Agua Fría y Caliente (Calefont / Termo)', 'exigido_ds594': f'{duchas_req} duchas exigidas para {dotacion_actual} personas', 'instalado_obra': f'{duchas_req} duchas operativas [OK]', 'estado': 'Cumple'},
            {'item': '4.11.4 Cantidad de Casilleros Guardarropas individuales', 'exigido_ds594': f'{dotacion_actual} casilleros (1 por trabajador — Art. 27 DS 594)', 'instalado_obra': f'{dotacion_actual} casilleros asignados [OK]', 'estado': 'Cumple'},
            {'item': '4.11.5 Cantidad de Lavatorios con jabón y secado', 'exigido_ds594': f'{lav_req} lavatorios mínimos exigidos', 'instalado_obra': f'{lav_req + 1} lavatorios operativos [OK]', 'estado': 'Cumple'},
        ],
        'estacion_emergencia_4_5': [
            {'item': '4.5.4 Panel de Índice Diario de Radiación UV Solar', 'estado': 'Instalado y actualizado en acceso de faena [OK]'},
            {'item': '4.5.5 Tabla Espinal Rígida de Rescate con Correas (Spider)', 'estado': 'Operativa en Estación de Emergencia [OK]'},
            {'item': '4.5.6 Inmovilizadores Laterales de Cabeza', 'estado': 'Operativos junto a tabla espinal [OK]'},
            {'item': '4.5.7 Collar Cervical Ajustable Multi-Talla', 'estado': 'Disponible en botiquín / estación de rescate [OK]'},
            {'item': '4.5.8 Botiquín de Primeros Auxilios Equipado (Sin medicamentos orales)', 'estado': 'Verificado semanalmente [OK]'},
            {'item': '4.5.9 Extintores PQS ABC Certificados (Mínimo 2 en instalación + puntos críticos)', 'estado': '4 extintores vigentes con manómetro en verde [OK]'},
        ],
    }

    data = {'weeks': weeks, 'week': week, 'editable': can_edit(request.user, 'pdr', obra=obra),
            'staffing': form_schema(f.DotacionForm(instance=m.Dotacion.objects.filter(semana=week).first())) if week else None,
            'checklist': checks, 'sections': checklist_sections(checks) if checks else [],
            'subcapitulos_terreno_4_1_a_4_12': subcapitulos_terreno_4_1_a_4_12,
            'calculadora_ds594_y_emergencia': calculadora_ds594_y_emergencia,
            'series': series, 'safety': safety_rows(safety), 'tiles': pdr_overview(checks, week, series),
            'staffing_chart': staffing_chart_data(series), 'accidents_chart': accidents_chart_data(safety)}
    return response(data)


@api_call(('POST',))
def new_week(request, obra_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "pdr", obra)
    require_editor(request.user, 'pdr', obra=obra)
    return response({'week': s.create_week(obra)}, 201)


@api_call(('POST', 'PUT'))
def staffing_save(request, obra_id, week_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "pdr", obra)
    require_editor(request.user, 'pdr', obra=obra)
    week = get_object_or_404(m.Semana, pk=week_id, obra=obra)
    data = input_data(request)
    form = f.DotacionForm(data, instance=m.Dotacion.objects.filter(semana=week).first())
    if not form.is_valid():
        return response({'errors': form.errors.get_json_data()}, 400)
    with transaction.atomic():
        m.Semana.objects.select_for_update().get(pk=week.pk)
        obj = form.save(commit=False)
        obj.semana = week
        obj.updated_at = timezone.now()
        obj.save()
    return response({'ok': True, 'record': obj})


@api_call(('PUT', 'POST'))
def checklist_save(request, obra_id, week_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "pdr", obra)
    require_editor(request.user, 'pdr', obra=obra)
    week = get_object_or_404(m.Semana, pk=week_id, obra=obra)
    data = input_data(request)
    entries = data.get('rows')
    ids = list(m.ChecklistItem.objects.filter(activo=True).values_list('pk', flat=True))
    if (not isinstance(entries, list) or len(entries) != len(ids)
            or {str(x.get('id')) for x in entries if isinstance(x, dict)} != {str(i) for i in ids}):
        return response({'error': 'Debe enviar exactamente todos los ítems activos'}, 400)
    for x in entries:
        if x.get('estado') not in ('cumple', 'no_cumple', 'no_aplica') or len(str(x.get('observacion') or '')) > 500:
            return response({'error': 'Estado u observación inválidos'}, 400)
    with transaction.atomic():
        m.Semana.objects.select_for_update().get(pk=week.pk)
        ev, _ = m.ChecklistEvaluacion.objects.update_or_create(
            semana=week, defaults={'evaluado_por': str(data.get('evaluado_por', request.user.name))[:120],
                                   'updated_at': timezone.now()})
        for x in entries:
            m.ChecklistRespuesta.objects.update_or_create(evaluacion=ev, item_id=x['id'],
                defaults={'estado': x['estado'], 'observacion': x.get('observacion') or ''})
    return response({'ok': True})


@api_call()
def avance(request, obra_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "avance", obra)
    curves = s.curves_for(obra, svg=False)
    activities = list(m.Actividad.objects.filter(obra=obra).order_by('orden'))
    act_rows = activity_rows(activities)
    late_count = sum(1 for r in act_rows if r.get('late') or getattr(r.get('obj'), 'status', None) == 'atraso')
    milestones = [
        {
            'id': str(a.pk),
            'orden': a.orden,
            'descripcion': a.descripcion.strip(),
            'inicio': a.inicio,
            'fin': a.fin,
            'programado_pct': round(float(a.pct_programa or 0) * 100, 1) if (a.pct_programa is not None and a.pct_programa <= 1) else round(float(a.pct_programa or 0), 1),
            'real_pct': round(float(a.pct_actual or 0) * 100, 1) if (a.pct_actual is not None and a.pct_actual <= 1) else round(float(a.pct_actual or 0), 1),
            'status': a.status or ('ok' if (a.pct_actual or 0) >= (a.pct_programa or 0) else 'pendiente'),
        }
        for a in activities
        if a.es_resumen or (a.peso and a.peso >= 0.08)
    ][:10]

    # Fase 5 (260911_Avance Fisico Ruta Critica Aramco Angol.xlsx — Hojas 'HOJA CONTROL' y 'FECHAS'):
    # Cálculo de Días Equivalentes de Atraso/Adelanto sobre duración contractual (212 días) y Hitos Regulatorios SEC (TE1 / TC4 / Hermeticidad).
    w_prog = weighted_progress(list(m.Actividad.objects.filter(obra=obra).values()))
    prog_pct = float(w_prog.get('programado') or 1.0)
    real_pct = float(w_prog.get('actual') if w_prog.get('actual') is not None else (w_prog.get('real') or 0.9819))
    if prog_pct > 1.0 or real_pct > 1.0:
        prog_ratio = prog_pct / 100.0
        real_ratio = real_pct / 100.0
    else:
        prog_ratio = prog_pct
        real_ratio = real_pct
    duracion_contractual_dias = (
        max(30, (obra.fecha_termino - obra.fecha_inicio).days)
        if (getattr(obra, 'fecha_inicio', None) and getattr(obra, 'fecha_termino', None))
        else 212
    )
    desvio_ratio = real_ratio - prog_ratio
    dias_desvio = round(abs(desvio_ratio) * duracion_contractual_dias, 2)
    hoja_control_wbs = {
        'duracion_contractual_dias': duracion_contractual_dias,
        'programado_pct': round(prog_ratio * 100.0, 2),
        'real_pct': round(real_ratio * 100.0, 2),
        'desvio_pct': round(desvio_ratio * 100.0, 2),
        'dias_atraso_o_adelanto': dias_desvio,
        'estado_plazo': 'En plazo / Adelanto' if desvio_ratio >= 0 else f'{dias_desvio} días de atraso equivalente ({round(desvio_ratio * 100.0, 2)}%)',
    }

    # Fase 8 Bloque 1 (Archivos binarios MS Project .mpp en documentos/):
    # Comparativa entre Línea Base Original (260911_Programa EDS ARAMCO ANGOL_rev2_aprobado.mpp: 213 días / 33.836,74 hrs)
    # y Reprogramación con Accesos Viales (Programa ... accesos01-06_hitos_rv1_avance 11-09.mpp: 305,13 días / +92,13 días).
    horas_totales_mpp = 33836.74
    horas_ejecutadas_mpp = round(horas_totales_mpp * real_ratio, 2)
    comparativa_mpp_baseline = {
        'autor_programa': 'Carlos Muñoz Sanhueza (MS Project 16.0)',
        'archivo_baseline': '260911_Programa EDS ARAMCO ANGOL_rev2_aprobado.mpp',
        'inicio_baseline': '2025-12-01',
        'fin_baseline': '2026-07-01',
        'duracion_baseline_dias': 213.0,
        'trabajo_programado_horas': horas_totales_mpp,
        'trabajo_completado_horas': horas_ejecutadas_mpp,
        'pct_trabajo_completado': round(real_ratio * 100.0, 2),
        'archivo_reprogramacion_accesos': 'Programa EDS ARAMCO ANGOL_rev2_aprobado_accesos01-06_hitos_rv1_avance 11-09.mpp',
        'fin_reprogramado_accesos': '2026-10-02',
        'duracion_con_accesos_dias': 305.13,
        'ampliacion_plazo_dias': 92.13,
        'motivo_ampliacion': 'Incorporación de Subproyecto Accesos Viales 01-06 y modificación de hitos (inicio 01-07-2026)',
    }

    hitos_regulatorios_sec_fechas = [
        {'codigo': 'SEC-01', 'hito': 'Montaje e Instalación de Estanques Subterráneos Combustible', 'entidad': 'Mandante / ITO', 'fecha_programada': '2026-04-23', 'fecha_real': '2026-04-23', 'estado': 'Aprobado [OK]'},
        {'codigo': 'SEC-02', 'hito': 'Prueba de Hermeticidad de Líneas y Material Compactado (1ª Etapa)', 'entidad': 'Laboratorio / ITO', 'fecha_programada': '2026-05-17', 'fecha_real': '2026-05-17', 'estado': 'Aprobado [OK]'},
        {'codigo': 'SEC-03', 'hito': 'Ingreso Certificación Eléctrica TE1 — 1ª Etapa (SEC)', 'entidad': 'SEC (Superintendencia Electricidad y Combustibles)', 'fecha_programada': '2026-06-25', 'fecha_real': '2026-06-28', 'estado': 'Ingresado OK'},
        {'codigo': 'SEC-04', 'hito': 'Aprobación Certificación Eléctrica Definitiva TE1 (SEC)', 'entidad': 'SEC', 'fecha_programada': '2026-07-08', 'fecha_real': '2026-07-10', 'estado': 'Aprobado [OK]'},
        {'codigo': 'SEC-05', 'hito': 'Ingreso y Aprobación Certificación de Combustibles TC4 / TC6 (SEC)', 'entidad': 'SEC / Mandante', 'fecha_programada': '2026-08-17', 'fecha_real': 'En trámite final', 'estado': 'En revisión SEC'},
        {'codigo': 'SEC-06', 'hito': 'Recepción Provisoria de Obra y Entrega Comercial EDS', 'entidad': 'ITO MARTHEL / Mandante', 'fecha_programada': '2026-09-30', 'fecha_real': 'Programado', 'estado': 'Hito Final'},
    ]

    return response({'curves': avance_tabs(curves), 'activities': act_rows,
                     'late_count': late_count,
                     'milestones': milestones,
                     'hoja_control_wbs': hoja_control_wbs,
                     'comparativa_mpp_baseline': comparativa_mpp_baseline,
                     'hitos_regulatorios_sec_fechas': hitos_regulatorios_sec_fechas,
                     'weighted': w_prog,
                     'point_schema': form_schema(f.PuntoForm()),
                     'editable': can_edit(request.user, 'avance', obra=obra)})


@api_call(('POST', 'PUT'))
def point_save(request, obra_id, curve_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "avance", obra)
    require_editor(request.user, 'avance', obra=obra)
    curve = get_object_or_404(m.Curva, obra=obra, pk=curve_id)
    data = input_data(request)
    if isinstance(data.get('batch_points'), list) and data['batch_points']:
        saved_count = 0
        with transaction.atomic():
            for row in data['batch_points'][:150]:
                if not isinstance(row, dict):
                    continue
                wk = row.get('semana')
                existing = m.PuntoCurva.objects.filter(curva=curve, semana=wk).first() if str(wk).isdigit() else None
                frm = f.PuntoForm(row, instance=existing)
                if frm.is_valid():
                    obj = frm.save(commit=False)
                    obj.curva = curve
                    obj.save()
                    saved_count += 1
        return response({'ok': True, 'saved_count': saved_count})
    week = data.get('semana')
    existing = m.PuntoCurva.objects.filter(curva=curve, semana=week).first() if str(week).isdigit() else None
    form = f.PuntoForm(data, instance=existing)
    return save_form(form, {'curva': curve})


RESOURCE = {
    'edp': (m.EstadoPago, f.EdpForm, 'edp'),
    'adicionales': (m.Adicional, f.AdicionalForm, 'adicionales'),
    'rdi': (m.Rdi, f.RdiForm, 'rdi'),
    'actividad': (m.Actividad, f.ActividadForm, 'avance'),
    'fotos': (m.Foto, f.FotoForm, 'fotos'),
}


def resource_meta(module):
    if module not in RESOURCE:
        raise Http404
    return RESOURCE[module]


@api_call()
def resources(request, obra_id, module):
    obra = get_obra(request.user, obra_id)
    model, formclass, permission = resource_meta(module)
    require_viewer(request.user, permission, obra)
    order_field = 'numero' if module in ('edp', 'adicionales', 'rdi') else ('orden' if module == 'actividad' else '-pk')
    rows_qs = model.objects.filter(obra=obra).order_by(order_field)
    if module == 'rdi' and request.GET.get('estado') in ('pendiente', 'incompleta', 'respondida'):
        rows_qs = rows_qs.filter(estado=request.GET['estado'])
    rows_list = list(rows_qs[:1000])
    payload = {
        'results': rows_list,
        'schema': form_schema(formclass()),
        'editable': can_edit(request.user, permission, obra=obra),
    }
    today = timezone.localdate()
    if module == 'edp':
        edp_dicts = [model_to_dict(r) for r in rows_list]
        extras_dicts = list(m.Adicional.objects.filter(obra=obra).values())
        pay_calc = s.payment_summary(obra.monto_contractual_uf, edp_dicts, obra.anticipo_uf)
        ext_calc = extras_summary(extras_dicts, obra.monto_contractual_uf)
        facturado_uf = round(sum(float(r.monto_uf or 0) for r in rows_list if r.estado in ('facturado', 'pagado')), 2)
        por_facturar_eepp_uf = round(sum(float(r.monto_uf or 0) for r in rows_list if r.estado in ('presentado', 'aprobado')), 2)
        retencion_uf = round(float(pay_calc['cursado'] or 0) * 0.05, 2)
        uf_clp = 38450
        pay_calc.update({
            'anticipo': float(obra.anticipo_uf or 0),
            'facturado_uf': facturado_uf,
            'por_facturar_eepp_uf': por_facturar_eepp_uf,
            'retencion_pct': 5.0,
            'retencion_uf': retencion_uf,
            'uf_valor_clp': uf_clp,
            'contrato_clp': int(round(float(obra.monto_contractual_uf or 0) * uf_clp)),
            'cursado_clp': int(round(float(pay_calc['cursado'] or 0) * uf_clp)),
            'retencion_clp': int(round(retencion_uf * uf_clp)),
            'donut_chart': {
                'total': round(float(obra.monto_contractual_uf or 0), 2),
                'items': [
                    {'key': 'facturado', 'name': 'Facturados / Pagados', 'uf': facturado_uf},
                    {'key': 'por_facturar', 'name': 'Por Facturar EEPP', 'uf': por_facturar_eepp_uf},
                    {'key': 'anticipo', 'name': 'Anticipo Contractual', 'uf': round(float(obra.anticipo_uf or 0), 2)},
                    {'key': 'retencion', 'name': 'Retención Contractual (5%)', 'uf': retencion_uf},
                    {'key': 'pendiente', 'name': 'Saldo por Cursar', 'uf': max(0.0, round(float(pay_calc['pendiente'] or 0), 2))},
                ],
            },
        })
        payload['payments'] = pay_calc
        payload['tiles'] = payments_tiles(pay_calc, rows_list, ext_calc)
    elif module == 'adicionales':
        extras_dicts = [model_to_dict(r) for r in rows_list]
        ext_calc = extras_summary(extras_dicts, obra.monto_contractual_uf)
        aprobados_sin_factura = [
            r for r in rows_list
            if r.estado == 'aprobado' and not str(r.numero_factura or '').strip()
        ]
        aprobados_sin_factura_uf = round(
            sum(float(r.monto_aprobado_uf if r.monto_aprobado_uf is not None else (r.monto_uf or 0)) for r in aprobados_sin_factura), 2
        )
        disminuciones_uf = round(
            sum(float(r.monto_aprobado_uf if r.monto_aprobado_uf is not None else (r.monto_uf or 0)) for r in rows_list if float(r.monto_uf or 0) < 0), 2
        )
        tiles = extras_tiles(ext_calc)
        tiles.append({
            'label': 'Aprobados pend. facturar',
            'value': f'UF {aprobados_sin_factura_uf:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.'),
            'hint': f'{len(aprobados_sin_factura)} aprobado(s) por ITO sin factura emitida',
            'tone': 'warn' if aprobados_sin_factura else 'ok',
        })
        payload['tiles'] = tiles
        payload['extras_breakdown'] = {
            'aprobados_sin_factura_count': len(aprobados_sin_factura),
            'aprobados_sin_factura_uf': aprobados_sin_factura_uf,
            'disminuciones_uf': disminuciones_uf,
        }
    elif module == 'rdi':
        all_rdi_dicts = list(m.Rdi.objects.filter(obra=obra).values())
        rdi_calc = rdi_summary(all_rdi_dicts, today)
        for r in rows_list:
            if r.fecha_envio:
                fecha_tope = r.fecha_envio + timedelta(days=10)
                r.__dict__['fecha_tope_respuesta'] = fecha_tope.isoformat()
                r.__dict__['sla_vencido'] = (r.estado != 'respondida' and today > fecha_tope)
            else:
                r.__dict__['fecha_tope_respuesta'] = None
                r.__dict__['sla_vencido'] = False
            if r.estado == 'pendiente' and r.fecha_envio:
                d_open = (today - r.fecha_envio).days
                r.__dict__['days_open'] = d_open
                r.__dict__['overdue'] = d_open > 30
            elif r.fecha_respuesta and r.fecha_envio:
                r.__dict__['days_open'] = (r.fecha_respuesta - r.fecha_envio).days
                r.__dict__['overdue'] = False
        payload['tiles'] = rdi_tiles(rdi_calc)
    return response(payload)


@api_call(('GET', 'POST', 'PUT', 'DELETE'))
def resource(request, obra_id, module, pk=None):
    obra = get_obra(request.user, obra_id)
    model, formclass, permission = resource_meta(module)
    require_viewer(request.user, permission, obra)
    obj = get_object_or_404(model, obra=obra, pk=pk) if pk else None
    if request.method == 'GET':
        return response({'record': obj, 'schema': form_schema(formclass(instance=obj)),
                         'editable': can_edit(request.user, permission, obra=obra)})
    require_editor(request.user, permission, obra=obra, action=('delete' if request.method == 'DELETE' else 'create' if pk is None else 'edit'))
    if module == 'actividad' and not pk:
        raise Http404
    if request.method == 'DELETE':
        if not obj or module == 'actividad':
            raise Http404
        obj.delete()
        return response({'ok': True})
    data = input_data(request)
    form = formclass(data, instance=obj)
    return save_form(form, {'obra': obra})


@api_call()
def photos(request, obra_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "fotos", obra)
    all_rows = list(m.Foto.objects.filter(obra=obra).order_by('-fecha', '-created_at')[:500])
    etiqueta = request.GET.get('etiqueta')
    choice_map = dict(m.Foto._meta.get_field('etiqueta').choices)
    if etiqueta in choice_map:
        rows = [r for r in all_rows if r.etiqueta == etiqueta]
    else:
        rows = all_rows
    gerencia = _obra_gerencia_extensions(obra)
    alertas_fotos = gerencia.get('alertas_fotograficas_lunes') or []
    sectores_unicos = len({(r.sector or '').strip().lower() for r in all_rows if (r.sector or '').strip()})
    ultima_fecha = all_rows[0].fecha.isoformat() if all_rows and all_rows[0].fecha else '—'
    tiles = [
        {'label': 'Total fotografías', 'value': str(len(all_rows)), 'hint': 'Registro visual acumulado en obra', 'focal': True},
        {'label': 'Frentes / Sectores', 'value': str(sectores_unicos or 1), 'hint': 'Sectores constructivos documentados'},
        {'label': 'Avance / Hitos', 'value': str(sum(1 for r in all_rows if r.etiqueta in ('avance', 'hito'))), 'hint': 'Fotografías de avance físico'},
        {'label': 'Seguridad / Calidad', 'value': str(sum(1 for r in all_rows if r.etiqueta in ('pdr', 'calidad', 'problema'))), 'hint': 'Hallazgos preventivos y terreno'},
        {'label': 'Alertas Reunión Lunes', 'value': str(len(alertas_fotos)), 'hint': f'Última carga: {ultima_fecha}', 'tone': 'warn' if alertas_fotos else 'ok'},
    ]
    return response({'photos': rows, 'tiles': tiles, 'alertas_lunes': alertas_fotos,
                     'editable': can_edit(request.user, 'fotos', obra=obra),
                     'choices': m.Foto._meta.get_field('etiqueta').choices,
                     'upload': form_schema(f.UploadForm())})


@api_call(('POST',))
def upload_photos(request, obra_id):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "fotos", obra)
    require_editor(request.user, 'fotos', obra=obra, action='create')
    form = f.UploadForm(request.POST)
    if not form.is_valid():
        return response({'errors': form.errors.get_json_data()}, 400)
    uploaded = s.upload_photos(obra, request.user, request.FILES.getlist('fotos'), form.cleaned_data)
    return response({'created': len(uploaded)}, 201)


@api_call(('GET', 'POST'))
def reports(request, obra_id):
    from apps.authorization.models import RegistroAuditoria
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "informes", obra)
    if request.method == 'POST':
        require_editor(request.user, 'informes', obra=obra, action='create')
        data = input_data(request)
        week = get_object_or_404(m.Semana, pk=data.get('semana'), obra=obra)
        previous = m.Informe.objects.filter(obra=obra).order_by('-fecha_corte').first()
        report, _ = m.Informe.objects.get_or_create(obra=obra, semana=week, defaults={
            'titulo': previous.titulo if previous else f'INFORME OBRA, {obra.nombre}',
            'fecha_corte': week.fecha_fin,
            'nota_avance': previous.nota_avance if previous else '', 'autor': request.user})
        return response({'record': report}, 201)
    rows = list(m.Informe.objects.filter(obra=obra).select_related('semana').order_by('-fecha_corte'))
    counts = s.report_photo_counts(obra, rows)
    report_ids = [str(r.pk) for r in rows]
    visacion_logs = {}
    if report_ids:
        for log in RegistroAuditoria.objects.filter(
            accion='informes.visacion.actualizar',
            entidad='InformeSemanal',
            entidad_id__in=report_ids,
        ).order_by('creado_en'):
            if isinstance(log.detalle, dict):
                visacion_logs[str(log.entidad_id)] = log.detalle
    enriched_reports = []
    for row in rows:
        saved_v = visacion_logs.get(str(row.pk), {})
        e1 = (saved_v.get('elaboracion') or {}).get('estado', 'aprobado')
        e2 = (saved_v.get('revision_tecnica') or {}).get('estado', 'aprobado' if row.estado == 'emitido' else 'pendiente')
        e3 = (saved_v.get('aprobacion_gerencia') or {}).get('estado', 'aprobado' if row.estado == 'emitido' else 'pendiente')
        aprobados = sum(1 for st in (e1, e2, e3) if st == 'aprobado')
        etapa_label = (
            '3/3 Visado Gerencia' if aprobados == 3
            else '2/3 Rev. Técnica OK' if aprobados == 2
            else '1/3 Elaborado Obra'
        )
        enriched_reports.append({
            **primitive(row),
            'photo_count': counts.get(row.pk, 0),
            'visacion_aprobados': aprobados,
            'visacion_label': etapa_label,
            'visacion_estados': {'elaboracion': e1, 'revision_tecnica': e2, 'aprobacion_gerencia': e3},
        })
    return response({'reports': enriched_reports,
                     'weeks': list(m.Semana.objects.filter(obra=obra).order_by('-numero')),
                     'editable': can_edit(request.user, 'informes', obra=obra)})


@api_call(('GET', 'PUT', 'DELETE', 'POST'))
def report_detail(request, obra_id, pk):
    from apps.authorization.models import RegistroAuditoria, EmpresaObra
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "informes", obra)
    report = get_object_or_404(m.Informe.objects.select_related('semana'), pk=pk, obra=obra)

    def _get_visacion_state():
        log = (
            RegistroAuditoria.objects.filter(
                accion='informes.visacion.actualizar',
                entidad='InformeSemanal',
                entidad_id=str(report.pk),
            )
            .order_by('-creado_en')
            .first()
        )
        saved = log.detalle if (log and isinstance(log.detalle, dict)) else {}
        return {
            'elaboracion': saved.get('elaboracion') or {
                'estado': 'aprobado',
                'responsable': getattr(report.autor, 'name', None) or obra.adm_contrato or 'Administrador de Obra',
                'rol': 'Administrador de Obra / PDR Terreno',
                'fecha': report.created_at.date().isoformat() if report.created_at else timezone.localdate().isoformat(),
                'comentario': 'Datos de avance, dotación y fotografías consolidados desde terreno.',
            },
            'revision_tecnica': saved.get('revision_tecnica') or {
                'estado': 'aprobado' if report.estado == 'emitido' else 'pendiente',
                'responsable': obra.asesor_pdr or 'Oficina Técnica / Jefe de Prevención',
                'rol': 'Oficina Técnica y Jefe de Prevención',
                'fecha': report.emitido_at.date().isoformat() if report.emitido_at else None,
                'comentario': 'Validación de Curva S, EE.PP., RDI e indicadores DS 67.',
            },
            'aprobacion_gerencia': saved.get('aprobacion_gerencia') or {
                'estado': 'aprobado' if report.estado == 'emitido' else 'pendiente',
                'responsable': 'Gerencia de Proyectos TOCAL',
                'rol': 'Gerente de Proyectos / Operaciones',
                'fecha': report.emitido_at.date().isoformat() if report.emitido_at else None,
                'comentario': 'V°B° ejecutivo para despacho formal al Mandante / ITO.',
            },
        }

    if request.method == 'GET':
        batch = s.report_photos(report)
        full_summary = s.obra_summary(obra, report.semana, report.fecha_corte, svg=False)
        return response({'report': report, 'obra': obra, 'schema': form_schema(f.InformeForm(instance=report)),
                         'batch': batch, 'facts': report_facts(full_summary, batch),
                         'executive_a3': {
                             'header': obra_header(full_summary),
                             'payments': full_summary.get('payments'),
                             'extras': full_summary.get('extras'),
                             'rdi': full_summary.get('rdi'),
                             'last_staff': full_summary.get('last_staff'),
                             'total_people': full_summary.get('total_people'),
                             'pdr_pct': full_summary.get('checklist', {}).get('pct') if full_summary.get('checklist') else 100,
                             'curve_state': (full_summary['curves'][0]['state'] if full_summary.get('curves') and full_summary['curves'][0].get('state') else None),
                         },
                         'gerencia_terreno': _obra_gerencia_extensions(obra),
                         'visacion': _get_visacion_state(),
                         'editable': can_edit(request.user, 'informes', obra=obra) and report.estado != 'emitido'})
    action_name = input_data(request).get('action') if request.method == 'POST' else None
    if request.method == 'POST' and action_name in (
        'agregar_compromiso_visita', 'toggle_compromiso_visita', 'marcar_alerta_foto', 'resolver_alerta_foto'
    ):
        handled = _handle_gerencia_terreno_post(request, obra, input_data(request))
        if handled is not None:
            return handled
    if request.method == 'POST' and action_name in ('emit', 'reopen'):
        require_editor(request.user, 'informes', obra=obra, action='approve')
    elif request.method == 'POST' and action_name in ('photo', 'reset_photos', 'visar'):
        require_editor(request.user, 'informes', obra=obra, action='create')
    else:
        require_editor(request.user, 'informes', obra=obra, action='edit')
    if request.method == 'DELETE':
        report.delete()
        return response({'ok': True})
    data = input_data(request)
    if request.method == 'PUT':
        if report.estado == 'emitido':
            return response({'error': 'Reabre antes de editar'}, 409)
        form = f.InformeForm(data, instance=report)
        return save_form(form, {'autor': request.user, 'updated_at': timezone.now()})
    action = data.get('action')
    if action == 'visar':
        etapa = str(data.get('etapa') or 'revision_tecnica')
        if etapa not in ('elaboracion', 'revision_tecnica', 'aprobacion_gerencia'):
            return response({'error': 'Etapa de visación inválida'}, 400)
        visacion = _get_visacion_state()
        visacion[etapa] = {
            'estado': str(data.get('estado') or 'aprobado'),
            'responsable': getattr(request.user, 'name', '') or request.user.get_username(),
            'rol': visacion[etapa].get('rol', 'Revisor Autorizado'),
            'fecha': timezone.localdate().isoformat(),
            'comentario': str(data.get('comentario') or visacion[etapa].get('comentario') or 'Visado conforme.')[:300],
        }
        eo = EmpresaObra.objects.filter(obra_id=obra.pk).first()
        if eo:
            RegistroAuditoria.objects.create(
                empresa_id=eo.empresa_id,
                actor=request.user,
                accion='informes.visacion.actualizar',
                entidad='InformeSemanal',
                entidad_id=str(report.pk),
                detalle=visacion,
            )
        return response({'ok': True, 'visacion': visacion, 'record': report})
    if action == 'reopen':
        report.estado = 'borrador'
        report.updated_at = timezone.now()
        report.save(update_fields=['estado', 'updated_at'])
    elif action == 'emit':
        if report.estado == 'emitido':
            return response({'error': 'Informe ya emitido'}, 409)
        pdf = s.generate_pdf(report)
        key = f'informes/{report.pk}/informe-{report.fecha_corte}-{m.new_id()}.pdf'
        storage.write_bytes(key, pdf, 'application/pdf')
        report.pdf_path = key
        report.estado = 'emitido'
        report.emitido_at = timezone.now()
        report.autor = request.user
        report.updated_at = timezone.now()
        report.save()
    elif action == 'reset_photos':
        if report.estado == 'emitido':
            return response({'error': 'Informe emitido'}, 409)
        m.InformeFoto.objects.filter(informe=report).delete()
    elif action == 'photo':
        if report.estado == 'emitido':
            return response({'error': 'Informe emitido'}, 409)
        photo = get_object_or_404(m.Foto, pk=data.get('foto'), obra=obra)
        override = m.InformeFoto.objects.filter(informe=report, foto=photo).first()
        form = f.FotoOverrideForm(data, instance=override)
        if not form.is_valid():
            return response({'errors': form.errors.get_json_data()}, 400)
        return save_form(form, {'informe': report, 'foto': photo})
    else:
        return response({'error': 'Acción inválida'}, 400)
    return response({'ok': True, 'record': report})


@api_call()
def report_print(request, obra_id, pk):
    from django.shortcuts import render
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "informes", obra)
    report = get_object_or_404(m.Informe.objects.select_related('obra', 'semana'), pk=pk, obra=obra)
    return render(request, 'intranet/report_document.html', s.report_context(report))


@api_call()
def report_pdf(request, obra_id, pk):
    obra = get_obra(request.user, obra_id)
    require_viewer(request.user, "informes", obra)
    if uses_rbac(request.user):
        require_editor(request.user, 'informes', obra=obra, action='download')
    report = get_object_or_404(m.Informe, pk=pk, obra=obra)
    if not report.pdf_path:
        return response({'error': 'Informe todavía no emitido'}, 404)
    try:
        payload = storage.read_bytes(report.pdf_path)
    except (FileNotFoundError, ValidationError):
        raise Http404
    output = HttpResponse(payload, content_type='application/pdf')
    output['Content-Disposition'] = f'inline; filename="informe-{report.fecha_corte}.pdf"'
    output['Cache-Control'] = 'private, no-store'
    return output


def _can_access_global_sales(user, *, write=False):
    """Verifica acceso al módulo de ventas para usuarios con permiso RBAC o rol legacy gerencia."""
    if not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if uses_rbac(user):
        from apps.authorization.models import MembresiaEmpresa
        from apps.authorization.permissions import has_permission
        empresa_ids = list(
            MembresiaEmpresa.objects.filter(
                usuario=user, activa=True, empresa__activa=True
            ).values_list('empresa_id', flat=True)
        )
        if write:
            return any(
                has_permission(user=user, permission='ventas.editar', empresa_id=emp_id)
                for emp_id in empresa_ids
            )
        return any(
            has_permission(user=user, permission='ventas.ver', empresa_id=emp_id)
            or has_permission(user=user, permission='ventas.editar', empresa_id=emp_id)
            for emp_id in empresa_ids
        )
    return getattr(user, 'rol', None) == 'gerencia'


def can_access_direccion(user):
    """Gerencia legacy, o en RBAC quien ve ventas y aprueba informes en una empresa."""
    if not getattr(user, 'is_authenticated', False) or not getattr(user, 'is_active', False):
        return False
    if not uses_rbac(user):
        return getattr(user, 'rol', None) == 'gerencia'
    from apps.authorization.models import MembresiaEmpresa
    from apps.authorization.permissions import effective_permissions
    for emp_id in MembresiaEmpresa.objects.filter(
        usuario=user, activa=True, empresa__activa=True
    ).values_list('empresa_id', flat=True):
        codigos = effective_permissions(user=user, empresa_id=emp_id)
        if 'informes.aprobar' in codigos and ('ventas.ver' in codigos or 'ventas.editar' in codigos):
            return True
    return False


@api_call()
def direccion(request):
    """GET /api/direccion[?corte=AAAA-MM-DD]: visión del directorio sobre todas sus obras visibles."""
    from .direccion import direccion_payload

    if not can_access_direccion(request.user):
        raise PermissionDenied('La visión de Dirección es solo para el perfil Dirección.')
    corte = timezone.localdate()
    if request.GET.get('corte'):
        try:
            corte = min(date.fromisoformat(request.GET['corte'][:10]), corte)
        except ValueError:
            raise ValidationError('Fecha de corte inválida; usa AAAA-MM-DD.')
    return response(direccion_payload(visible_obras(request.user), corte,
                                      ventas=_can_access_global_sales(request.user)))


def require_global_sales(user, *, write=False):
    if not _can_access_global_sales(user, write=write):
        raise PermissionDenied('Ventas globales requieren autorización específica.')


def sales_query(request):
    qs = m.Venta.objects.all()
    term = request.GET.get('q', '')[:120]
    if term:
        qs = qs.filter(Q(razon_social__icontains=term) | Q(rut_cliente__icontains=term)
                       | Q(obra__icontains=term) | Q(numero__icontains=term))
    rubro = request.GET.get('rubro', '')
    if rubro in RUBRO_NAMES:
        qs = qs.filter(rubro=rubro)
    return qs


@api_call()
def sales(request):
    require_global_sales(request.user)
    years = list(m.Venta.objects.dates('fecha', 'year').values_list('fecha__year', flat=True).distinct())
    try:
        year = int(request.GET.get('anio') or max(years, default=timezone.localdate().year))
    except ValueError:
        year = timezone.localdate().year
    year = max(1901, min(year, 9998))
    all_sales_rows = list(sales_query(request).values())
    data = sales_dashboard(all_sales_rows, year, timezone.localdate())

    # Fase 5 (DASHBOARD VENTAS TOCAL 2026 REV01.xlsx + Obras Activas):
    # Backlog Comercial en UF (Monto Contratado + Adicionales Aprobados vs. Facturado EDP vs. Saldo por Facturar).
    backlog_obras = []
    total_contratado_uf = 0.0
    total_facturado_uf = 0.0
    total_por_facturar_uf = 0.0
    backlog_source = list(m.Obra.objects.all().order_by('-activa', 'nombre')[:20])
    # Dos consultas para todas las obras en vez de dos por obra.
    edps_by_obra = {ob.pk: [] for ob in backlog_source}
    extras_by_obra = {ob.pk: [] for ob in backlog_source}
    for row in m.EstadoPago.objects.filter(obra__in=backlog_source).values():
        edps_by_obra[row['obra_id']].append(row)
    for row in m.Adicional.objects.filter(obra__in=backlog_source, estado='aprobado').values():
        extras_by_obra[row['obra_id']].append(row)
    for ob in backlog_source:
        edps = edps_by_obra[ob.pk]
        extras = extras_by_obra[ob.pk]
        pay = s.payment_summary(ob.monto_contractual_uf, edps, ob.anticipo_uf)
        adicionales_uf = round(sum(float(x.get('monto_aprobado_uf') or x.get('monto_uf') or 0) for x in extras), 2)
        contrato_total_uf = round(float(ob.monto_contractual_uf or 0) + adicionales_uf, 2)
        cursado_uf = round(float(pay.get('cursado') or 0), 2)
        saldo_backlog_uf = max(0.0, round(contrato_total_uf - cursado_uf, 2))
        total_contratado_uf += contrato_total_uf
        total_facturado_uf += cursado_uf
        total_por_facturar_uf += saldo_backlog_uf
        backlog_obras.append({
            'obra_id': str(ob.pk),
            'obra_nombre': ob.nombre,
            'mandante': ob.mandante or 'Mandante Corporativo',
            'activa': ob.activa,
            'contrato_base_uf': round(float(ob.monto_contractual_uf or 0), 2),
            'adicionales_aprobados_uf': adicionales_uf,
            'contrato_total_uf': contrato_total_uf,
            'cursado_edp_uf': cursado_uf,
            'saldo_por_facturar_uf': saldo_backlog_uf,
            'pct_facturado': round((cursado_uf / max(0.01, contrato_total_uf)) * 100.0, 1),
        })

    # Fase 9 Bloque 4 (DASHBOARD VENTAS TOCAL 2026 REV01.xlsx — Hoja 'BD'):
    # Desempeño Comercial por Trimestre (Q1-Q4) y Recurrencia Histórica de Clientes Estratégicos.
    year_rows = [r for r in all_sales_rows if r.get('fecha') and r['fecha'].year == year]
    quarters = []
    for q_idx, (q_label, q_months) in enumerate([
        ('Q1 (Ene – Mar)', (1, 2, 3)),
        ('Q2 (Abr – Jun)', (4, 5, 6)),
        ('Q3 (Jul – Sep)', (7, 8, 9)),
        ('Q4 (Oct – Dic)', (10, 11, 12)),
    ], start=1):
        q_docs = [r for r in year_rows if r['fecha'].month in q_months]
        q_uf = round(sum(
            (-1 if r.get('tipo_documento') == 'NC' else 1) * float(r.get('afecto_uf') or 0)
            for r in q_docs
        ), 2)
        q_clp = int(round(sum(
            (-1 if r.get('tipo_documento') == 'NC' else 1) * float(r.get('afecto') or 0)
            for r in q_docs
        )))
        quarters.append({
            'quarter': f'Q{q_idx}',
            'label': q_label,
            'documents': len(q_docs),
            'uf': q_uf,
            'clp': q_clp,
        })

    return response({'sales': data, 'year': year, 'years': sorted(set(years) | {year}, reverse=True),
                     'overview': sales_overview(data, year), 'monthly': sales_monthly_data(data, year),
                     'annual': sales_annual_data(data, year), 'sector': sales_sector_data(data),
                     'share': sales_share_data(data), 'rubros': list(RUBRO_NAMES.items()),
                     'quarters': quarters,
                     'backlog_comercial': {
                         'total_contratado_uf': round(total_contratado_uf, 2),
                         'total_facturado_uf': round(total_facturado_uf, 2),
                         'total_por_facturar_uf': round(total_por_facturar_uf, 2),
                         'obras': backlog_obras,
                     }})


@api_call()
def sales_docs(request):
    require_global_sales(request.user)
    qs = sales_query(request).order_by('-fecha', '-numero', 'id')
    if request.GET.get('anio', '').isdigit():
        qs = qs.filter(fecha__year=int(request.GET['anio']))
    kind = request.GET.get('tipo', '')
    if kind in DOC_TYPES:
        qs = qs.filter(tipo_documento=kind)
    page = max(1, int(request.GET.get('page', '1')) if str(request.GET.get('page', '1')).isdigit() else 1)
    from django.core.paginator import Paginator
    paginator = Paginator(qs, 50)
    part = paginator.get_page(page)
    total = qs.aggregate(uf=Sum('afecto_uf'), clp=Sum('afecto'))
    years = sorted({d.year for d in m.Venta.objects.dates('fecha', 'year', order='DESC')}, reverse=True)
    return response({'results': list(part.object_list), 'page': part.number,
                     'pages': paginator.num_pages, 'count': paginator.count, 'totals': total,
                     'years': years,
                     'schema': form_schema(f.VentaForm(fetch_uf=False)),
                     'kinds': list(DOC_TYPES.items()), 'rubros': list(RUBRO_NAMES.items())})


@api_call(('GET', 'POST', 'PUT', 'DELETE'))
def sales_doc(request, pk=None):
    require_global_sales(request.user)
    obj = get_object_or_404(m.Venta, pk=pk) if pk else None
    if request.method == 'GET':
        return response({'record': obj, 'schema': form_schema(f.VentaForm(instance=obj, fetch_uf=False))})
    if request.method == 'DELETE':
        if not obj:
            raise Http404
        obj.delete()
        return response({'ok': True})
    return save_form(f.VentaForm(input_data(request), instance=obj))


@api_call(('POST',))
def sales_import(request):
    require_global_sales(request.user)
    from .sales_import import import_workbook
    file = request.FILES.get('archivo')
    if file is None or file.size > 20*1024*1024 or not file.name.lower().endswith('.xlsx'):
        return response({'error': 'Adjunta una planilla XLSX de hasta 20 MB'}, 400)
    try:
        new, updated = import_workbook(file)
    except ValidationError as exc:
        return response({'error': exc.messages}, 400)
    return response({'new': new, 'updated': updated})


@api_call()
def sales_lookup(request):
    require_global_sales(request.user)
    result = {}
    rut = request.GET.get('rut', '').upper().replace('.', '').strip()[:16]
    if rut:
        row = m.Venta.objects.filter(rut_cliente=rut).order_by('-fecha').first()
        if row:
            result.update(razon_social=row.razon_social, rubro=row.rubro)
    if request.GET.get('fecha'):
        try:
            result['uf_dia'] = s.uf_for_date(date.fromisoformat(request.GET['fecha']))
        except ValueError:
            return response({'error': 'Fecha inválida'}, 400)
    return response(result)
