import socket
import threading
import json
import sys
import time

TIEMPO_VISTOS = 120


def enviar(sock, mensaje):
    texto = json.dumps(mensaje) + "\n"
    sock.sendall(texto.encode("utf-8"))


class Nodo:
    def __init__(self, nombre, puerto):
        self.nombre = nombre
        self.puerto = puerto
        self.conexiones = {}
        self.vistos = {}
        self.candado = threading.RLock()
        self.archivo_log = "bitacora_" + nombre + ".txt"
        self.activo = True

    def log(self, texto):
        hora = time.strftime("%H:%M:%S")
        linea = "[" + hora + "] [" + self.nombre + "] " + texto
        with self.candado:
            print(linea, flush=True)
            with open(self.archivo_log, "a", encoding="utf-8") as archivo:
                archivo.write(linea + "\n")

    def iniciar(self):
        self.servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.servidor.bind(("0.0.0.0", self.puerto))
        self.servidor.settimeout(1.0)
        self.servidor.listen()
        self.log("Nodo iniciado, escuchando en el puerto " + str(self.puerto))
        hilo = threading.Thread(target=self.aceptar_conexiones, daemon=True)
        hilo.start()

    def aceptar_conexiones(self):
        while self.activo:
            try:
                sock, _ = self.servidor.accept()
                sock.settimeout(None)
                hilo = threading.Thread(target=self.recibir_conexion, args=(sock,), daemon=True)
                hilo.start()
            except socket.timeout:
                continue
            except OSError:
                break

    def recibir_conexion(self, sock):
        lector = sock.makefile("r", encoding="utf-8")
        try:
            linea = lector.readline()
            if not linea:
                sock.close()
                return
            hola = json.loads(linea)
            nombre = hola["nombre"]
            tipo = hola["entidad"]
        except (ValueError, KeyError, OSError):
            sock.close()
            return

        with self.candado:
            if nombre in self.conexiones:
                try:
                    enviar(sock, {"tipo": "ERROR", "detalle": "nombre repetido"})
                except OSError:
                    pass
                sock.close()
                self.log("Conexion rechazada, el nombre " + nombre + " ya existe")
                return

        try:
            enviar(sock, {"tipo": "BIENVENIDA", "nodo": self.nombre})
        except OSError:
            sock.close()
            return

        self.registrar(nombre, tipo, sock, hola)
        self.leer_mensajes(nombre, lector)

    def conectar_vecino(self, host, puerto):
        try:
            sock = socket.create_connection((host, puerto), timeout=5)
            sock.settimeout(None)
        except OSError:
            self.log("No pude conectarme a " + host + ":" + str(puerto))
            return

        try:
            enviar(sock, {"tipo": "HELLO", "entidad": "NODO", "nombre": self.nombre})
            lector = sock.makefile("r", encoding="utf-8")
            respuesta = json.loads(lector.readline())
            nombre_vecino = respuesta["nodo"]
        except (ValueError, KeyError, OSError):
            self.log("El vecino " + host + ":" + str(puerto) + " no respondio bien")
            sock.close()
            return

        self.registrar(nombre_vecino, "NODO", sock, {"puerto": puerto})
        hilo = threading.Thread(target=self.leer_mensajes, args=(nombre_vecino, lector), daemon=True)
        hilo.start()

    def registrar(self, nombre, tipo, sock, meta=None):
        with self.candado:
            self.conexiones[nombre] = {"sock": sock, "tipo": tipo, "meta": meta or {}}
        self.log("Conectado: " + nombre + " (" + tipo + "). Conexiones activas: " + str(len(self.conexiones)))

    def quitar(self, nombre):
        with self.candado:
            if nombre in self.conexiones:
                try:
                    self.conexiones[nombre]["sock"].close()
                except OSError:
                    pass
                del self.conexiones[nombre]
                self.log("Desconectado: " + nombre)

    def leer_mensajes(self, nombre, lector):
        try:
            for linea in lector:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    mensaje = json.loads(linea)
                except ValueError:
                    continue
                self.procesar(mensaje, nombre)
        except (OSError, ConnectionResetError):
            pass
        self.quitar(nombre)

    def limpiar_vistos(self):
        ahora = time.time()
        viejos = [mid for mid, ts in self.vistos.items() if ahora - ts > TIEMPO_VISTOS]
        for mid in viejos:
            del self.vistos[mid]

    def procesar(self, mensaje, de):
        id_mensaje = mensaje.get("id")
        if id_mensaje is None:
            return

        with self.candado:
            if id_mensaje in self.vistos:
                self.log("DUPLICADO descartado id=" + id_mensaje[:8] + " (llego de " + de + ")")
                return
            self.vistos[id_mensaje] = time.time()
            self.limpiar_vistos()
            conexion = self.conexiones.get(de)

        if conexion is None:
            return

        if conexion["tipo"] in ("GUI", "GESTOR") and not mensaje.get("nodo_origen"):
            mensaje["nodo_origen"] = self.nombre

        # Anotar este nodo en la huella de ruta
        huella = mensaje.setdefault("huella", [])
        if self.nombre not in huella:
            huella.append(self.nombre)

        folio_txt = (" folio=" + mensaje["folio"]) if mensaje.get("folio") else ""
        self.log("RECIBIDO " + str(mensaje.get("codigo")) + " id=" + id_mensaje[:8] + folio_txt + " huella=" + "->".join(huella) + " de " + de)
        self.difundir(mensaje, de)

    def difundir(self, mensaje, excepto):
        enviados = []
        huella = mensaje.get("huella", [])
        with self.candado:
            for nombre, info in list(self.conexiones.items()):
                if nombre == excepto:
                    continue
                if info["tipo"] == "NODO" and nombre in huella:
                    continue
                try:
                    enviar(info["sock"], mensaje)
                    enviados.append(nombre)
                except OSError:
                    self.log("Error al enviar a " + nombre)
        if enviados:
            self.log("   REENVIADO id=" + mensaje["id"][:8] + " a: " + ", ".join(enviados))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Uso: python node_ads.py <nombre> <puerto> [vecino1 vecino2 ...]")
        sys.exit(1)

    nodo = Nodo(sys.argv[1], int(sys.argv[2]))
    nodo.iniciar()

    for vecino in sys.argv[3:]:
        host, puerto = vecino.split(":")
        nodo.conectar_vecino(host, int(puerto))

    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        nodo.activo = False
        print("\n[" + nodo.nombre + "] Nodo cerrado correctamente.")