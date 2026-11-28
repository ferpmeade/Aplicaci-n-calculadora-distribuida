import tkinter as tk
from tkinter import ttk
import socket
import json
import sys
import threading
import queue
import uuid
import time
import math
import subprocess
import os

# Paleta moderna estilo Dark Telemetry Dashboard
BG_MAIN = "#0b0f17"
BG_CARD = "#131926"
BG_ELEVATED = "#1c2436"
BORDER = "#263147"
TEXT_PRIMARY = "#f1f5f9"
TEXT_MUTED = "#94a3b8"

ACCENT_BLUE = "#3b82f6"
ACCENT_CYAN = "#06b6d4"
ACCENT_GREEN = "#10b981"
ACCENT_RED = "#ef4444"
ACCENT_AMBER = "#f59e0b"
ACCENT_PURPLE = "#a855f7"

CARPETA_BASE = os.path.dirname(os.path.abspath(__file__))

ESTILO_GEN = {
    "suma": {"color": "#10b981", "tag": "SUM"},
    "resta": {"color": "#f59e0b", "tag": "RES"},
    "multiplicacion": {"color": "#a855f7", "tag": "MUL"},
    "division": {"color": "#ef4444", "tag": "DIV"},
}

SERVICIOS_DISPONIBLES = ["suma", "resta", "multiplicacion", "division"]


def enviar(sock, mensaje):
    texto = json.dumps(mensaje) + "\n"
    sock.sendall(texto.encode("utf-8"))


