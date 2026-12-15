"""Memoria persistente por zona y episodio (SQLite): escaladas, supresión de repetidas y reintentos de entrega."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import statistics as st

NIVELES = ["bajo", "moderado", "alto", "critico"]
VENTANA_H = 3.0                  # ventana configurable: alertas de una zona dentro de ella pertenecen al mismo episodio
MAX_INTENTOS = 3
LEASE_MIN = 2.0                  # tiempo que un consumidor tiene reservada una entrega antes de que otro pueda tomarla
TZ_MTY = dt.timezone(dt.timedelta(hours=-6))          # Monterrey sin horario de verano desde 2022
BACKOFF_MIN = 5.0                # espera base entre reintentos; se duplica en cada intento


def rank(n: str) -> int:
    return NIVELES.index(n) if n in NIVELES else -1


def abrir(path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path), timeout=30, isolation_level=None)       # transacciones explícitas (BEGIN IMMEDIATE)
    con.row_factory = sqlite3.Row
    con.executescript("""
    CREATE TABLE IF NOT EXISTS episodios (id INTEGER PRIMARY KEY AUTOINCREMENT, zona TEXT, abierto_utc TEXT, ultima_utc TEXT,
        nivel_max TEXT, nivel_actual TEXT, hora_objetivo TEXT, estado TEXT DEFAULT 'abierto');
    CREATE TABLE IF NOT EXISTS eventos (id INTEGER PRIMARY KEY AUTOINCREMENT, episodio_id INTEGER, ts_utc TEXT, tipo TEXT, nivel TEXT, alerta_json TEXT);
    CREATE TABLE IF NOT EXISTS entregas (id INTEGER PRIMARY KEY AUTOINCREMENT, episodio_id INTEGER, evento_id INTEGER, canal TEXT,
        estado TEXT, intentos INTEGER DEFAULT 0, proximo_intento_utc TEXT, ultimo_error TEXT, texto TEXT, reserva INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS confirmaciones (episodio_id INTEGER, ts_utc TEXT, quien TEXT);
    """)
    if "reserva" not in {r[1] for r in con.execute("PRAGMA table_info(entregas)")}:        # bases creadas antes de las reservas
        con.execute("ALTER TABLE entregas ADD COLUMN reserva INTEGER DEFAULT 0")
    for col, tipo in (("incierta", "INTEGER DEFAULT 0"), ("limite_utc", "TEXT"), ("message_id", "INTEGER"), ("en_vuelo", "TEXT DEFAULT ''"), ("cierre", "TEXT")):   # D17
        if col not in {r[1] for r in con.execute("PRAGMA table_info(entregas)")}:
            con.execute(f"ALTER TABLE entregas ADD COLUMN {col} {tipo}")
            if col == "en_vuelo":              # una base antigua con un envío en curso: ese intento pertenece a la reserva vigente
                con.execute("UPDATE entregas SET en_vuelo=CAST(reserva AS TEXT) WHERE estado='enviando' AND intentos>0")
            if col == "cierre":                # bases de versiones intermedias: el motivo del cierre se recupera del texto que lo escribió, una sola vez
                con.execute("UPDATE entregas SET cierre='intentos' WHERE estado='agotada' AND ultimo_error LIKE '%tres intentos de red sin confirmaci%'")
                con.execute("UPDATE entregas SET cierre='sin_tiempo' WHERE estado='agotada' AND cierre IS NULL AND ultimo_error LIKE '%sin tiempo para otro intento%'")
                con.execute("UPDATE entregas SET cierre='plazo' WHERE estado='agotada' AND cierre IS NULL AND ultimo_error LIKE 'fuera de plazo%'")
                con.execute("UPDATE entregas SET en_vuelo=CAST(reserva AS TEXT) WHERE estado='enviando' AND intentos>0 AND COALESCE(en_vuelo, '')=''")
    _migrar_plazos(con)
    if "nivel_comunicado" not in {r[1] for r in con.execute("PRAGMA table_info(episodios)")}:   # máximo ya encolado para el operador
        con.execute("ALTER TABLE episodios ADD COLUMN nivel_comunicado TEXT")
    return con


def _limite_de_alerta(alerta: dict) -> dt.datetime | None:
    """La hora límite por defecto es la hora de acción de la alerta, que es la que lee el operador (hora local de Monterrey)."""
    try:
        t = dt.datetime.fromisoformat(str(alerta["hora_accion"]).replace(" ", "T"))
    except (KeyError, ValueError, TypeError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=TZ_MTY)           # una zona explícita se respeta; sin zona es hora local de Monterrey


def _instante(texto) -> dt.datetime | None:
    """Convierte un instante guardado a fecha con zona; un texto ilegible o sin zona no es un plazo utilizable."""
    try:
        t = dt.datetime.fromisoformat(str(texto))
    except (ValueError, TypeError):
        return None
    return t if t.tzinfo else None


def _migrar_plazos(con) -> None:
    """Concilia el plazo de las entregas activas con la hora de acción de su alerta, que es la que lee el operador.
    Conserva el más temprano entre el plazo guardado (si es un instante válido) y esa hora; si no hay ninguno utilizable,
    cierra la entrega para revisión y, si estaba en envío, conserva su incertidumbre. Todo en una transacción, así otra
    conexión no puede confirmar una entrega entre la lectura y la escritura."""
    con.execute("BEGIN IMMEDIATE")
    try:
        for f in con.execute("SELECT e.id, e.estado, e.limite_utc, v.alerta_json FROM entregas e LEFT JOIN eventos v ON v.id=e.evento_id "
                             "WHERE e.estado IN ('pendiente','fallida','reservada','enviando')").fetchall():
            try:
                lim = _limite_de_alerta(json.loads(f["alerta_json"])) if f["alerta_json"] else None
            except ValueError:
                lim = None
            candidatos = [t for t in (lim, _instante(f["limite_utc"])) if t is not None]
            if not candidatos:
                con.execute("UPDATE entregas SET estado='agotada', proximo_intento_utc=NULL, incierta=CASE WHEN ?='enviando' THEN 1 ELSE incierta END, "
                            "ultimo_error='sin plazo conocido tras migrar la base: revisar' WHERE id=?", (f["estado"], f["id"]))
            elif _iso(min(candidatos)) != f["limite_utc"]:
                con.execute("UPDATE entregas SET limite_utc=? WHERE id=?", (_iso(min(candidatos)), f["id"]))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise


def _iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).isoformat(timespec="seconds")


def _comunicado(con, ep) -> str | None:
    """Máximo nivel que ya llegó o puede llegar al operador. Se deriva de los eventos nuevos y escalados cuya entrega sigue viva, se envió
    o se intentó transmitir; una entrega agotada sin ningún intento (venció antes de salir) no comunicó nada y no debe suprimir la siguiente
    alerta del mismo nivel. No se usa el valor guardado: una versión intermedia pudo guardar ahí el máximo observado."""
    generadas = [f[0] for f in con.execute("SELECT nivel FROM eventos WHERE episodio_id=? AND tipo IN ('nueva','escalada')", (ep["id"],))]
    niveles = [f[0] for f in con.execute(
        "SELECT v.nivel FROM eventos v JOIN entregas e ON e.evento_id=v.id WHERE v.episodio_id=? AND v.tipo IN ('nueva','escalada') "
        "AND (e.estado IN ('enviada','pendiente','fallida','reservada','enviando') OR (e.estado IN ('agotada','reemplazada') AND e.intentos>0))",
        (ep["id"],))]
    if niveles:
        return max(niveles, key=rank)
    if generadas:
        return None                                                   # hubo alertas, pero ninguna llegó a salir ni sigue pendiente
    if con.execute("SELECT 1 FROM eventos WHERE episodio_id=? AND tipo='invalida' LIMIT 1", (ep["id"],)).fetchone():
        return None                                                   # lo único registrado no se pudo enviar: nada se ha comunicado
    return ep["nivel_max"]


def registrar(con, alerta: dict, ahora: dt.datetime, ventana_h: float = VENTANA_H, canal: str = "telegram", texto: str = "",
              limite: dt.datetime | None = None) -> dict:
    """Decide qué hacer con una alerta: nueva, escalada o repetida (suprimida). Atómico entre procesos.

    limite: hora tras la cual ya no tiene sentido enviar ni reintentar la instrucción (la hora límite de ajuste del pago)."""
    zona, nivel = alerta["zona"], alerta["nivel"]
    # el plazo efectivo es el más temprano entre el explícito y la hora de acción que lee el operador; sin hora de acción utilizable
    # no hay plazo confiable aunque se pase uno explícito
    accion = _limite_de_alerta(alerta)
    limite = None if accion is None else (min(limite, accion) if limite else accion)
    motivo_invalida = "sin plazo utilizable: la alerta no trae hora de acción"
    if limite is not None and _iso(limite) <= _iso(ahora):          # una instrucción ya vencida no se envía ni sustituye al aviso vigente
        limite, motivo_invalida = None, "plazo vencido al registrar: la hora límite ya pasó"
    corte = _iso(ahora - dt.timedelta(hours=ventana_h))
    con.execute("BEGIN IMMEDIATE")
    try:
        # un episodio solo acepta eventos posteriores a su apertura; un evento atrasado no reescribe su historia
        ep = con.execute("SELECT * FROM episodios WHERE zona=? AND estado='abierto' AND ultima_utc>=? AND abierto_utc<=? "
                         "ORDER BY ultima_utc DESC, id DESC LIMIT 1", (zona, corte, _iso(ahora))).fetchone()
        if ep is None:
            eid = con.execute("INSERT INTO episodios (zona, abierto_utc, ultima_utc, nivel_max, nivel_actual, hora_objetivo, nivel_comunicado) VALUES (?,?,?,?,?,?,?)",
                              (zona, _iso(ahora), _iso(ahora), nivel, nivel, f"{alerta['fecha']} {alerta['hora']:02d}:00", nivel)).lastrowid
            tipo = "nueva" if limite is not None else "invalida"
        else:
            eid = ep["id"]
            atrasado = _iso(ahora) < ep["ultima_utc"]
            # un evento atrasado se registra, pero no sustituye al aviso vigente ni se envía: ya lo superó un evento posterior
            # se compara con el máximo comunicado al operador, no con el máximo observado: un crítico atrasado sube nivel_max
            # pero no llega al operador, y el siguiente crítico vigente debe poder escalar
            comunicado = _comunicado(con, ep)
            tipo = "atrasada" if atrasado else ("escalada" if comunicado is None or rank(nivel) > rank(comunicado) else "repetida")
            if tipo == "escalada" and limite is None:
                tipo = "invalida"                  # no puede enviarse: no sustituye al aviso vigente ni eleva el nivel comunicado
            # un evento atrasado no reescribe el nivel actual ni la última actividad
            con.execute("UPDATE episodios SET nivel_actual=CASE WHEN ?>=ultima_utc THEN ? ELSE nivel_actual END, "
                        "ultima_utc=MAX(ultima_utc, ?), nivel_max=?, nivel_comunicado=? WHERE id=?",
                        (_iso(ahora), nivel, _iso(ahora), nivel if rank(nivel) > rank(ep["nivel_max"]) else ep["nivel_max"],
                         nivel if tipo == "escalada" else (comunicado or nivel), eid))
        ev = con.execute("INSERT INTO eventos (episodio_id, ts_utc, tipo, nivel, alerta_json) VALUES (?,?,?,?,?)",
                         (eid, _iso(ahora), tipo, nivel, json.dumps(alerta, ensure_ascii=False))).lastrowid
        entrega = None
        if tipo in ("nueva", "escalada", "invalida"):        # las repetidas no generan mensaje: evita fatiga de alertas
            if tipo == "escalada":                           # la instrucción anterior queda obsoleta y no debe llegar después de la nueva
                con.execute("UPDATE entregas SET estado='reemplazada' WHERE episodio_id=? AND estado IN ('pendiente','fallida','reservada','enviando')", (eid,))
            if limite is None:                               # sin plazo utilizable no se envía: queda visible para revisión
                entrega = con.execute("INSERT INTO entregas (episodio_id, evento_id, canal, estado, proximo_intento_utc, texto, ultimo_error) VALUES (?,?,?,?,?,?,?)",
                                      (eid, ev, canal, "agotada", None, texto, motivo_invalida)).lastrowid
            else:
                entrega = con.execute("INSERT INTO entregas (episodio_id, evento_id, canal, estado, proximo_intento_utc, texto, limite_utc) VALUES (?,?,?,?,?,?,?)",
                                      (eid, ev, canal, "pendiente", _iso(ahora), texto, _iso(limite))).lastrowid
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return {"episodio_id": eid, "tipo": tipo, "entrega_id": entrega}


_DEBIDAS = "estado IN ('pendiente','fallida','reservada','enviando') AND intentos<? AND proximo_intento_utc<=?"


def pendientes(con, ahora: dt.datetime) -> list[sqlite3.Row]:
    """Consulta sin reservar; para trabajar usa reclamar."""
    return con.execute(f"SELECT * FROM entregas WHERE {_DEBIDAS} ORDER BY id", (MAX_INTENTOS, _iso(ahora))).fetchall()


def _cerrar(con, entrega_id: int, motivo: str, incierta: int, cierre: str) -> None:
    """cierre: 'intentos' (tres intentos contados), 'plazo' (pasó la hora límite) o 'sin_tiempo'; solo el primero puede reabrirse con liberar."""
    con.execute("UPDATE entregas SET estado='agotada', proximo_intento_utc=NULL, incierta=?, ultimo_error=?, cierre=? WHERE id=?",
                (incierta, motivo, cierre, entrega_id))


def reclamar(con, ahora: dt.datetime, limite: int | None = None, excluir=()) -> list[sqlite3.Row]:
    """Reserva de forma atómica las entregas debidas, sin consumir ningún intento: el intento solo se cuenta en iniciar_envio,
    justo antes de la red. Una reserva que vence antes de llamar a la red no gasta presupuesto; una que vence con la red ya
    iniciada deja la entrega marcada como incierta (pudo haber llegado). Cada reserva lleva un número que debe devolverse.
    Las entregas fuera de plazo o sin intentos quedan agotadas, visibles en casos_para_revision.
    limite: cuántas reservar como máximo (procesar reserva de una en una, para que un envío lento no deje vencer la reserva de las
    siguientes); excluir: identificadores que no se reservan en esta llamada."""
    con.execute("BEGIN IMMEDIATE")
    try:
        filas = con.execute("SELECT * FROM entregas WHERE estado IN ('pendiente','fallida','reservada','enviando') "
                            "AND proximo_intento_utc<=? ORDER BY id", (_iso(ahora),)).fetchall()
        out = []
        for f in filas:
            if f["id"] in excluir or (limite is not None and len(out) >= limite):
                continue
            incierta = 1 if (f["incierta"] or f["estado"] == "enviando") else 0
            if f["limite_utc"] and _iso(ahora) >= f["limite_utc"]:
                _cerrar(con, f["id"], "fuera de plazo: ya pasó la hora límite de ajuste del pago", incierta, "plazo")
                continue
            if f["intentos"] >= MAX_INTENTOS:
                _cerrar(con, f["id"], "tres intentos de red sin confirmación", incierta, "intentos")
                continue
            con.execute("UPDATE entregas SET estado='reservada', reserva=reserva+1, incierta=?, proximo_intento_utc=? WHERE id=?",
                        (incierta, _iso(ahora + dt.timedelta(minutes=LEASE_MIN)), f["id"]))
            out.append(con.execute("SELECT * FROM entregas WHERE id=?", (f["id"],)).fetchone())
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return out


def vigente(con, entrega_id: int, reserva: int, ahora: dt.datetime) -> bool:
    """Consulta de solo lectura: la reserva sigue siendo la actual, no venció y la instrucción no ha caducado.
    Para enviar hay que usar iniciar_envio, que hace la misma comprobación y la transición en una sola transacción."""
    e = con.execute("SELECT estado, reserva, proximo_intento_utc, limite_utc FROM entregas WHERE id=?", (entrega_id,)).fetchone()
    return (e is not None and e["estado"] == "reservada" and e["reserva"] == reserva
            and e["proximo_intento_utc"] is not None and e["proximo_intento_utc"] > _iso(ahora)
            and not (e["limite_utc"] and _iso(ahora) >= e["limite_utc"]))


def iniciar_envio(con, entrega_id: int, reserva: int, ahora: dt.datetime) -> sqlite3.Row | None:
    """Transición atómica reservada -> enviando que valida la reserva, su vencimiento, el plazo y el presupuesto, cuenta el
    intento y renueva la reserva. Devuelve la fila, o None si no se debe llamar a la red. La llamada a la red va después del commit.
    Una caída entre este commit y la red todavía consume un intento sin transmitir: SQLite y Telegram no comparten transacción."""
    con.execute("BEGIN IMMEDIATE")
    try:
        e = con.execute("SELECT * FROM entregas WHERE id=?", (entrega_id,)).fetchone()
        if (e is None or e["estado"] != "reservada" or e["reserva"] != reserva or e["intentos"] >= MAX_INTENTOS
                or e["proximo_intento_utc"] is None or e["proximo_intento_utc"] <= _iso(ahora)
                or (e["limite_utc"] and _iso(ahora) >= e["limite_utc"])):
            con.execute("COMMIT")
            return None
        con.execute("UPDATE entregas SET estado='enviando', intentos=intentos+1, proximo_intento_utc=?, en_vuelo=? WHERE id=?",
                    (_iso(ahora + dt.timedelta(minutes=LEASE_MIN)), _vuelo_con(e["en_vuelo"], reserva), entrega_id))
        fila = con.execute("SELECT * FROM entregas WHERE id=?", (entrega_id,)).fetchone()
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return fila


def marcar(con, entrega_id: int, ok: bool, ahora: dt.datetime, error: str | None = None, reserva: int | None = None,
           incierto: bool = False, message_id: int | None = None) -> str:
    """Registra el resultado de un intento iniciado con iniciar_envio. Un estado terminal nunca se sobrescribe y el
    resultado de una reserva anterior no cuenta. incierto: la red falló después de enviar la solicitud, así que el mensaje
    pudo haber llegado; la marca se conserva hasta resolver la entrega para avisar de un posible reenvío."""
    if ok and not (isinstance(message_id, int) and not isinstance(message_id, bool)):
        raise ValueError("una confirmación necesita el message_id entero que devolvió Telegram")
    con.execute("BEGIN IMMEDIATE")
    try:
        e = con.execute("SELECT * FROM entregas WHERE id=?", (entrega_id,)).fetchone()
        tenia = False
        if reserva is not None:        # el intento de esta reserva llegó a la red: queda resuelto y ya no puede devolverse con liberar, cualquiera que sea el estado actual
            vuelo, tenia = _vuelo_sin(e["en_vuelo"], reserva)
            if tenia:
                con.execute("UPDATE entregas SET en_vuelo=? WHERE id=?", (vuelo, entrega_id))
                e = con.execute("SELECT * FROM entregas WHERE id=?", (entrega_id,)).fetchone()
        if ok and tenia and e["estado"] not in ("enviada", "reemplazada"):
            # Telegram confirmó un intento propio que llegó tarde, después de que otro consumidor tomara o cerrara la entrega: el mensaje
            # llegó, así que la entrega queda enviada y no se repite ni se presenta como no confirmada
            con.execute("UPDATE entregas SET estado='enviada', proximo_intento_utc=NULL, message_id=?, cierre=NULL WHERE id=?", (message_id, entrega_id))
            con.execute("COMMIT")
            return "enviada"
        if e["estado"] in ("enviada", "agotada", "reemplazada"):
            con.execute("COMMIT")
            # un consumidor con reserva solo debe ver su propia transición: una entrega ya cerrada por otro es obsoleta
            # (salvo reemplazada, que lo explica); sin reserva se devuelve el estado terminal
            return "obsoleta" if (reserva is not None and e["estado"] != "reemplazada") else e["estado"]
        # con reserva, solo cuenta el resultado del intento en curso de esa reserva; sin ella, solo el uso sin cola
        # (entregas pendientes o fallidas, donde el intento se cuenta aquí). Nada más puede cerrar una entrega ajena
        if reserva is not None:
            valido = e["estado"] == "enviando" and e["reserva"] == reserva
        else:
            valido = e["estado"] in ("pendiente", "fallida")
        if not valido:
            con.execute("COMMIT")
            return "obsoleta"
        n = e["intentos"]
        if reserva is None:
            n += 1
        resto = _vuelo_sin(e["en_vuelo"], reserva)[0] if reserva is not None else (e["en_vuelo"] or "")
        transmitidos = max(n - len([x for x in resto.split(",") if x]), 1)        # los intentos de otros consumidores que siguen en vuelo no se han transmitido: no alargan la espera
        inc = 1 if (e["incierta"] or incierto) else 0
        cierre = None
        if ok:
            estado, prox = "enviada", None
        elif n >= MAX_INTENTOS:
            estado, prox, error, cierre = "agotada", None, (error or "") + " | tres intentos de red sin confirmación", "intentos"
        else:
            prox_dt = ahora + dt.timedelta(minutes=BACKOFF_MIN * 2 ** (transmitidos - 1))
            if e["limite_utc"] and _iso(prox_dt) >= e["limite_utc"]:
                estado, prox, error, cierre = "agotada", None, (error or "") + " | sin tiempo para otro intento antes de la hora límite", "sin_tiempo"
            else:
                estado, prox = "fallida", _iso(prox_dt)
        con.execute("UPDATE entregas SET estado=?, intentos=?, proximo_intento_utc=?, ultimo_error=?, incierta=?, message_id=COALESCE(?, message_id), en_vuelo=?, cierre=? WHERE id=?",
                    (estado, n, prox, error, inc, message_id, resto, cierre, entrega_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return estado


def _vuelo_con(texto, reserva: int) -> str:
    """Reservas con un intento contado y sin resolver; se guardan separadas por comas."""
    return ",".join([x for x in (texto or "").split(",") if x] + [str(reserva)])


def _vuelo_sin(texto, reserva: int) -> tuple[str, bool]:
    partes = [x for x in (texto or "").split(",") if x]
    ok = str(reserva) in partes
    if ok:
        partes.remove(str(reserva))
    return ",".join(partes), ok


def liberar(con, entrega_id: int, reserva: int, ahora: dt.datetime) -> bool:
    """Resuelve el intento propio que se decidió no transmitir y le restituye el intento, porque nada salió. Si la entrega sigue en
    ese intento, vuelve a pendiente. Si otro consumidor ya tomó la entrega porque la reserva venció, el intento devuelto se descuenta igual
    (el intento está registrado por reserva), de modo que una demora sin envío no agota la entrega; la marca de incertidumbre que puso la
    recuperación se conserva por prudencia. No toca la incertidumbre de intentos anteriores."""
    con.execute("BEGIN IMMEDIATE")
    try:
        e = con.execute("SELECT * FROM entregas WHERE id=?", (entrega_id,)).fetchone()
        if e is not None and e["estado"] == "agotada":
            resto, propio = _vuelo_sin(e["en_vuelo"], reserva)
            por_intentos = e["cierre"] == "intentos"
            en_plazo = not e["limite_utc"] or _iso(ahora) < e["limite_utc"]
            if propio and por_intentos and en_plazo and e["intentos"] > 0:
                # otro consumidor la cerró por intentos mientras este seguía en vuelo; si este intento nunca salió a la red y aún hay tiempo, vuelve a estar disponible
                con.execute("UPDATE entregas SET estado='pendiente', intentos=intentos-1, proximo_intento_utc=?, en_vuelo=?, ultimo_error=NULL, cierre=NULL WHERE id=?",
                            (_iso(ahora), resto, entrega_id))
                con.execute("COMMIT")
                return True
            con.execute("COMMIT")
            return False
        if e is not None and e["estado"] == "enviada":
            resto, propio = _vuelo_sin(e["en_vuelo"], reserva)
            if propio and e["intentos"] > 0:          # otro intento ya llegó; este nunca salió, así que no se cuenta
                con.execute("UPDATE entregas SET intentos=intentos-1, en_vuelo=? WHERE id=?", (resto, entrega_id))
            con.execute("COMMIT")
            return bool(propio)
        if e is None or e["estado"] == "reemplazada":
            con.execute("COMMIT")
            return False
        resto, propio = _vuelo_sin(e["en_vuelo"], reserva)
        if not propio or e["intentos"] <= 0:
            con.execute("COMMIT")
            return False
        if e["estado"] == "enviando" and e["reserva"] == reserva:
            if e["limite_utc"] and _iso(ahora) >= e["limite_utc"]:      # el intento nunca salió, pero ya pasó la hora límite: no vuelve a estar disponible
                con.execute("UPDATE entregas SET estado='agotada', intentos=intentos-1, proximo_intento_utc=NULL, en_vuelo=?, ultimo_error=?, cierre='plazo' WHERE id=?",
                            (resto, "fuera de plazo: ya pasó la hora límite de ajuste del pago", entrega_id))
            else:
                con.execute("UPDATE entregas SET estado='pendiente', intentos=intentos-1, proximo_intento_utc=?, en_vuelo=? WHERE id=?",
                            (_iso(ahora), resto, entrega_id))
        else:                                                         # otro consumidor ya la tomó: solo se devuelve el intento propio
            con.execute("UPDATE entregas SET intentos=intentos-1, en_vuelo=? WHERE id=?", (resto, entrega_id))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return True


def _puede_transmitir(con, entrega_id: int, reserva: int, reloj) -> bool:
    """Última comprobación antes de la red: el intento sigue en curso, su reserva no venció y no pasó el plazo. La hora se lee
    después de consultar la fila, para que un retraso en la consulta no deje pasar un plazo."""
    e = con.execute("SELECT estado, reserva, proximo_intento_utc, limite_utc FROM entregas WHERE id=?", (entrega_id,)).fetchone()
    ahora = reloj()
    return (e is not None and e["estado"] == "enviando" and e["reserva"] == reserva and e["proximo_intento_utc"] is not None
            and e["proximo_intento_utc"] > _iso(ahora) and not (e["limite_utc"] and _iso(ahora) >= e["limite_utc"]))


def texto_para_envio(fila) -> str:
    """Texto que se envía: la referencia es la misma en todos los intentos y, si un intento anterior fue incierto, avisa del posible reenvío.
    El pago objetivo del texto es absoluto, de modo que aplicarlo dos veces no cambia nada."""
    base = f"{fila['texto']} [ref. {fila['id']}]"
    if fila["incierta"]:
        return f"Posible reenvío de la alerta {fila['id']}. Si el pago ya está en el objetivo indicado, no hagas otro ajuste. {base}"
    return base


def casos_para_revision(con) -> list[dict]:
    """Entregas agotadas: nadie confirmó que llegaran y ya no se reintentan. Requieren revisión humana inmediata."""
    return [dict(r) for r in con.execute("SELECT id, episodio_id, limite_utc, intentos, incierta, ultimo_error FROM entregas "
                                         "WHERE estado='agotada' ORDER BY id")]


def fijo(instante: dt.datetime):
    """Reloj fijo solo para simulaciones y pruebas: devuelve siempre el mismo instante. Con un remitente real un lote lento seguiría
    comprobando los plazos con una hora congelada, así que procesar no acepta un datetime suelto."""
    return lambda: instante


def procesar(con, reloj, enviar_fn) -> dict:
    """Un ciclo del consumidor. reloj: función sin argumentos que devuelve la hora actual (con simulación, fijo(instante)); se consulta
    en cada entrega y de nuevo al registrar el resultado, así un lote lento no usa la hora de su inicio. enviar_fn(texto) -> dict con
    estado 'enviado' y message_id entero; cualquier excepción cuenta como fallo y, salvo que traiga incierto=False, como incierto.
    Antes de llamar a enviar_fn se vuelve a comprobar la entrega, pero queda una ventana mínima en la que una escalada puede
    llegar entre esa comprobación y la red: si ocurre, el envío se cuenta como obsoleto y no como enviado.
    No hay ningún programador conectado a esta función ni a Telegram."""
    if not callable(reloj):
        raise TypeError("procesar necesita un reloj (función sin argumentos); para una simulación usa memoria.fijo(instante)")
    ahora = reloj
    res = {"enviadas": 0, "rechazadas": 0, "inciertas": 0, "omitidas": 0, "obsoletas": 0}
    vistas = set()
    while True:                       # de una en una: la reserva de la siguiente empieza cuando termina la anterior, no al inicio del lote
        filas = reclamar(con, ahora(), limite=1, excluir=vistas)
        if not filas:
            break
        e = filas[0]
        vistas.add(e["id"])
        f = iniciar_envio(con, e["id"], e["reserva"], ahora())
        if f is None:
            res["omitidas"] += 1
            continue
        if not _puede_transmitir(con, e["id"], e["reserva"], ahora):           # reemplazada, vencida o fuera de plazo entre iniciar y enviar
            liberar(con, e["id"], e["reserva"], ahora())                       # nada salió: el intento no se consume ni se marca incierto
            res["obsoletas"] += 1
            continue
        try:
            r = enviar_fn(texto_para_envio(f))
        except Exception as ex:                                                # noqa: BLE001
            inc = bool(getattr(ex, "incierto", True))
            marcar(con, e["id"], False, ahora(), type(ex).__name__, reserva=e["reserva"], incierto=inc)
            res["inciertas" if inc else "rechazadas"] += 1
            continue
        mid = r.get("message_id") if isinstance(r, dict) else None
        if not (isinstance(r, dict) and r.get("estado") == "enviado" and isinstance(mid, int) and not isinstance(mid, bool)):
            desactivado = isinstance(r, dict) and r.get("estado") == "desactivado"       # nada salió: no es un envío ni una duda
            if desactivado:                                                           # el intento no se consume: con el envío habilitado después sigue disponible
                liberar(con, e["id"], e["reserva"], ahora())
                res["rechazadas"] += 1
                continue
            marcar(con, e["id"], False, ahora(), "respuesta sin confirmación", reserva=e["reserva"], incierto=True)
            res["inciertas"] += 1
            continue
        estado = marcar(con, e["id"], True, ahora(), reserva=e["reserva"], message_id=mid)
        res["enviadas" if estado == "enviada" else "obsoletas"] += 1
    return res


def confirmar(con, episodio_id: int, ahora: dt.datetime, quien: str = "operador") -> bool:
    """Registra el acuse del operador. Devuelve False si ya existía el mismo acuse (mismo episodio, operador e instante), que no se guarda dos veces."""
    con.execute("BEGIN IMMEDIATE")
    try:
        ya = con.execute("SELECT 1 FROM confirmaciones WHERE episodio_id=? AND ts_utc=? AND quien=?", (episodio_id, _iso(ahora), quien)).fetchone()
        if not ya:
            con.execute("INSERT INTO confirmaciones VALUES (?,?,?)", (episodio_id, _iso(ahora), quien))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return not ya


def metricas_operador(con) -> dict:
    """Minutos desde la primera alerta del episodio hasta la confirmación, y proporción sin confirmar."""
    eps = con.execute("SELECT id, abierto_utc FROM episodios").fetchall()
    mins = []
    for e in eps:
        c = con.execute("SELECT MIN(ts_utc) t FROM confirmaciones WHERE episodio_id=?", (e["id"],)).fetchone()["t"]
        if c:
            mins.append((dt.datetime.fromisoformat(c) - dt.datetime.fromisoformat(e["abierto_utc"])).total_seconds() / 60)
    return {"episodios": len(eps), "confirmados": len(mins), "sin_confirmar": len(eps) - len(mins),
            "pct_sin_confirmar": (len(eps) - len(mins)) / len(eps) if eps else None,
            "mediana_minutos_hasta_confirmar": st.median(mins) if mins else None}


def revisar_antes_de_desembolso(alerta_previa: dict, mm_nuevo: float, recalcular) -> dict:
    """Mejora 1: al acercarse el pago, recalcula con el pronóstico más reciente y decide mantener, actualizar o cancelar.
    recalcular(mm) -> dict de alerta nueva o None si ya no hay riesgo."""
    nueva = recalcular(mm_nuevo)
    if nueva is None:
        return {"accion": "cancelar", "motivo": "con el pronóstico actualizado el riesgo baja del umbral de alerta", "alerta": None}
    cambio = (nueva["nivel"] != alerta_previa["nivel"]) or (nueva.get("pago_objetivo") != alerta_previa.get("pago_objetivo"))
    return {"accion": "actualizar" if cambio else "mantener", "motivo": "cambió el nivel o el pago objetivo" if cambio else "sin cambios", "alerta": nueva}
