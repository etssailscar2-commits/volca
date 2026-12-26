"""Lecteur et simulateur visuel G-code 2D pour VOLCA CUT.
Simulation hors machine : G0/G1, ligne courante, vitesse accélérée et estimation du temps.
"""
from __future__ import annotations
import math, re, os, json, tkinter as tk
from tkinter import ttk, filedialog, messagebox

_WORD = re.compile(r'([A-Z])\s*(-?(?:\d+(?:\.\d*)?|\.\d+))', re.I)

def parse_gcode(path, rapid_mm_min=7000.0, cut_mm_min=6000.0, arc_tolerance_mm=0.5):
    """Lit les mouvements G-code courants sans piloter la machine.

    Prend en charge G0/G1, arcs G2/G3 dans le plan XY, G20/G21,
    G90/G91, G90.1/G91.1, et changements d'outil T/M6. Les arcs sont
    discrétisés pour l'affichage ; le texte original reste intact.
    """
    x=y=z=0.0; feed=1000.0; mode=0; unit=1.0
    absolute=True; arc_center_absolute=False; plane='XY'; tool=None
    segments=[]; total=0.0
    with open(path, 'r', encoding='utf-8-sig', errors='replace') as f:
        lines=f.readlines()

    def append_segment(no, start, end, rapid, raw, current_tool):
        nonlocal total
        dist=math.dist(start,end)
        xy_distance=math.hypot(end[0]-start[0],end[1]-start[1])
        if rapid: speed=rapid_mm_min
        elif xy_distance>1e-9: speed=cut_mm_min
        else: speed=max(feed,1.0)
        duration=dist/speed*60.0
        segments.append({'line':no,'start':start,'end':end,'rapid':rapid,
                         'duration':duration,'raw':raw.rstrip(),'tool':current_tool})
        total += duration

    for no, raw in enumerate(lines, 1):
        # Retire commentaires parenthèses et commentaires ';' sans altérer le fichier.
        code=re.sub(r'\([^)]*\)', '', raw.split(';',1)[0]).strip().upper()
        if not code:
            continue
        words=[(k.upper(),float(v)) for k,v in _WORD.findall(code)]
        if not words:
            continue
        values={}
        g_codes=[]
        for k,v in words:
            if k=='G': g_codes.append(v)
            else: values[k]=v
        for g in g_codes:
            if abs(g-0)<1e-8: mode=0
            elif abs(g-1)<1e-8: mode=1
            elif abs(g-2)<1e-8: mode=2
            elif abs(g-3)<1e-8: mode=3
            elif abs(g-17)<1e-8: plane='XY'
            elif abs(g-18)<1e-8: plane='XZ'
            elif abs(g-19)<1e-8: plane='YZ'
            elif abs(g-20)<1e-8: unit=25.4
            elif abs(g-21)<1e-8: unit=1.0
            elif abs(g-90)<1e-8: absolute=True
            elif abs(g-91)<1e-8: absolute=False
            elif abs(g-90.1)<1e-8: arc_center_absolute=True
            elif abs(g-91.1)<1e-8: arc_center_absolute=False
        if 'T' in values: tool=int(values['T'])
        if 'F' in values and values['F']>0: feed=values['F']*unit
        start=(x,y,z)
        def target(axis, old):
            if axis not in values: return old
            v=values[axis]*unit
            return v if absolute else old+v
        nx,ny,nz=target('X',x),target('Y',y),target('Z',z)
        end=(nx,ny,nz)
        if mode in (0,1) and any(a in values for a in ('X','Y','Z')):
            append_segment(no,start,end,mode==0,raw,tool)
        elif mode in (2,3) and plane!='XY' and any(a in values for a in ('X','Y','Z')):
            raise ValueError(f'Arcs G2/G3 dans le plan {plane} non pris en charge par le visualiseur (ligne {no}).')
        elif mode in (2,3) and plane=='XY' and ('X' in values or 'Y' in values):
            # I/J définissent le centre relatif au départ par défaut ; R est supporté
            # pour les arcs non ambigus (petit arc). I/J restent préférés.
            if 'I' in values or 'J' in values:
                if arc_center_absolute:
                    cx=values.get('I',x/unit)*unit; cy=values.get('J',y/unit)*unit
                else:
                    cx=x+values.get('I',0.0)*unit; cy=y+values.get('J',0.0)*unit
                radius=math.hypot(x-cx,y-cy)
            elif 'R' in values:
                radius=abs(values['R']*unit)
                dx,dy=nx-x,ny-y; chord=math.hypot(dx,dy)
                if chord<1e-9 or chord>2*radius+1e-7:
                    raise ValueError(f'Arc G{mode} invalide à la ligne {no}: rayon R incompatible.')
                h=math.sqrt(max(0.0,radius*radius-chord*chord/4))
                sign=-1 if (mode==2) else 1
                cx=(x+nx)/2 + sign*(-dy/chord)*h
                cy=(y+ny)/2 + sign*(dx/chord)*h
            else:
                raise ValueError(f'Arc G{mode} sans centre I/J ni rayon R à la ligne {no}.')
            a0=math.atan2(y-cy,x-cx); a1=math.atan2(ny-cy,nx-cx)
            if mode==2:
                sweep=-((a0-a1)%(2*math.pi))
            else:
                sweep=(a1-a0)%(2*math.pi)
            if abs(sweep)<1e-9 and math.hypot(nx-x,ny-y)<1e-8: sweep=-2*math.pi if mode==2 else 2*math.pi
            steps=max(8,min(20000,int(abs(sweep)*max(radius,1.0)/max(arc_tolerance_mm,0.05))))
            prev=start
            for i in range(1,steps+1):
                a=a0+sweep*i/steps
                p=(nx,ny,nz) if i==steps else (cx+radius*math.cos(a),cy+radius*math.sin(a),z+(nz-z)*i/steps)
                append_segment(no,prev,p,False,raw,tool); prev=p
        elif mode in (0,1) and any(a in values for a in ('X','Y','Z')):
            append_segment(no,start,end,mode==0,raw,tool)
        x,y,z=nx,ny,nz
    return lines, segments, total

