import email
import imaplib
import json
import re
import threading
import tkinter as tk
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from tkinter import messagebox, scrolledtext, simpledialog, ttk
from urllib.request import Request, urlopen

from credenciales import cifrar, descifrar
from rutas import CONFIG_PATH, SYSTEM_CONFIG_PATH, STATE_PATH, escribir_json, leer_json

BASE_DIR = Path(__file__).resolve().parent
IMAP_SERVER = "imap.dondominio.com"
IMAP_PORT = 993
INTERVAL_SECONDS = 300


def texto_cabecera(value):
  try:
    return str(make_header(decode_header(value or "")))
  except Exception:
    return str(value or "")


def extraer_texto(msg):
  partes = []
  candidatos = msg.walk() if msg.is_multipart() else [msg]
  for parte in candidatos:
    if parte.get_content_maintype() == "multipart":
      continue
    if parte.get_content_disposition() == "attachment":
      continue
    if parte.get_content_type() != "text/plain":
      continue
    datos = parte.get_payload(decode=True) or b""
    charset = parte.get_content_charset() or "utf-8"
    try:
      partes.append(datos.decode(charset, errors="replace"))
    except LookupError:
      partes.append(datos.decode("utf-8", errors="replace"))
  texto = "\n".join(partes).replace("\r\n", "\n").strip()
  cortes = [r"^El .+ escribió:$", r"^On .+ wrote:$", r"^-{2,}\s*Mensaje original\s*-{2,}$",
            r"^From:\s", r"^De:\s"]
  lineas = []
  for linea in texto.splitlines():
    if any(re.search(patron, linea, re.I) for patron in cortes):
      break
    if not linea.lstrip().startswith(">"):
      lineas.append(linea)
  return "\n".join(lineas).strip()[:12000]


def es_automatico(msg, asunto):
  auto = str(msg.get("Auto-Submitted", "")).lower()
  precedence = str(msg.get("Precedence", "")).lower()
  palabras = ("fuera de la oficina", "out of office", "respuesta automática",
              "automatic reply", "autoreply", "vacation reply")
  return ((auto and auto != "no") or precedence in {"bulk", "junk", "list"}
          or any(x in asunto.lower() for x in palabras))


def es_rebote(msg, asunto, remitente):
  tipo = msg.get_content_type().lower()
  remitente = remitente.lower()
  return (tipo == "multipart/report" or "mailer-daemon" in remitente
          or "postmaster" in remitente or "delivery status" in asunto.lower()
          or "undelivered" in asunto.lower() or "no entregado" in asunto.lower())


def referencia_original(msg):
  valor = str(msg.get("In-Reply-To", "")).strip()
  if valor:
    return valor.split()[0]
  referencias = str(msg.get("References", "")).split()
  return referencias[-1] if referencias else ""


def fecha_mensaje(msg):
  try:
    return parsedate_to_datetime(str(msg.get("Date", ""))).astimezone().isoformat()
  except Exception:
    return datetime.now().astimezone().isoformat()


def datos_rebote(msg):
  bruto = msg.as_string()
  ids = re.findall(r"Original-Message-ID:\s*(<[^>]+>)", bruto, re.I)
  correos = re.findall(r"Final-Recipient:\s*[^;]+;\s*([^\s;]+)", bruto, re.I)
  estados = re.findall(r"Status:\s*([245]\.\d+\.\d+)", bruto, re.I)
  permanente = any(x.startswith("5.") for x in estados)
  return (ids[0] if ids else "", correos[0] if correos else "",
          "Error permanente" if permanente else "Error temporal")


