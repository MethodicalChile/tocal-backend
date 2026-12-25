"""
Motor de generacion e interpolacion de plantillas oficiales TOCAL segun plantillas.md.

Implementa los 5 documentos normativos de TOCAL:
1. Contrato de trabajo a plazo fijo (contrato_plazo)
2. Contrato por obra o faena (contrato_obra)
3. Anexo de contrato (prorroga o cambio de hito)
4. Finiquito de contrato de trabajo (finiquito)
5. Ficha de ingreso de personal de obra (ficha)
"""

from datetime import date, datetime
from apps.documents.labor_rules import monto_en_palabras

MESES_ES = [
    'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
    'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'
]


def fecha_larga(d: date | datetime | str | None) -> str:
    """Convierte una fecha a formato 'dd de Mes de aaaa'."""
    if not d:
        return ""
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d.split('T')[0])
        except Exception:
            return d
    elif isinstance(d, datetime):
        d = d.date()
    mes = MESES_ES[d.month - 1]
    return f"{d.day} de {mes} de {d.year}"


def fecha_corta(d: date | datetime | str | None) -> str:
    """Convierte una fecha a formato 'dd/mm/aaaa'."""
    if not d:
        return ""
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d.split('T')[0])
        except Exception:
            return d
    elif isinstance(d, datetime):
        d = d.date()
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def formato_pesos(monto: int | float | None) -> str:
    """Formatea un monto como '$123.456' con separador de miles chileno."""
    if monto is None:
        return "$0"
    m = int(round(monto))
    # Formato con separador de miles con punto
    formatted = f"{m:,}".replace(',', '.')
    return f"${formatted}"


