"""Panel de uso diario. Nunca muestra ni edita claves."""
import os
import subprocess
import sys
import threading
import queue
import json
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from mvp import settings
from captacion.servicio import paths

ROOT=Path(__file__).resolve().parent

class Panel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Patrimonio Plus · Centro de trabajo')
        self.geometry('960x720'); self.minsize(820,640); self.configure(bg='#f1f5f3')
        self.events=queue.Queue(); self.jobs={}; self.closing=False
        style=ttk.Style(self); style.theme_use('clam')
        style.configure('TButton',font=('Segoe UI',11),padding=12)
        style.configure('TLabel',font=('Segoe UI',11),background='#f1f5f3')
        header=tk.Frame(self,bg='#21543b',padx=26,pady=22); header.pack(fill='x')
        tk.Label(header,text='Tu centro de trabajo',font=('Segoe UI',23,'bold'),bg='#21543b',fg='white').pack(anchor='w')
        tk.Label(header,text='Campañas, seguimiento y captación en un solo lugar',font=('Segoe UI',11),bg='#21543b',fg='white').pack(anchor='w',pady=(8,0))
        cards=ttk.Frame(self,padding=22); cards.pack(fill='x')
        actions=[('Iniciar campaña','Correo y WhatsApp. Revisa los destinatarios antes de enviar.',lambda:self.launch('Campañas','campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR/Envio.py')),
          ('Ejecutar seguimiento','Abre el monitor de respuestas de correo.',lambda:self.launch('Seguimiento','campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR/Seguimiento.py')),
          ('Ejecutar captación','Busca nuevos candidatos. Continúa donde se interrumpió hoy.',lambda:self.launch('Captación','captacion/servicio.py')),
          ('Ver inmuebles captados','Abre el último Excel disponible en este equipo.',self.excel),
          ('Abrir Odoo','Consulta contactos, leads y documentos.',self.odoo),
          ('Preparar sesión del chatbot','Copia las instrucciones para iniciar Claude Cowork.',self.claude)]
        for i,(title,desc,fn) in enumerate(actions):
            cell=ttk.Frame(cards,padding=9); cell.grid(row=i//2,column=i%2,sticky='nsew')
            ttk.Button(cell,text=title,command=fn).pack(fill='x')
            ttk.Label(cell,text=desc,wraplength=380).pack(anchor='w',pady=6)
        cards.columnconfigure(0,weight=1); cards.columnconfigure(1,weight=1)
        self.state=ttk.Label(self,text='Consultando estado…',padding=(25,5)); self.state.pack(fill='x')
        self.log=tk.Text(self,height=7,font=('Segoe UI',10),state='disabled',wrap='word',bg='white',relief='flat')
        self.log.pack(fill='both',expand=True,padx=26,pady=8)
        footer=ttk.Frame(self,padding=(22,4,22,18)); footer.pack(fill='x')
        ttk.Button(footer,text='Ayuda rápida',command=self.help).pack(side='left')
        ttk.Button(footer,text='Configuración técnica',command=self.tech).pack(side='right')
        self.protocol('WM_DELETE_WINDOW',self.close)
        self.after(500,self.tick)
    def launch(self,label,script,*args):
        if label in self.jobs and self.jobs[label].poll() is None:
            messagebox.showinfo(label,'Esta función ya está abierta.'); return
        try:
            proc=subprocess.Popen([sys.executable,'-u',str(ROOT/script),*args],cwd=ROOT,env={**os.environ,'PYTHONIOENCODING':'utf-8'},stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.jobs[label]=proc
            self.events.put(label+' iniciado.')
            def read():
                for line in proc.stdout:
                    text=line.strip()
                    if text: self.events.put(label+': '+text)
                code=proc.wait()
                self.events.put(label+(': finalizado.' if code==0 else ': finalizado con pendientes. Contacta con informática si se repite.'))
            threading.Thread(target=read,daemon=True).start()
        except Exception as e: messagebox.showerror(label,str(e))
    def tick(self):
        while not self.events.empty():
            text=self.events.get()
            for key,value in os.environ.items():
                if value and any(k in key for k in ('TOKEN','SECRET','KEY','PASSWORD')): text=text.replace(value,'[oculto]')
            self.log.configure(state='normal'); self.log.insert('end',text+'\n'); self.log.see('end'); self.log.configure(state='disabled')
        try:
            f=paths()/'estado.json'
            state=json.loads(f.read_text()) if f.exists() else {}
            self.state.configure(text='Captación: '+state.get('status','sin primera ejecución')+'   ·   '+str(state.get('count',0))+' candidatos registrados')
        except Exception: self.state.configure(text='Captación: configuración inicial pendiente')
        if self.closing and all(p.poll() is not None for p in self.jobs.values()):
            self.destroy(); return
        self.after(1000,self.tick)
    def excel(self):
        folder=paths()
        master=folder/f'Captacion-{folder.name[-12:]}.xlsx'
        files=[master] if master.exists() else sorted(folder.glob('*.xlsx'))
        if not files: messagebox.showinfo('Captación','Todavía no hay resultados. Ejecuta captación después de la preparación inicial.'); return
        os.startfile(str(files[-1]))
    def odoo(self):
        settings(); url=os.getenv('ODOO_URL','')
        if url.startswith('https://'): webbrowser.open(url+'/odoo')
        else: messagebox.showinfo('Odoo','Informática debe configurar Odoo una vez.')
    def claude(self):
        prompt='Lee CLAUDE.md en la carpeta '+str(ROOT)+'. Inicia el flujo de leads según sus reglas y recupera los pendientes. No inicies campañas masivas por esta instrucción.'
        self.clipboard_clear(); self.clipboard_append(prompt); self.update()
        messagebox.showinfo('Chatbot','Instrucción copiada.\n\nAbre Claude Cowork, selecciona la carpeta del proyecto y pega la instrucción. Mantén las sesiones de los portales y WhatsApp abiertas.\n\nEste botón no inicia un agente autónomo.')
    def help(self):
        messagebox.showinfo('Uso diario','1. Iniciar campaña: prepara texto, contactos y adjuntos; enviar inicia envíos reales.\n2. Seguimiento: deja abierta su ventana para revisar el correo.\n3. Captación: se ejecuta diariamente tras la instalación técnica. El botón permite recuperar pendientes.\n4. Ver inmuebles captados: abre el Excel. También se guarda en Documentos de Odoo.\n\nLos candidatos captados no se añaden a la cartera ni se ofrecen a clientes automáticamente.\nCerrar este menú no detiene las ventanas de seguimiento ni la captación en curso.')
    def tech(self):
        win=tk.Toplevel(self); win.title('Configuración inicial · Informática'); win.geometry('560x490')
        ttk.Label(win,text='Solo para la preparación técnica inicial.',padding=18).pack()
        ttk.Button(win,text='Abrir guía de instalación',command=lambda:os.startfile(str(ROOT/'GUIA-CAPTACION-Y-MENU.md'))).pack(fill='x',padx=20,pady=8)
        ttk.Button(win,text='Configurar remitentes',command=lambda:self.launch('Remitentes','campanas/ARCHIVOS_INTERNOS_NO_MODIFICAR/Configurar_remitentes.py')).pack(fill='x',padx=20,pady=8)
        ttk.Button(win,text='Comprobar conexiones del chatbot',command=lambda:self.launch('Diagnóstico','mvp.py','diagnostico')).pack(fill='x',padx=20,pady=8)
        ttk.Button(win,text='Activar captación diaria en este equipo',command=self.schedule).pack(fill='x',padx=20,pady=8)
        ttk.Button(win,text='Perfil comercial y reglas',command=self.profile).pack(fill='x',padx=20,pady=8)
        ttk.Button(win,text='Aplicar reglas',command=lambda:self.launch('Reglas','mvp.py','politica')).pack(fill='x',padx=20,pady=8)
        ttk.Label(win,text='Las claves se conservan en .env. El panel no las muestra.',wraplength=450,padding=20).pack()
    def schedule(self):
        if not messagebox.askyesno('Equipo principal','La captación diaria debe ejecutarse solo en un ordenador. ¿Es este el equipo principal? Desactiva la tarea anterior si estaba programada en otro equipo.'):
            return
        self.launch('Programación diaria','programar_captacion.py')
    def profile(self):
        try:
            from mvp import Gateway,save_json
            file=ROOT/'politica.json'
            if not file.exists(): save_json(file,Gateway().call('policy',company_id=settings()['company_id']))
            os.startfile(str(file))
            messagebox.showinfo('Reglas','Después de editar y guardar, aplica los cambios con el botón Aplicar reglas.')
        except Exception:messagebox.showerror('Reglas','No se pudieron abrir las reglas. Revisa la conexión con Odoo.')
    def close(self):
        if any(p.poll() is None for p in self.jobs.values()):
            if not messagebox.askyesno('Cerrar menú','Hay funciones abiertas. Seguirán ejecutándose. Para detener el monitor, cierra su propia ventana. ¿Cerrar solo el menú?'): return
        if any(p.poll() is None for p in self.jobs.values()):
            self.closing=True; self.withdraw()
        else: self.destroy()

if __name__=='__main__': Panel().mainloop()