class GCodeReader:
    def __init__(self, parent):
        self.parent=parent; self.path=None; self.on_loaded=None; self.program_paths=[]; self.lines=[]; self.segments=[]; self.total=0.; self.index=0; self.elapsed=0.; self.playing=False; self.after_id=None
        self.frame=ttk.Frame(parent,padding=10); self.frame.pack(fill=tk.BOTH,expand=True)
        bar=ttk.Frame(self.frame); bar.pack(fill=tk.X,pady=(0,8))
        ttk.Button(bar,text='Ouvrir un fichier NC / TAP',command=self.open_file).pack(side=tk.LEFT)
        ttk.Button(bar,text='Contrôle sécurité CNC',command=self.check_safety).pack(side=tk.LEFT,padx=(6,0))
        ttk.Label(bar,text='Programme :').pack(side=tk.LEFT,padx=(12,3))
        self.program_choice=tk.StringVar(value='')
        self.program_combo=ttk.Combobox(bar,textvariable=self.program_choice,state='readonly',width=42)
        self.program_combo.pack(side=tk.LEFT,padx=3)
        self.program_combo.bind('<<ComboboxSelected>>',self._select_program)
        self.filename=ttk.Label(bar,text='Aucun fichier chargé'); self.filename.pack(side=tk.LEFT,padx=8)
        self.editor_visible=True
        self.editor_toggle=ttk.Button(bar,text='Masquer le programme',command=self.toggle_editor)
        self.editor_toggle.pack(side=tk.RIGHT,padx=3,before=self.filename)
        self.canvas=tk.Canvas(self.frame,bg='#101820',highlightthickness=0,height=360); self.canvas.pack(fill=tk.BOTH,expand=True)
        editor_bar=ttk.Frame(self.frame); self.editor_bar=editor_bar; editor_bar.pack(fill=tk.X,pady=(8,2))
        ttk.Label(editor_bar,text='PROGRAMME G-CODE — modifiable').pack(side=tk.LEFT)
        ttk.Button(editor_bar,text='Enregistrer les modifications',command=self.save_edits).pack(side=tk.RIGHT,padx=3)
        self.code_text=tk.Text(self.frame,height=10,wrap=tk.NONE,undo=True,font=('Consolas',9))
        self.code_text.pack(fill=tk.BOTH,expand=False)
        self.code_text.insert('1.0','Sélectionnez un programme G-code généré pour afficher et modifier son contenu.')
        view_controls=ttk.Frame(self.frame); self.view_controls=view_controls; view_controls.pack(fill=tk.X,pady=(4,0))
        ttk.Label(view_controls,text='Vue :').pack(side=tk.LEFT,padx=(2,6))
        ttk.Button(view_controls,text='−',width=3,command=lambda:self._zoom_at(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,1/1.2)).pack(side=tk.LEFT,padx=2)
        ttk.Button(view_controls,text='+',width=3,command=lambda:self._zoom_at(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,1.2)).pack(side=tk.LEFT,padx=2)
        ttk.Button(view_controls,text='Cadrer',command=self.reset_view).pack(side=tk.LEFT,padx=3)
        ttk.Label(view_controls,text='Molette : zoom • clic milieu/droit maintenu : déplacer').pack(side=tk.LEFT,padx=10)
        controls=ttk.Frame(self.frame); self.controls=controls; controls.pack(fill=tk.X,pady=8)
        ttk.Button(controls,text='|◀',command=self.reset).pack(side=tk.LEFT,padx=2)
        self.play_btn=ttk.Button(controls,text='▶ Lecture',command=self.toggle); self.play_btn.pack(side=tk.LEFT,padx=2)
        ttk.Button(controls,text='Pas suivant ▶|',command=self.step).pack(side=tk.LEFT,padx=2)
        ttk.Label(controls,text='Vitesse').pack(side=tk.LEFT,padx=(18,4))
        self.speed=tk.DoubleVar(value=10.0); ttk.Scale(controls,from_=0.25,to=100,variable=self.speed,orient=tk.HORIZONTAL,length=180).pack(side=tk.LEFT)
        self.speed_label=ttk.Label(controls,text='10×'); self.speed_label.pack(side=tk.LEFT,padx=4)
        self.speed.trace_add('write',lambda *_:self.speed_label.config(text=f'{self.speed.get():.2g}×'))
        self.progress=ttk.Scale(self.frame,from_=0,to=1,orient=tk.HORIZONTAL,command=self.seek); self.progress.pack(fill=tk.X)
        info=ttk.Frame(self.frame); self.info=info; info.pack(fill=tk.X,pady=4)
        self.line_label=ttk.Label(info,text='Ligne : —'); self.line_label.pack(side=tk.LEFT,padx=8)
        self.time_label=ttk.Label(info,text='Temps : 00:00 / 00:00'); self.time_label.pack(side=tk.LEFT,padx=16)
        self.coord_label=ttk.Label(info,text='X: —  Y: —  Z: —'); self.coord_label.pack(side=tk.LEFT,padx=16)
        self.status=ttk.Label(self.frame,text='Simulation visuelle uniquement — ne pilote pas la machine.',foreground='#A33A2B'); self.status.pack(anchor=tk.W)
        self.zoom=1.0; self.pan_x=0.0; self.pan_y=0.0; self._pan_anchor=None
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<MouseWheel>', self._wheel_zoom)
        self.canvas.bind('<Button-4>', lambda e:self._zoom_at(e.x,e.y,1.15))
        self.canvas.bind('<Button-5>', lambda e:self._zoom_at(e.x,e.y,1/1.15))
        self.canvas.bind('<ButtonPress-2>', self._pan_start)
        self.canvas.bind('<B2-Motion>', self._pan_move)
        self.canvas.bind('<ButtonPress-3>', self._pan_start)
        self.canvas.bind('<B3-Motion>', self._pan_move)
        self.canvas.bind('<Double-Button-1>', lambda e:self.reset_view())

    def toggle_editor(self):
        self.editor_visible=not self.editor_visible
        if self.editor_visible:
            self.editor_bar.pack(fill=tk.X,pady=(8,2),before=self.status)
            self.code_text.pack(fill=tk.BOTH,expand=False,before=self.status)
            self.editor_toggle.config(text='Masquer le programme')
        else:
            self.editor_bar.pack_forget()
            self.code_text.pack_forget()
            self.editor_toggle.config(text='Afficher le programme')

    def check_safety(self):
        """Contrôle hors ligne des limites machine et bridages configurés."""
        if not self.segments:
            messagebox.showinfo('Contrôle sécurité CNC', 'Chargez d’abord un programme G-code.', parent=self.frame)
            return
        win = tk.Toplevel(self.frame)
        win.title('Paramètres du contrôle de sécurité CNC')
        win.transient(self.frame.winfo_toplevel())
        win.grab_set()
        body = ttk.Frame(win, padding=12); body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(body, text='Enveloppe réelle de la machine (mm)', font=('Segoe UI', 10, 'bold')).grid(row=0, column=0, columnspan=4, sticky='w', pady=(0,8))
        defaults = [('X min', '0'), ('X max', '3000'), ('Y min', '0'), ('Y max', '2000'), ('Z min', ''), ('Z max', '')]
        vars_ = {}
        for i, (label, default) in enumerate(defaults):
            row, col = 1+i//2, (i%2)*2
            ttk.Label(body, text=label).grid(row=row, column=col, sticky='w', padx=(0,5), pady=3)
            var=tk.StringVar(value=default); vars_[label]=var
            ttk.Entry(body, textvariable=var, width=12).grid(row=row, column=col+1, sticky='w', pady=3)
        ttk.Label(body, text='Rayon outil (mm)').grid(row=4,column=0,sticky='w',pady=3)
        radius_var=tk.StringVar(value='3'); ttk.Entry(body,textvariable=radius_var,width=12).grid(row=4,column=1,sticky='w')
        ttk.Label(body, text='Marge bridage (mm)').grid(row=4,column=2,sticky='w',pady=3)
        clearance_var=tk.StringVar(value='5'); ttk.Entry(body,textvariable=clearance_var,width=12).grid(row=4,column=3,sticky='w')
        ttk.Label(body, text='Bridages rectangulaires — JSON (facultatif)', font=('Segoe UI', 9, 'bold')).grid(row=5,column=0,columnspan=4,sticky='w',pady=(12,3))
        fixtures_text=tk.Text(body,width=68,height=5,wrap='word'); fixtures_text.grid(row=6,column=0,columnspan=4,sticky='ew')
        fixtures_text.insert('1.0','[]')
        ttk.Label(body, text='Format : [{"name":"Bride 1","x_min":100,"y_min":100,"x_max":200,"y_max":150,"top_z":20}]', foreground='#666').grid(row=7,column=0,columnspan=4,sticky='w',pady=(3,8))
        ttk.Label(body, text='X/Y sont préremplis à 3000 × 2000 mm. Renseignez impérativement les limites Z réelles.').grid(row=8,column=0,columnspan=4,sticky='w',pady=(0,8))
        def run_check():
            try:
                import json
                from cnc_safety import Fixture, check_toolpath_safety
                bounds={'x_min':float(vars_['X min'].get()),'x_max':float(vars_['X max'].get()),
                        'y_min':float(vars_['Y min'].get()),'y_max':float(vars_['Y max'].get()),
                        'z_min':float(vars_['Z min'].get()),'z_max':float(vars_['Z max'].get())}
                raw=json.loads(fixtures_text.get('1.0','end-1c') or '[]')
                fixtures=[Fixture(**item) for item in raw]
                report=check_toolpath_safety(self.segments,bounds,fixtures,float(radius_var.get()),float(clearance_var.get()))
                win.destroy()
                details=[f"Segments contrôlés : {report.checked_segments}",
                         f"Erreurs : {len(report.errors)} | Avertissements : {len(report.warnings)}",
                         '', *[f"[{i.code}] {i.message}" for i in report.issues[:80]]] or ['Aucun dépassement détecté.']
                details.append('')
                details.append('Ce contrôle géométrique ne remplace pas la simulation cinématique ni la validation sur le contrôleur NC Studio.')
                messagebox.showwarning('Contrôle sécurité CNC', '\n'.join(details), parent=self.frame) if report.errors else messagebox.showinfo('Contrôle sécurité CNC', '\n'.join(details), parent=self.frame)
            except Exception as exc:
                messagebox.showerror('Paramètres de sécurité invalides',str(exc),parent=win)
        actions=ttk.Frame(body); actions.grid(row=9,column=0,columnspan=4,sticky='e',pady=(8,0))
        ttk.Button(actions,text='Annuler',command=win.destroy).pack(side=tk.RIGHT,padx=4)
        ttk.Button(actions,text='Analyser le programme',command=run_check).pack(side=tk.RIGHT,padx=4)
        win.update_idletasks(); win.geometry(f"{max(560,win.winfo_reqwidth())}x{win.winfo_reqheight()}")

    def load_files(self, paths):
        """Charge tous les programmes créés et sélectionne le premier."""
        self.program_paths = list(dict.fromkeys(os.path.abspath(p) for p in paths if os.path.isfile(p)))
        self.program_combo['values'] = [os.path.basename(p) for p in self.program_paths]
        if self.program_paths:
            self.program_combo.current(0)
            self.load_file(self.program_paths[0])
        return bool(self.program_paths)

    def _select_program(self, _event=None):
        idx = self.program_combo.current()
        if 0 <= idx < len(self.program_paths): self.load_file(self.program_paths[idx])

    def save_edits(self):
        if not self.path:
            messagebox.showwarning('G-code', 'Aucun programme à enregistrer.', parent=self.frame); return
        try:
            content = self.code_text.get('1.0', 'end-1c')
            with open(self.path, 'w', encoding='utf-8', newline='\n') as f: f.write(content.rstrip() + '\n')
            if not self.load_file(self.path): raise ValueError('Le programme modifié ne peut pas être relu.')
            self.status.config(text='Modifications enregistrées dans ' + os.path.basename(self.path))
        except Exception as exc:
            messagebox.showerror('Enregistrement G-code', str(exc), parent=self.frame)

    def open_file(self):
        p=filedialog.askopenfilename(parent=self.frame,filetypes=[('G-code','*.nc *.tap *.txt *.gcode *.cnc'),('Tous les fichiers','*.*')])
        if p:
            if os.path.abspath(p) not in self.program_paths: self.program_paths.append(os.path.abspath(p))
            self.program_combo['values'] = [os.path.basename(x) for x in self.program_paths]
            self.program_combo.current(self.program_paths.index(os.path.abspath(p)))
            self.load_file(p)

    def load_file(self, p):
        """Charge un fichier existant dans le simulateur, sans exécuter de commande machine."""
        try:
            rapid_speed, cut_speed = self._estimation_speeds()
            lines, segments, total = parse_gcode(p, rapid_mm_min=rapid_speed, cut_mm_min=cut_speed)
        except Exception as e:
            messagebox.showerror('Lecture G-code',str(e),parent=self.frame)
            return False
        self.stop(); self.path=p; self.lines=lines; self.segments=segments; self.total=total
        self.reset_view()
        self.index=0; self.elapsed=0.; self.filename.config(text=os.path.basename(p))
        self.code_text.delete('1.0', tk.END); self.code_text.insert('1.0', ''.join(lines))
        self.progress.config(to=max(1,len(self.segments))); self.progress.set(0)
        self.status.config(text=f'{len(self.lines)} lignes | {len(self.segments)} mouvements | Temps estimé : {self.fmt(self.total)} (hors accélérations, pauses et changements outil)')
        self.draw(); self.update_info()
        if callable(self.on_loaded):
            self.on_loaded(p)
        return True

    @staticmethod
    def _estimation_speeds():
        """Utilise les mêmes vitesses mémorisées que le visualiseur 3D."""
        settings_path=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'gcode_visualizer_settings.json')
        try:
            with open(settings_path,'r',encoding='utf-8') as source: values=json.load(source)
        except (OSError,ValueError,TypeError):
            values={}
        speeds=[]
        for key,default in (('rapid_speed',7000.0),('cut_speed',6000.0)):
            try:value=float(values.get(key,default))
            except (AttributeError,TypeError,ValueError):value=default
            speeds.append(value if math.isfinite(value) and value>0 else default)
        return tuple(speeds)

    @staticmethod
    def fmt(seconds):
        s=max(0,int(seconds)); return f'{s//3600:02d}:{(s%3600)//60:02d}:{s%60:02d}'
    def stop(self):
        self.playing=False
        if self.after_id:
            try:self.frame.after_cancel(self.after_id)
            except Exception:pass
            self.after_id=None
        if hasattr(self,'play_btn'):self.play_btn.config(text='▶ Lecture')
    def toggle(self):
        if not self.segments:return
        if self.playing:self.stop();return
        self.playing=True; self.play_btn.config(text='Ⅱ Pause'); self.tick()
    def tick(self):
        if not self.playing:return
        # Le multiplicateur change le temps de simulation, pas les avances NC.
        count=max(1,int(self.speed.get()))
        for _ in range(count):
            if self.index>=len(self.segments):self.stop();break
            self.elapsed+=self.segments[self.index]['duration']; self.index+=1
        self.progress.set(self.index); self.draw(); self.update_info()
        if self.playing:self.after_id=self.frame.after(max(5,int(40/max(self.speed.get(),0.25))),self.tick)
    def reset(self):self.stop();self.index=0;self.elapsed=0.;self.progress.set(0);self.draw();self.update_info()
    def step(self):
        self.stop()
        if self.index<len(self.segments):self.elapsed+=self.segments[self.index]['duration'];self.index+=1
        self.progress.set(self.index);self.draw();self.update_info()
    def seek(self,value):
        if not self.segments:return
        self.stop(); self.index=min(len(self.segments),max(0,int(float(value)))); self.elapsed=sum(s['duration'] for s in self.segments[:self.index]); self.draw();self.update_info()
    def update_info(self):
        if not self.segments:self.line_label.config(text='Ligne : —');self.time_label.config(text='Temps : 00:00:00 / 00:00:00');return
        s=self.segments[min(max(self.index-1,0),len(self.segments)-1)]
        self.line_label.config(text=f'Ligne : {s["line"]} / {len(self.lines)}')
        self.time_label.config(text=f'Temps : {self.fmt(self.elapsed)} / {self.fmt(self.total)}')
        p=s['end'];self.coord_label.config(text=f'X: {p[0]:.2f}  Y: {p[1]:.2f}  Z: {p[2]:.2f}')
    def _wheel_zoom(self, event):
        factor=1.15 if event.delta>0 else 1/1.15
        self._zoom_at(event.x,event.y,factor)
        return "break"
    def _zoom_at(self, px, py, factor):
        old=self.zoom; self.zoom=max(0.05,min(50.0,self.zoom*factor))
        ratio=self.zoom/old
        self.pan_x=px-(px-self.pan_x)*ratio
        self.pan_y=py-(py-self.pan_y)*ratio
        self.draw()
    def _pan_start(self,event):
        self._pan_anchor=(event.x-self.pan_x,event.y-self.pan_y)
    def _pan_move(self,event):
        if self._pan_anchor:
            self.pan_x=event.x-self._pan_anchor[0]; self.pan_y=event.y-self._pan_anchor[1]
            self.draw()
    def reset_view(self):
        self.zoom=1.0; self.pan_x=0.0; self.pan_y=0.0; self.draw()
    def draw(self):
        c=self.canvas;c.delete('all')
        if not self.segments:return
        pts=[(s['start'][0],s['start'][1]) for s in self.segments]+[(s['end'][0],s['end'][1]) for s in self.segments]
        xs=[p[0] for p in pts];ys=[p[1] for p in pts];w=max(xs)-min(xs) or 1;h=max(ys)-min(ys) or 1
        cw=max(c.winfo_width(),100);ch=max(c.winfo_height(),100);scale=min((cw-50)/w,(ch-50)/h)
        ox=(cw-w*scale)/2-min(xs)*scale;oy=(ch-h*scale)/2+max(ys)*scale
        def xy(p):return ox+p[0]*scale,oy-p[1]*scale
        for i,s in enumerate(self.segments):
            a=xy(s['start']);b=xy(s['end']);color='#657586' if s['rapid'] else ('#35C98B' if i<self.index else '#2C91D0')
            c.create_line(*a,*b,fill=color,width=2 if not s['rapid'] else 1,dash=(4,3) if s['rapid'] else None)
        if self.index:
            p=xy(self.segments[min(self.index-1,len(self.segments)-1)]['end']);c.create_oval(p[0]-5,p[1]-5,p[0]+5,p[1]+5,fill='#FFB020',outline='white')
        c.create_text(12,12,anchor='nw',fill='white',text='Vert : usinage   Gris pointillé : rapide   Orange : outil | Molette : zoom, clic milieu/droit : déplacer, double-clic : cadrer')