PLANTILLA_CONTRATO_PLAZO = """CONTRATO DE TRABAJO A PLAZO FIJO
CONSTRUCTORA TOCAL LTDA.

En {ciudad}, a {fecha_emision}, entre la empresa CONSTRUCTORA TOCAL LTDA., en adelante "EMPLEADOR", representada legalmente por su representante legal, y Don(ña) {nombre}, Rut: {rut}, {estado_civil}, de nacionalidad {nacionalidad}, nacido el {fecha_nacimiento}, domiciliado en {domicilio}, Correo Electronico ({correo}), en adelante el "TRABAJADOR", se ha convenido el siguiente contrato de trabajo:

PRIMERO: Alcance de las actividades y declaracion
El "EMPLEADOR" contrata al "TRABAJADOR" quien acepta y se compromete a desempenar para el "EMPLEADOR" la actividad de "{cargo}", en la obra "{obra}" en adelante "la Obra", ubicada en {direccion_obra}.

SEGUNDO: Obligaciones adicionales
Asi mismo se deja constancia que el trabajador se compromete a realizar otras obligaciones que imponga el "EMPLEADOR" tales como:
a) Marcar tarjeta de asistencia o a la falta de esta, firmar en orden cronologico el libro de asistencia, donde debera registrar dia a dia la hora de entrada, de salida y hora de colacion.
b) Respetar y cumplir las funciones internas que senale el empleador y en general todas las disposiciones que se hayan dictado o que se dicten a futuro para buen funcionamiento de los servicios que se presten.
c) Obedecer fielmente las ordenes de sus superiores, cumplir con interes, diligencia y honradez las funciones de su cargo.
d) Dedicar toda su atencion y actividad a los servicios que le sean encomendados, sin distraer tiempo de su jornada en trabajos particulares o de terceras personas.
e) Observar orden, disciplina y respeto en todos sus actos, tanto con sus superiores como con sus companeros de trabajo y subordinados.
f) Asistir al desempeno de su funcion con puntualidad en la hora de llegada.
g) Solicitar al bodeguero o a quien corresponda, los insumos, herramientas e instrumentos necesarios para su labor.
h) Devolver las herramientas, instrumentos e insumos no utilizados a bodega, limpios y en buen estado, informando de cualquier desperfecto, perdida o deterioro de los mismos.
i) Mantener aseado y ordenado su lugar de trabajo, siendo de especial importancia el dejar libre de restos y desperdicios de cualquier tipo el area de trabajo en los recintos de los clientes atendidos.
j) Realizar la funcion para la cual fue contratado, con la vestimenta apropiada, aseo personal intachable, con esmero y eficiencia.
k) Mantener las maquinas en optimas condiciones respecto a su mantencion y aseo, debiendo controlar permanentemente el funcionamiento de los diferentes sistemas, informando al jefe superior de cualquier irregularidad o falla de los mismos.
l) Reportar a su jefe directo el material faltante.
m) Dar cumplimiento a las normas de seguridad instruidas.
n) Cumplir con las disposiciones contenidas en el PTS (Procedimiento de Trabajo Seguro) y las exigencias de su contrato de trabajo.
o) Informar a su jefe directo, todo incidente o accidente del que pueda ser testigo afectado dentro del mismo dia de su ocurrencia, quien informara a su vez de manera inmediata al APR (Asesor en Prevencion de Riesgos).
p) Utilizar en forma efectiva y correcta los EEPP (Equipos de elementos de proteccion personal), de acuerdo al riesgo al que se expone.
q) No exponer su integridad fisica y/o su salud a riesgos no controlados.
r) Estar en conocimiento de los trabajos a realizar, de los riesgos que involucran dichas tareas, asi como tambien de las medidas de control.
s) Denunciar a la supervision las condiciones de riesgos que no esten controladas o que amenacen su integridad.

TERCERO: Jornada de trabajo
La jornada ordinaria de trabajo sera la siguiente: lunes a jueves, de 08:00 a 13:00 hrs. y de 14:00 a 18:00 hrs.; viernes, de 08:00 a 14:00 hrs. Sin perjuicio de lo anterior, el EMPLEADOR podra modificar este horario conforme a las necesidades inherentes para las cuales ha sido contratado el TRABAJADOR.

CUARTO: Horas extraordinarias
Esta jornada ordinaria de trabajo no impide que puedan las partes, de comun acuerdo como lo hacen en este acto, trabajar horas extraordinarias, en el momento en que sobrevengan circunstancias que pudieren ocasionar perjuicios en la marcha normal de la obra, para lo cual el "EMPLEADOR" a su representante directo en faena, dara el aviso correspondiente al "TRABAJADOR". Las horas extraordinarias se pagaran con el recargo legal del cincuenta por ciento (50%), y se cancelaran conjuntamente con el respectivo sueldo.

QUINTO: Descuentos extraordinarios
El "TRABAJADOR" autoriza al "EMPLEADOR" a descontar de sus remuneraciones e indemnizaciones, cuando ocurran las siguientes situaciones:
a) Perdidas y/o destrozos de productos, herramientas o articulos a su cargo. Se deja constancia que el valor a considerar sera el de un producto nuevo que este en el comercio.
b) Reparacion de herramientas u objetos a su cargo o de uso. Lo anterior por uso negligente o malos tratos. Se deja constancia que el valor a considerar sera el que determine el servicio tecnico respectivo. En todo caso este servicio lo determina el "EMPLEADOR".
En caso de caducidad del contrato, el descuento total por lo senalado en letras a) y b) respectivamente, se hara de las sumas que deban pagarsele al "TRABAJADOR" en dicho momento. En el evento de que no exista suma alguna que deba pagarse, o que estas sean insuficientes, el "EMPLEADOR" podra accionar en contra del "TRABAJADOR" de acuerdo al derecho comun.

SEXTO: Monto del contrato
El "EMPLEADOR" cancelara por la prestacion de servicios del "TRABAJADOR", de acuerdo a la siguiente estructura:
Sueldo Base: {sueldo_base}, ({sueldo_base_palabras} pesos) por mes trabajado.
Gratificacion Legal: Se pagara el 25% de gratificacion legal, con tope de 4,75 I.M.M., de acuerdo a lo establecido en el articulo 50 del Codigo del Trabajo.
El sueldo se pagara mensualmente por periodo vencido, en dinero efectivo o transferencia electronica, moneda nacional dentro de los primeros cinco dias siguientes al mes devengado y del monto de ellas el empleador hara las deducciones que establecen las leyes vigentes.

SEPTIMO: Duracion del contrato
El presente contrato tendra caracter de Plazo Fijo, con vigencia hasta el {fecha_termino} y solo podra ponerse termino en conformidad a la legislacion vigente. (Articulo 159 N 4).
Las partes acuerdan que el "EMPLEADOR" podra poner termino al contrato de trabajo sin pagar indemnizacion alguna al "TRABAJADOR" cuando incurra en alguna de las causales del Art. 160 del Codigo del Trabajo, y en conformidad a causal de su N 7, se considerara como falta grave a las obligaciones del presente Contrato, entre otras sin que la enumeracion sea taxativa: no dar cumplimiento al Reglamento Interno; descuido injustificado de labores; presentarse en estado de intemperancia; ejecutar negociaciones incompatibles; fumar en lugares prohibidos; o mantener relaciones sentimentales en obra que comprometan la seguridad y disciplina.

OCTAVO: De la renuncia del trabajador
Se deja establecido que en caso de renuncia del "TRABAJADOR", este debera dar aviso por escrito al empleador con treinta dias de anticipacion a lo menos.

NOVENO: Disposiciones legales
Se entienden incorporadas a este contrato, todas las disposiciones legales vigentes y las que se dicten con posterioridad a la fecha de suscripcion y que tengan relacion con el.

DECIMO: Prohibicion de negociar colectivamente
Las partes dejan expresa constancia de las circunstancias que el trabajador no puede negociar colectivamente de conformidad a lo establecido en el Articulo 305 N 1 del Codigo del Trabajo, como asimismo tampoco podra integrar comisiones negociadoras.

DECIMO PRIMERO: Reglamento Interno
Se entrega al trabajador adjunto a su contrato, el Reglamento Interno de Orden, Higiene y Seguridad de la Empresa.

DECIMO SEGUNDO: Fecha de inicio
Se deja constancia que el "TRABAJADOR" comenzo a prestar sus servicios para el "EMPLEADOR" el dia {fecha_ingreso}.

DECIMO TERCERO: Firmas
El presente contrato se firma en dos ejemplares del mismo tenor, quedando uno en poder del "TRABAJADOR".

DECIMO CUARTO: Descuentos obligatorios y prevision
A traves de la presente clausula autorizo a mi empleador para que descuenten mensualmente del pago de mis remuneraciones, los dividendos correspondientes a credito social otorgado por C.C.A.F. Se deja constancia que el trabajador confirma estar afiliado en AFP {afp} y sistema de salud {salud}.

Firmas:
EMPLEADOR: CONSTRUCTORA TOCAL LTDA.
TRABAJADOR: {nombre} - R.U.T.: {rut}
"""

