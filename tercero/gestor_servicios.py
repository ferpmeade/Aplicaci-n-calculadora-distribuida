import socket
import json
import sys
import time
import uuid


def enviar(sock, mensaje):
    texto = json.dumps(mensaje) + "\n"
    sock.sendall(texto.encode("utf-8"))


class GestorServicios:
    def __init__(self, host, puerto):
        self.nombre = "GESTOR-" + uuid.uuid4().hex[:4]
        self.buffer = ""
        self.sock = socket.create_connection((host, puerto))
        enviar(self.sock, {"tipo": "HELLO", "entidad": "GESTOR", "nombre": self.nombre})

        bienvenida = json.loads(self.leer_linea(timeout=3.0))
        if bienvenida.get("tipo") != "BIENVENIDA":
            print("El nodo rechazo la conexion:", bienvenida)
            sys.exit(1)

        self.mi_nodo = bienvenida["nodo"]
        print("[" + self.nombre + "] Conectado al Campo de Datos via nodo " + self.mi_nodo)

    def leer_linea(self, timeout=1.0):
        self.sock.settimeout(timeout)
        while True:
            if "\n" in self.buffer:
                linea, self.buffer = self.buffer.split("\n", 1)
                return linea
            try:
                datos = self.sock.recv(4096)
                if not datos:
                    return None
                self.buffer += datos.decode("utf-8")
            except socket.timeout:
                return None
            except OSError:
                return None

    def vaciar_buffer(self):
        while self.leer_linea(timeout=0.05) is not None:
            pass

    def consultar_topologia(self):
        self.vaciar_buffer()
        id_req = str(uuid.uuid4())
        enviar(self.sock, {
            "id": id_req,
            "codigo": "TOPOLOGIA_REQ",
            "origen": self.nombre,
            "huella": [self.mi_nodo],
        })

        celulas = {}
        nodos_vistos = {self.mi_nodo}
        limite = time.time() + 1.2

        while time.time() < limite:
            linea = self.leer_linea(timeout=0.2)
            if not linea:
                continue
            try:
                msg = json.loads(linea)
            except ValueError:
                continue

            for n in msg.get("huella", []):
                nodos_vistos.add(n)

            if msg.get("codigo") == "TOPOLOGIA_RES" and msg.get("id_solicitud") == id_req:
                celulas[msg["nombre"]] = {
                    "nodo": msg.get("nodo", "?"),
                    "genes": msg.get("genes", {}),
                }
                nodos_vistos.add(msg.get("nodo", "?"))

        print("\n=== TOPOLOGIA ACTUAL DEL CAMPO DE DATOS ===")
        print("Nodos alcanzables: " + ", ".join(sorted(nodos_vistos)))
        if not celulas:
            print("Celulas servidoras conectadas: (ninguna)")
        else:
            for nombre, info in sorted(celulas.items()):
                genes = info["genes"]
                genes_txt = ", ".join([s + " v" + v for s, v in genes.items()]) if genes else "(sin genes activos)"
                print("  - " + nombre + " [Nodo: " + info["nodo"] + "] -> Genes: " + genes_txt)
        print("===========================================\n")
        return celulas

    def enviar_orden(self, accion, celula, servicio):
        self.vaciar_buffer()
        id_cmd = str(uuid.uuid4())
        enviar(self.sock, {
            "id": id_cmd,
            "codigo": "GESTION_CMD",
            "accion": accion,
            "destino": celula,
            "servicio": servicio,
            "origen": self.nombre,
            "huella": [self.mi_nodo],
        })

        limite = time.time() + 2.0
        while time.time() < limite:
            linea = self.leer_linea(timeout=0.2)
            if not linea:
                continue
            try:
                msg = json.loads(linea)
            except ValueError:
                continue
            if msg.get("codigo") == "GESTION_RES" and msg.get("id_solicitud") == id_cmd:
                estado = "OK" if msg.get("ok") else "ERROR"
                print("[" + estado + "] " + str(msg.get("detalle")))
                print("Genes actuales en " + celula + ": " + str(msg.get("genes")))
                return
        print("[TIMEOUT] No hubo respuesta de la celula " + celula)

    def menu(self):
        while True:
            print("Opciones del Gestor de Servicios:")
            print("  1. Consultar topologia")
            print("  2. Dar de ALTA un microservicio en una celula")
            print("  3. Dar de BAJA un microservicio de una celula")
            print("  4. MODIFICAR / recargar microservicio desde disco")
            print("  5. Salir (el sistema seguira operando sin el gestor)")
            opcion = input("Elige una opcion (1-5): ").strip()

            if opcion == "1":
                self.consultar_topologia()
            elif opcion == "2":
                self.consultar_topologia()
                cel = input("Nombre de la celula destino: ").strip()
                srv = input("Microservicio (suma, resta, multiplicacion, division): ").strip()
                if cel and srv:
                    self.enviar_orden("ALTA", cel, srv)
            elif opcion == "3":
                self.consultar_topologia()
                cel = input("Nombre de la celula destino: ").strip()
                srv = input("Microservicio a retirar: ").strip()
                if cel and srv:
                    self.enviar_orden("BAJA", cel, srv)
            elif opcion == "4":
                self.consultar_topologia()
                cel = input("Nombre de la celula destino: ").strip()
                srv = input("Microservicio a recargar desde disco: ").strip()
                if cel and srv:
                    self.enviar_orden("MODIFICAR", cel, srv)
            elif opcion == "5":
                print("Cerrando gestor...")
                break


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python gestor_servicios.py <host:puerto>")
        sys.exit(1)

    host, puerto = sys.argv[1].split(":")
    gestor = GestorServicios(host, int(puerto))
    gestor.menu()