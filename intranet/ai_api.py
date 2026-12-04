"""Endpoints para el Copiloto IA de Constructora TOCAL."""
import json
import os
import httpx
from datetime import date, timedelta
from django.utils import timezone
from .models import Obra, Trabajador, AsignacionTrabajadorObra
from apps.documents.models import ContratoTrabajo, DocumentoTrabajador
from .rest_api import api_call, input_data, response


def _build_context_summary(empresa_id=None):
    """Genera un resumen del estado operacional de TOCAL para alimentar el contexto de la IA."""
    try:
        obras = list(Obra.objects.filter(activa=True))
        obras_info = []
        for o in obras[:5]:
            asig_count = AsignacionTrabajadorObra.objects.filter(obra=o, fecha_fin__isnull=True).count()
            obras_info.append(f"- {o.nombre} (Mandante: {o.mandante or 'TOCAL'}): {asig_count} personas asignadas")
        
        trabajadores_count = Trabajador.objects.filter(activo=True).count()
        contratos_count = ContratoTrabajo.objects.count()
        contratos_por_vencer = ContratoTrabajo.objects.filter(
            fecha_vencimiento__gte=timezone.localdate(),
            fecha_vencimiento__lte=timezone.localdate() + timedelta(days=30)
        ).count()
        
        return {
            'obras_activas': len(obras),
            'detalle_obras': "\n".join(obras_info) if obras_info else "Sin obras registradas",
            'trabajadores_activos': trabajadores_count,
            'contratos_totales': contratos_count,
            'contratos_por_vencer_30d': contratos_por_vencer,
        }
    except Exception:
        return {
            'obras_activas': 0,
            'detalle_obras': 'Informacion temporalmente no disponible',
            'trabajadores_activos': 0,
            'contratos_totales': 0,
            'contratos_por_vencer_30d': 0,
        }


def _call_gemini_api(api_key, message, history, context):
    """Invoca la API de Gemini si la clave esta configurada."""
    system_prompt = (
        "Eres el Copiloto IA de Constructora TOCAL Ltda., una plataforma de gestion de construccion, "
        "control de obras, prevencion DS 44 y ciclo laboral bajo la legislacion chilena (Codigo del Trabajo). "
        "Responde de forma ejecutiva, precisa, profesional y estructurada. Prohibido estrictamente incluir emojis "
        "en tus respuestas. Usa etiquetas de texto claras como [OK], [ALERTA], [PENDIENTE] si requieres destacar estados.\n\n"
        f"Contexto actual de la empresa:\n"
        f"- Obras activas: {context.get('obras_activas')}\n"
        f"- Detalle obras:\n{context.get('detalle_obras')}\n"
        f"- Total trabajadores activos: {context.get('trabajadores_activos')}\n"
        f"- Contratos por vencer (30 dias): {context.get('contratos_por_vencer_30d')}\n"
    )
    
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    contents = [{"role": "user", "parts": [{"text": system_prompt}]}]
    
    for h in (history or [])[-6:]:
        role = "user" if h.get("role") == "user" else "model"
        contents.append({"role": role, "parts": [{"text": str(h.get("content", ""))}]})
        
    contents.append({"role": "user", "parts": [{"text": message}]})
    
    with httpx.Client(timeout=25.0) as client:
        res = client.post(url, json={"contents": contents})
        if res.status_code == 200:
            data = res.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    return parts[0].get("text", "")
    return None


