# Copyright (C) 2026 Javier Ríos Cledera
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Informe automático de disco. Solo pone en frases lo que mide la skill (skill/analisis-tecnica-disco), con las cifras y el orden de importancia de su SKILL.md y sus
referencias. Aquí no se mide nada ni se añaden criterios propios. Mismo formato que entrenador.py."""
from entrenador import n

# Orden de las fichas que genera analizar.py, de la skill en spec_base.json
BALANCEO, ROFF, GIRO, LOFF, RON, LON, FINAL, SALIDA, RECUPERA = range(9)
NUM = 9

EJ = {
    'izquierdo_tarde': ['Giro a posición de fuerza sin disco, buscando dos apoyos seguidos', 'Medios giros encadenados'],
    'vuelo': ['Paso al centro rozando el suelo', 'Giro completo lento'],
    'se_levanta': ['Medio giro «bajo»', 'Lanzamiento parado con pausa abajo'],
    'bloqueo': ['Lanzamientos parados con pies fijos', 'Balón medicinal contra la izquierda firme'],
    'angulo': ['Lanzamientos parados apuntando a una referencia', 'Revisar la inclinación del tronco en esos parados'],
}
QUE = {'pies fijos': 'los dos pies siguen en el suelo cuando sale el disco', 'apoyo simple': 'solo un pie toca el suelo cuando sale el disco',
       'con salto': 'los dos pies están en el aire cuando sale el disco'}
RITMO = {'velocidad': 'entras largo y la parte final es corta y rápida', 'fuerza': 'el final dura mucho respecto a la entrada: ganas casi todo en el último doble apoyo',
         'equilibrado': 'reparto equilibrado entre la entrada y el final'}
DIR = {'horizontal': 'salida baja, con más avance', 'equilibrada': 'salida de altura media', 'vertical': 'salida alta, con más extensión de piernas'}
PERFIL = {  # (qué conservar, qué suele fallar, qué priorizar), de tipos_lanzador.md
    'Rotador de pies fijos': ('recorrido largo y entrada amplia', 'que ceda la izquierda o que la derecha deje de girar', 'bloqueo izquierdo, giro continuo del pie derecho y movilidad de tronco'),
    'Palanca (pies fijos y fuerza)': ('una posición de fuerza sólida', 'llegar al centro sin velocidad por una entrada corta', 'barrido amplio de la derecha, entrada más larga y giros sin disco'),
    'Saltador de velocidad': ('llegar rápido y despegar', 'saltar antes de acabar el recorrido o salirse del círculo', 'finales con pies fijos como ejercicio: primero gira, luego sube'),
    'Saltador de fuerza': ('la potencia de piernas y la salida alta', 'que el salto sustituya al giro o que el ángulo suba demasiado', 'ritmo de entrada, llegar antes con la izquierda y controlar el ángulo')}


def ok(x):
    return x is not None and x == x


def salida_fiable(M):
    s = M.get('salida')
    return bool(s and M['eventos'].get('lateral') and not s.get('avisos'))


def tiempos_fiables(M):
    return not M['eventos'].get('dudoso')


def dudas(M):
    e, s, d = M['eventos'], M.get('salida'), []
    if e.get('dudoso'):
        d.append('No se han distinguido bien los apoyos: los que ves son aproximados y no se valoran los tiempos. Corrígelos en «Revisar apoyos».')
    if e.get('lado_confianza') in ('media', 'baja'):
        d.append(f'Se ha analizado como {"zurdo" if e["zurdo"] else "diestro"}, pero no está claro. Si no es así, cámbialo en «Cambiar datos».')
    if not M['apoyo_salida']['manual']:
        d.append('Comprueba en «Revisar apoyos» cuántos pies tocan el suelo al salir el disco: de eso depende el tipo de lanzador.')
    if not e.get('lateral'):
        d.append('La cámara no parece estar en lateral, o no se ve bien el avance del pie izquierdo. No se dan velocidad, ángulo ni altura de salida, '
                 'y los ángulos de rodilla y tronco son aproximados.')
    elif not s:
        d.append('No se ha visto el disco en vuelo: no hay velocidad ni ángulo, y el momento de la salida sale de la mano. Puedes marcar el disco a mano, más abajo.')
    else:
        d += s.get('avisos', [])
        if s['puntos'] < 6:
            d.append(f'Solo hay {s["puntos"]} puntos del disco en vuelo: la velocidad y el ángulo son orientativos.')
    if M['camara_px'] >= 5:
        d.append(f'La cámara se movió (hasta {M["camara_px"]:.0f} píxeles). Está corregido, pero con trípode las medidas serían mejores.')
    if M['fps_real'] <= 35:
        d.append(f'A {M["fps_real"]:.0f} imágenes por segundo, cada tiempo tiene un margen de ±{n(1 / M["fps_real"], 3)} s y no se distingue bien un final '
                 'con salto de uno con pies fijos. Grabar a 120–240 fps lo mejora mucho.')
    return d


def informe(M, tp):
    _e, f, s = M['eventos'], M['fases'], M.get('salida')
    pos, rec, err, bien = M['posiciones'], M['recorrido'], [], []
    fichas = [dict(estado='neutro', haces='', mejorar='', bien='', corto='') for _ in range(NUM)]
    ang = lambda ev, k: pos.get(ev, {}).get(k) if ok(pos.get(ev, {}).get(k)) else None
    tf = tiempos_fiables(M)

    def falla(peso, ficha, titulo, que, importa, causa, corr, ej, corto):
        err.append(dict(peso=peso, nivel='principal' if peso >= 2 else 'leve', ficha=ficha, titulo=titulo, que_pasa=que, importa=importa,
                        causa=causa, correccion=corr, ejercicios=EJ[ej]))
        x = fichas[ficha]
        x['estado'] = 'mejorar'
        x['mejorar'] = (x['mejorar'] + ' ' + corr).strip()
        x['corto'] = x['corto'] if x.get('_p', 0) >= peso else corto
        x['_p'] = max(peso, x.get('_p', 0))

    def acierta(ficha, txt, corto):
        bien.append(txt)
        x = fichas[ficha]
        x['bien'] = (x['bien'] + ' ' + txt).strip()
        if x['estado'] != 'mejorar':
            x.update(estado='bien', corto=corto)

    # 1. Transición
    t = f['transicion_s']
    if tf and t is not None:
        if t > .25:
            falla(5, RON, 'El pie izquierdo tarda en llegar',
                  f'Entre el apoyo del derecho en el centro y el del izquierdo delante pasan {n(t)} s. Lo normal son 0,17–0,22 s; más de 0,25 s es una fase descompensada.',
                  'Mientras esperas al izquierdo el disco pierde velocidad y la cadera se adelanta sin apoyo.',
                  'La pierna izquierda va pasiva o abierta en el aire.',
                  'Nada más pisar con el derecho, busca el suelo con el izquierdo.', 'izquierdo_tarde', f'Izquierdo tarde: {n(t)} s')
        elif .17 <= t <= .22:
            acierta(RON, f'El izquierdo llega a tiempo: {n(t)} s después del derecho.', f'Izquierdo a tiempo: {n(t)} s')
    # 2. Vuelo
    v = f['vuelo_s']
    if tf and v is not None and v > .12:
        falla(2.5, LOFF, 'Vuelo largo hacia el centro', f'Estás {n(v)} s en el aire; lo normal son 0,06–0,10 s.',
              'En el aire no puedes acelerar el disco.', 'Saltas hacia arriba con la izquierda en vez de empujar hacia delante.',
              'Pasa al centro rozando el suelo.', 'vuelo', f'Vuelo largo: {n(v)} s')
    # 3. Se levanta antes de tiempo (en centímetros, con la estatura)
    sub = rec.get('subida_cadera_antes_de_Lon_rel')
    if tf and ok(sub):
        if sub > .03:
            falla(3, LON, 'Te levantas antes de apoyar el izquierdo',
                  f'La cadera sube unos {sub * M["altura"] * 100:.0f} cm antes de que apoye el izquierdo.',
                  'Gastas las piernas antes del doble apoyo, que es donde más se acelera el disco.', 'Estiras la derecha para esperar al izquierdo.',
                  'Quédate «sentado» sobre la derecha hasta notar el izquierdo en el suelo.', 'se_levanta', 'Cadera alta antes de tiempo')
        else:
            acierta(LON, 'Aguantas bajo hasta que apoya el izquierdo.', 'Llegas bajo')
    # 4. Bloqueo
    k0, kmin, k1 = ang('lon', 'rodilla_izq'), rec.get('rodilla_izq_min_final'), ang('suelta', 'rodilla_izq')
    if tf and None not in (k0, k1) and ok(kmin):
        cede = k0 - kmin
        if cede > 10:
            falla(4, FINAL, 'El bloqueo izquierdo cede', f'La rodilla izquierda se dobla de {k0:.0f}° a {kmin:.0f}° durante el final.',
                  'Si el lado izquierdo no frena, esa velocidad no pasa al disco.', 'Apoyas con la pierna blanda o con el cuerpo ya encima.',
                  'Clava el izquierdo firme y gira contra él.', 'bloqueo', f'Rodilla izq. cede {cede:.0f}°')
        else:
            acierta(FINAL, f'La rodilla izquierda no cede y se estira hasta {k1:.0f}° en la salida.' if k1 - k0 > 10 else 'La rodilla izquierda no cede en el final.', 'Bloqueo firme')
    # 5. Salida
    if salida_fiable(M):
        a = s['angulo']
        if a < 30:
            falla(2, SALIDA, 'Salida plana', f'El disco sale a {a:.0f}°; lo habitual son 32–39°.', 'Cae antes de aprovechar la velocidad.',
                  'Tronco caído o empuje solo hacia delante.', 'Empuja desde el suelo hacia arriba y lanza por encima de una referencia.', 'angulo', f'Salida plana: {a:.0f}°')
        elif a > 42:
            falla(2, SALIDA, 'Salida demasiado alta', f'El disco sale a {a:.0f}°; lo habitual son 32–39°.', 'Al subir tanto se pierde velocidad de salida.',
                  'Tronco muy atrás en el final.', 'Acompaña con el pecho hacia delante al soltar.', 'angulo', f'Salida alta: {a:.0f}°')
        elif 32 <= a <= 39:
            acierta(SALIDA, f'Ángulo de salida en el rango bueno ({a:.0f}°).', f'Ángulo {a:.0f}°')

    g = lambda ev, k: f'{ang(ev, k):.0f}°' if ang(ev, k) is not None else None
    con = lambda txt, x: txt + (f' con la rodilla a {x}.' if x else '.')
    fichas[BALANCEO]['haces'] = 'Balanceo. El disco va atrás, a la altura del hombro, con el tronco girado.'
    fichas[ROFF]['haces'] = con('Despega el pie derecho y quedas sobre la izquierda', g('roff', 'rodilla_izq'))
    fichas[GIRO]['haces'] = 'Giras sobre el pie izquierdo. Comprueba que la derecha barre amplia y que el disco se queda atrás.'
    fichas[LOFF]['haces'] = 'Despega el izquierdo hacia el centro.' if v is None or v > 0 else 'El izquierdo sigue en el suelo cuando ya apoya el derecho: pasas sin vuelo.'
    fichas[RON]['haces'] = con('Apoyas el derecho en el centro', g('ron', 'rodilla_der')) + ' Debe caer sobre la punta y seguir girando (se valora a ojo).'
    fichas[LON]['haces'] = 'Apoya el izquierdo: posición de fuerza.' + (f' Rodilla derecha a {g("lon", "rodilla_der")}.' if g('lon', 'rodilla_der') else '')
    fichas[FINAL]['haces'] = 'Giras y empujas contra la izquierda' + (f' durante {n(f["final_s"])} s.' if tf and f['final_s'] else '.')
    fichas[SALIDA]['haces'] = (f'Sale el disco a {n(s["v"], 1)} m/s, {s["angulo"]:.0f}° y {n(s["altura"])} m de altura.' if salida_fiable(M)
                               else 'Sale el disco. En este vídeo no se puede medir la velocidad ni el ángulo.')
    fichas[RECUPERA]['haces'] = 'Recuperación: frena sin salirte del círculo. Si cambias de pies, que sea después de soltar.'
    for x in fichas:
        x.pop('_p', None)
    err.sort(key=lambda x: -x['peso'])
    for i, x in enumerate(err):
        if i >= 3:
            x['nivel'] = 'leve'
        del x['peso']
    if err:
        res = f'Lo primero que hay que trabajar: {err[0]["titulo"][0].lower() + err[0]["titulo"][1:]}.'
        if bien:
            res += f' A favor: {bien[0][0].lower() + bien[0][1:]}'
    else:
        res = 'No aparece ningún error claro en las medidas de este lanzamiento.' if tf else 'Antes de valorar este lanzamiento hay que corregir los apoyos.'
    return dict(autor='automatico', resumen=res, errores=err, bien=bien, fichas=fichas, dudas=dudas(M))


def tipo(tp, repetido=None):
    """El tipo de lanzador en frases, para la pantalla."""
    eje = lambda t, d, txt: dict(eje=t, valor=d['valor'], confianza=d['confianza'], texto=txt.get(d['valor'], 'no se puede valorar en este vídeo'))
    p = PERFIL.get(tp['tipo'])
    return dict(nombre=tp['tipo'], ejes=[eje('Final', tp['final'], QUE), eje('Ritmo', tp['ritmo'], RITMO), eje('Salida', tp['direccion'], DIR)],
                perfil=p and dict(conservar=p[0], falla=p[1], priorizar=p[2]))


def resumen(M):
    """Medidas para las listas y la evolución. Las que no son fiables van a None."""
    f, tf, sf, s = M['fases'], tiempos_fiables(M), salida_fiable(M), M.get('salida') or {}
    g = lambda ev, k: M['posiciones'].get(ev, {}).get(k) if tf and ok(M['posiciones'].get(ev, {}).get(k)) else None
    k0, kmin = g('lon', 'rodilla_izq'), M['recorrido'].get('rodilla_izq_min_final')
    sub = M['recorrido'].get('subida_cadera_antes_de_Lon_rel')
    return dict(t=f['transicion_s'] if tf else None, entrada=f['entrada_s'] if tf else None, vuelo=f['vuelo_s'] if tf else None, final=f['final_s'] if tf else None,
                v=s.get('v') if sf else None, angulo=s.get('angulo') if sf else None, rodilla=g('lon', 'rodilla_der'),
                cede=round(max(0, k0 - kmin), 1) if k0 is not None and ok(kmin) else None,
                subida=round(sub * M['altura'] * 100, 1) if tf and ok(sub) else None, caida=None, lateral=bool(M['eventos'].get('lateral')))


def tabla(M):
    f, p, r = M['fases'], M['posiciones'], M['recorrido']
    s = lambda x: '–' if x is None else n(x) + ' s'
    g = lambda ev, k: f'{p[ev][k]:.0f}°' if ok(p.get(ev, {}).get(k)) else '–'
    rel = lambda x: n(x) if ok(x) else '–'
    tr = lambda ev: '–' if not ok(p.get(ev, {}).get('tronco_incl')) else f'{abs(p[ev]["tronco_incl"]):.0f}° ' + ('adelante' if p[ev]['tronco_incl'] > 0 else 'atrás')
    return [['Entrada: despega el derecho → despega el izquierdo', s(f['entrada_s']), '0,34–0,44 s'],
            ['Vuelo', 'sin vuelo' if f['vuelo_s'] is not None and f['vuelo_s'] <= 0 else s(f['vuelo_s']), '0,06–0,10 s'],
            ['Transición: derecho → izquierdo en el suelo', s(f['transicion_s']), '0,17–0,22 s'],
            ['Final: izquierdo → salida del disco', s(f['final_s']), '0,20–0,27 s'],
            ['Rodilla izquierda al despegar el derecho', g('roff', 'rodilla_izq'), '120–125°'],
            ['Rodilla derecha al apoyar el izquierdo', g('lon', 'rodilla_der'), '120–130°'],
            ['Rodilla izquierda: apoyo → salida', g('lon', 'rodilla_izq') + ' → ' + g('suelta', 'rodilla_izq'), 'sin doblarse, hasta 170–175°'],
            ['Tronco al apoyar el izquierdo', tr('lon'), 'casi vertical'],
            ['Disco más alto en la transición (en estaturas, aproximado)', rel(r.get('disco_max_transicion_rel')), '0,80'],
            ['Disco más bajo en el final (en estaturas, aproximado)', rel(r.get('disco_min_final_rel')), '0,42']]