PLANTILLA_CONTRATO_OBRA = """CONTRATO DE TRABAJO POR OBRA O FAENA
CONSTRUCTORA TOCAL LTDA.

En {ciudad}, a {fecha_emision}, entre la empresa CONSTRUCTORA TOCAL LTDA., en adelante "EMPLEADOR", representada legalmente por su representante legal, y Don(ña) {nombre}, Rut: {rut}, {estado_civil}, de nacionalidad {nacionalidad}, nacido el {fecha_nacimiento}, domiciliado en {domicilio}, Correo Electronico ({correo}), en adelante el "TRABAJADOR", se ha convenido el siguiente contrato de trabajo:

PRIMERO: Alcance de las actividades y declaracion
El "EMPLEADOR" contrata al "TRABAJADOR" quien acepta y se compromete a desempenar para el "EMPLEADOR" la actividad de "{cargo}", en la obra "{obra}" en adelante "la Obra", ubicada en {direccion_obra}.

SEGUNDO: Obligaciones adicionales
Asi mismo se deja constancia que el trabajador se compromete a realizar otras obligaciones que imponga el "EMPLEADOR" tales como orden, disciplina, uso estricto de EPP y cumplimiento integral del Reglamento Interno de la Empresa.

TERCERO: Jornada de trabajo
La jornada ordinaria de trabajo sera de lunes a jueves de 08:00 a 13:00 hrs. y de 14:00 a 18:00 hrs.; viernes de 08:00 a 14:00 hrs.

CUARTO: Horas extraordinarias
Pactadas de comun acuerdo para contingencias que amenacen la marcha normal de la obra, pagaderas con recargo legal del 50%.

QUINTO: Descuentos extraordinarios
Autorizados expresamente por el trabajador en caso de perdidas o deterioros negligentes de herramientas o equipos a su cargo.

SEXTO: Monto del contrato
El "EMPLEADOR" cancelara por la prestacion de servicios del "TRABAJADOR", de acuerdo a la siguiente estructura:
Sueldo Base: {sueldo_base}, ({sueldo_base_palabras} pesos) por mes trabajado.
Gratificacion Legal: 25% con tope legal de 4,75 I.M.M. (Art. 50 Codigo del Trabajo).

SEPTIMO: Duracion del contrato
El presente contrato tendra caracter de contrato por Obra o Faena, y su vigencia se extendera hasta {hito} de la obra individualizada en la clausula primera, y solo podra ponerse termino en conformidad a la legislacion vigente. (Articulo 159 N 5).

OCTAVO: Indemnizacion especial Ley 21.122
En caso de terminacion por conclusion de los trabajos o servicios que dieron origen al contrato (Art. 159 N 5), y siempre que el contrato hubiere estado vigente por un mes o mas, el trabajador tendra derecho a la indemnizacion legal establecida en el Articulo 163 inciso tercero del Codigo del Trabajo.

NOVENO: Disposiciones legales y firmas
Rigen todas las normas legales vigentes. El contrato se firma en dos ejemplares quedando uno en poder del trabajador. Afiliacion previsional: AFP {afp}, Salud: {salud}.

Firmas:
EMPLEADOR: CONSTRUCTORA TOCAL LTDA.
TRABAJADOR: {nombre} - R.U.T.: {rut}
"""