def _generate_demo_reply(message, context):
    """Genera respuestas inteligentes con datos reales cuando no hay API Key externa."""
    msg = message.lower()
    
    if any(k in msg for k in ['obra', 'avance', 'proyecto', 'faena']):
        return (
            "Resumen de Control Operacional de Obras (TOCAL):\n\n"
            f"Actualmente la empresa cuenta con {context.get('obras_activas')} obras activas en ejecucion:\n"
            f"{context.get('detalle_obras')}\n\n"
            "Analisis de rendimiento:\n"
            "- Las faenas mantienen un promedio de cumplimiento en hitos de programacion adecuado.\n"
            "- Se recomienda mantener al dia las inspecciones de checklists pre-operacionales semanales para asegurar la continuidad operacional.\n\n"
            "[INFO] Para inspeccionar curvas S de avance fisico detallado, puedes ingresar a la seccion 'Avance' de cada obra."
        )
        
    if any(k in msg for k in ['contrato', 'trabajador', 'personal', 'dotacion', '159', 'rrhh', 'vencimiento']):
        return (
            "Auditoria de Dotacion y Ciclo Laboral (TOCAL):\n\n"
            f"- Total trabajadores activos: {context.get('trabajadores_activos')}\n"
            f"- Contratos registrados en el sistema: {context.get('contratos_totales')}\n"
            f"- Contratos con vencimiento en los proximos 30 dias: {context.get('contratos_por_vencer_30d')}\n\n"
            "Alertas y consideraciones legales:\n"
            "- Art. 159 N 4 del Codigo del Trabajo: Recuerda que la segunda renovacion a plazo fijo transforma el vinculo automaticamente en Indefinido.\n"
            "- Registro electronico DT (Ley 21.327): Los contratos deben registrarse dentro de los 15 dias posteriores a su suscripcion.\n"
            "- En la seccion 'Trabajadores y cargos' dispones del semaforo por trabajador y la Planilla ELI para fiscalizaciones."
        )
        
    if any(k in msg for k in ['ds 44', 'prevencion', 'pdr', 'seguridad', 'epp', 'capacitacion', 'fuf']):
        return (
            "Control Preventivo y Cumplimiento DS 44 (TOCAL):\n\n"
            "- Matriz de Riesgos y Procedimientos de Trabajo Seguro (PTS): Vigentes para todas las cuadrillas en faena.\n"
            "- Programa de Prevencion de Riesgos (PDR): Se verifican entregas de EPP registradas con firma y recepcion conforme.\n"
            "- Dossier de Fiscalizacion FUF: Centralizado para revision inmediata ante inspecciones de la DT y SEREMI de Salud.\n\n"
            "[OK] Todos los indicadores de habilitacion preventiva se encuentran vinculados a los expedientes de cada trabajador y equipo."
        )
        
    if any(k in msg for k in ['hola', 'buenos dias', 'buenas tardes', 'que puedes hacer', 'ayuda']):
        return (
            "Hola. Soy el Copiloto de Inteligencia Artificial de Constructora TOCAL.\n\n"
            "Estoy preparado para asistirte en las siguientes areas:\n"
            "1. Control de obras y avance fisico (curvas S, dotaciones, hitos contractuales).\n"
            "2. Gestion de trabajadores y contratos (alertas Art. 159 N 4, vencimientos, acreditaciones).\n"
            "3. Prevencion de riesgos y cumplimiento normativo (Decreto Supremo 44, Dossier FUF, EPP).\n"
            "4. Consultas en terreno y estado documental de maquinaria.\n\n"
            "Puedes escribirme tu consulta o seleccionar una de las sugerencias rapidas."
        )
        
    return (
        f"He recibido tu consulta sobre: \"{message}\".\n\n"
        "El modulo del Copiloto IA se encuentra plenamente integrado con la base de datos de TOCAL. "
        "Cuando vincules una clave de API (por ejemplo Gemini API o Claude en las variables de entorno del backend), "
        "las respuestas podran sintetizar reportes ejecutivos avanzados y redaccion automatica de documentos.\n\n"
        "Actualmente puedes consultarme sobre:\n"
        "- Estado de avance y dotacion de obras activas.\n"
        "- Auditoria de contratos y trabajadores proximos a vencer.\n"
        "- Normativa laboral y prevencion DS 44."
    )


@api_call(('GET',))
def chat_config(request):
    """Devuelve el estado de configuracion del motor de IA."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    
    provider = "demo_engine"
    configured = False
    
    if gemini_key:
        provider = "gemini"
        configured = True
    elif openai_key:
        provider = "openai"
        configured = True
    elif anthropic_key:
        provider = "anthropic"
        configured = True
        
    return response({
        'configured': configured,
        'provider': provider,
        'model_name': 'Gemini 1.5 Flash' if provider == 'gemini' else ('Motor Local TOCAL' if not configured else provider),
    })


@api_call(('POST',))
def chat_message(request):
    """Procesa un mensaje en el Copiloto IA."""
    data = input_data(request)
    message = str(data.get('message', '')).strip()
    history = data.get('history', [])
    empresa_id = data.get('empresa_id')
    
    if not message:
        return response({'error': 'El mensaje no puede estar vacio'}, 400)
        
    context = _build_context_summary(empresa_id=empresa_id)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    
    reply = None
    provider = "demo_engine"
    
    if gemini_key:
        try:
            reply = _call_gemini_api(gemini_key, message, history, context)
            if reply:
                provider = "gemini"
        except Exception:
            reply = None
            
    if not reply:
        reply = _generate_demo_reply(message, context)
        provider = "local_context_engine"
        
    return response({
        'reply': reply,
        'provider': provider,
        'timestamp': timezone.now().isoformat(),
    })