class MonitorVisualADS:
    def __init__(self, host, puerto):
        self.host = host
        self.puerto_base = puerto
        self.nombre = "MONITOR-" + uuid.uuid4().hex[:4]
        self.cola = queue.Queue()
        self.buffer = ""
        self.activo = True

        self.nodos_puertos = {"N1": puerto}
        self.procesos = {}
        self.celulas = {}

        self.sock = socket.create_connection((host, puerto))
        enviar(self.sock, {"tipo": "HELLO", "entidad": "GESTOR", "nombre": self.nombre})
        bienvenida = json.loads(self.leer_linea_sync())
        if bienvenida.get("tipo") != "BIENVENIDA":
            print("El nodo rechazo la conexion:", bienvenida)
            sys.exit(1)

        self.mi_nodo = bienvenida["nodo"]
        self.nodos_puertos[self.mi_nodo] = puerto

        self.crear_ventana()

        hilo = threading.Thread(target=self.escuchar, daemon=True)
        hilo.start()

        self.registrar_evento("Conectado al Campo de Datos vía " + self.mi_nodo, "INFO")
        self.ventana.after(200, self.procesar_cola)
        self.ventana.after(400, self.sondear_topologia)

    def leer_linea_sync(self):
        while "\n" not in self.buffer:
            datos = self.sock.recv(4096)
            if not datos:
                return "{}"
            self.buffer += datos.decode("utf-8")
        linea, self.buffer = self.buffer.split("\n", 1)
        return linea

    def boton(self, parent, texto, bg, fg, cmd, padx=12, pady=6):
        btn = tk.Button(
            parent,
            text=texto,
            bg=bg,
            fg=fg,
            activebackground=BG_ELEVATED,
            activeforeground=TEXT_PRIMARY,
            font=("Segoe UI", 9, "bold"),
            bd=0,
            relief="flat",
            cursor="hand2",
            padx=padx,
            pady=pady,
            command=cmd,
        )
        return btn

    def pedir_seleccion(self, titulo, campos):
        resultado = {}
        dlg = tk.Toplevel(self.ventana)
        dlg.title(titulo)
        dlg.configure(bg=BG_CARD)
        dlg.resizable(False, False)
        dlg.transient(self.ventana)
        dlg.grab_set()

        style = ttk.Style(dlg)
        style.theme_use("clam")
        style.configure(
            "Dark.TCombobox",
            fieldbackground=BG_ELEVATED,
            background=BG_ELEVATED,
            foreground=TEXT_PRIMARY,
            arrowcolor=TEXT_PRIMARY,
            bordercolor=BORDER,
        )

        combos = {}
        for idx, (clave, etiqueta, opciones) in enumerate(campos):
            tk.Label(
                dlg, text=etiqueta, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Segoe UI", 10)
            ).grid(row=idx, column=0, sticky="w", padx=16, pady=(14 if idx == 0 else 6, 4))

            cb = ttk.Combobox(
                dlg, values=opciones, state="readonly", width=25, font=("Segoe UI", 10), style="Dark.TCombobox"
            )
            if opciones:
                cb.current(0)
            cb.grid(row=idx, column=1, padx=16, pady=(14 if idx == 0 else 6, 4))
            combos[clave] = cb

        frame_btn = tk.Frame(dlg, bg=BG_CARD)
        frame_btn.grid(row=len(campos), column=0, columnspan=2, pady=16)

        def confirmar():
            for clave, cb in combos.items():
                resultado[clave] = cb.get()
            dlg.destroy()

        self.boton(frame_btn, "Confirmar", ACCENT_GREEN, "#062016", confirmar, padx=18).pack(side="left", padx=6)
        self.boton(frame_btn, "Cancelar", BG_ELEVATED, TEXT_MUTED, dlg.destroy, padx=14).pack(side="left", padx=6)

        dlg.update_idletasks()
        x = self.ventana.winfo_x() + (self.ventana.winfo_width() - dlg.winfo_width()) // 2
        y = self.ventana.winfo_y() + (self.ventana.winfo_height() - dlg.winfo_height()) // 2
        dlg.geometry(f"+{x}+{y}")

        self.ventana.wait_window(dlg)
        return resultado if resultado else None

    def crear_ventana(self):
        self.ventana = tk.Tk()
        self.ventana.title("ADS Telemetry & Control · " + self.nombre)
        self.ventana.configure(bg=BG_MAIN)
        self.ventana.geometry("1240x740")
        self.ventana.protocol("WM_DELETE_WINDOW", self.cerrar_todo)

        # --- BARRA SUPERIOR ---
        header = tk.Frame(self.ventana, bg=BG_CARD, highlightbackground=BORDER, highlightthickness=1)
        header.pack(fill="x", padx=14, pady=(12, 8))

        izq = tk.Frame(header, bg=BG_CARD)
        izq.pack(side="left", padx=14, pady=10)

        tk.Label(izq, text="● CAMPO DE DATOS ADS", bg=BG_CARD, fg=ACCENT_CYAN,
                 font=("Segoe UI", 11, "bold")).pack(side="left")

        self.lbl_stats = tk.Label(izq, text="   Nodos: 1  ·  Células: 0", bg=BG_CARD, fg=TEXT_MUTED,
                                  font=("Segoe UI", 10))
        self.lbl_stats.pack(side="left", padx=10)

        der = tk.Frame(header, bg=BG_CARD)
        der.pack(side="right", padx=12, pady=8)

        self.boton(der, "⚡ Cargar Default (4x4)", ACCENT_AMBER, "#1f1300", self.cargar_default).pack(side="left", padx=4)
        self.boton(der, "🗑️ Borrar Todo", "#3f1d24", "#fca5a5", self.borrar_todo).pack(side="left", padx=4)

        tk.Frame(der, bg=BORDER, width=2, height=22).pack(side="left", padx=8)

        self.boton(der, "+ Nodo", ACCENT_BLUE, "#ffffff", self.crear_nodo).pack(side="left", padx=3)
        self.boton(der, "+ Célula", ACCENT_GREEN, "#052e16", self.crear_celula).pack(side="left", padx=3)
        self.boton(der, "- Matar Célula", ACCENT_RED, "#ffffff", self.matar_celula).pack(side="left", padx=3)
        self.boton(der, "+ Calculadora", ACCENT_CYAN, "#042f2e", self.crear_gui).pack(side="left", padx=3)

        # --- SUBBARRA DE GESTOR DE GENES ---
        subbar = tk.Frame(self.ventana, bg=BG_CARD, highlightbackground=BORDER, highlightthickness=1)
        subbar.pack(fill="x", padx=14, pady=(0, 8))

        tk.Label(subbar, text="GESTOR EN CALIENTE:", bg=BG_CARD, fg=TEXT_MUTED,
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=14, pady=7)

        self.boton(subbar, "+ Inyectar Gen", BG_ELEVATED, ACCENT_GREEN,
                   lambda: self.accion_gestor("ALTA"), padx=10, pady=4).pack(side="left", padx=4, pady=4)
        self.boton(subbar, "- Retirar Gen", BG_ELEVATED, ACCENT_RED,
                   lambda: self.accion_gestor("BAJA"), padx=10, pady=4).pack(side="left", padx=4, pady=4)
        self.boton(subbar, "↻ Recargar Versión", BG_ELEVATED, ACCENT_CYAN,
                   lambda: self.accion_gestor("MODIFICAR"), padx=10, pady=4).pack(side="left", padx=4, pady=4)

        # Leyenda compacta a la derecha de la subbarra
        leyenda = tk.Frame(subbar, bg=BG_CARD)
        leyenda.pack(side="right", padx=14)
        items = [
            ("Nodo", ACCENT_BLUE),
            ("Reserva", "#64748b"),
            ("Suma", ESTILO_GEN["suma"]["color"]),
            ("Resta", ESTILO_GEN["resta"]["color"]),
            ("Multi", ESTILO_GEN["multiplicacion"]["color"]),
            ("Div", ESTILO_GEN["division"]["color"]),
        ]
        for nom, col in items:
            tk.Label(leyenda, text="● " + nom, bg=BG_CARD, fg=col, font=("Segoe UI", 8, "bold")).pack(side="left", padx=6)

        # --- CUERPO PRINCIPAL: MAPA (IZQ) + TELEMETRÍA (DER) ---
        cuerpo = tk.Frame(self.ventana, bg=BG_MAIN)
        cuerpo.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        self.canvas = tk.Canvas(cuerpo, bg=BG_CARD, highlightthickness=1, highlightbackground=BORDER)
        self.canvas.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.canvas.bind("<Configure>", lambda e: self.dibujar())

        panel_log = tk.Frame(cuerpo, bg=BG_CARD, width=340, highlightthickness=1, highlightbackground=BORDER)
        panel_log.pack(side="right", fill="y")
        panel_log.pack_propagate(False)

        tk.Label(panel_log, text="TELEMETRÍA Y EVENTOS EN VIVO", bg=BG_CARD, fg=TEXT_PRIMARY,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=12, pady=(10, 6))

        self.txt_log = tk.Text(
            panel_log,
            bg="#090d14",
            fg=TEXT_PRIMARY,
            font=("Consolas", 8),
            bd=0,
            padx=8,
            pady=8,
            wrap="word",
            state="disabled",
        )
        self.txt_log.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self.txt_log.tag_config("INFO", foreground=TEXT_MUTED)
        self.txt_log.tag_config("OK", foreground=ACCENT_GREEN)
        self.txt_log.tag_config("WARN", foreground=ACCENT_AMBER)
        self.txt_log.tag_config("ERR", foreground=ACCENT_RED)
        self.txt_log.tag_config("ACK", foreground=ACCENT_CYAN)

    def registrar_evento(self, texto, tag="INFO"):
        hora = time.strftime("%H:%M:%S")
        self.txt_log.config(state="normal")
        self.txt_log.insert("end", f"[{hora}] {texto}\n", tag)
        self.txt_log.see("end")
        self.txt_log.config(state="disabled")

    def lanzar_nodo_interno(self, nombre_nodo, puerto_nuevo):
        if nombre_nodo in self.nodos_puertos:
            return
        vecinos = [self.host + ":" + str(p) for p in self.nodos_puertos.values()]
        cmd = [sys.executable, os.path.join(CARPETA_BASE, "node_ads.py"), nombre_nodo, str(puerto_nuevo)] + vecinos
        proc = subprocess.Popen(cmd, cwd=CARPETA_BASE)
        self.procesos[nombre_nodo] = proc
        self.nodos_puertos[nombre_nodo] = puerto_nuevo
        self.registrar_evento(f"Nodo {nombre_nodo} iniciado (:{puerto_nuevo})", "OK")

    def lanzar_celula_interna(self, nodo, srv=""):
        puerto = self.nodos_puertos[nodo]
        prefijo = ESTILO_GEN[srv]["tag"] if srv in ESTILO_GEN else "CEL"
        nombre_cel = f"{prefijo}-{nodo}-{uuid.uuid4().hex[:2]}"

        if srv:
            cmd = [
                sys.executable,
                os.path.join(CARPETA_BASE, "celula_servidor.py"),
                f"{self.host}:{puerto}",
                srv,
                nombre_cel,
            ]
        else:
            cmd = [
                sys.executable,
                "-c",
                f"import sys; sys.path.insert(0, r'{CARPETA_BASE}'); "
                f"from celula_servidor import CelulaServidor; "
                f"c = CelulaServidor('{self.host}', {puerto}, '{nombre_cel}', None); "
                f"c.correr()",
            ]

        proc = subprocess.Popen(cmd, cwd=CARPETA_BASE)
        self.procesos[nombre_cel] = proc

    def cargar_default(self):
        self.registrar_evento("Desplegando topología Default (4 nodos × 4 operaciones)...", "WARN")
        for idx in range(2, 5):
            self.lanzar_nodo_interno(f"N{idx}", self.puerto_base + idx - 1)

        def poblar_celulas():
            for nodo in ["N1", "N2", "N3", "N4"]:
                for srv in SERVICIOS_DISPONIBLES:
                    self.lanzar_celula_interna(nodo, srv)
            self.registrar_evento("16 células servidoras desplegadas en N1..N4.", "OK")

        # Espera 600ms para que los nodos enlacen sus sockets antes de conectar celulas
        self.ventana.after(600, poblar_celulas)

    def borrar_todo(self):
        cantidad = len(self.procesos)
        for nombre, proc in list(self.procesos.items()):
            try:
                proc.terminate()
            except Exception:
                pass
        self.procesos.clear()
        self.celulas.clear()
        self.nodos_puertos = {self.mi_nodo: self.puerto_base}
        self.dibujar()
        self.registrar_evento(f"Entorno reiniciado ({cantidad} procesos detenidos). Solo {self.mi_nodo} activo.", "ERR")

    def crear_nodo(self):
        siguiente_num = len(self.nodos_puertos) + 1
        nombre_nodo = f"N{siguiente_num}"
        while nombre_nodo in self.nodos_puertos:
            siguiente_num += 1
            nombre_nodo = f"N{siguiente_num}"

        puerto_nuevo = self.puerto_base + siguiente_num - 1
        self.lanzar_nodo_interno(nombre_nodo, puerto_nuevo)
        self.dibujar()

    def crear_celula(self):
        nodos_disp = sorted(self.nodos_puertos.keys())
        opciones_srv = ["vacía (0 genes - reserva)"] + SERVICIOS_DISPONIBLES

        sel = self.pedir_seleccion("Nueva Célula", [
            ("nodo", "Nodo destino:", nodos_disp),
            ("srv", "Microservicio inicial:", opciones_srv),
        ])
        if not sel:
            return

        nodo = sel["nodo"]
        srv = "" if sel["srv"].startswith("vacía") else sel["srv"]
        self.lanzar_celula_interna(nodo, srv)
        self.registrar_evento(f"Célula lanzada en {nodo} ({srv or 'reserva vacía'})", "OK")

    def matar_celula(self):
        if not self.celulas:
            self.registrar_evento("No hay células activas para detener.", "WARN")
            return

        lista = sorted(self.celulas.keys())
        sel = self.pedir_seleccion("Simular Falla (Matar Célula)", [
            ("celula", "Selecciona célula:", lista),
        ])
        if not sel:
            return

        objetivo = sel["celula"]
        if objetivo in self.procesos:
            self.procesos[objetivo].terminate()
            del self.procesos[objetivo]
            self.registrar_evento(f"Falla simulada: {objetivo} terminada.", "ERR")
        else:
            self.registrar_evento(f"{objetivo} se inició fuera del panel; ciérrala en su terminal.", "WARN")

    def crear_gui(self):
        nodos_disp = sorted(self.nodos_puertos.keys())
        sel = self.pedir_seleccion("Nueva Calculadora GUI", [
            ("nodo", "Nodo destino:", nodos_disp),
            ("min_ack", "Mínimo de ACKs:", ["1", "2", "3"]),
        ])
        if not sel:
            return

        nodo = sel["nodo"]
        min_ack = sel["min_ack"]
        puerto = self.nodos_puertos[nodo]
        nombre_gui = f"GUI-{nodo}-{uuid.uuid4().hex[:2]}"

        cmd = [sys.executable, os.path.join(CARPETA_BASE, "celula_gui.py"), f"{self.host}:{puerto}", nombre_gui, min_ack]
        proc = subprocess.Popen(cmd, cwd=CARPETA_BASE)
        self.procesos[nombre_gui] = proc
        self.registrar_evento(f"Calculadora {nombre_gui} abierta en {nodo} (MinACK={min_ack})", "ACK")

    def escuchar(self):
        self.sock.settimeout(0.5)
        while self.activo:
            try:
                datos = self.sock.recv(4096)
                if not datos:
                    break
                self.buffer += datos.decode("utf-8")
                while "\n" in self.buffer:
                    linea, self.buffer = self.buffer.split("\n", 1)
                    linea = linea.strip()
                    if linea:
                        try:
                            self.cola.put(json.loads(linea))
                        except ValueError:
                            pass
            except socket.timeout:
                continue
            except OSError:
                break

    def sondear_topologia(self):
        if not self.activo:
            return
        ahora = time.time()
        caidas = [c for c, info in self.celulas.items() if ahora - info["visto"] > 3.5]
        for c in caidas:
            nodo_ant = self.celulas[c]["nodo"]
            del self.celulas[c]
            self.registrar_evento(f"Desconectada: {c} ({nodo_ant})", "ERR")

        try:
            enviar(self.sock, {
                "id": str(uuid.uuid4()),
                "codigo": "TOPOLOGIA_REQ",
                "origen": self.nombre,
                "huella": [self.mi_nodo],
            })
        except OSError:
            pass

        self.dibujar()
        self.ventana.after(1200, self.sondear_topologia)

    def procesar_cola(self):
        hubo_cambios = False
        while not self.cola.empty():
            msg = self.cola.get()
            codigo = msg.get("codigo", "")

            for n in msg.get("huella", []):
                if n not in self.nodos_puertos:
                    self.nodos_puertos[n] = self.puerto_base
                    hubo_cambios = True

            if codigo == "TOPOLOGIA_RES":
                nombre = msg.get("nombre")
                nodo = msg.get("nodo", "?")
                genes = msg.get("genes", {})
                if nodo not in self.nodos_puertos:
                    self.nodos_puertos[nodo] = self.puerto_base

                if nombre not in self.celulas:
                    genes_txt = ", ".join(genes.keys()) if genes else "vacía"
                    self.registrar_evento(f"Conectada: {nombre} en {nodo} [{genes_txt}]", "OK")
                    hubo_cambios = True
                elif self.celulas[nombre]["genes"] != genes:
                    genes_txt = ", ".join(genes.keys()) if genes else "vacía"
                    self.registrar_evento(f"Genes en {nombre} → [{genes_txt}]", "WARN")
                    hubo_cambios = True

                self.celulas[nombre] = {"nodo": nodo, "genes": genes, "visto": time.time()}

            elif codigo == "GEN_ESTADO":
                self.registrar_evento(
                    f"Gen {msg.get('servicio')} [{msg.get('estado')}] en {msg.get('origen')}", "WARN"
                )
                hubo_cambios = True

            elif codigo == "ACK_MSG":
                self.registrar_evento(f"ACK {msg.get('folio')} ← {msg.get('origen')}", "ACK")

            elif codigo.endswith("_RES") and codigo not in ("TOPOLOGIA_RES", "GESTION_RES"):
                self.registrar_evento(f"{codigo} ({msg.get('folio')}) ← {msg.get('origen')}", "OK")

            elif codigo == "GESTION_RES":
                self.registrar_evento(f"Gestor: {msg.get('detalle')}", "WARN")
                hubo_cambios = True

        if hubo_cambios:
            self.dibujar()

        self.ventana.after(150, self.procesar_cola)

    def accion_gestor(self, accion):
        if not self.celulas:
            self.registrar_evento("No hay células servidoras activas.", "WARN")
            return

        lista = sorted(self.celulas.keys())
        sel = self.pedir_seleccion(f"{accion} de microservicio", [
            ("celula", "Célula destino:", lista),
            ("servicio", "Microservicio:", SERVICIOS_DISPONIBLES),
        ])
        if not sel:
            return

        try:
            enviar(self.sock, {
                "id": str(uuid.uuid4()),
                "codigo": "GESTION_CMD",
                "accion": accion,
                "destino": sel["celula"],
                "servicio": sel["servicio"],
                "origen": self.nombre,
                "huella": [self.mi_nodo],
            })
        except OSError:
            self.registrar_evento("Error enviando orden.", "ERR")

    def dibujar(self):
        self.canvas.delete("all")
        w = max(self.canvas.winfo_width(), 720)
        h = max(self.canvas.winfo_height(), 500)

        lista_nodos = sorted(self.nodos_puertos.keys())
        n_count = len(lista_nodos)
        self.lbl_stats.config(text=f"   Nodos: {n_count}  ·  Células activas: {len(self.celulas)}")

        if n_count == 0:
            return

        cx, cy = w / 2, h / 2
        radio_malla = min(w, h) * 0.25 if n_count > 1 else 0

        pos_nodos = {}
        for i, nodo in enumerate(lista_nodos):
            angulo = (2 * math.pi * i / n_count) - math.pi / 2
            nx = cx + radio_malla * math.cos(angulo)
            ny = cy + radio_malla * math.sin(angulo)
            pos_nodos[nodo] = (nx, ny)

        # Enlaces de malla entre nodos
        for i in range(n_count):
            for j in range(i + 1, n_count):
                x1, y1 = pos_nodos[lista_nodos[i]]
                x2, y2 = pos_nodos[lista_nodos[j]]
                self.canvas.create_line(x1, y1, x2, y2, fill="#1e293b", width=2, dash=(6, 4))

        por_nodo = {n: [] for n in lista_nodos}
        for nom, info in sorted(self.celulas.items()):
            if info["nodo"] in por_nodo:
                por_nodo[info["nodo"]].append((nom, info["genes"]))

        # Dibujar celulas en abanico amplio para evitar traslapes
        for idx_n, nodo in enumerate(lista_nodos):
            nx, ny = pos_nodos[nodo]
            cels = por_nodo[nodo]
            total_c = len(cels)
            angulo_base = (2 * math.pi * idx_n / n_count) - math.pi / 2

            for k, (nom_cel, genes) in enumerate(cels):
                if n_count == 1:
                    ang_c = (2 * math.pi * k / max(total_c, 1)) - math.pi / 2
                else:
                    dispersion = 0.56
                    offset = (k - (total_c - 1) / 2.0) * dispersion
                    ang_c = angulo_base + offset

                dist = 132 if n_count > 1 else 165
                sx = nx + dist * math.cos(ang_c)
                sy = ny + dist * math.sin(ang_c)

                if not genes:
                    color = "#64748b"
                    tags_txt = "VACÍA"
                else:
                    primer_gen = list(genes.keys())[0]
                    color = ESTILO_GEN.get(primer_gen, {"color": ACCENT_GREEN})["color"]
                    tags_txt = "+".join([ESTILO_GEN.get(g, {"tag": g[:3].upper()})["tag"] for g in genes.keys()])

                self.canvas.create_line(nx, ny, sx, sy, fill=color, width=2)

                # Pildora moderna de celula (evita texto encimado)
                pw, ph = 38, 17
                self.canvas.create_rectangle(
                    sx - pw, sy - ph, sx + pw, sy + ph,
                    fill=BG_ELEVATED, outline=color, width=2
                )
                self.canvas.create_text(sx, sy - 5, text=nom_cel[:10], fill=TEXT_PRIMARY, font=("Segoe UI", 7, "bold"))
                self.canvas.create_text(sx, sy + 7, text=tags_txt, fill=color, font=("Segoe UI", 7, "bold"))

        # Dibujar nodos principales encima
        for nodo, (nx, ny) in pos_nodos.items():
            # Halo exterior sutil
            self.canvas.create_oval(nx - 34, ny - 34, nx + 34, ny + 34, fill="", outline="#1d4ed8", width=1)
            self.canvas.create_oval(nx - 28, ny - 28, nx + 28, ny + 28, fill=ACCENT_BLUE, outline="#93c5fd", width=2)
            self.canvas.create_text(nx, ny - 4, text=nodo, fill="#ffffff", font=("Segoe UI", 10, "bold"))
            self.canvas.create_text(nx, ny + 10, text=f":{self.nodos_puertos[nodo]}", fill="#dbeafe", font=("Segoe UI", 7))

    def cerrar_todo(self):
        self.activo = False
        for p in self.procesos.values():
            try:
                p.terminate()
            except Exception:
                pass
        self.ventana.destroy()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python monitor_visual.py <host:puerto>")
        sys.exit(1)

    host, puerto = sys.argv[1].split(":")
    app = MonitorVisualADS(host, int(puerto))
    app.ventana.mainloop()