PLANTILLA_ANEXO = """ANEXO DE CONTRATO DE TRABAJO
CONSTRUCTORA TOCAL LTDA.

En {ciudad}, a {fecha_emision}, entre CONSTRUCTORA TOCAL LTDA., representada legalmente por su representante legal, y Don(ña) {nombre}, Rut: {rut}, se acuerda modificar el contrato de trabajo de fecha {fecha_contrato} en los siguientes terminos:

PRIMERO: Modificacion de vigencia
{clausula_primera_anexo}

SEGUNDO: Ratificacion de estipulaciones
En todo lo no modificado por el presente anexo, rigen integramente las clausulas del contrato de trabajo individualizado.

TERCERO: Ejemplares
El presente anexo se firma en dos ejemplares del mismo tenor, quedando uno en poder del "TRABAJADOR".

Firmas:
CONSTRUCTORA TOCAL LTDA. - EMPLEADOR
{nombre} - R.U.T.: {rut} - TRABAJADOR
"""

PLANTILLA_FINIQUITO = """FINIQUITO DE CONTRATO DE TRABAJO
CONSTRUCTORA TOCAL LTDA.

En {ciudad}, a {fecha_emision}, entre la empresa CONSTRUCTORA TOCAL LTDA., representada por su representante legal, en adelante tambien aludida como "el empleador", por una parte y, por la otra, don(ña) {nombre}, cedula de identidad {rut}, en adelante indistintamente como "el trabajador", y ambos comparecientes en adelante conjuntamente como "las partes", se acuerda el siguiente finiquito:

PRIMERO: Relacion laboral y causal
Don(ña) {nombre}, declara haberle prestado servicios a CONSTRUCTORA TOCAL LTDA., en calidad de {cargo}, en la Obra {obra}, ubicada en {direccion_obra}, desde el {desde} hasta el {hasta}, fecha esta ultima de terminacion de su contrato de trabajo, de conformidad a lo dispuesto en {causal}.

SEGUNDO: Liquidacion y montos adeudados
El Trabajador declara recibir en este acto, a su entera satisfaccion, de parte de CONSTRUCTORA TOCAL LTDA. la suma de {total} ({total_palabras} pesos), segun la liquidacion que se senala a continuacion:

- Vacaciones proporcionales: {vacaciones}
- Indemnizacion por termino de obra o faena (Art. 163): {indemnizacion}
- TOTAL A PAGAR: {total}

Don(ña) {nombre}, declara haber analizado y estudiado detenidamente dicha liquidacion, aceptandola en todas sus partes, sin tener observacion alguna que formularle.

TERCERO: Forma de pago
El pago de las sumas indicadas, por un monto total de {total}, se paga por el empleador en este mismo y unico acto a don(ña) {nombre}, mediante transferencia electronica, que el trabajador declara recibir a su entera y total satisfaccion.

CUARTO: Finiquito y liberacion mutua
Don(ña) {nombre}, deja constancia que durante el tiempo que presto servicios a CONSTRUCTORA TOCAL LTDA., recibio oportunamente el total de las remuneraciones, beneficios y demas prestaciones convenidas de acuerdo a su contrato de trabajo, clase de trabajo ejecutado y disposiciones legales pertinentes y que, en tal virtud, el empleador nada le adeuda por tales conceptos, ni por horas extraordinarias, asignacion familiar, feriado, indemnizacion por anos de servicios, imposiciones previsionales, asi como por ningun otro concepto, ya sea legal o contractual.

QUINTO: Renuncia de acciones
Don(ña) {nombre}, renuncia y se desiste expresamente de todo tipo de accion legal, procedimiento o reclamo que tenga, crea o pretenda tener en contra de CONSTRUCTORA TOCAL LTDA., fundados directa o indirectamente en las relaciones laborales que los ligaron.

SEXTO: Poder liberatorio
Don(ña) {nombre}, declara conocer y aceptar el poder liberatorio del finiquito y su caracter transaccional.

SEPTIMO: Declaracion Ley 21.389 (RNDPA)
De conformidad con lo dispuesto en el articulo 13 del texto refundido de la ley N 14.908 y la ley 21.389 que crea el Registro Nacional de Deudores de Pensiones de Alimentos, el empleador declara que a la fecha de termino de la relacion laboral no ha sido notificado de resolucion judicial que le exija retener y pagar pension de alimentos con cargo a la remuneracion del trabajador ni de las indemnizaciones que puedan corresponderle.

Para constancia, las partes firman el presente finiquito en tres ejemplares, quedando uno en poder de cada una de ellas, y en cumplimiento de la legislacion vigente.

Firmas:
CONSTRUCTORA TOCAL LTDA. - EMPLEADOR
{nombre} - TRABAJADOR (Ratificacion ante ministro de fe / Notario)
"""


