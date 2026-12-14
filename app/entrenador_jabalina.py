# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Informe automático de jabalina. Solo pone en frases lo que mide y juzga la skill (skill/analisis-tecnica-jabalina): el estado de cada medida
sale de su comparativa.json; las causas, correcciones y ejercicios, de su modelo_ideal.md. Mismo formato que entrenador.py."""
from entrenador import n

# medida de la skill → (orden de importancia, ficha, título, causa, corrección, ejercicios). La ficha es el comienzo de su título en spec_base.json
E = [
    ('Codo respecto al hombro en el tirón', 10, 'Arco', 'Codo por debajo del hombro al tirar', 'Tiras de lado o el brazo baja antes del arco.', 'Codo alto, por encima del hombro y cerca de la cabeza.',
     ['Lanzar a clavar cerca, a 10–15 m', 'Bola por encima de la cabeza, pocas repeticiones']),
    ('Rodilla izquierda: lo que cede', 9, 'Arco', 'La pierna de bloqueo cede', 'La izquierda llega blanda o el cuerpo ya está encima.', 'Clava la izquierda y lanza contra ella.',
     ['3 pasos con parada sobre la izquierda', 'Balón medicinal a dos manos contra la pierna firme', 'Fuerza excéntrica de cuádriceps']),
    ('Rodilla izquierda al bloquear', 8.5, 'Bloqueo', 'Llegas al bloqueo con la izquierda doblada', 'El pie cae debajo del cuerpo en vez de por delante.', 'Manda el pie izquierdo delante, con la pierna casi estirada.',
     ['3 pasos con parada sobre la izquierda', 'Multisaltos']),
    ('Rodilla izquierda en la salida', 8, 'Salida', 'Sueltas con la izquierda doblada', 'La pierna no se recupera después de amortiguar.', 'Acaba alto: estira la izquierda al soltar.',
     ['Balón medicinal a dos manos contra la pierna firme', '3 pasos con parada sobre la izquierda']),
    ('Frenado de la cadera', 7.5, 'Arco', 'El bloqueo no frena el cuerpo', 'La izquierda no para la cadera y sigues corriendo mientras tiras.', 'Frena en seco con la izquierda y deja que pase el brazo.',
     ['3 pasos con parada sobre la izquierda', 'Balón medicinal a dos manos contra la pierna firme']),
    ('Tronco al bloquear', 7, 'Bloqueo', 'Llegas al bloqueo con el tronco adelantado', 'Los pies no adelantan al cuerpo en el cruce.', 'Que los pies lleguen antes que el pecho.',
     ['Cruces sobre obstáculos bajos', 'Parado con el peso atrás y paso largo']),
    ('Mano por detrás de la cadera', 6.8, 'Bloqueo', 'El brazo tira antes de tiempo', 'La mano se adelanta antes de que bloquee la izquierda.', '«La mano se queda»: cadera delante y el brazo espera.',
     ['Parado con pausa en el arco', 'Goma elástica: cadera delante y brazo espera']),
    ('Base', 6.5, 'Bloqueo', 'Base corta entre el último derecho y el bloqueo', 'El izquierdo cae demasiado cerca del derecho.', 'Último paso largo y rápido.',
     ['Marcas en el suelo para el último derecho y el bloqueo', '3 pasos con una marca que se aleja poco a poco']),
    ('Final', 6, 'Salida', 'El final es largo', 'Suele indicar un bloqueo blando.', 'Nada más clavar la izquierda, dispara.',
     ['3 pasos con parada sobre la izquierda', 'Ritmo «derecha-izquierda» rápido sin jabalina']),
    ('Apoyo derecho', 5.5, 'Último apoyo derecho', 'Te paras sobre la derecha', 'El pie izquierdo espera en el aire.', 'Derecha-izquierda seguidos, sin pausa.',
     ['Ritmo «derecha-izquierda» rápido sin jabalina', 'Cruces continuos acabando en doble apoyo']),
    ('Rodilla derecha', 5, 'Último apoyo derecho', 'Te hundes en el último apoyo derecho', 'La derecha amortigua demasiado al caer del cruce.', 'Pisa activo con la derecha y sigue empujando.',
     ['Saltos de derecha a izquierda con contacto corto', 'Cruces continuos con cadera alta', 'Sentadilla a una pierna']),
    ('Codo al bloquear', 4.5, 'Bloqueo', 'Llegas al bloqueo con el codo muy doblado', 'El brazo se encoge en los cruces.', 'Brazo largo hasta que bloquee la izquierda.',
     ['Cruces con brazo largo', 'Correr con la jabalina armada']),
    ('Codo en el último apoyo derecho', 4.2, 'Último apoyo derecho', 'Brazo encogido en los cruces', 'El brazo no se relaja atrás.', 'Brazo largo y relajado en los cruces.',
     ['Cruces con brazo largo', 'Correr con la jabalina armada']),
    ('Mano respecto al hombro', 4, 'Último apoyo derecho', 'La mano va baja', 'La mano cae al armar.', 'Mano a la altura del hombro desde el armado.', ['Cruces con brazo largo', 'Correr con la jabalina armada']),
    ('Velocidad que se pierde', 3.8, 'Cruce', 'Pierdes velocidad en el cruce', 'Frenas para colocarte.', 'El cruce empuja hacia delante: no te pares a colocarte.',
     ['Cruces con salida lanzada', 'Carrera de 5–7 pasos que no frena']),
    ('Vuelo del cruce', 3.5, 'Cruce', 'Cruce demasiado alto', 'Empujas hacia arriba con la izquierda.', 'Empuja atrás, no abajo: cruce rasante.', ['Cruces rasantes', 'Cruces con salida lanzada']),
    ('Jabalina al bloquear', 3.2, 'Bloqueo', 'Jabalina mal colocada al bloquear', 'La punta se va al armar o en los cruces.', 'Punta cerca de la ceja hasta el final.',
     ['Clavar en un blanco cercano', 'Control de la punta a la altura del ojo']),
    ('Ángulo de ataque', 3, 'Salida', 'La punta no va alineada con la trayectoria', 'La mano no pasa por detrás de la punta.', 'Lanza «a través de la punta».',
     ['Clavar en un blanco cercano', 'Control de la punta a la altura del ojo']),
    ('Ángulo de salida', 2.8, 'Salida', 'Ángulo de salida fuera de lo habitual', 'La inclinación del tronco al bloquear manda en la salida.', 'Primero velocidad; después, ajusta el ángulo.',
     ['Clavar en un blanco cercano', 'Parado con el peso atrás y paso largo']),
    ('Altura de salida', 2.5, 'Salida', 'Sueltas bajo', 'Tronco caído, rodilla doblada o codo bajo.', 'Acaba alto, con el brazo por encima.', ['3 pasos con parada sobre la izquierda', 'Bola por encima de la cabeza']),
    ('Orden de la cadena', 5.8, 'Arco', 'El brazo se adelanta a la cadera', 'El tirón empieza por la mano o el hombro.', 'Cadera, hombro, codo y, al final, la mano.',
     ['Parado con pausa en el arco', 'Goma elástica: cadera delante y brazo espera']),
]
HACES = {'Preparación': 'Posición de partida, con el peso atrás.', 'Entrada': 'Último apoyo izquierdo antes del cruce: empujas hacia delante.', 'Cruce': 'La derecha pasa rasante y adelanta al tronco.',
         'Último': 'Apoya el derecho.', 'Bloqueo': 'Apoya el izquierdo: empieza el bloqueo.', 'Arco': 'Arco y tirón: cadera, hombro, codo y mano, en ese orden.', 'Salida': 'Sale la jabalina.',
         'Recuperación': 'Recuperación: frena sin pasar la línea.'}
BRAZO = {'codo': 'aceleras doblando y estirando el codo de golpe', 'hombro': 'llegas con el brazo largo y tiras con el hombro', 'mixto': 'intermedio entre látigo y palanca',
         'encogido': 'el codo va doblado desde los cruces: es un fallo de formación, no un estilo'}
RITMO = {'corto': 'derecha-izquierda muy seguidos', 'intermedio': 'apoyo derecho de duración media', 'largo': 'apoyo derecho largo'}
TRAY = {'tensa': 'sale por debajo de 32°', 'media': 'sale entre 32° y 37°', 'alta': 'sale por encima de 37°'}
PERFIL = {
    'Látigo rápido': ('velocidad de llegada y elasticidad', 'que el tronco se vaya adelante si el pie izquierdo tarda', 'pie izquierdo activo, movilidad de hombro y tríceps rápido'),
    'Látigo de apoyo largo': ('el recorrido y la paciencia del brazo', 'pararse sobre la derecha', 'cruces con ritmo y una derecha que empuja y no espera'),
    'Palanca rápida': ('el recorrido del brazo y la línea limpia', 'tirar solo de hombro, sin cadera', 'cadera antes que hombro, pullover y balón medicinal por encima de la cabeza'),
    'Palanca de apoyo largo': ('una posición de fuerza sólida', 'perder velocidad antes del bloqueo', 'base larga con izquierda rápida y carrera que no se frena')}


def salida_fiable(M):
    s = M.get('salida')
    return bool(s and M['toma'].get('lateral') and not s.get('avisos'))


def dudas(M):
    e, s, t, d = M['eventos'], M.get('salida'), M['toma'], []
    if e.get('dudoso'):
        d.append('No se han distinguido bien los apoyos: los que ves son aproximados. Corrígelos en «Revisar apoyos».')
    if M.get('zurdo'):
        d.append('Se ha analizado como zurdo, en espejo: «derecha» es siempre el lado del brazo que lanza. Si no es así, cámbialo en «Cambiar datos».')
    if not s:
        d.append('No se ha visto la jabalina en vuelo: no hay velocidad ni ángulos de salida, y el momento de soltar sale de la mano.')
    elif not t.get('lateral'):
        d.append('La toma no parece lateral (' + (', '.join(t.get('motivo') or []) or 'no se puede comprobar') + '): no se dan velocidad ni ángulos de la jabalina.')
    else:
        d += s.get('avisos', [])
    if t.get('aviso_fps'):
        d.append('Las fases duran demasiado: si es cámara lenta, indica en «Cambiar datos» a cuántas imágenes por segundo se grabó.')
    if t.get('inclinacion_corregida'):
        d.append(f'La cámara estaba inclinada {n(abs(t["inclinacion"]), 1)}°: está corregido.')
    if str(M.get('nivel_motivo', '')).startswith('supuesto'):
        d.append('Falta la marca o la jabalina no es la absoluta: se compara como nivel de desarrollo. Puedes indicar el nivel en «Cambiar datos».')
    if M['fps_real'] <= 35:
        d.append(f'A {M["fps_real"]:.0f} imágenes por segundo, cada tiempo tiene un margen de ±{n(1 / M["fps_real"], 3)} s. Grabar a 120–240 fps lo mejora mucho.')
    d.append('La skill de jabalina solo se ha probado con simulaciones: comprueba los apoyos y la línea de la jabalina antes de fiarte de los datos.')
    return d


def informe(M, comp, titulos):
    """titulos: los de las fichas de spec_base.json, que cambian si el lanzamiento es parado."""
    fichas = [dict(estado='neutro', haces=next((v for k, v in HACES.items() if t.startswith(k)), ''), mejorar='', bien='', corto='') for t in titulos]
    donde = lambda c: next((i for i, t in enumerate(titulos) if t.startswith(c)), next((i for i, t in enumerate(titulos) if t.startswith('Bloqueo')), 0))
    err, bien = [], []
    for c in comp:
        x = next((x for x in E if c['medida'].startswith(x[0])), None)
        if not x or c['estado'] not in ('revisar', 'bien'):
            continue
        _, peso, fi, tit, causa, corr, ej = x
        i = donde(fi)
        if c['estado'] == 'revisar':
            err.append(dict(peso=peso, nivel='principal', ficha=i, titulo=tit, que_pasa=f'{c["medida"]}: {c["valor"]}. Referencia: {c["referencia"]}.',
                            importa=c['nota'], causa=causa, correccion=corr, ejercicios=ej))
        elif peso >= 5:
            bien.append((peso, f'{c["medida"]}: {c["valor"]}.', i))
    err.sort(key=lambda e: -e['peso'])
    for k, e in enumerate(err):
        f = fichas[e['ficha']]
        if f['estado'] != 'mejorar':
            f.update(estado='mejorar', corto=e['titulo'] if len(e['titulo']) < 34 else e['correccion'][:32])
        f['mejorar'] = (f['mejorar'] + ' ' + e['correccion']).strip()
        e['nivel'] = 'principal' if k < 3 else 'leve'
        del e['peso']
    bien.sort(reverse=True)
    for _, t, i in bien:
        f = fichas[i]
        f['bien'] = (f['bien'] + ' ' + t).strip()
        if f['estado'] == 'neutro':
            f.update(estado='bien', corto='Bien')
    if err:
        res = f'Lo primero que hay que trabajar: {err[0]["titulo"][0].lower() + err[0]["titulo"][1:]}.'
    else:
        res = 'Antes de valorar este lanzamiento hay que corregir los apoyos.' if M['eventos'].get('dudoso') else 'No aparece ningún error claro en las medidas de este lanzamiento.'
    return dict(autor='automatico', resumen=res, errores=err, bien=[t for _, t, _ in bien[:3]], fichas=fichas, dudas=dudas(M))


def tipo(tp):
    eje = lambda t, d, txt: dict(eje=t, valor=d['valor'], confianza=d['confianza'], texto=txt.get(d['valor'], 'no se puede valorar en este vídeo'))
    p = PERFIL.get(tp['tipo'])
    return dict(nombre=tp['tipo'], ejes=[eje('Brazo', tp['brazo'], BRAZO), eje('Ritmo', tp['ritmo'], RITMO), eje('Trayectoria', tp['trayectoria'], TRAY)],
                perfil=p and dict(conservar=p[0], falla=p[1], priorizar=p[2]))


def resumen(M):
    """Medidas para las listas y la evolución. Las que dependen de un apoyo dudoso o de una salida no fiable van a None."""
    f, b, p, s, ev = M['fases'], M['base'], M['posiciones'], M.get('salida') or {}, M['eventos']
    sf, mal = salida_fiable(M), set(ev['dudosos']) if ev.get('dudoso') else set()
    g = lambda v, *de: None if mal & set(de) else v
    return dict(t=g(f.get('entrega_s'), 'ron', 'lon'), final=g(f.get('final_s'), 'lon'), v=s.get('v') if sf else None, angulo=s.get('angulo') if sf else None, ataque=s.get('ataque') if sf else None,
                base=g(b.get('base_m'), 'ron', 'lon'), cede=g(b.get('rodilla_izq_cede'), 'lon'), bloqueo=g((p.get('lon') or {}).get('rodilla_izq'), 'lon'),
                codo=g((p.get('lon') or {}).get('codo_der'), 'lon'), caida=None, lateral=bool(M['toma'].get('lateral')))


def tabla(M):
    f, p, b = M['fases'], M['posiciones'], M['base']
    s = lambda x: '–' if x is None else n(x) + ' s'
    g = lambda ev, k: '–' if (p.get(ev) or {}).get(k) is None else f'{p[ev][k]:.0f}°'
    return [['Impulso: último izquierdo → derecho', s(f.get('impulso_s')), ''], ['Vuelo del cruce', s(f.get('vuelo_s')), 'bajo y rasante'],
            ['Último derecho → bloqueo', s(f.get('entrega_s')), '0,15–0,28 s; es estilo'], ['Bloqueo → salida', s(f.get('final_s')), '0,11–0,16 s'],
            ['Codo: último derecho → bloqueo → salida', ' → '.join(g(k, 'codo_der') for k in ('ron', 'lon', 'suelta')), 'largo, se dobla y se estira'],
            ['Rodilla izquierda: bloqueo → salida', g('lon', 'rodilla_izq') + ' → ' + g('suelta', 'rodilla_izq'), 'sin doblarse, 160–180°'],
            ['Base', '–' if b.get('base_m') is None else n(b['base_m']) + ' m', '']]
