import socket
import json
import sys
import time
import uuid
import os
import importlib.util
import threading
import random

CARPETA_MS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "microservicios")

CODIGO_A_SERVICIO = {
    "SUM_REQ": "suma",
    "SUB_REQ": "resta",
    "MUL_REQ": "multiplicacion",
    "DIV_REQ": "division",
}

MAX_REPLICAS_POR_SERVICIO = 2
ESPERA_ANTES_CLONAR = 0.15
COOLDOWN_CLONACION = 4.0


def enviar(sock, mensaje):
    texto = json.dumps(mensaje) + "\n"
    sock.sendall(texto.encode("utf-8"))


def log(nombre, texto):
    hora = time.strftime("%H:%M:%S")
    print("[" + hora + "] [" + nombre + "] " + texto, flush=True)


class CelulaServidor:
    def __init__(self, host, puerto, nombre, servicio_inicial=None):
        self.host = host
        self.puerto = puerto
        self.nombre = nombre
        self.genes_activos = {}
        self.candado = threading.RLock()
        self.activo = True
        self.buffer = ""

        self.acks_vistos = {}
        self.replicas_conocidas = {}
        self.ultima_clonacion = 0.0

        self.sock = socket.create_connection((host, puerto))
        enviar(self.sock, {
            "tipo": "HELLO",
            "entidad": "SERVIDOR",
            "nombre": self.nombre,
            "servicio": servicio_inicial or "ninguno"
        })

        respuesta = json.loads(self.leer_linea())
        if respuesta.get("tipo") != "BIENVENIDA":
            log(self.nombre, "El nodo rechazo la conexion: " + str(respuesta))
            sys.exit(1)

        self.mi_nodo = respuesta["nodo"]
        log(self.nombre, "Conectada al nodo " + self.mi_nodo + " (sin logica fija en codigo base)")

        if servicio_inicial:
            _, detalle = self.cargar_gen(servicio_inicial)
            log(self.nombre, detalle)
        else:
            log(self.nombre, "Arranque limpio: 0 genes activos en memoria (lista como reserva/clonacion).")

    def leer_linea(self):
        self.sock.settimeout(1.0)
        while self.activo:
            if "\n" in self.buffer:
                linea, self.buffer = self.buffer.split("\n", 1)
                return linea
            try:
                datos = self.sock.recv(4096)
                if not datos:
                    return None
                self.buffer += datos.decode("utf-8")
            except socket.timeout:
                continue
            except (OSError, ConnectionResetError):
                return None
        return None

    def cargar_gen(self, servicio):
        ruta = os.path.join(CARPETA_MS, servicio + ".py")
        if not os.path.isfile(ruta):
            return False, "No existe el archivo en disco: " + ruta

        try:
            nombre_mod = "ms_" + servicio + "_" + uuid.uuid4().hex[:6]
            spec = importlib.util.spec_from_file_location(nombre_mod, ruta)
            modulo = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(modulo)

            if not hasattr(modulo, "CODIGO_REQ") or not hasattr(modulo, "CODIGO_RES") or not hasattr(modulo, "ejecutar"):
                return False, "Microservicio invalido (faltan CODIGO_REQ, CODIGO_RES o ejecutar)"

            with self.candado:
                self.genes_activos[servicio] = {
                    "modulo": modulo,
                    "req": modulo.CODIGO_REQ,
                    "res": modulo.CODIGO_RES,
                    "version": getattr(modulo, "VERSION", "1.0"),
                }
                self.replicas_conocidas.setdefault(servicio, set()).add(self.nombre)

            self.anunciar_estado(servicio, "ACTIVO")
            return True, "Gen cargado en memoria: " + servicio + " v" + getattr(modulo, "VERSION", "1.0") + " (" + modulo.CODIGO_REQ + ")"
        except Exception as e:
            return False, "Error cargando " + servicio + ": " + str(e)

    def descargar_gen(self, servicio):
        with self.candado:
            if servicio not in self.genes_activos:
                return False, "El gen " + servicio + " no estaba activo"
            del self.genes_activos[servicio]
            if servicio in self.replicas_conocidas:
                self.replicas_conocidas[servicio].discard(self.nombre)

        self.anunciar_estado(servicio, "INACTIVO")
        return True, "Gen descargado de memoria: " + servicio

    def recargar_gen(self, servicio):
        self.descargar_gen(servicio)
        return self.cargar_gen(servicio)

    def anunciar_estado(self, servicio, estado):
        try:
            enviar(self.sock, {
                "id": str(uuid.uuid4()),
                "codigo": "GEN_ESTADO",
                "origen": self.nombre,
                "nodo": self.mi_nodo,
                "servicio": servicio,
                "estado": estado,
                "huella": [self.mi_nodo],
            })
        except OSError:
            pass

    def resumen_genes(self):
        with self.candado:
            return {s: info["version"] for s, info in self.genes_activos.items()}

    def buscar_gen_por_codigo(self, codigo_req):
        with self.candado:
            for servicio, info in self.genes_activos.items():
                if info["req"] == codigo_req:
                    return servicio, info
        return None, None

    def ejecutar_y_responder(self, mensaje, servicio, gen, por_recuperacion=False):
        folio = mensaje.get("folio", "SIN-FOLIO")
        huella = list(mensaje.get("huella", []))

        ack = {
            "id": str(uuid.uuid4()),
            "id_solicitud": mensaje["id"],
            "folio": folio,
            "codigo": "ACK_MSG",
            "servicio": servicio,
            "origen": self.nombre,
            "nodo": self.mi_nodo,
            "huella": [self.mi_nodo],
        }
        try:
            enviar(self.sock, ack)
            log(self.nombre, "ACK enviado para folio=" + folio + " (huella: " + "->".join(huella) + ")")
        except OSError:
            return

        es_local = (mensaje.get("nodo_origen") == self.mi_nodo)
        es_respaldo = (mensaje.get("modo_respaldo") is True)

        if not es_local and not es_respaldo and not por_recuperacion:
            log(self.nombre, "Folio " + folio + " confirmado con ACK; ejecucion delegada a celula local de " + str(mensaje.get("nodo_origen")))
            return

        a, b = mensaje["operandos"]
        resultado, error = gen["modulo"].ejecutar(a, b)
        etiqueta = " [AUTORRECUPERACION]" if por_recuperacion else ""
        log(self.nombre, "[" + servicio + " v" + gen["version"] + "]" + etiqueta + " Procesando folio=" + folio + " (" + str(a) + ", " + str(b) + ") = " + str(resultado))

        respuesta = {
            "id": str(uuid.uuid4()),
            "id_solicitud": mensaje["id"],
            "folio": folio,
            "codigo": gen["res"],
            "origen": self.nombre,
            "nodo": self.mi_nodo,
            "huella": [self.mi_nodo],
            "resultado": resultado,
            "error": error,
        }
        try:
            enviar(self.sock, respuesta)
        except OSError:
            pass

    def vigilar_autorrecuperacion(self, mensaje, servicio):
        # Prioridad absoluta a celulas vacias (reserva); las que ya tienen genes esperan mas
        extra = 0.0 if len(self.genes_activos) == 0 else 0.45
        time.sleep(ESPERA_ANTES_CLONAR + extra + random.uniform(0.0, 0.15))

        if not self.activo:
            return

        folio = mensaje.get("folio", "")
        with self.candado:
            # Si alguna replica ya envio ACK para este folio, no se clona
            if len(self.acks_vistos.get(folio, set())) > 0:
                return

            # Si nadie respondio ACK en toda la red, las replicas previas cayeron
            self.replicas_conocidas[servicio] = set()

            ahora = time.time()
            if ahora - self.ultima_clonacion < COOLDOWN_CLONACION:
                log(self.nombre, "[ANTI-PROLIFERACION] Clonacion omitida por enfriamiento activo (" + servicio + ")")
                return

            es_local = (mensaje.get("nodo_origen") == self.mi_nodo)
            if not es_local:
                time.sleep(0.20)
                if len(self.acks_vistos.get(folio, set())) > 0:
                    return

            self.ultima_clonacion = time.time()

        log(self.nombre, "[AUTORRECUPERACION] Sin celulas activas para '" + servicio + "' (folio=" + folio + "). Clonando microservicio desde disco...")
        ok, detalle = self.cargar_gen(servicio)
        log(self.nombre, detalle)
        if ok:
            _, gen = self.buscar_gen_por_codigo(mensaje.get("codigo", ""))
            if gen is not None:
                self.ejecutar_y_responder(mensaje, servicio, gen, por_recuperacion=True)

    def atender_control(self, mensaje):
        codigo = mensaje.get("codigo", "")

        if codigo == "ACK_MSG":
            folio = mensaje.get("folio")
            emisor = mensaje.get("origen")
            srv = mensaje.get("servicio")
            if folio and emisor:
                with self.candado:
                    self.acks_vistos.setdefault(folio, set()).add(emisor)
                    if srv:
                        self.replicas_conocidas.setdefault(srv, set()).add(emisor)
            return True

        if codigo == "GEN_ESTADO":
            srv = mensaje.get("servicio")
            emisor = mensaje.get("origen")
            estado = mensaje.get("estado")
            if srv and emisor:
                with self.candado:
                    s = self.replicas_conocidas.setdefault(srv, set())
                    if estado == "ACTIVO":
                        s.add(emisor)
                    elif estado == "INACTIVO":
                        s.discard(emisor)
            return True

        if codigo == "TOPOLOGIA_REQ":
            reporte = {
                "id": str(uuid.uuid4()),
                "id_solicitud": mensaje["id"],
                "codigo": "TOPOLOGIA_RES",
                "entidad": "SERVIDOR",
                "nombre": self.nombre,
                "nodo": self.mi_nodo,
                "genes": self.resumen_genes(),
                "huella": [self.mi_nodo],
            }
            try:
                enviar(self.sock, reporte)
            except OSError:
                pass
            return True

        if codigo == "GESTION_CMD":
            if mensaje.get("destino") != self.nombre:
                return True

            accion = mensaje.get("accion")
            servicio = mensaje.get("servicio", "")

            if accion == "ALTA":
                ok, detalle = self.cargar_gen(servicio)
            elif accion == "BAJA":
                ok, detalle = self.descargar_gen(servicio)
            elif accion == "MODIFICAR":
                ok, detalle = self.recargar_gen(servicio)
            else:
                ok, detalle = False, "Accion desconocida: " + str(accion)

            log(self.nombre, "[GESTOR -> " + str(accion) + "] " + detalle)
            resp = {
                "id": str(uuid.uuid4()),
                "id_solicitud": mensaje["id"],
                "codigo": "GESTION_RES",
                "origen": self.nombre,
                "nodo": self.mi_nodo,
                "ok": ok,
                "detalle": detalle,
                "genes": self.resumen_genes(),
            }
            try:
                enviar(self.sock, resp)
            except OSError:
                pass
            return True

        return False

    def correr(self):
        while self.activo:
            linea = self.leer_linea()
            if linea is None:
                break
            linea = linea.strip()
            if not linea:
                continue

            try:
                mensaje = json.loads(linea)
            except ValueError:
                continue

            if self.atender_control(mensaje):
                continue

            codigo = mensaje.get("codigo", "")
            servicio, gen = self.buscar_gen_por_codigo(codigo)

            if gen is not None:
                self.ejecutar_y_responder(mensaje, servicio, gen, por_recuperacion=False)
            elif codigo in CODIGO_A_SERVICIO:
                srv_faltante = CODIGO_A_SERVICIO[codigo]
                hilo = threading.Thread(
                    target=self.vigilar_autorrecuperacion,
                    args=(mensaje, srv_faltante),
                    daemon=True,
                )
                hilo.start()

        log(self.nombre, "Desconectada del nodo.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python celula_servidor.py <host:puerto> [servicio] [nombre]")
        sys.exit(1)

    host, puerto = sys.argv[1].split(":")
    servicio_ini = sys.argv[2] if len(sys.argv) > 2 else None
    nombre_cel = sys.argv[3] if len(sys.argv) > 3 else (servicio_ini or "celula") + "-" + uuid.uuid4().hex[:4]

    celula = CelulaServidor(host, int(puerto), nombre_cel, servicio_ini)
    try:
        celula.correr()
    except KeyboardInterrupt:
        celula.activo = False
        try:
            celula.sock.close()
        except OSError:
            pass
        print("\n[" + celula.nombre + "] Celula detenida limpiamente.")