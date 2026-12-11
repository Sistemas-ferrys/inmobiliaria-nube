"""Startup checks and a friendly first-open guide; no messages are sent here."""
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk,messagebox
from mvp import Gateway,settings

ROOT=Path(__file__).resolve().parent


def main():
    settings()
    browsers=ROOT/'Preparar_PC/navegadores'
    if browsers.exists(): os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH',str(browsers))
    window=tk.Tk();window.title('Inmobiliaria · Comprobación de inicio');window.geometry('650x400')
    style=ttk.Style(window);style.theme_use('clam');style.configure('TLabel',font=('Segoe UI',11));style.configure('TButton',font=('Segoe UI',11),padding=10)
    frame=ttk.Frame(window,padding=26);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Preparando tu centro de trabajo',font=('Segoe UI',19,'bold')).pack(anchor='w',pady=(0,18))
    label=ttk.Label(frame,text='Comprobando la conexión con Odoo y Asana…',wraplength=590);label.pack(anchor='w')
    bar=ttk.Progressbar(frame,mode='indeterminate');bar.pack(fill='x',pady=20);bar.start()
    ttk.Label(frame,text='La primera vez en este ordenador tendrás que vincular WhatsApp y configurar el correo si vas a utilizarlo. Claude y los portales conservan sus propios accesos.',wraplength=590).pack(anchor='w')
    events=queue.Queue()
    def check():
        try:
            cfg=settings()
            if not cfg.get('company_id') or not cfg.get('property_model'):
                events.put(('error','Falta la configuración inicial de la compañía. Informática debe ejecutar configurar.cmd.'));return
            result=Gateway(cfg).call('diagnostic',company_id=cfg['company_id'])
            events.put(('ok' if result.get('ready') else 'error','\n'.join(result.get('errors',[])) or 'Conexión preparada.'))
        except Exception:
            events.put(('error','No se ha podido completar la comprobación. Puedes abrir el menú y pedir a informática que revise las conexiones.'))
    choice={'open':False}
    def open_menu():choice['open']=True;window.destroy()
    def tick():
        try:kind,text=events.get_nowait()
        except queue.Empty:window.after(150,tick);return
        bar.stop();bar.pack_forget();label.configure(text=text)
        if kind=='ok':window.after(300,open_menu)
        else:
            ttk.Button(frame,text='Abrir menú y revisar pendientes',command=open_menu).pack(anchor='w',pady=18)
            ttk.Label(frame,text='No se han enviado mensajes ni creado tareas durante esta comprobación.',wraplength=590).pack(anchor='w')
    threading.Thread(target=check,daemon=True).start();window.after(150,tick);window.mainloop()
    if choice['open']:
        from panel import Panel
        panel=Panel()
        marker=ROOT/'.runtime/primera-apertura.txt'
        if not marker.exists():
            def welcome():
                messagebox.showinfo('Primera apertura en este ordenador','El menú ya está preparado.\n\n• Correo: Configuración técnica → Configurar remitentes (solo una vez en este usuario).\n• WhatsApp: vincula la cuenta con QR al iniciar la primera campaña.\n• Chatbot: abre Claude Cowork con esta carpeta y conecta sus sesiones.\n• Captación diaria: actívala solo en el ordenador principal, desde Configuración técnica.\n\nNo uses dos copias para contactar a las mismas personas a la vez.')
                marker.parent.mkdir(exist_ok=True);marker.write_text('ok',encoding='utf-8')
            panel.after(500,welcome)
        panel.mainloop()


if __name__=='__main__':main()
