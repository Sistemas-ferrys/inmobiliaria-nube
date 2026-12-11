import csv
import io
import hashlib
import json
import mimetypes
import os
import random
import re
import smtplib
import threading
import time
import tkinter as tk
import unicodedata
from datetime import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import make_msgid
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from contenido import texto_mensaje, html_mensaje, texto_whatsapp
from firma import append_footer
from click_tracking import enlace_seguimiento, texto_seguimiento, pixel_seguimiento
from credenciales import cifrar, descifrar
from rutas import CONFIG_PATH, SYSTEM_CONFIG_PATH, escribir_json, leer_json
from core import Estado, normalizar_telefono
from odoo_sync import sync_via_service
from odoo_outbox import enqueue, flush
from odoo_service import service
from send_guard import claim

BASE_DIR = Path(__file__).resolve().parent
USER_DIR = BASE_DIR.parent
CSV_PATH = USER_DIR / "envios.csv"
WA_LOCAL = Path(os.environ.get('LOCALAPPDATA') or USER_DIR / 'DATOS_USUARIO') / 'PatrimonioPlus' / 'CampanasWhatsApp'


class AplicacionEnvioCorreo:
  def __init__(self, ventana):
    self.ventana = ventana
    self.companias = []
    self.odoo_ready = False
    self.perfiles = []
    self.archivo_path = CSV_PATH if CSV_PATH.exists() else None
    self.filas_destinatarios = []
    self.adjunto_path = []
    self.tipo_material = tk.StringVar(value="enlace")
    self.wa_db = Estado(WA_LOCAL / 'historial.sqlite')
    self.wa_sync_lock = threading.Lock()
    self.wa_service_ready = False
    self.last_wa_sync_error = ''
    self.en_curso = False

    ventana.title("Campañas de correo y WhatsApp - Patrimonio Plus")
    ventana.geometry("920x900")
    ventana.minsize(840, 760)
    ventana.configure(bg="#F3F6F4")
    self.configurar_estilos()

    cabecera = tk.Frame(ventana, bg="#1F5134", height=92)
    cabecera.pack(fill="x")
    tk.Label(cabecera, text="Campañas de correo y WhatsApp", bg="#1F5134", fg="white",
             font=("Segoe UI", 21, "bold")).pack(anchor="w", padx=30, pady=(16, 0))
    tk.Label(cabecera, text="Un CSV; cada contacto se envía por su canal",
             bg="#1F5134", fg="#DDEADF", font=("Segoe UI", 10)).pack(
                 anchor="w", padx=31, pady=(0, 14))

    canvas = tk.Canvas(ventana, bg='#F3F6F4', highlightthickness=0)
    barra = ttk.Scrollbar(ventana, orient='vertical', command=canvas.yview)
    barra.pack(side='right', fill='y')
    canvas.pack(fill='both', expand=True)
    canvas.configure(yscrollcommand=barra.set)
    contenedor = tk.Frame(canvas, bg="#F3F6F4")
    window = canvas.create_window((16, 12), window=contenedor, anchor='nw')
    contenedor.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>', lambda e: canvas.itemconfigure(window, width=e.width - 32))
    canvas.bind_all('<MouseWheel>', lambda e: canvas.yview_scroll(-int(e.delta / 120), 'units'))
    contenedor.columnconfigure(0, weight=1)
    contenedor.columnconfigure(1, weight=1)

    remitente = self.tarjeta(contenedor, "1  Cuenta emisora (correo)", 0, 0, 2)
    self.tarjeta_remitente = remitente
    fila_rem = tk.Frame(remitente, bg="white")
    fila_rem.pack(fill="x", padx=18, pady=(2, 8))
    self.combo_remitente = ttk.Combobox(fila_rem, state="readonly", font=("Segoe UI", 10))
    self.combo_remitente.pack(side="left", fill="x", expand=True)
    ttk.Button(fila_rem, text="Actualizar", command=self.cargar_perfiles).pack(
        side="left", padx=(8, 0))
    ttk.Button(fila_rem, text="Cambiar contraseña", command=self.cambiar_password).pack(side="left", padx=8)
    tk.Label(remitente,
             text="La cuenta seleccionada envía los correos. La contraseña se guarda tras validar el acceso.",
             bg="white", fg="#68756E", font=("Segoe UI", 8)).pack(
                 anchor="w", padx=18, pady=(0, 12))

    campana = self.tarjeta(contenedor, "2  Destinatarios y contenido", 1, 0, 2)
    grid = tk.Frame(campana, bg="white")
    grid.pack(fill="x", padx=18, pady=(0, 14))
    grid.columnconfigure(1, weight=1)

    tk.Label(grid, text="CSV de destinatarios\n(no se adjunta)", bg="white",
             font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", padx=(0, 12), pady=5)
    archivo_fila = tk.Frame(grid, bg="white")
    archivo_fila.grid(row=0, column=1, sticky="ew", pady=5)
    archivo_fila.columnconfigure(0, weight=1)
    self.label_archivo = tk.Label(
        archivo_fila, text="Ningún archivo seleccionado", anchor="w",
        bg="#F6F8F6", fg="#44534B", relief="solid", borderwidth=1,
        font=("Segoe UI", 9), padx=8, pady=6)
    self.label_archivo.grid(row=0, column=0, sticky="ew")
    ttk.Button(archivo_fila, text="Elegir CSV",
               command=self.seleccionar_archivo).grid(row=0, column=1, padx=(8, 0))

    tk.Label(grid, text="Compañía de la campaña", bg="white").grid(row=6, column=0, sticky="w", pady=5)
    sociedad = tk.Frame(grid, bg="white")
    sociedad.grid(row=6, column=1, sticky="ew", pady=5)
    self.combo_compania = ttk.Combobox(sociedad, state="readonly", width=42)
    self.combo_compania.pack(side="left", fill="x", expand=True)
    ttk.Button(sociedad, text="Actualizar compañías", command=self.cargar_companias).pack(side="left", padx=6)
    ttk.Button(sociedad, text="Preparar Odoo", command=lambda: self.cargar_companias(True)).pack(side="left")

    self.entry_asunto = self.campo(
        grid, 1, "Asunto", "Propuesta para {empresa}")
    self.label_asunto = grid.grid_slaves(row=1, column=0)[0]
    self.ayuda_asunto = tk.Label(
        grid, text="Puedes escribir {empresa} en el asunto y se sustituirá automáticamente para cada destinatario.",
        bg="white", fg="#28704A", font=("Segoe UI", 8))
    self.ayuda_asunto.grid(row=2, column=1, sticky="w", pady=(0, 5))

    tk.Label(grid, text="Información de la campaña", bg="white",
             font=("Segoe UI", 9)).grid(row=3, column=0, sticky="nw", padx=(0, 12), pady=5)
    material = tk.Frame(grid, bg="white")
    material.grid(row=3, column=1, sticky="ew", pady=5)
    material.columnconfigure(0, weight=1)

    tk.Label(material, text="Enlace principal (opcional, se usa con {enlace})", bg="white").grid(row=0, column=0, sticky="w")
    ttk.Button(material, text="Cómo funcionan los enlaces", command=self.ayuda_enlaces).grid(row=0, column=1, columnspan=2, padx=5)
    self.entry_landing = ttk.Entry(material)
    self.entry_landing.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(3, 8))
    tk.Label(material, text="Archivos que recibirá el contacto (opcional: PDF, CSV, vídeo…)", bg="white").grid(row=2, column=0, sticky="w")
    self.label_adjunto = tk.Label(material, text="Sin archivo", anchor="w", bg="#F6F8F6", fg="#68756E")
    self.label_adjunto.grid(row=3, column=0, sticky="ew")
    self.btn_adjunto = ttk.Button(material, text="Elegir archivos", command=self.seleccionar_adjunto)
    self.btn_adjunto.grid(row=3, column=1, padx=8)
    ttk.Button(material, text="Quitar", command=self.quitar_adjunto).grid(row=3, column=2)
    self.ayuda_material = tk.Label(
        grid,
        text="Usa un enlace HTTPS cuando sea posible. Si no existe, selecciona Archivo adjunto y el documento viajará con cada correo.",
        bg="white", fg="#28704A", font=("Segoe UI", 8), wraplength=620, justify="left")
    self.ayuda_material.grid(row=4, column=1, sticky="w", pady=(0, 4))
    tk.Label(grid, text='Enlaces: pega la URL directamente en el mensaje, o rellena Enlace principal y escribe {enlace}.\nSi rellenas Enlace principal sin usar {enlace}, se añade al final. Puedes usar varias URL directas.',
             bg='white', fg='#44534B', font=('Segoe UI', 9), wraplength=600, justify='left').grid(row=5, column=1, sticky='w', pady=6)

    mensaje = self.tarjeta(contenedor, "3  Mensaje", 2, 0, 2)
    self.ayuda_mensaje = tk.Label(mensaje, text="Puedes usar {empresa}. Si envías un enlace, conserva {enlace}; con archivo adjunto es opcional.",
                                  bg="white", fg="#68756E", font=("Segoe UI", 8), wraplength=770, justify="left")
    self.ayuda_mensaje.pack(anchor="w", padx=18)
    self.text_mensaje = scrolledtext.ScrolledText(
        mensaje, height=9, font=("Segoe UI", 10), relief="solid", borderwidth=1,
        wrap="word")
    self.text_mensaje.pack(fill="both", expand=True, padx=18, pady=(5, 14))
    self.text_mensaje.insert(
        tk.END,
        "Buenos días, {empresa}:\n\n"
        "Queremos presentarle una oportunidad que puede resultar de su interés. "
        "\n\n"
        "Si encaja con sus criterios, quedamos a su disposición.\n\n"
        "Un saludo,\nPatrimonio Plus")

    acciones = self.tarjeta(contenedor, "4  Comprobar y enviar", 3, 0, 2)
    
    grid_prueba = tk.Frame(acciones, bg="white")
    grid_prueba.pack(fill="x", padx=18, pady=(0, 8))
    grid_prueba.columnconfigure(1, weight=1)

    tk.Label(grid_prueba, text="Correo de prueba:", bg="white", font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w", pady=2)
    self.entry_correo_prueba = ttk.Entry(grid_prueba)
    self.entry_correo_prueba.grid(row=0, column=1, sticky="ew", padx=(8, 12), pady=2)
    self.entry_correo_prueba.bind("<KeyRelease>", lambda e: self.actualizar_campos_canal())

    tk.Label(grid_prueba, text="WhatsApp de prueba:", bg="white", font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w", pady=2)
    self.entry_wa_prueba = ttk.Entry(grid_prueba)
    self.entry_wa_prueba.grid(row=1, column=1, sticky="ew", padx=(8, 12), pady=2)
    self.entry_wa_prueba.bind("<KeyRelease>", lambda e: self.actualizar_campos_canal())

    self.btn_prueba = ttk.Button(grid_prueba, text="Enviar prueba", command=self.iniciar_prueba)
    self.btn_prueba.grid(row=0, column=2, rowspan=2, padx=(4, 0), sticky="ns")

    tk.Label(acciones, text="Indica al menos un destino de prueba. Se ejecutarán simultáneamente los canales informados.", bg="white", fg="#526159").pack()
    ttk.Button(acciones, text='Vista previa', command=self.vista_previa).pack(pady=(0, 5))

    self.btn_enviar = tk.Button(
        acciones, text="INICIAR CAMPAÑA", font=("Segoe UI", 12, "bold"),
        bg="#2E7D32", activebackground="#256629", fg="white", activeforeground="white",
        relief="flat", padx=24, pady=11, command=self.iniciar_proceso)
    self.btn_enviar.pack(pady=(4, 10))
    self.wa_auto_label = tk.Label(acciones, text='WhatsApp se enviará automáticamente con Chrome.',
                                  bg='white', fg='#526159')
    self.wa_auto_label.pack()
    self.label_estado = tk.Label(
        acciones, text="", bg="white", fg="#526159", font=("Segoe UI", 9))
    self.label_estado.pack(pady=(0, 10))

    registro = self.tarjeta(contenedor, "Estado del proceso", 4, 0, 2)
    self.log_text = scrolledtext.ScrolledText(
        registro, height=5, font=("Consolas", 9), bg="#F7F9F7",
        relief="flat", state="disabled")
    self.log_text.pack(fill="both", expand=True, padx=18, pady=(0, 4))
    self.label_airtable = tk.Label(registro, text='Odoo: comprobando conexión automática…', bg='white', fg='#526159')
    self.label_airtable.pack(anchor='w', padx=18, pady=(0, 12))

    self.cargar_perfiles()
    self.actualizar_archivo()
    self.actualizar_modo_material()
    self.ventana.after(500, self.cargar_companias)
    self.ventana.after(20000, self.sincronizacion_periodica)

  def cargar_companias(self, preparar=False):
    def worker():
      try:
        result = service('setup' if preparar else 'bootstrap')
        if result.get('version') != '2-multiempresa':
          raise RuntimeError('La versión del motor local no coincide. Actualiza la carpeta completa.')
        def update():
          self.companias = result['companies']
          self.odoo_ready = result.get('ready', False)
          self.combo_compania['values'] = [f"{c['name']} (ID {c['id']})" for c in self.companias]
          self.combo_compania.set('')
          status = 'Odoo conectado. Elige compañía.' if self.odoo_ready else 'Conectado. Pulsa Preparar Odoo una vez para crear los campos.'
          self.label_airtable.config(text=status)
        self.ventana.after(0, update)
      except Exception as exc:
        text = str(exc)
        self.ventana.after(0, lambda: self.label_airtable.config(text='Odoo: '+text, fg='#B3261E'))
    threading.Thread(target=worker, daemon=True).start()

  def configurar_estilos(self):
    estilo = ttk.Style()
    try:
      estilo.theme_use("clam")
    except tk.TclError:
      pass
    estilo.configure("TButton", font=("Segoe UI", 9), padding=(10, 6))
    estilo.configure("TCombobox", padding=5)
    estilo.configure("TEntry", padding=5)

  @staticmethod
  def tarjeta(padre, titulo, fila, columna, columnas=1):
    marco = tk.Frame(padre, bg="white", highlightbackground="#DCE4DF",
                     highlightthickness=1)
    marco.grid(row=fila, column=columna, columnspan=columnas, sticky="nsew",
               padx=5, pady=6)
    tk.Label(marco, text=titulo, bg="white", fg="#1F5134",
             font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=18, pady=(13, 9))
    return marco

  @staticmethod
  def campo(padre, fila, etiqueta, valor):
    tk.Label(padre, text=etiqueta, bg="white", font=("Segoe UI", 9)).grid(
        row=fila, column=0, sticky="w", padx=(0, 12), pady=5)
    entrada = ttk.Entry(padre)
    entrada.insert(0, valor)
    entrada.grid(row=fila, column=1, sticky="ew", pady=5)
    return entrada

  def cargar_perfiles(self):
    try:
      datos = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
      self.perfiles = datos.get("remitentes", [])
    except Exception:
      self.perfiles = []
    nombres = [p.get("nombre", "Sin nombre") for p in self.perfiles]
    self.combo_remitente["values"] = nombres
    if nombres:
      self.combo_remitente.current(0)
    else:
      self.combo_remitente.set("")

  def seleccionar_archivo(self):
    ruta = filedialog.askopenfilename(
        title="Selecciona envios.csv",
        initialdir=str(self.archivo_path.parent if self.archivo_path else USER_DIR),
        filetypes=[("Archivo CSV", "*.csv")])
    if ruta:
      self.archivo_path = Path(ruta)
      self.actualizar_archivo()

  def seleccionar_adjunto(self):
    rutas = filedialog.askopenfilenames(
        title="Selecciona los archivos para correo y WhatsApp",
        initialdir=str(USER_DIR),
        filetypes=[("Todos los archivos", "*.*")])
    if rutas:
      self.adjunto_path = [Path(ruta) for ruta in rutas]
      self.tipo_material.set("archivo")
      self.actualizar_modo_material()

  def ayuda_enlaces(self):
    messagebox.showinfo('Cómo funcionan los enlaces',
      'OPCIÓN 1 · Pegar URL en el mensaje\n'
      'Escribe: Información: https://ejemplo.com/local\n'
      'En correo: Información: Abrir enlace · ejemplo.com (pulsable).\n'
      'En WhatsApp: Información: https://ejemplo.com/local\n\n'
      'OPCIÓN 2 · Usar {enlace}\n'
      'En Enlace principal pega: https://ejemplo.com/local\n'
      'En el mensaje escribe: Consulta aquí: {enlace}\n'
      'El programa sustituye {enlace} por esa URL. Puedes colocarlo donde quieras.\n'
      'Si no escribes {enlace}, la URL principal se añade al final.\n\n'
      'MAPS Y OTROS ENLACES\n'
      'Google Maps: Ver ubicación · maps.app.goo.gl (en correo).\n'
      'Cualquier otra web: Abrir enlace · su-dominio (en correo).\n'
      'El destino siempre es la URL original; WhatsApp muestra la URL completa.\n\n'
      'Puedes pegar varias URL en el cuerpo, incluso con un archivo adjunto.\n'
      'No uses {enlace} si dejas vacío Enlace principal. Para otro enlace, pega su URL directamente.', parent=self.ventana)

  def quitar_adjunto(self):
    self.adjunto_path = []
    self.actualizar_modo_material()

  def actualizar_modo_material(self):
    self.entry_landing.config(state="normal")
    self.tipo_material.set('archivo' if self.adjunto_path else 'enlace')
    self.label_adjunto.config(text=', '.join(p.name for p in self.adjunto_path) if self.adjunto_path else 'Sin archivo', fg='#285C3D')

  def cambiar_password(self):
    if self.en_curso: return
    index = self.combo_remitente.current()
    if index < 0: return
    correo = self.perfiles[index].get('correo')
    config = leer_json(CONFIG_PATH, {'remitentes': []})
    for perfil in config['remitentes']:
      if perfil.get('correo') == correo: perfil['password_cifrada'] = ''
    escribir_json(CONFIG_PATH, config)
    self.perfiles[index]['password_cifrada'] = ''
    messagebox.showinfo('Cambiar contraseña', 'En la siguiente prueba de correo se pedirá la nueva contraseña. Solo se guardará si el servidor acepta el acceso.')

  def actualizar_archivo(self):
    if not self.archivo_path:
      self.filas_destinatarios = []
      self.label_archivo.config(text="Ningún archivo seleccionado", fg="#B3261E")
      self.label_estado.config(text="Selecciona un CSV", fg="#B3261E")
      return
    try:
      self.filas_destinatarios = self.leer_destinatarios(self.archivo_path)
      for aviso in self.avisos_csv:self.log(aviso)
      total = len(self.filas_destinatarios)
      email_count = sum(x['canal'] == 'correo' for x in self.filas_destinatarios)
      wa_count = total - email_count
      self.label_archivo.config(
          text=f"{self.archivo_path.name}  ·  {total} envíos preparados", fg="#285C3D")
      self.label_estado.config(
          text=f"Lista preparada: {email_count} correos · {wa_count} WhatsApp",
          fg="#526159")
      self.actualizar_campos_canal()
    except Exception as error:
      self.filas_destinatarios = []
      self.label_archivo.config(text=self.archivo_path.name, fg="#B3261E")
      self.label_estado.config(text="No se pudo leer la lista: " + str(error), fg="#B3261E")
      self.actualizar_campos_canal()

  def actualizar_campos_canal(self):
    test_email = self.entry_correo_prueba.get().strip()
    test_wa = self.entry_wa_prueba.get().strip()
    has_email = any(x['canal'] == 'correo' for x in self.filas_destinatarios) or bool(test_email) or not self.filas_destinatarios
    has_wa = any(x['canal'] == 'whatsapp' for x in self.filas_destinatarios) or bool(test_wa)
    if has_email:
      self.tarjeta_remitente.grid()
      for widget in (self.label_asunto, self.entry_asunto, self.ayuda_asunto): widget.grid()
    else:
      self.tarjeta_remitente.grid_remove()
      for widget in (self.label_asunto, self.entry_asunto, self.ayuda_asunto): widget.grid_remove()
    if has_wa:
      self.wa_auto_label.pack()
    else:
      self.wa_auto_label.pack_forget()
    self.ayuda_mensaje.config(text='En correo: Maps → «Ver ubicación · dominio»; otras URL → «Abrir enlace · dominio».\nEn WhatsApp: se conserva la URL completa. {empresa} personaliza el nombre.')
    self.ayuda_material.config(text='Puedes combinar texto, enlaces y un archivo. WhatsApp envía primero el texto; las imágenes como fotos y el resto como documentos. Límites de esta herramienta: correo 20 MB; solo WhatsApp 50 MB.')
    self.btn_enviar.config(state=tk.NORMAL if self.filas_destinatarios and not self.en_curso else tk.DISABLED)
    self.actualizar_modo_material()

  @staticmethod
  def normalizar_cabecera(valor):
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")
    alias = {
      "email": "correo", "e_mail": "correo", "correo_electronico": "correo",
      "mail": "correo", "whatsapp": "telefono", "movil": "telefono", "numero_de_telefono": "telefono", "tel": "telefono",
      "name": "empresa", "phone": "telefono", "mobile": "telefono", "nombre": "empresa", "razon_social": "empresa", "id": "id_tracking",
      "empresa_nombre": "empresa", "nombre_empresa": "empresa",
      "nombre_clinica": "empresa", "clinica": "empresa", "company": "empresa",
    }
    return alias.get(texto, texto)

  @classmethod
  def normalizar_filas(cls, cabeceras, filas):
    claves = [cls.normalizar_cabecera(x) for x in cabeceras]
    if len(set(claves)) != len(claves): raise ValueError('Hay columnas repetidas en la cabecera.')
    nuevo = 'empresa' in claves and bool({'correo', 'telefono'} & set(claves))
    antiguo = (len(claves) == 3 and claves[0] in ('contacto', 'correo', 'telefono')
               and claves[1:] == ['empresa', 'id_tracking'])
    if antiguo: nuevo = False
    if not (nuevo or antiguo):
      raise ValueError(
          "Cabecera no reconocida. Usa empresa;correo;telefono;id_tracking (separador ; o coma). "
          "también se admite contacto;empresa;id_tracking antiguo")
    salida = []
    cls.avisos_csv = []
    vistos = set()
    for numero, valores in enumerate(filas, 2):
      if not any(str(x).strip() for x in valores):
        continue
      if len(valores) != len(claves):
        raise ValueError(f'Fila {numero}: el número de columnas no coincide con la cabecera.')
      datos = dict(zip(claves, (str(v).strip() for v in valores)))
      if nuevo and not datos['empresa']:
        raise ValueError(f'Fila {numero}: falta el nombre de la empresa.')
      datos['empresa'] = datos['empresa'] or 'Empresa'
      datos.setdefault('id_tracking', '')
      if antiguo:
        contacto = datos[claves[0]]
        email = contacto if '@' in contacto else ''
        telefono = '' if email else contacto
      else:
        email = datos.get('correo', ''); telefono = datos.get('telefono', '')
      if nuevo and not (email or telefono):
        cls.avisos_csv.append(f'Fila {numero}: omitida, sin correo ni teléfono para los canales del CSV.')
        continue
      if email:
        if not re.fullmatch(r'[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}', email, re.I):
          cls.avisos_csv.append(f'Fila {numero}: correo inválido, canal omitido.')
        else:
          key = ('correo', email.lower())
          if key not in vistos:
            salida.append({**datos, 'canal': 'correo', 'correo': email, 'contacto': email, '_fila_origen': numero})
            vistos.add(key)
      if telefono:
        phone = normalizar_telefono(telefono)
        if not phone:
          cls.avisos_csv.append(f'Fila {numero}: teléfono inválido, canal omitido.')
        else:
          key = ('whatsapp', phone)
          if key not in vistos:
            salida.append({**datos, 'canal': 'whatsapp', 'correo': email, 'telefono': phone, 'contacto': phone, '_fila_origen': numero})
            vistos.add(key)
    if not salida:
      raise ValueError("no contiene correos ni teléfonos válidos")
    return salida

  @classmethod
  def leer_csv(cls, ruta):
    raw = ruta.read_bytes()
    try: texto = raw.decode('utf-8-sig')
    except UnicodeDecodeError: texto = raw.decode('cp1252')
    if texto.lower().startswith('sep='):
      separator = texto[4:5]; texto = texto.split('\n', 1)[-1]
    else:
      header = texto.splitlines()[0] if texto else ''
      separator = max((';', ',', '\t'), key=header.count)
    lector = csv.reader(io.StringIO(texto), delimiter=separator, strict=True)
    try: filas = list(lector)
    except csv.Error as exc: raise ValueError(f'CSV mal formado cerca de la línea {lector.line_num}: revisa comillas y separadores.') from exc
    if not filas:
      raise ValueError("el archivo está vacío")
    return cls.normalizar_filas(filas[0], filas[1:])

  @classmethod
  def leer_destinatarios(cls, ruta):
    if ruta.suffix.lower() != ".csv":
      raise ValueError("formato no compatible; utiliza únicamente CSV")
    return cls.leer_csv(ruta)

  @staticmethod
  def cargar_tracking_url():
    datos = leer_json(SYSTEM_CONFIG_PATH, {})
    return str(datos.get("tracking_url", "")).strip().rstrip("/")

  def log(self, mensaje):
    self.ventana.after(0, self._escribir_log, mensaje)

  def _escribir_log(self, mensaje):
    self.log_text.config(state="normal")
    self.log_text.insert(tk.END, mensaje + "\n")
    self.log_text.see(tk.END)
    self.log_text.config(state="disabled")

  def obtener_datos(self, exigir_prueba=False, autenticar=True):
    index = self.combo_compania.current()
    if not self.odoo_ready:
      return None, "La conexión con Odoo no está preparada. Revisa el estado y pulsa Preparar Odoo si faltan campos."
    if index < 0 or index >= len(self.companias):
      return None, "Elige la compañía de esta campaña."
    company_id = self.companias[index]['id']
    if not self.filas_destinatarios and not exigir_prueba:
      return None, "Selecciona un CSV válido."

    correo_prueba = self.entry_correo_prueba.get().strip() if exigir_prueba else ''
    wa_prueba = self.entry_wa_prueba.get().strip() if exigir_prueba else ''

    if exigir_prueba:
      has_email = bool(correo_prueba)
      has_wa = bool(wa_prueba)
    else:
      has_email = any(f['canal'] == 'correo' for f in self.filas_destinatarios)
      has_wa = any(f['canal'] == 'whatsapp' for f in self.filas_destinatarios)

    perfil = {}
    if has_email:
      indice = self.combo_remitente.current()
      if indice < 0 or indice >= len(self.perfiles):
        return None, "No hay ningún remitente configurado. Pide ayuda a informática."
      perfil = dict(self.perfiles[indice])
      for saved in leer_json(CONFIG_PATH, {}).get("remitentes", []):
        if saved.get("correo") == perfil.get("correo"): perfil.update(saved)
      try:
        perfil["password"] = descifrar(perfil.get("password_cifrada", ""))
      except Exception:
        perfil["password"] = ""

    asunto = self.entry_asunto.get().strip()
    datos = {
      "company_id": company_id,
      "perfil": perfil,
      "cc": str(perfil.get("cc", "")).strip(),
      "asunto": asunto,
      "campana": f"{asunto if has_email else 'Campaña WhatsApp'} · {datetime.now():%Y-%m-%d %H:%M}",
      "modo_material": self.tipo_material.get(),
      "landing": self.entry_landing.get().strip(),
      "adjunto": self.adjunto_path,
      "tracking": self.cargar_tracking_url(),
      "cuerpo": self.text_mensaje.get("1.0", tk.END).strip(),
      "correo_prueba": correo_prueba,
      "wa_prueba": wa_prueba,
      "has_email": has_email,
      "has_wa": has_wa,
      "filas": list(self.filas_destinatarios),
    }

    error = self.validar(datos, exigir_prueba)
    if error: return datos, error

    if has_email:
      if not perfil.get('pie_firma', {}).get('html'):
        return None, 'Configura el pie de firma de esta cuenta en Configurar remitentes antes de enviar correos.'
      if not perfil["password"] and autenticar:
        password = simpledialog.askstring(
            "Primera ejecución en este ordenador",
            "Windows necesita volver a proteger la contraseña de la cuenta\n"
            f"{perfil.get('correo', '')}.\n\n"
            "Introduce la contraseña de envío del buzón (o de aplicación si tu proveedor la exige). Se guardará tras validar el acceso:",
            show="*", parent=self.ventana)
        if not password:
          return None, "No se introdujo la contraseña del buzón."
        perfil['password'] = password
        perfil['_guardar_password'] = True
    return datos, None

  @staticmethod
  def validar(datos, exigir_prueba=False):
    requeridos = [("cuerpo", "mensaje")]
    if datos['has_email']:
      requeridos.extend([('asunto', 'asunto'), ('tracking', 'servicio de seguimiento')])

    if exigir_prueba:
      if not datos['correo_prueba'] and not datos['wa_prueba']:
        return "Debes rellenar al menos un campo de prueba (Correo o WhatsApp)."
      if datos['correo_prueba'] and not re.fullmatch(
          r'[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}', datos['correo_prueba'], re.I):
        return 'El correo de prueba no es válido.'
      if datos['wa_prueba'] and not normalizar_telefono(datos['wa_prueba']):
        return 'El número de WhatsApp de prueba no es válido.'

    faltan = [nombre for clave, nombre in requeridos if not datos.get(clave)]
    if faltan:
      if "servicio de seguimiento" in faltan:
        return "Informática debe configurar una vez el servicio de seguimiento."
      return "Completa: " + ", ".join(faltan) + "."

    tracking = urlparse(datos["tracking"])
    if datos['has_email'] and datos['tracking']!='local://odoo':
      return "La conexión de seguimiento debe ser local://odoo"

    landing = datos.get('landing', '')
    if landing and (urlparse(landing).scheme != 'https' or not urlparse(landing).netloc):
      return 'El enlace principal debe comenzar por https:// y tener un dominio.'
    if '{enlace}' in datos['cuerpo'] and not landing:
      return 'Has escrito {enlace}: pega una URL en Enlace principal o elimina ese marcador.'

    adjuntos = datos.get('adjunto') or []
    if isinstance(adjuntos, (str, Path)): adjuntos = [adjuntos]
    total = 0
    for adjunto in adjuntos:
      path = Path(adjunto)
      if not path.is_file(): return 'El archivo ya no existe. Vuelve a seleccionarlo o pulsa Quitar.'
      limit = 20 if datos['has_email'] else 50
      if path.stat().st_size == 0: return 'El archivo está vacío.'
      if path.stat().st_size > limit * 1024 * 1024: return f'El archivo supera el límite de esta herramienta ({limit} MB). Usa un enlace al archivo.'
      total += path.stat().st_size
    if datos['has_email'] and total > 20 * 1024 * 1024: return 'Los archivos juntos superan 20 MB para correo. Reduce los adjuntos o usa enlaces.'
    if datos['has_wa'] and re.search(r'\{[^{}]+\}', datos['cuerpo'].replace('{empresa}', '').replace('{enlace}', '')):
      return 'El mensaje de WhatsApp solo admite {empresa} y {enlace}.'
    return None

  @staticmethod
  def conectar_smtp(perfil):
    seguridad = perfil.get("seguridad", "STARTTLS")
    if seguridad == "SSL/TLS":
      servidor = smtplib.SMTP_SSL(
          perfil["servidor"], int(perfil["puerto"]), timeout=30)
    else:
      servidor = smtplib.SMTP(
          perfil["servidor"], int(perfil["puerto"]), timeout=30)
      servidor.ehlo()
      if seguridad == "STARTTLS":
        servidor.starttls()
        servidor.ehlo()
    try:
      servidor.login(perfil["correo"], perfil["password"])
      if perfil.get('_guardar_password'):
        token = cifrar(perfil['password'])
        config = leer_json(CONFIG_PATH, {'remitentes': []})
        for saved in config['remitentes']:
          if saved.get('correo') == perfil['correo']: saved['password_cifrada'] = token
        escribir_json(CONFIG_PATH, config)
        perfil['password_cifrada'] = token
        perfil.pop('_guardar_password', None)
      return servidor
    except smtplib.SMTPAuthenticationError:
      config = leer_json(CONFIG_PATH, {'remitentes': []})
      for saved in config['remitentes']:
        if saved.get('correo') == perfil['correo'] and saved.get('password_cifrada') == perfil.get('password_cifrada'):
          saved['password_cifrada'] = ''
      escribir_json(CONFIG_PATH, config)
      servidor.close()
      raise
    except Exception:
      servidor.close()
      raise

  @staticmethod
  def error_envio(error):
    if isinstance(error, smtplib.SMTPAuthenticationError):
      return 'El servidor rechazó el acceso al correo (535/autenticación). Revisa la cuenta remitente, la contraseña de envío y el acceso SMTP. No se envió este correo. En la siguiente prueba se pedirá de nuevo la contraseña.'
    return str(error)

  @staticmethod
  def token(destinatario, campana, company_id=None):
    base = f"{company_id}|{campana.lower()}|{destinatario.lower()}".encode("utf-8")
    return hashlib.sha256(base).hexdigest()[:20]

  @staticmethod
  def registrar(endpoint, evento, token, empresa="", correo="", campana="",
                 message_id="", detalle_error="", estado_error="", company_id=None, recipient_error=False):
    enqueue(endpoint, {"backend": "odoo", "event": evento, "id": token, "empresa": empresa,
                       "correo": correo, "campana": campana, "message_id": message_id,
                       "detalle_error": detalle_error, "estado_error": estado_error, "recipient_error":recipient_error,
                       "secret": leer_json(SYSTEM_CONFIG_PATH, {}).get("monitor_secret", ""), "company_id": company_id})

  @staticmethod
  def permitido(endpoint, empresa, correo, telefono, campana, company_id=None):
    payload = {"backend": "odoo", "event": "eligibility", "id": "check-eligibility", "empresa": empresa,
               "correo": correo, "telefono": telefono, "campana": campana, "company_id": company_id,
               "secret": leer_json(SYSTEM_CONFIG_PATH, {}).get("monitor_secret", "")}
    from odoo_service import request
    result = request(payload)
    if not result.get("ok") or not result.get("allowed"):
      raise RuntimeError(result.get("reason", "No se pudo validar la exclusión en Odoo"))

  @staticmethod
  def construir_html(texto, enlace_visible, pixel_url, usar_enlace=True):
    return html_mensaje(texto, enlace_visible, pixel_url if pixel_url.startswith('https://') else '', transform_url=lambda url: enlace_seguimiento(url, pixel_url))

  def crear_mensaje(self, datos, destinatario, empresa, token, message_id):
    pixel = pixel_seguimiento(token,datos['company_id'])
    asunto = datos["asunto"].replace("{empresa}", empresa)
    cuerpo = datos["cuerpo"].replace("{empresa}", empresa)
    usar_enlace = bool(datos.get("landing"))

    mensaje = MIMEMultipart("mixed")
    mensaje["From"] = datos["perfil"]["correo"]
    mensaje["To"] = destinatario
    if datos["cc"]:
      mensaje["Cc"] = datos["cc"]
    mensaje["Subject"] = asunto
    mensaje["Message-ID"] = message_id
    mensaje["X-Tracking-ID"] = token

    mensaje.attach(append_footer(
        texto_seguimiento(cuerpo, datos.get("landing", ""), pixel),
        self.construir_html(cuerpo, datos["landing"], pixel, usar_enlace),
        datos["perfil"].get("pie_firma")))

    for ruta in (datos.get('adjunto') if isinstance(datos.get('adjunto'), (list, tuple)) else [datos.get('adjunto')]):
      if not ruta: continue
      ruta = Path(ruta)
      tipo, _ = mimetypes.guess_type(str(ruta))
      subtipo = (tipo.split("/", 1)[1] if tipo and "/" in tipo else "octet-stream")
      adjunto = MIMEApplication(ruta.read_bytes(), _subtype=subtipo, Name=ruta.name)
      adjunto.add_header("Content-Disposition", "attachment", filename=ruta.name)
      mensaje.attach(adjunto)
    return mensaje

  @staticmethod
  def destinatarios_envio(principal, cc):
    copias = cc.replace(";", ",").split(",")
    return [principal] + [x.strip() for x in copias if x.strip()]

  @staticmethod
  def clasificar_error_envio(error):
    if isinstance(error,smtplib.SMTPAuthenticationError):return "Error temporal"
    codigo = getattr(error, "smtp_code", None)
    if isinstance(error, smtplib.SMTPRecipientsRefused):
      codigos = [dato[0] for dato in error.recipients.values() if dato]
      codigo = codigos[0] if codigos else None
    if isinstance(codigo, int) and 400 <= codigo < 500:
      return "Error temporal"
    if isinstance(codigo, int) and codigo >= 500:
      return "Error permanente"
    return "Error temporal"

  def iniciar_prueba(self):
    if self.en_curso: return
    datos, error = self.obtener_datos(exigir_prueba=True)
    if error:
      messagebox.showerror("Revisa los datos", error)
      return
    self.en_curso = True
    self.btn_prueba.config(state=tk.DISABLED)
    self.btn_enviar.config(state=tk.DISABLED)
    self._limpiar_log()
    threading.Thread(target=self.ejecutar_pruebas, args=(datos,), daemon=True).start()

  def ejecutar_pruebas(self, datos):
    res_mensajes = []
    try:
      if datos['has_email']:
        self._enviar_prueba_correo(datos, res_mensajes)
      if datos['has_wa']:
        self._enviar_prueba_whatsapp(datos, res_mensajes)
      
      if res_mensajes:
        resumen = "\n\n".join(res_mensajes)
        self.ventana.after(0, messagebox.showinfo, "Pruebas de envío", resumen)
    finally:
      self.sincronizar_whatsapp()
      self.ventana.after(0, self.fin_operacion)

  def _enviar_prueba_correo(self, datos, res_mensajes=None):
    correo = datos["correo_prueba"]
    token = "prueba-" + hashlib.sha256(
        f"{time.time()}|{correo}".encode()).hexdigest()[:14]
    try:
      self.log("Comprobando la conexión con la cuenta seleccionada…")
      message_id = make_msgid(domain=datos["perfil"]["correo"].split("@")[-1])
      mensaje = self.crear_mensaje(
          datos, correo, "Empresa de prueba", token, message_id)
      with self.conectar_smtp(datos["perfil"]) as servidor:
        servidor.sendmail(datos["perfil"]["correo"],
                          [correo],
                          mensaje.as_string())
      try:
        self.registrar(datos["tracking"], "sent", token, "PRUEBA", correo,
                       datos["campana"], message_id=message_id, company_id=datos["company_id"])
      except Exception as aviso:
        self.log("[AVISO] El correo salió, pero no se preparó el registro: " + str(aviso))
      self.log("[ÉXITO] Correo de prueba enviado a " + correo)
      if res_mensajes is not None:
        res_mensajes.append(f"✓ Correo de prueba enviado a {correo}.\nAbre el mensaje y responde para comprobar el monitor y Odoo.")
    except Exception as error:
      msg_err = self.error_envio(error)
      self.log("[ERROR] " + msg_err)
      if res_mensajes is not None:
        res_mensajes.append(f"✗ Error enviando correo de prueba a {correo}:\n{msg_err}")

  def _enviar_prueba_whatsapp(self, datos, res_mensajes=None):
    browser = None
    row = None
    phone = normalizar_telefono(datos['wa_prueba'])
    try:
      self._sync_required()
      text = self.mensaje_whatsapp(datos, 'Empresa de prueba')
      cid = self.wa_db.guardar(datos['campana'],
                             [{'empresa': 'PRUEBA', 'nombre': 'Prueba', 'telefono': phone, 'texto': text, 'detalle': self.detalle_adjunto(datos), 'correo_asociado': datos.get('correo_prueba','')}],
                             'automatico', company_id=datos['company_id'])
      self.preparar_enlaces_whatsapp(cid, datos)
      row = self.wa_db.rows(cid)[0]
      text = row['texto']
      self._sync_required()
      from web_sender import NavegadorWhatsApp
      browser = NavegadorWhatsApp(WA_LOCAL / 'chrome_perfil', self.log)
      browser.listo()
      self.wa_db.transition(row['id'], 'Pendiente', 'Enviando', 'Prueba automática en curso.')
      try:
        browser.enviar(phone, text, datos['adjunto']) if datos.get('adjunto') else browser.enviar(phone, text)
      except Exception as exc:
        self.wa_db.transition(row['id'], 'Enviando', 'Incierto', str(exc))
        raise
      self.wa_db.transition(row['id'], 'Enviando', 'Enviado Web',
                            self.detalle_confirmacion_whatsapp(browser) + self.detalle_adjunto(datos))
      self.log('[OK] Prueba automática enviada por WhatsApp · ' + phone)
      if res_mensajes is not None:
        res_mensajes.append(f"✓ WhatsApp de prueba enviado a {phone}.\n{self.detalle_confirmacion_whatsapp(browser)}{self.detalle_adjunto(datos)}")
    except Exception as exc:
      if row:
        current = next((r['estado'] for r in self.wa_db.rows(cid) if r['id'] == row['id']), None)
        if current == 'Pendiente':
          self.wa_db.transition(row['id'], 'Pendiente', 'Omitido', 'La prueba no llegó a enviarse: ' + str(exc))
      self.log('[AVISO] Prueba de WhatsApp detenida: ' + str(exc))
      if res_mensajes is not None:
        res_mensajes.append(f"✗ Error enviando WhatsApp de prueba a {phone}:\n{exc}")
    finally:
      if browser:
        try: browser.cerrar()
        except Exception: pass

  @staticmethod
  def detalle_confirmacion_whatsapp(browser):
    uncertain=getattr(browser,'sin_confirmacion',[])
    if uncertain:
      return 'Aceptado automáticamente sin confirmación visual. '+ '; '.join(uncertain)+'. Entrega no comprobada; no reenviar.'
    return 'Mensaje observado en el chat; entrega no comprobada.'

  def preparar_enlaces_whatsapp(self, cid, datos):
    # Keep direct URLs in WhatsApp. Email tracking is unchanged.
    return

  @staticmethod
  def mensaje_whatsapp(datos, empresa):
    return texto_whatsapp(datos['cuerpo'].replace('{empresa}', empresa), datos.get('landing', ''))

  def vista_previa(self):
    datos, error = self.obtener_datos(autenticar=False)
    if error: messagebox.showerror('Revisa los datos', error); return
    win = tk.Toplevel(self.ventana); win.title('Vista previa · no se envía nada'); win.geometry('780x560')
    area = scrolledtext.ScrolledText(win, wrap='word'); area.pack(fill='both', expand=True)
    for row in datos['filas']:
      text = (self.mensaje_whatsapp(datos, row['empresa']) if row['canal'] == 'whatsapp'
              else texto_mensaje(datos['cuerpo'].replace('{empresa}', row['empresa']), datos.get('landing', '')))
      text += self.detalle_adjunto(datos)
      area.insert('end', f"{row['canal'].upper()} · {row['contacto']} · {row['empresa']}\n{text}\n{'─'*40}\n")
    area.config(state='disabled')

  def iniciar_proceso(self):
    if self.en_curso: return
    datos, error = self.obtener_datos()
    if error:
      messagebox.showerror("Revisa los datos", error)
      return
    total = len(datos['filas'])
    email_count = sum(f['canal'] == 'correo' for f in datos['filas'])
    wa_count = total - email_count
    if not messagebox.askyesno(
        "Confirmar campaña",
        f"Se enviarán {email_count} correos y {wa_count} mensajes de WhatsApp.\n"
        + (f"Correo desde: {datos['perfil']['correo']}\n" if email_count else '')
        + ("WhatsApp: envío automático con Chrome\n" if wa_count else '')
        + "\n¿Quieres continuar?"):
      return
    self.en_curso = True
    self.btn_prueba.config(state=tk.DISABLED)
    self.btn_enviar.config(state=tk.DISABLED, bg="#8A948E")
    self._limpiar_log()
    threading.Thread(target=self.enviar_correos, args=(datos,), daemon=True).start()

  def fin_operacion(self):
    self.en_curso = False
    self.btn_prueba.config(state=tk.NORMAL)
    self.btn_enviar.config(state=tk.NORMAL if self.filas_destinatarios else tk.DISABLED, bg='#2E7D32')

  @staticmethod
  def detalle_adjunto(datos):
    adjuntos = datos.get('adjunto') or []
    if isinstance(adjuntos, (str, Path)): adjuntos = [adjuntos]
    return (' Archivos: ' + ', '.join(Path(p).name for p in adjuntos) + ' (fotos o documentos según el tipo).') if adjuntos else ''

  def _limpiar_log(self):
    self.log_text.config(state="normal")
    self.log_text.delete("1.0", tk.END)
    self.log_text.config(state="disabled")

  def sincronizacion_periodica(self):
    if not self.en_curso: self.sincronizar_whatsapp()
    self.ventana.after(20000, self.sincronizacion_periodica)

  def sincronizar_whatsapp(self):
    if not self.wa_sync_lock.acquire(blocking=False): return
    threading.Thread(target=self._sincronizar_worker, daemon=True).start()

  def _sincronizar_worker(self):
    try:
      count, via = self._sync_core()
      self.ventana.after(0, lambda: self.label_airtable.config(
          text=f'WhatsApp sincronizado con Odoo ({via}) · {count} registro(s) actualizado(s).', fg='#1F5134'))
      self.last_wa_sync_error = ''
    except Exception as exc:
      msg = str(exc)
      self.ventana.after(0, lambda: self.label_airtable.config(text='Odoo pendiente: ' + msg, fg='#B3261E'))
      if msg != self.last_wa_sync_error:
        self.log('Odoo: ' + msg); self.last_wa_sync_error = msg
    finally: self.wa_sync_lock.release()

  def _sync_core(self):
    flush()
    system = leer_json(SYSTEM_CONFIG_PATH, {})
    endpoint = str(system.get('tracking_url', '')).strip()
    secret = str(system.get('monitor_secret', '')).strip()
    count, _ = sync_via_service(self.wa_db, endpoint, secret, probe=not self.wa_service_ready)
    self.wa_service_ready = True
    return count, 'Odoo API'

  def _sync_required(self):
    with self.wa_sync_lock:
      count, via = self._sync_core()
    self.ventana.after(0, lambda: self.label_airtable.config(
        text=f'WhatsApp sincronizado con Odoo ({via}) · {count} registro(s) actualizado(s).', fg='#1F5134'))

  def enviar_correos(self, datos):
    filas = datos['filas']
    browser = None
    resultados = dict(confirmados=0, incidencias=0, omitidos=0)
    try:
      if not filas:
        raise ValueError("La lista no contiene destinatarios.")
      wa_fil = [{'empresa': f['empresa'], 'nombre': f['empresa'], 'telefono': f['telefono'],
                 'texto': self.mensaje_whatsapp(datos, f['empresa']), 'detalle': self.detalle_adjunto(datos),
                 'correo_asociado': f.get('correo', ''),
                 'seguimiento_correo': self.token(f['correo'], datos['campana'], datos['company_id']) if f.get('correo') else ''}
                for f in filas if f['canal'] == 'whatsapp']
      wa_map = {}
      if wa_fil:
        # Guardado local inmediato; Odoo se sincroniza al terminar.
        cid = self.wa_db.guardar(datos['campana'], wa_fil, 'automatico', company_id=datos['company_id'])
        self.preparar_enlaces_whatsapp(cid, datos)
        self._sync_required()
        wa_map = {f['telefono']: f for f in self.wa_db.rows(cid)}
      self.log(f"Campaña iniciada · {len(filas)} destinatarios")
      for i, fila in enumerate(filas, start=1):
        if fila['canal'] == 'whatsapp':
          row = wa_map[fila['telefono']]
          if row['telefono'] in self.wa_db.excluidos():
            self.wa_db.transition(row['id'], 'Pendiente', 'Omitido', 'Baja registrada.')
            resultados['omitidos'] += 1
            continue
          entered_sending = False
          try:
            self.permitido(datos['tracking'], row['empresa'], row.get('correo_asociado',''), row['telefono'], datos['campana'], datos['company_id'])
            if browser is None:
              from web_sender import NavegadorWhatsApp
              browser = NavegadorWhatsApp(WA_LOCAL / 'chrome_perfil', self.log)
              browser.listo()
            claim(datos['company_id'],datos['campana'],'whatsapp',row['telefono'])
            self.wa_db.transition(row['id'], 'Pendiente', 'Enviando', 'Comprobar el chat si se interrumpe.')
            entered_sending = True
            browser.enviar(row['telefono'], row['texto'], datos['adjunto']) if datos.get('adjunto') else browser.enviar(row['telefono'], row['texto'])
            self.wa_db.transition(row['id'], 'Enviando', 'Enviado Web',
                                  self.detalle_confirmacion_whatsapp(browser) + self.detalle_adjunto(datos))
            resultados['confirmados'] += 1
            self.log(f"[OK {i}/{len(filas)}] WhatsApp · {fila['empresa']} · {fila['telefono']}")
          except Exception as error:
            estado = 'Enviando' if entered_sending else 'Pendiente'
            try: self.wa_db.transition(row['id'], estado,
                                      'Incierto' if estado == 'Enviando' else 'Omitido', str(error))
            except Exception as registro_error:
              self.log(f'[AVISO] No se pudo guardar el estado local: {registro_error}')
            resultados['incidencias'] += 1
            self.log(f'[CONTINÚA {i}/{len(filas)}] WhatsApp · {fila["telefono"]}: {error}')
            # Cerrar cualquier vista previa pendiente antes del próximo contacto.
            if browser:
              try: browser.cerrar()
              except Exception: pass
            browser = None
            continue
          if i < len(filas) and filas[i].get('_fila_origen') != fila.get('_fila_origen'):
            espera = random.randint(45, 90)
            self.log(f'Pausa de {espera} s antes del siguiente contacto.')
            time.sleep(espera)
          continue
        destinatario = fila["correo"].strip()
        empresa = (fila.get("empresa") or "Empresa").strip()
        token = self.token(destinatario, datos["campana"], datos["company_id"])
        message_id = make_msgid(domain=datos["perfil"]["correo"].split("@")[-1])
        try:
          self.permitido(datos['tracking'], empresa, destinatario, '', datos['campana'], datos['company_id'])
        except Exception as bloqueo:
          resultados['omitidos'] += 1
          self.log(f'[OMITIDO] {empresa}: {bloqueo}')
          continue
        try:
          mensaje = self.crear_mensaje(
              datos, destinatario, empresa, token, message_id)
          claim(datos['company_id'],datos['campana'],'correo',destinatario)
          with self.conectar_smtp(datos["perfil"]) as servidor:
            servidor.sendmail(datos["perfil"]["correo"],
                              self.destinatarios_envio(destinatario, datos["cc"]),
                              mensaje.as_string())
          try:
            self.registrar(datos["tracking"], "sent", token, empresa, destinatario,
                           datos["campana"], message_id=message_id, company_id=datos["company_id"])
          except Exception as aviso:
            self.log(f"[AVISO] {empresa}: no se preparó el seguimiento ({aviso})")
          resultados['confirmados'] += 1
          self.log(f"[OK {i}/{len(filas)}] {empresa} · {destinatario}")
        except Exception as error:
          self.log(f"[ERROR {i}/{len(filas)}] {empresa}: {self.error_envio(error)}")
          resultados['incidencias'] += 1
          try:
            estado_error = self.clasificar_error_envio(error)
            self.registrar(datos["tracking"], "error", token, empresa,
                           destinatario, datos["campana"],
                           message_id=message_id, detalle_error=str(error),
                           estado_error=estado_error, company_id=datos["company_id"], recipient_error=isinstance(error,smtplib.SMTPRecipientsRefused))
          except Exception as aviso:
            self.log(f"[AVISO] No se pudo registrar el error: {aviso}")
          continue
        if i < len(filas) and filas[i].get('_fila_origen') != fila.get('_fila_origen'):
          espera = random.randint(120, 600)
          self.log(f"Pausa de seguridad: {espera // 60} min {espera % 60} s")
          time.sleep(espera)
      resumen = (f"Procesados: {len(filas)} · Confirmados: {resultados['confirmados']} · "
                 f"Con incidencias: {resultados['incidencias']} · Omitidos: {resultados['omitidos']}.")
      self.log('CAMPAÑA FINALIZADA · ' + resumen)
      self.ventana.after(0, messagebox.showinfo, 'Campaña finalizada',
                         resumen + '\nLos resultados de WhatsApp se sincronizan con Odoo. '
                         'Los envíos inciertos no se reintentan automáticamente.')
    except Exception as error:
      self.log("[ERROR CRÍTICO] " + str(error))
      self.ventana.after(0, messagebox.showerror, "Proceso detenido", str(error))
    finally:
      if browser:
        try: browser.cerrar()
        except Exception: pass
      self.sincronizar_whatsapp()
      self.ventana.after(0, self.fin_operacion)


if __name__ == "__main__":
  root = tk.Tk()
  try:
    AplicacionEnvioCorreo(root)
    root.mainloop()
  except Exception as error:
    try:
      root.withdraw()
      messagebox.showerror("No se pudo abrir la herramienta", str(error), parent=root)
    finally:
      root.destroy()