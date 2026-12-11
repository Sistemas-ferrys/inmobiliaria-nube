import json
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk, filedialog
from firma import import_footer, from_text, preview, clean_html
import tempfile
import webbrowser

from credenciales import cifrar
from rutas import CONFIG_PATH, SYSTEM_CONFIG_PATH, escribir_json, leer_json

BASE_DIR = Path(__file__).resolve().parent


class Configurador:
  def __init__(self, root):
    self.root = root
    root.title("Administración de remitentes")
    root.geometry(f"{min(960,root.winfo_screenwidth()-60)}x{min(700,root.winfo_screenheight()-100)}")
    root.columnconfigure(0,weight=1);root.rowconfigure(1,weight=1)
    root.configure(bg="#F4F6F4")
    self.datos = self.cargar()
    self.pie_firma = {}

    cabecera = tk.Frame(root, bg="#1F5134", height=82)
    cabecera.grid(row=0,column=0,sticky="ew")
    tk.Label(cabecera, text="Administración de remitentes",
             bg="#1F5134", fg="white", font=("Segoe UI", 18, "bold")).pack(
                 anchor="w", padx=24, pady=(16, 0))
    tk.Label(cabecera, text="Uso reservado a la persona responsable de informática",
             bg="#1F5134", fg="#DDEADF", font=("Segoe UI", 9)).pack(
                 anchor="w", padx=25)

    host=ttk.Frame(root);host.grid(row=1,column=0,sticky='nsew',padx=12,pady=10)
    host.columnconfigure(0,weight=1);host.rowconfigure(0,weight=1)
    canvas=tk.Canvas(host,highlightthickness=0,bg='#F4F6F4')
    canvas.grid(row=0,column=0,sticky='nsew')
    vertical=ttk.Scrollbar(host,orient='vertical',command=canvas.yview);vertical.grid(row=0,column=1,sticky='ns')
    horizontal=ttk.Scrollbar(host,orient='horizontal',command=canvas.xview);horizontal.grid(row=1,column=0,sticky='ew')
    canvas.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
    cuerpo=tk.Frame(canvas,bg='#F4F6F4')
    interior=canvas.create_window((0,0),window=cuerpo,anchor='nw')
    cuerpo.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
    canvas.bind('<Configure>',lambda e:canvas.itemconfigure(interior,width=max(e.width,cuerpo.winfo_reqwidth())))
    acciones=ttk.Frame(root);acciones.grid(row=2,column=0,sticky='ew',padx=12,pady=10)

    tk.Label(cuerpo, text="Remitentes configurados", bg="#F4F6F4",
             font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    self.lista = tk.Listbox(cuerpo, width=28, height=14, exportselection=False, font=("Segoe UI", 10))
    self.lista.grid(row=1, column=0, rowspan=8, sticky="ns", pady=(7, 0), padx=(0, 20))
    self.lista.bind("<<ListboxSelect>>", self.cargar_seleccion)

    self.campos = {}
    etiquetas = [
      ("nombre", "Nombre visible"),
      ("correo", "Correo emisor"),
      ("servidor", "Servidor SMTP"),
      ("puerto", "Puerto"),
      ("cc", "Copia automática (CC, opcional)"),
      ("password", "Contraseña del buzón"),
    ]
    for fila, (clave, texto) in enumerate(etiquetas, start=1):
      tk.Label(cuerpo, text=texto, bg="#F4F6F4",
               font=("Segoe UI", 9)).grid(row=fila, column=1, sticky="w", pady=(5, 1))
      entrada = ttk.Entry(cuerpo, width=38, show="*" if clave == "password" else "")
      entrada.grid(row=fila, column=2, sticky="ew", pady=(5, 1))
      self.campos[clave] = entrada
    fila_seguridad = len(etiquetas) + 1
    tk.Label(cuerpo, text="Seguridad", bg="#F4F6F4",
             font=("Segoe UI", 9)).grid(row=fila_seguridad, column=1, sticky="w", pady=(5, 1))
    self.seguridad = ttk.Combobox(cuerpo, values=["STARTTLS", "SSL/TLS"],
                                  state="readonly", width=35)
    self.seguridad.set("STARTTLS")
    self.seguridad.grid(row=fila_seguridad, column=2, sticky="ew")
    tk.Label(cuerpo, text="Deja la contraseña vacía para conservar la existente.",
             bg="#F4F6F4", fg="#6A756E", font=("Segoe UI", 8)).grid(
                 row=fila_seguridad + 1, column=1, columnspan=2, sticky="w", pady=5)

    ttk.Button(acciones, text="Pie de firma…", command=self.editar_firma).pack(side="left",padx=4)

    botones = ttk.Frame(acciones)
    botones.pack(side="right")
    ttk.Button(botones, text="Nuevo", command=self.nuevo).pack(side="left", padx=4)
    ttk.Button(botones, text="Eliminar", command=self.eliminar).pack(side="left", padx=4)
    ttk.Button(botones, text="Guardar", command=self.guardar).pack(side="left", padx=4)

    tk.Label(cuerpo,text="Odoo y Asana: archivo .env de la carpeta principal.\nSeguimiento local de respuestas; sin medición de aperturas ni clics.",bg="#F4F6F4",justify="left").grid(row=fila_seguridad+3,column=0,columnspan=3,pady=10)
    cuerpo.columnconfigure(2,weight=1)
    self.refrescar()

  @staticmethod
  def cargar():
    try:
      return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
      return {"remitentes": []}

  def refrescar(self):
    self.lista.delete(0, tk.END)
    for perfil in self.datos["remitentes"]:
      self.lista.insert(tk.END, perfil.get("nombre", "Sin nombre"))

  def indice(self):
    seleccion = self.lista.curselection()
    return seleccion[0] if seleccion else None

  def cargar_seleccion(self, _evento=None):
    indice = self.indice()
    if indice is None:
      return
    perfil = self.datos["remitentes"][indice]
    self.pie_firma = perfil.get("pie_firma", {})
    for clave in ("nombre", "correo", "servidor", "puerto", "cc"):
      self.campos[clave].delete(0, tk.END)
      self.campos[clave].insert(0, str(perfil.get(clave, "")))
    self.campos["password"].delete(0, tk.END)
    self.seguridad.set(perfil.get("seguridad", "STARTTLS"))

  def nuevo(self):
    self.pie_firma = {}
    self.lista.selection_clear(0, tk.END)
    for entrada in self.campos.values():
      entrada.delete(0, tk.END)
    self.campos["puerto"].insert(0, "587")
    self.seguridad.set("STARTTLS")

  def guardar(self):
    valores = {k: e.get().strip() for k, e in self.campos.items()}
    if not all(valores[k] for k in ("nombre", "correo", "servidor", "puerto")):
      messagebox.showerror("Faltan datos", "Completa nombre, correo, servidor y puerto.")
      return
    try:
      puerto = int(valores["puerto"])
      if not 1 <= puerto <= 65535:
        raise ValueError
    except ValueError:
      messagebox.showerror("Puerto incorrecto", "Introduce un puerto entre 1 y 65535.")
      return
    indice = self.indice()
    anterior = self.datos["remitentes"][indice] if indice is not None else {}
    password_cifrada = anterior.get("password_cifrada", "")
    if valores["password"]:
      try:
        password_cifrada = cifrar(valores["password"])
      except Exception as error:
        messagebox.showerror("No se pudo proteger la contraseña", str(error))
        return
    if not password_cifrada:
      messagebox.showerror("Falta la contraseña",
                           "Introduce la contraseña del buzón antes de guardar.")
      return
    perfil = {
      "nombre": valores["nombre"], "correo": valores["correo"],
      "servidor": valores["servidor"], "puerto": puerto,
      "seguridad": self.seguridad.get(), "cc": valores["cc"],
      "password_cifrada": password_cifrada,
      "pie_firma": self.pie_firma,
    }
    if indice is None:
      self.datos["remitentes"].append(perfil)
    else:
      self.datos["remitentes"][indice] = perfil
    escribir_json(CONFIG_PATH, self.datos)
    self.refrescar()
    self.lista.selection_set(indice if indice is not None else len(self.datos["remitentes"])-1)
    messagebox.showinfo("Remitente guardado",
                        "La contraseña ha quedado cifrada para este usuario de Windows.")

  def editar_firma(self):
    try:
      from tkinterweb import HtmlFrame
    except ImportError:
      messagebox.showerror("Preparar vista HTML", "Cierra y abre ABRIR_PROYECTO.cmd para instalar la nueva vista HTML.")
      return
    dialog=tk.Toplevel(self.root)
    dialog.title("Pie de firma de este remitente")
    dialog.geometry(f"{min(900,dialog.winfo_screenwidth()-60)}x{min(650,dialog.winfo_screenheight()-100)}")
    dialog.columnconfigure(0,weight=1);dialog.rowconfigure(1,weight=1)
    dialog.transient(self.root);dialog.grab_set()
    draft=dict(self.pie_firma)
    ttk.Label(dialog,text="Importa un .eml que contenga solo el pie. Después: Aplicar y Guardar remitente.",wraplength=550).grid(row=0,column=0,sticky="ew",padx=12,pady=10)
    tabs=ttk.Notebook(dialog);tabs.grid(row=1,column=0,sticky='nsew',padx=12)
    visual=ttk.Frame(tabs);source=ttk.Frame(tabs);plain=ttk.Frame(tabs)
    tabs.add(visual,text='Vista HTML');tabs.add(source,text='Código HTML');tabs.add(plain,text='Texto alternativo')
    renderer=HtmlFrame(visual,messages_enabled=False,javascript_enabled=False,forms_enabled=False,objects_enabled=False,on_link_click=lambda url:None)
    renderer.pack(fill='both',expand=True)
    code=tk.Text(source,wrap='word');code.pack(fill='both',expand=True)
    editor=tk.Text(plain,wrap='word');editor.pack(fill='both',expand=True)
    def populate():
      code.delete('1.0','end');code.insert('1.0',draft.get('html',''))
      editor.delete('1.0','end');editor.insert('1.0',draft.get('text',''))
      renderer.load_html(preview(draft));tabs.select(visual)
    def current():
      content,fallback=clean_html(code.get('1.0','end-1c'))
      return {**draft,'html':content,'text':editor.get('1.0','end-1c') or fallback}
    def refresh(_event=None):
      if tabs.select()==str(visual):renderer.load_html(preview(current()))
    def importar():
      nonlocal draft
      path=filedialog.askopenfilename(parent=dialog,filetypes=[("Pie de firma", "*.eml *.html *.htm *.txt")])
      if not path:return
      try:draft=import_footer(path);populate()
      except Exception as exc:messagebox.showerror("No se pudo importar",str(exc),parent=dialog)
    def ver():
      with tempfile.NamedTemporaryFile(suffix='.html',delete=False) as file:
        file.write(preview(current()).encode('utf-8'));path=file.name
      webbrowser.open(Path(path).as_uri())
    def aplicar():
      self.pie_firma=current();dialog.destroy()
    def quitar():
      self.pie_firma={};dialog.destroy()
    buttons=ttk.Frame(dialog);buttons.grid(row=2,column=0,sticky='ew',padx=12,pady=12)
    for label,command in [("Importar",importar),("Ver en navegador",ver),("Quitar pie",quitar),("Aplicar",aplicar)]:
      ttk.Button(buttons,text=label,command=command).pack(side='left',padx=4)
    populate();tabs.bind('<<NotebookTabChanged>>',refresh)

  def eliminar(self):
    indice = self.indice()
    if indice is None:
      return
    if messagebox.askyesno("Eliminar remitente", "¿Eliminar el remitente seleccionado?"):
      self.datos["remitentes"].pop(indice)
      escribir_json(CONFIG_PATH, self.datos)
      self.nuevo()
      self.refrescar()


if __name__ == "__main__":
  ventana = tk.Tk()
  try:
    Configurador(ventana)
    ventana.mainloop()
  except Exception as error:
    try:
      ventana.withdraw()
      messagebox.showerror("No se pudo abrir el configurador", str(error), parent=ventana)
    finally:
      ventana.destroy()