def render_documento(tipo_documento: str, context: dict) -> str:
    """Interpola y genera el texto formal para cualquiera de las 5 plantillas TOCAL."""
    nombre_upper = (context.get('nombre') or '').strip().upper()
    obra_upper = (context.get('obra') or '').strip().upper()
    rut = context.get('rut') or ''
    ciudad = context.get('ciudad') or 'Temuco'
    fecha_emision = fecha_larga(context.get('fecha_emision') or date.today())
    fecha_ingreso = fecha_larga(context.get('fecha_ingreso'))
    fecha_termino = fecha_larga(context.get('fecha_termino'))
    fecha_nacimiento = fecha_larga(context.get('fecha_nacimiento'))
    fecha_contrato = fecha_larga(context.get('fecha_contrato'))

    sueldo_base_val = context.get('sueldo_base') or 0
    sueldo_base_str = formato_pesos(sueldo_base_val)
    sueldo_base_pal = monto_en_palabras(sueldo_base_val)

    total_val = context.get('total') or 0
    total_str = formato_pesos(total_val)
    total_pal = monto_en_palabras(total_val)

    vacaciones_str = formato_pesos(context.get('vacaciones') or 0)
    indemnizacion_str = formato_pesos(context.get('indemnizacion') or 0)

    afp_str = (context.get('afp') or 'Habitat').upper()
    salud_str = (context.get('salud') or 'Fonasa').upper()
    correo_str = context.get('correo') or 'sin correo'
    domicilio_str = context.get('domicilio') or 'Domicilio registrado en obra'
    direccion_obra = context.get('direccion_obra') or 'Ubicacion de obra TOCAL'
    estado_civil = context.get('estado_civil') or 'Soltero(a)'
    nacionalidad = context.get('nacionalidad') or 'Chilena'
    cargo = context.get('cargo') or 'Trabajador de Obra'
    hito = (context.get('hito') or 'termino de la obra').lower()

    if tipo_documento in ('contrato_plazo', 'plazo'):
        return PLANTILLA_CONTRATO_PLAZO.format(
            ciudad=ciudad,
            fecha_emision=fecha_emision,
            nombre=nombre_upper,
            rut=rut,
            estado_civil=estado_civil,
            nacionalidad=nacionalidad,
            fecha_nacimiento=fecha_nacimiento or 'fecha no informada',
            domicilio=domicilio_str,
            correo=correo_str,
            cargo=cargo,
            obra=obra_upper,
            direccion_obra=direccion_obra,
            sueldo_base=sueldo_base_str,
            sueldo_base_palabras=sueldo_base_pal,
            fecha_termino=fecha_termino,
            fecha_ingreso=fecha_ingreso,
            afp=afp_str,
            salud=salud_str,
        )

    elif tipo_documento in ('contrato_obra', 'obra'):
        return PLANTILLA_CONTRATO_OBRA.format(
            ciudad=ciudad,
            fecha_emision=fecha_emision,
            nombre=nombre_upper,
            rut=rut,
            estado_civil=estado_civil,
            nacionalidad=nacionalidad,
            fecha_nacimiento=fecha_nacimiento or 'fecha no informada',
            domicilio=domicilio_str,
            correo=correo_str,
            cargo=cargo,
            obra=obra_upper,
            direccion_obra=direccion_obra,
            sueldo_base=sueldo_base_str,
            sueldo_base_palabras=sueldo_base_pal,
            hito=hito,
            afp=afp_str,
            salud=salud_str,
        )

    elif tipo_documento in ('anexo', 'anexo_prorroga', 'anexo_hito'):
        es_prorroga = context.get('tipo_anexo') == 'prorroga' or context.get('nueva_fecha_termino') is not None
        if es_prorroga:
            nueva_dur = fecha_larga(context.get('nueva_duracion') or context.get('nueva_fecha_termino'))
            clausula = (
                f"Se modifica la clausula SEPTIMA del contrato, prorrogandose su vigencia hasta el {nueva_dur}, "
                "fecha en que terminara de pleno derecho conforme al Articulo 159 N 4 del Codigo del Trabajo."
            )
        else:
            nueva_dur = (context.get('nueva_duracion') or context.get('nuevo_hito') or 'termino de obra').lower()
            clausula = (
                f"Se modifica la clausula SEPTIMA del contrato por obra o faena, extendiendose su vigencia hasta {nueva_dur} "
                f"de la obra \"{obra_upper}\"."
            )

        return PLANTILLA_ANEXO.format(
            ciudad=ciudad,
            fecha_emision=fecha_emision,
            nombre=nombre_upper,
            rut=rut,
            fecha_contrato=fecha_contrato,
            clausula_primera_anexo=clausula,
        )

    elif tipo_documento == 'finiquito':
        es_obra = context.get('modalidad') in ('obra', 'por_obra', 'hito')
        causal = (
            "Art. 159 N 5 esto es, CONCLUSION DEL TRABAJO O SERVICIO QUE DIO ORIGEN AL CONTRATO"
            if es_obra else
            "Art. 159 N 4 esto es, VENCIMIENTO DEL PLAZO CONVENIDO EN EL CONTRATO"
        )
        return PLANTILLA_FINIQUITO.format(
            ciudad=ciudad,
            fecha_emision=fecha_emision,
            nombre=nombre_upper,
            rut=rut,
            cargo=cargo.upper(),
            obra=obra_upper,
            direccion_obra=direccion_obra,
            desde=fecha_corta(context.get('desde') or context.get('fecha_inicio')),
            hasta=fecha_corta(context.get('hasta') or context.get('fecha_termino')),
            causal=causal,
            total=total_str,
            total_palabras=total_pal,
            vacaciones=vacaciones_str,
            indemnizacion=indemnizacion_str if es_obra else "$0",
        )

    else:
        # Ficha de ingreso estructurada
        return f"""FICHA DE INGRESO DE PERSONAL DE OBRA TOCAL
RUT: {rut} | Trabajador: {nombre_upper}
Obra: {obra_upper} | Cargo: {cargo}
Modalidad: {context.get('modalidad', 'plazo')} | Ingreso: {fecha_ingreso}
Sueldo Liquido: {formato_pesos(context.get('sueldo_liquido', 0))}
Prevision: AFP {afp_str} | Salud: {salud_str}
Banco: {context.get('banco', 'BancoEstado')} | Cuenta: {context.get('tipo_cuenta', 'Cuenta RUT')} N {context.get('numero_cuenta', '')}
V°B° Administrador: {'SI' if context.get('vb_administrador') else 'PENDIENTE'}
"""