class Monitor:
  def __init__(self, root):
    self.root = root
    self.stop_event = threading.Event()
    self.running = False
    self.perfiles, self.endpoint, self.secret = self.cargar()
    root.title("Seguimiento de respuestas - Patrimonio Plus")
    root.geometry("760x520")
    root.configure(bg="#F3F6F4")
    tk.Label(root, text="Seguimiento de respuestas", bg="#1F5134", fg="white",
             font=("Segoe UI", 19, "bold"), padx=24, pady=18).pack(fill="x")
    selector = tk.Frame(root, bg="#F3F6F4")
    selector.pack(fill="x", padx=24, pady=(18, 5))
    tk.Label(selector, text="Cuenta que se revisará:", bg="#F3F6F4",
             font=("Segoe UI", 10)).pack(side="left")
    self.combo_cuenta = ttk.Combobox(selector, state="readonly", width=42,
                                     values=[p.get("nombre", p.get("correo", ""))
                                             for p in self.perfiles])
    self.combo_cuenta.pack(side="left", padx=10, fill="x", expand=True)
    if self.perfiles:
      self.combo_cuenta.current(0)
    self.btn_iniciar = ttk.Button(selector, text="Iniciar seguimiento",
                                  command=self.iniciar)
    self.btn_iniciar.pack(side="left")
    self.status = tk.Label(root, text="Selecciona una cuenta y pulsa Iniciar seguimiento",
                           bg="#F3F6F4", fg="#365746",
                           font=("Segoe UI", 10, "bold"))
    self.status.pack(anchor="w", padx=24, pady=(8, 6))
    self.log_box = scrolledtext.ScrolledText(root, font=("Consolas", 9), state="disabled")
    self.log_box.pack(fill="both", expand=True, padx=24, pady=(0, 18))
    tk.Label(root, text="Deja esta ventana abierta. Se revisará el buzón cada 5 minutos.",
             bg="#F3F6F4", fg="#65756D").pack(pady=(0, 16))
    root.protocol("WM_DELETE_WINDOW", self.cerrar)

  def iniciar(self):
    if self.running:
      return
    indice = self.combo_cuenta.current()
    if indice < 0 or indice >= len(self.perfiles):
      messagebox.showerror("Selecciona una cuenta", "Elige la cuenta que deseas revisar.")
      return
    self.perfil_activo = self.perfiles[indice]
    try:
      password = descifrar(self.perfil_activo.get("password_cifrada", ""))
    except Exception:
      password = ""
    if not password:
      password = simpledialog.askstring(
          "Primera ejecución en este ordenador",
          "Windows necesita volver a proteger la contraseña de la cuenta\n"
          f"{self.perfil_activo.get('correo', '')}.\n\n"
          "Introduce la contraseña del buzón. Solo se pedirá una vez en este usuario de Windows:",
          show="*", parent=self.root)
      if not password:
        return
      try:
        token = cifrar(password)
        self.perfil_activo["password_cifrada"] = token
        datos_config = leer_json(CONFIG_PATH, {"remitentes": []})
        remitentes = datos_config.get("remitentes", [])
        if indice < len(remitentes):
          remitentes[indice]["password_cifrada"] = token
        escribir_json(CONFIG_PATH, datos_config)
      except Exception as error:
        messagebox.showerror("No se pudo guardar la contraseña", str(error))
        return
    self.running = True
    self.combo_cuenta.config(state="disabled")
    self.btn_iniciar.config(state="disabled")
    threading.Thread(target=self.bucle, daemon=True).start()

  def log(self, message):
    def write():
      self.log_box.config(state="normal")
      self.log_box.insert(tk.END, f"{datetime.now():%d/%m/%Y %H:%M:%S}  {message}\n")
      self.log_box.see(tk.END)
      self.log_box.config(state="disabled")
    self.root.after(0, write)

  def set_status(self, message):
    self.root.after(0, lambda: self.status.config(text=message))

  def cargar(self):
    perfiles = leer_json(CONFIG_PATH, {"remitentes": []}).get("remitentes", [])
    sistema = leer_json(SYSTEM_CONFIG_PATH, {})
    endpoint = str(sistema.get("tracking_url", "")).strip().rstrip("/")
    if not perfiles or not endpoint:
      raise RuntimeError("Falta configurar el remitente o el servicio de seguimiento.")
    secret = str(sistema.get("monitor_secret", "")).strip()
    if not secret:
      raise RuntimeError("Falta la clave privada del monitor.")
    return perfiles, endpoint, secret

  @staticmethod
  def estado():
    return leer_json(STATE_PATH, {"uids": {}})

  @staticmethod
  def guardar_estado(state):
    escribir_json(STATE_PATH, state)

  @staticmethod
  def registrar(endpoint, payload):
    from odoo_service import request
    return request(payload)

  def revisar_perfil(self, perfil, endpoint, secret, state):
    cuenta = perfil["correo"].strip().lower()
    password = descifrar(perfil.get("password_cifrada", ""))
    if not password:
      raise RuntimeError(f"{cuenta}: no hay contraseña guardada")
    vistos = set(state.setdefault("uids", {}).setdefault(cuenta, []))
    procesados = []
    with imaplib.IMAP4_SSL(IMAP_SERVER, IMAP_PORT) as mailbox:
      mailbox.login(cuenta, password)
      status, _ = mailbox.select("INBOX", readonly=True)
      if status != "OK":
        raise RuntimeError(f"{cuenta}: no se pudo abrir INBOX")
      status, data = mailbox.uid("search", None, "ALL")
      if status != "OK":
        raise RuntimeError(f"{cuenta}: no se pudo consultar el buzón")
      uids = data[0].split()[-500:]
      for uid_bytes in uids:
        uid = uid_bytes.decode("ascii", errors="ignore")
        if uid in vistos:
          continue
        status, parts = mailbox.uid("fetch", uid_bytes, "(RFC822)")
        if status != "OK" or not parts or not isinstance(parts[0], tuple):
          continue
        try:
          msg = email.message_from_bytes(parts[0][1])
          asunto = texto_cabecera(msg.get("Subject"))
          nombre, remitente = parseaddr(texto_cabecera(msg.get("From")))
          if es_rebote(msg, asunto, remitente):
            original_id, correo_fallido, estado_error = datos_rebote(msg)
            result = self.registrar(endpoint, {"event": "bounce", "id": "inbox-bounce", "secret": secret,
                "message_id": original_id, "correo": correo_fallido,
                "estado_error": estado_error, "detalle_error": extraer_texto(msg),
                "fecha_mensaje": fecha_mensaje(msg)})
            if result.get("ambiguous"):raise RuntimeError("Rebote coincide con varias campañas; revisar correlación")
            if result.get("matched"):
              self.log(f"Rebote registrado: {correo_fallido or original_id} ({estado_error})")
          elif not es_automatico(msg, asunto):
            cuerpo = extraer_texto(msg)
            result = self.registrar(endpoint, {"event": "reply", "id": "inbox-reply", "secret": secret,
                "message_id": referencia_original(msg), "correo": remitente,
                "cuerpo_respuesta": cuerpo, "asunto_respuesta": asunto,
                "fecha_mensaje": fecha_mensaje(msg)})
            if result.get("ambiguous"):raise RuntimeError("Respuesta coincide con varias campañas; revisar correlación")
            if result.get("matched"):
              self.log(f"Respuesta registrada: {nombre or remitente} · {asunto}")
        except Exception as error:
          state.setdefault('revisar',{}).setdefault(cuenta,{})[uid]=str(error)[:600]
          self.log('Revisar mensaje '+uid+': '+str(error)+'. Continúo con los demás.')
          self.guardar_estado(state)
          continue
        state.setdefault('revisar',{}).setdefault(cuenta,{}).pop(uid,None)
        procesados.append(uid)
    if procesados:
      unidos = sorted(vistos | set(procesados), key=int)
      state["uids"][cuenta] = unidos[-2000:]
      self.guardar_estado(state)

  def ciclo(self):
    state = self.estado()
    self.revisar_perfil(self.perfil_activo, self.endpoint, self.secret, state)
    self.registrar(self.endpoint, {"event": "sweep", "id": "daily-sweep",
                                   "secret": self.secret})

  def bucle(self):
    self.log("Monitor iniciado.")
    while not self.stop_event.is_set():
      try:
        self.set_status("Conectado · revisando cada 5 minutos")
        self.ciclo()
        self.log("Revisión completada.")
      except Exception as error:
        self.set_status("Atención: se produjo un error")
        self.log("ERROR: " + str(error))
      self.stop_event.wait(INTERVAL_SECONDS)

  def cerrar(self):
    self.stop_event.set()
    self.root.destroy()


if __name__ == "__main__":
  root = tk.Tk()
  try:
    Monitor(root)
    root.mainloop()
  except Exception as error:
    try:
      root.withdraw()
      messagebox.showerror("No se pudo abrir el seguimiento", str(error), parent=root)
    finally:
      root.destroy()
