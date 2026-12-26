"""Native, independent Wavefield settings window; JSON messages over stdio."""
from __future__ import annotations
import json
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, colorchooser, messagebox, simpledialog, filedialog
from pathlib import Path

from app_identity import APP_WM_CLASS, icon_path
from app_config import (EFFECTS, GEOMETRY_LABELS, FPS_OPTIONS, RENDER_HEIGHTS, SPIN_REST_DEFAULT,
                        SPIN_REST_RANGE, SPIN_SPEED_DEFAULT, SPIN_SPEED_RANGE, SPIN_DURATION_RANGE)
from palettes import (PALETTE_PRESETS, BAND_KEYS, BAND_LABELS, default_palette,
                      CUSTOM_PALETTE_LABEL, custom_palette_name, find_palette_name,
                      read_palette_file, write_palette_file)

BG = "#101821"
PANEL = "#1b2935"
SIDEBAR = "#141f2a"
LINE = "#263746"
FG = "#eaf2f9"
MUTED = "#9dafbe"
ACCENT = "#70d8ed"

def list_audio_sources():
    """Return friendly PulseAudio/PipeWire source names without recording audio."""
    try:
        raw = subprocess.run(["pactl","--format=json","list","sources"],capture_output=True,
                             check=True,text=True,timeout=3).stdout
        objects = json.loads(raw)
        items = []
        for src in objects:
            name = src.get("name")
            if not isinstance(name,str) or not name:
                continue
            desc = src.get("description") or src.get("properties",{}).get("device.description") or name
            monitor = name.endswith(".monitor") or src.get("monitor_of_sink") not in (None,"",-1,4294967295,"4294967295","n/a")
            items.append({"name":name,"description":str(desc),"monitor":monitor})
        return sorted(items,key=lambda x:(not x["monitor"],x["description"].lower(),x["name"])), ""
    except (OSError,subprocess.SubprocessError,ValueError,TypeError,AttributeError):
        try:
            result = subprocess.run(["pactl","list","sources","short"],capture_output=True,
                                    check=True,text=True,timeout=3)
            items = []
            for line in result.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2 and parts[1]:
                    items.append({"name":parts[1],"description":parts[1],"monitor":parts[1].endswith(".monitor")})
            return sorted(items,key=lambda x:(not x["monitor"],x["name"])), ""
        except (OSError,subprocess.SubprocessError) as exc:
            return [],f"Unable to list audio sources. {exc}"

class SettingsWindow:
    def __init__(self,root):
        self.root = root
        self.inbox = queue.SimpleQueue()
        self.source_results = queue.SimpleQueue()
        self.state = {}
        self.sources = []
        self.audio_choices = {}
        self.display_choices = {}
        self.updating = False
        self.effect_request_id = 0
        self.effect_pending = {}
        self.geometry_pending = None
        self.effect_buttons = {}
        self.effect_notes = {}
        self.rotation_vars = {}
        self.rotation_labels = {}
        self.rotation_scales = {}
        self.rotation_after = {}
        self.rotation_pending = {}
        self.gain_after = None
        self.refreshing = False
        self.palette = default_palette()
        self.palette_name = "Original"
        self.custom_palettes = {}
        self.palette_pending = None  # request id, time, catalog operation?
        self.palette_notice = ""
        self.palette_notice_error = False
        self.swatches = {}
        root.title("Wavefield Settings")
        root.geometry("800x700")
        root.minsize(650,480)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=FG, font=("Sans",10),
                        borderwidth=0, relief="flat", focuscolor=ACCENT)
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Muted.TLabel", foreground=MUTED, font=("Sans",9))
        style.configure("Error.TLabel", foreground="#ff988e", font=("Sans",9))
        style.configure("Heading.TLabel", font=("Sans",21,"bold"))
        style.configure("Section.TLabel", font=("Sans",12,"bold"))
        style.configure("Accent.TLabel", foreground=ACCENT, font=("Sans",10,"bold"))
        style.configure("TButton", background=PANEL, foreground=FG, padding=(12,9),
                        borderwidth=0, relief="flat", bordercolor=PANEL,
                        lightcolor=PANEL,darkcolor=PANEL)
        style.map("TButton", background=[("active","#2a4050"),("pressed","#365568")],
                  foreground=[("disabled",MUTED)])
        style.configure("Primary.TButton", background="#226c80", foreground="#ffffff",
                        bordercolor="#226c80",lightcolor="#226c80",darkcolor="#226c80")
        style.map("Primary.TButton", background=[("active","#33879c"),("pressed","#215c70")])
        style.configure("TCheckbutton", background=BG, foreground=FG,padding=(0,8),
                        indicatorcolor=PANEL, indicatorbackground=PANEL)
        style.map("TCheckbutton", background=[("active",BG)],
                  indicatorcolor=[("selected",ACCENT)],foreground=[("disabled",MUTED)])
        style.configure("TCombobox", fieldbackground=PANEL, background=PANEL,
                        foreground=FG, arrowcolor=ACCENT, padding=8,
                        bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
        style.map("TCombobox",fieldbackground=[("readonly",PANEL)],foreground=[("readonly",FG)],
                  selectbackground=[("readonly",PANEL)],selectforeground=[("readonly",FG)])
        root.option_add("*TCombobox*Listbox.background",PANEL)
        root.option_add("*TCombobox*Listbox.foreground",FG)
        root.option_add("*TCombobox*Listbox.selectBackground","#345c70")
        style.configure("Horizontal.TScale",background=ACCENT,troughcolor=PANEL,
                        lightcolor=ACCENT,darkcolor=ACCENT,sliderlength=21,borderwidth=0)
        style.configure("Vertical.TScrollbar",background=PANEL,troughcolor=BG,
                        bordercolor=BG,arrowcolor=MUTED,lightcolor=PANEL,darkcolor=PANEL)
        style.configure("TSeparator",background=LINE)

        # Persistent sidebar and footer; only the current page scrolls.
        body = tk.Frame(root,bg=BG)
        body.pack(fill="both",expand=True)
        sidebar = tk.Frame(body,bg=SIDEBAR,width=184)
        sidebar.pack(side="left",fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar,text="Wavefield",bg=SIDEBAR,fg=FG,font=("Sans",18,"bold"),
                 anchor="w").pack(fill="x",padx=16,pady=(25,0))
        self.version = tk.Label(sidebar,text="",bg=SIDEBAR,fg=MUTED,font=("Sans",9),anchor="w")
        self.version.pack(fill="x",padx=17,pady=(3,26))
        self.nav = {}
        self.pages = {}
        for key,label in (("general","Display & audio"),("effects","Visual effects"),
                          ("rotation","Rotation"),("colors","Color palette"),("render","Rendering")):
            btn = tk.Button(sidebar,text=label,anchor="w",font=("Sans",10,"bold"),bd=0,
                            relief="flat",highlightthickness=0,bg=SIDEBAR,fg=MUTED,
                            activebackground=PANEL,activeforeground=FG,padx=13,pady=12,
                            command=lambda k=key:self.show_page(k))
            btn.pack(fill="x",padx=10,pady=2)
            self.nav[key] = btn
        tk.Label(sidebar,text="Tab  Settings   ·   F11  Fullscreen",bg=SIDEBAR,fg=MUTED,
                 font=("Sans",8),wraplength=150,justify="left",anchor="w").pack(
                     side="bottom",fill="x",padx=16,pady=18)

        pane = ttk.Frame(body)
        pane.pack(side="left",fill="both",expand=True)
        self.canvas = tk.Canvas(pane,bg=BG,bd=0,highlightthickness=0)
        scrollbar = ttk.Scrollbar(pane,orient="vertical",command=self.canvas.yview)
        scrollbar.pack(side="right",fill="y")
        self.canvas.pack(side="left",fill="both",expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.page_host = ttk.Frame(self.canvas,padding=(24,21,22,20))
        self.page_id = self.canvas.create_window(0,0,anchor="nw",window=self.page_host)
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.page_id,width=e.width))
        self.page_host.bind("<Configure>",lambda _:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        root.bind_all("<Button-4>",lambda e:self.scroll(e,-3))
        root.bind_all("<Button-5>",lambda e:self.scroll(e,3))
        root.bind_all("<MouseWheel>",lambda e:self.scroll(e,-max(1,abs(e.delta)//120)*3 if e.delta>0 else max(1,abs(e.delta)//120)*3))
        for key,title in (("general","Display & audio"),("effects","Visual effects"),
                          ("rotation","Rotation"),("colors","Color palette"),("render","Rendering")):
            page=ttk.Frame(self.page_host)
            self.pages[key]=page
            ttk.Label(page,text=title,style="Heading.TLabel").pack(anchor="w",pady=(0,20))

        general=self.pages["general"]
        display=self.section(general,"Display")
        ttk.Label(display,text="Fullscreen target").pack(anchor="w",pady=(0,7))
        self.display_var = tk.StringVar()
        self.display_combo = ttk.Combobox(display,textvariable=self.display_var,state="readonly",width=1)
        self.display_combo.pack(fill="x")
        self.display_combo.bind("<<ComboboxSelected>>",self.on_display)
        actions = ttk.Frame(display)
        actions.pack(fill="x",pady=(10,4))
        self.full_button=ttk.Button(actions,text="Go fullscreen",style="Primary.TButton",
                                    command=lambda:self.send("fullscreen"))
        self.full_button.pack(side="left",fill="x",expand=True,padx=(0,6))
        ttk.Button(actions,text="Return to window",command=lambda:self.send("windowed")).pack(side="left",fill="x",expand=True)
        self.display_status=ttk.Label(display,text="",style="Muted.TLabel",wraplength=365)
        self.display_status.pack(anchor="w",pady=(4,0))

        audio=self.section(general,"Audio input")
        self.input_var=tk.StringVar()
        self.input_combo=ttk.Combobox(audio,textvariable=self.input_var,state="readonly",width=1)
        self.input_combo.pack(fill="x")
        self.input_combo.bind("<<ComboboxSelected>>",self.on_audio)
        audio_actions=ttk.Frame(audio)
        audio_actions.pack(fill="x",pady=(10,4))
        self.refresh_button=ttk.Button(audio_actions,text="Refresh sources",command=self.refresh_sources)
        self.refresh_button.pack(side="left",padx=(0,6))
        ttk.Button(audio_actions,text="Retry input",command=lambda:self.send("retry_audio")).pack(side="left")
        self.audio_status=ttk.Label(audio,text="",style="Muted.TLabel",wraplength=365)
        self.audio_status.pack(anchor="w",pady=(4,0))
        self.source_status=ttk.Label(audio,text="",style="Muted.TLabel",wraplength=365)
        self.source_status.pack(anchor="w")
        # Only displayed when the renderer reports a missing Snap plug.
        self.permission_frame=ttk.Frame(audio)
        ttk.Label(self.permission_frame,text="Audio permission",
                  style="Accent.TLabel").pack(anchor="w",pady=(3,4))
        ttk.Label(self.permission_frame,text="Run this command in Terminal, then select Retry input.",
                  wraplength=365,style="Muted.TLabel").pack(anchor="w")
        self.permission_command=tk.StringVar()
        ttk.Entry(self.permission_frame,textvariable=self.permission_command,
                  state="readonly",font=("Monospace",9)).pack(fill="x",pady=(5,5))
        self.permission_copy=ttk.Button(self.permission_frame,text="Copy command",
                                        command=self.copy_permission_command)
        self.permission_copy.pack(anchor="w")
        playback=self.section(general,"Playback")
        row=ttk.Frame(playback); row.pack(fill="x")
        self.pause_button=ttk.Button(row,text="Pause animation",command=lambda:self.send("pause"))
        self.pause_button.pack(side="left",fill="x",expand=True,padx=(0,6))
        ttk.Button(row,text="Test full spin",command=lambda:self.send("spin")).pack(side="left",fill="x",expand=True)

        visuals=self.pages["effects"]
        geometry=self.section(visuals,"Grid geometry")
        self.geometry_var=tk.StringVar(value="Flat")
        self.geometry_combo=ttk.Combobox(geometry,textvariable=self.geometry_var,
                                        values=tuple(GEOMETRY_LABELS.values()),state="disabled",width=1)
        self.geometry_combo.pack(fill="x")
        self.geometry_combo.bind("<<ComboboxSelected>>",self.on_geometry)
        self.geometry_status=ttk.Label(geometry,text="Press C to cycle geometries.",
                                      style="Muted.TLabel",wraplength=365)
        self.geometry_status.pack(anchor="w",pady=(6,0))
        eframe=self.section(visuals,"Visible effects")
        for key,label in EFFECTS.items():
            row=ttk.Frame(eframe)
            row.pack(fill="x",pady=3)
            title=ttk.Frame(row)
            title.pack(side="left",fill="x",expand=True,anchor="w")
            ttk.Label(title,text=label).pack(anchor="w")
            note=ttk.Label(title,text="",style="Muted.TLabel")
            self.effect_notes[key]=note
            button=tk.Button(row,text="—",width=9,font=("Sans",10,"bold"),
                             bd=0,relief="flat",highlightthickness=1,
                             highlightbackground=LINE,pady=6,
                             bg=PANEL,fg=MUTED,activebackground="#2a4050",
                             activeforeground=FG,state="disabled",
                             command=lambda k=key:self.toggle_effect(k))
            button.pack(side="right")
            self.effect_buttons[key]=button
        self.effects_status=ttk.Label(visuals,text="Connecting to visualizer…",
                                      style="Muted.TLabel",wraplength=365,justify="left")
        self.effects_status.pack(anchor="w",pady=8)

        rotation=self.pages["rotation"]
        timing=self.section(rotation,"Rotation frequency")
        ttk.Label(timing,text="Minimum rest between full spins").pack(anchor="w")
        self.rotation_slider(timing,"spin_rest",SPIN_REST_DEFAULT,*SPIN_REST_RANGE,
                             "More frequent","Less frequent")
        ttk.Label(timing,text="Music still triggers each spin. At 0 seconds, no minimum rest is enforced.",
                  style="Muted.TLabel",wraplength=365,justify="left").pack(anchor="w",pady=(10,0))
        speed=self.section(rotation,"Rotation speed")
        ttk.Label(speed,text="Full-spin speed multiplier").pack(anchor="w")
        self.rotation_slider(speed,"spin_speed",SPIN_SPEED_DEFAULT,*SPIN_SPEED_RANGE,
                             "0.5× slower","2.0× faster")
        ttk.Label(speed,text="The speed still responds to music intensity. Changes ease into an active spin.",
                  style="Muted.TLabel",wraplength=365,justify="left").pack(anchor="w",pady=(10,0))
        actions=self.section(rotation,"Preview")
        self.rotation_status=ttk.Label(actions,text="Connecting to visualizer…",
                                      style="Muted.TLabel",wraplength=365,justify="left")
        self.rotation_status.pack(anchor="w",pady=(0,12))
        row=ttk.Frame(actions)
        row.pack(fill="x")
        self.rotation_test=ttk.Button(row,text="Test full spin",style="Primary.TButton",
                                      command=lambda:self.send("spin"),state="disabled")
        self.rotation_test.pack(side="left",padx=(0,6))
        ttk.Button(row,text="Reset rotation timing",command=self.reset_rotation).pack(side="left")

        colors=self.pages["colors"]
        preset=self.section(colors,"Palette")
        self.preset_var=tk.StringVar(value="Original")
        self.preset_combo=ttk.Combobox(preset,textvariable=self.preset_var,
                                       values=tuple(PALETTE_PRESETS),state="disabled",width=1)
        self.preset_combo.pack(fill="x")
        self.preset_combo.bind("<<ComboboxSelected>>",self.on_preset)
        self.palette_buttons={}
        actions=ttk.Frame(preset)
        actions.pack(fill="x",pady=(9,0))
        for key,label,command in (("save","Save as…",self.save_palette_as),
                                  ("update","Update",self.update_saved_palette),
                                  ("rename","Rename…",self.rename_saved_palette),
                                  ("delete","Delete…",self.delete_saved_palette)):
            button=ttk.Button(actions,text=label,state="disabled",command=command,
                              style="Primary.TButton" if key=="save" else "TButton")
            button.grid(row=0,column=len(self.palette_buttons),sticky="ew",padx=(0,5))
            actions.columnconfigure(len(self.palette_buttons),weight=1)
            self.palette_buttons[key]=button
        sharing=ttk.Frame(preset)
        sharing.pack(fill="x",pady=(7,0))
        for i,(key,label,command) in enumerate((
                ("import","Import…",self.import_palette_file),
                ("export","Export palette…",self.export_current_palette),
                ("export_all","Export all…",self.export_saved_palettes))):
            button=ttk.Button(sharing,text=label,state="disabled",command=command)
            button.grid(row=0,column=i,sticky="ew",padx=(0,5))
            sharing.columnconfigure(i,weight=1)
            self.palette_buttons[key]=button
        self.palette_status=ttk.Label(preset,text="Connecting to visualizer…",style="Muted.TLabel",
                                      wraplength=365,justify="left")
        self.palette_status.pack(anchor="w",pady=(8,0))
        self.preview=tk.Canvas(preset,bg=BG,bd=0,highlightthickness=0,height=58)
        self.preview.pack(fill="x",pady=(10,0))
        self.preview.bind("<Configure>",lambda _:self.draw_palette_preview())
        tone=self.section(colors,"Waveform & terrain")
        self.color_row(tone,"wave","Waveform glow")
        self.color_row(tone,"grid","Grid terrain")
        bands=self.section(colors,"Spectrum colors")
        for k,label in zip(BAND_KEYS,BAND_LABELS):
            self.color_row(bands,k,label)
        ttk.Label(bands,text="Band colors apply to sparks, bursts, afterglow and motes. Changes apply while the animation is running.",
                  style="Muted.TLabel",wraplength=365,justify="left").pack(anchor="w",pady=(10,8))
        ttk.Button(bands,text="Restore original palette",
                   command=lambda:self.request_palette("palette_load","Original")).pack(anchor="w")

        performance=self.pages["render"]
        gain=self.section(performance,"Waveform sensitivity")
        self.gain_var=tk.DoubleVar(value=1.0)
        self.gain_label=ttk.Label(gain,text="1.00×",style="Accent.TLabel")
        self.gain_label.pack(anchor="e")
        ttk.Scale(gain,from_=.15,to=2.5,variable=self.gain_var,orient="horizontal",command=self.on_gain).pack(fill="x")
        limits=ttk.Frame(gain); limits.pack(fill="x",pady=(3,0))
        ttk.Label(limits,text="0.15×",style="Muted.TLabel").pack(side="left")
        ttk.Label(limits,text="2.50×",style="Muted.TLabel").pack(side="right")
        quality=self.section(performance,"Performance")
        ttk.Label(quality,text="Internal render height").pack(anchor="w",pady=(0,7))
        self.height_var=tk.StringVar()
        self.height_combo=ttk.Combobox(quality,textvariable=self.height_var,values=[f"{h}p" for h in RENDER_HEIGHTS],state="readonly",width=1)
        self.height_combo.pack(fill="x")
        self.height_combo.bind("<<ComboboxSelected>>",lambda _:self.set_value("render_height",int(self.height_var.get()[:-1])))
        ttk.Label(quality,text="Frame rate limit").pack(anchor="w",pady=(14,7))
        self.fps_var=tk.StringVar()
        self.fps_combo=ttk.Combobox(quality,textvariable=self.fps_var,values=[f"{f} FPS" for f in FPS_OPTIONS],state="readonly",width=1)
        self.fps_combo.pack(fill="x")
        self.fps_combo.bind("<<ComboboxSelected>>",lambda _:self.set_value("fps",int(self.fps_var.get().split()[0])))
        ttk.Label(quality,text="Lower the internal resolution to reduce GPU load at fullscreen.",
                  style="Muted.TLabel",wraplength=365).pack(anchor="w",pady=(12,0))

        ttk.Separator(root).pack(fill="x")
        footer=ttk.Frame(root,padding=(16,10,16,12))
        footer.pack(fill="x")
        self.stats=ttk.Label(footer,text="Connecting to visualizer…",style="Muted.TLabel")
        self.stats.pack(anchor="w",pady=(0,6))
        self.save_status=ttk.Label(footer,text="",style="Muted.TLabel",wraplength=570)
        self.save_status.pack(anchor="w")
        bottom=ttk.Frame(footer); bottom.pack(fill="x")
        ttk.Button(bottom,text="Reset defaults",command=self.reset_defaults).pack(side="left")
        ttk.Button(bottom,text="Quit Wavefield",command=lambda:self.send("quit")).pack(side="left",padx=6)
        ttk.Button(bottom,text="Close settings",style="Primary.TButton",command=root.destroy).pack(side="right")
        self.show_page("general")
        self.refresh_sources()
        self.rebuild_sources()
        threading.Thread(target=self.read_parent,daemon=True).start()
        root.after(60,self.poll)

    def section(self,parent,title):
        if len(parent.winfo_children()) > 1:
            ttk.Separator(parent).pack(fill="x",pady=(2,17))
        ttk.Label(parent,text=title,style="Section.TLabel").pack(anchor="w",pady=(0,10))
        frame=ttk.Frame(parent)
        frame.pack(fill="x",pady=(0,17))
        return frame

    def show_page(self,key):
        for name,page in self.pages.items():
            page.pack_forget()
            self.nav[name].configure(bg="#263e4d" if name==key else SIDEBAR,
                                     fg=ACCENT if name==key else MUTED)
        self.pages[key].pack(fill="both",expand=True)
        self.root.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(0)

    def scroll(self,event,units):
        # Do not steal wheel input from combo-box popups or the fixed sidebar.
        widget=self.root.winfo_containing(event.x_root,event.y_root)
        while widget is not None:
            if widget==self.canvas:
                self.canvas.yview_scroll(units,"units")
                return "break"
            widget=getattr(widget,"master",None)

    def color_row(self,parent,key,label):
        row=ttk.Frame(parent)
        row.pack(fill="x",pady=3)
        ttk.Label(row,text=label).pack(side="left",fill="x",expand=True)
        button=tk.Button(row,text=self.palette[key],font=("Monospace",10,"bold"),width=12,
                         relief="flat",bd=0,highlightthickness=0,pady=6,cursor="hand2",
                         command=lambda k=key,l=label:self.choose_color(k,l))
        button.pack(side="right")
        self.swatches[key]=button
        self.paint_swatch(key)

    def paint_swatch(self,key):
        color=self.palette[key]
        r,g,b=(int(color[i:i+2],16) for i in (1,3,5))
        fg="#101820" if .299*r+.587*g+.114*b>145 else "#ffffff"
        self.swatches[key].configure(text=color,bg=color,fg=fg,activebackground=color,activeforeground=fg)

    def draw_palette_preview(self):
        c=self.preview
        c.delete("all")
        w=max(1,c.winfo_width())
        # Show the actual palette anchor interpolation, with the extended bass range.
        stops=(4,9,14,18,20)
        for x in range(0,w,2):
            lane=20*x/max(1,w-1)
            i=next((i for i,s in enumerate(stops) if lane<=s),4)
            j=max(0,i-1)
            f=0 if i==j else (lane-stops[j])/(stops[i]-stops[j])
            a,b=self.palette[BAND_KEYS[j]],self.palette[BAND_KEYS[i]]
            rgb=[round(int(a[k:k+2],16)*(1-f)+int(b[k:k+2],16)*f) for k in (1,3,5)]
            c.create_rectangle(x,31,min(x+2,w),55,fill="#%02x%02x%02x"%tuple(rgb),outline="")
        c.create_rectangle(0,0,w,26,fill="#0a1016",outline="")
        for x in range(0,w,24):
            c.create_line(x,0,x+12,26,fill=self.palette["grid"])
        c.create_line(0,14,w*.18,11,w*.32,18,w*.46,7,w*.62,18,w*.80,10,w,15,
                      fill=self.palette["wave"],width=2,smooth=True)

    def update_palette(self,palette):
        if palette==self.palette and self.preview.find_all():
            return
        self.palette=palette.copy()
        for k in self.swatches:
            self.paint_swatch(k)
        self.draw_palette_preview()

    def palette_base(self):
        return PALETTE_PRESETS.get(self.palette_name,self.custom_palettes.get(self.palette_name))

    def refresh_palette_controls(self):
        cfg=self.state.get("settings")
        if not cfg:
            return
        pending=self.palette_pending
        confirmed=False
        if pending and self.state.get("settings_ack",0)>=pending[0]:
            if pending[2] and self.state.get("palette_ack",0)==pending[0]:
                self.palette_notice=self.state.get("palette_message","")
                self.palette_notice_error=self.state.get("palette_error",False)
            self.palette_pending=pending=None
            confirmed=True
        waiting=pending is not None
        busy=waiting and pending[2]
        if not waiting:
            if not confirmed and (self.palette_name!=cfg.get("palette_name","") or
                                  self.palette!=cfg.get("palette",default_palette())):
                self.palette_notice=""
                self.palette_notice_error=False
            self.custom_palettes=cfg.get("custom_palettes",{}).copy()
            self.palette_name=cfg.get("palette_name","")
            self.update_palette(cfg.get("palette",default_palette()))
        names=(*PALETTE_PRESETS,*sorted(self.custom_palettes,key=str.casefold),CUSTOM_PALETTE_LABEL)
        self.preset_combo.configure(values=names,state="disabled" if busy else "readonly")
        selected=self.palette_name or CUSTOM_PALETTE_LABEL
        if self.preset_var.get()!=selected:
            self.preset_var.set(selected)
        custom=self.palette_name in self.custom_palettes
        changed=self.palette_base()!=self.palette
        self.palette_buttons["save"].configure(state="disabled" if busy else "normal")
        for key in ("import","export"):
            self.palette_buttons[key].configure(state="disabled" if busy else "normal")
        self.palette_buttons["export_all"].configure(state="normal" if self.custom_palettes and not busy else "disabled")
        self.palette_buttons["update"].configure(state="normal" if custom and changed and not busy else "disabled")
        for key in ("rename","delete"):
            self.palette_buttons[key].configure(state="normal" if custom and not busy else "disabled")
        for button in self.swatches.values():
            button.configure(state="disabled" if busy else "normal")
        if waiting and time.monotonic()-pending[1]>3:
            status="No confirmation yet. Make sure the visualizer is running."
        elif waiting:
            status="Applying palette change…" if busy else "Applying colors…"
        elif self.palette_notice:
            status=self.palette_notice
        elif not self.palette_name:
            status="Current colors are unnamed — Save as to keep them."
        elif changed:
            status="Modified colors — save as a named palette." if not custom else "Modified colors — Update or Save as."
        elif custom:
            status="Saved custom palette."
        elif self.palette_name:
            status="Built-in preset."
        else:
            status="Current colors are unnamed."
        self.palette_status.configure(text=status,style="Error.TLabel" if self.palette_notice_error and not waiting else "Muted.TLabel")

    def request_palette(self,action,name=None,**kwargs):
        if not self.state.get("settings") or (self.palette_pending and self.palette_pending[2]):
            return
        self.effect_request_id+=1
        request_id=self.effect_request_id
        self.palette_pending=(request_id,time.monotonic(),True)
        self.palette_notice=""
        self.palette_notice_error=False
        self.send(action,name=name,request_id=request_id,**kwargs)
        self.refresh_palette_controls()

    def apply_palette(self,patch):
        if not self.state.get("settings") or (self.palette_pending and self.palette_pending[2]):
            return
        self.update_palette({**self.palette,**patch})
        self.palette_notice=""
        self.palette_notice_error=False
        self.effect_request_id+=1
        self.palette_pending=(self.effect_request_id,time.monotonic(),False)
        self.send("set",settings={"palette":patch},request_id=self.effect_request_id)
        self.refresh_palette_controls()

    def on_preset(self,_):
        name=self.preset_var.get()
        # Keep the selection confirmed by the renderer; the preview updates
        # only when the load operation is acknowledged.
        self.request_palette("palette_load","" if name==CUSTOM_PALETTE_LABEL else name)

    def choose_color(self,key,label):
        if not self.state.get("settings"):
            return
        _,color=colorchooser.askcolor(color=self.palette[key],title=label,parent=self.root)
        if color:
            self.apply_palette({key:color.upper()})

    def ask_palette_name(self,title,prompt,initial=""):
        value=simpledialog.askstring(title,prompt,initialvalue=initial,parent=self.root)
        if value is None:
            return None
        try:
            return custom_palette_name(value)
        except ValueError as exc:
            messagebox.showerror(title,str(exc),parent=self.root)
            return None

    def save_palette_as(self):
        name=self.ask_palette_name("Save palette","Name your current colors:")
        if name is None:
            return
        existing=find_palette_name(self.custom_palettes,name)
        if existing and not messagebox.askyesno("Replace palette",f"Replace the saved palette “{existing}” with the current colors?",parent=self.root):
            return
        self.request_palette("palette_save",name,overwrite=existing is not None)

    def update_saved_palette(self):
        name=self.palette_name
        if name in self.custom_palettes and messagebox.askyesno(
                "Update palette",f"Replace “{name}” with the current colors?",parent=self.root):
            self.request_palette("palette_save",name,overwrite=True)

    def rename_saved_palette(self):
        name=self.palette_name
        if name not in self.custom_palettes:
            return
        new=self.ask_palette_name("Rename palette","New palette name:",name)
        if new is None:
            return
        existing=find_palette_name(self.custom_palettes,new)
        if existing and existing!=name:
            messagebox.showerror("Rename palette","A palette with that name already exists.",parent=self.root)
            return
        self.request_palette("palette_rename",name,new_name=new)

    def delete_saved_palette(self):
        name=self.palette_name
        if name in self.custom_palettes and messagebox.askyesno(
                "Delete palette",f"Delete “{name}”? The currently displayed colors will be kept.",parent=self.root):
            self.request_palette("palette_delete",name)

    def import_palette_file(self):
        if not self.state.get("settings") or (self.palette_pending and self.palette_pending[2]):
            return
        path=filedialog.askopenfilename(parent=self.root,title="Import Wavefield palettes",
                    filetypes=(("Wavefield palette JSON","*.json"),("All files","*")))
        if not path:
            return
        try:
            document=read_palette_file(path)
        except (OSError,ValueError) as exc:
            self.palette_notice=str(exc)
            self.palette_notice_error=True
            self.refresh_palette_controls()
            messagebox.showerror("Import palettes",str(exc),parent=self.root)
            return
        self.request_palette("palette_import",document=document)

    def export_palette_file(self,catalog,filename):
        if not catalog or not self.state.get("settings") or (self.palette_pending and self.palette_pending[2]):
            return
        path=filedialog.asksaveasfilename(parent=self.root,title="Export Wavefield palettes",
                    initialfile=filename,defaultextension=".json",
                    filetypes=(("Wavefield palette JSON","*.json"),("All files","*")),
                    confirmoverwrite=True)
        if not path:
            return
        try:
            write_palette_file(path,catalog)
        except (OSError,ValueError) as exc:
            self.palette_notice=str(exc)
            self.palette_notice_error=True
            self.refresh_palette_controls()
            messagebox.showerror("Export palettes",str(exc),parent=self.root)
            return
        self.palette_notice=f"Exported {len(catalog)} palette{'s' if len(catalog)!=1 else ''} to {Path(path).name}."
        self.palette_notice_error=False
        self.refresh_palette_controls()

    def export_current_palette(self):
        # Use the current visible colors even when not saved as a preset.
        name=self.palette_name or "Wavefield custom"
        filename="".join(c if c.isalnum() or c in "-_" else "-" for c in name).strip("-")
        self.export_palette_file({name:self.palette.copy()},f"{filename or 'wavefield'}-palette.json")

    def export_saved_palettes(self):
        self.export_palette_file({name:colors.copy() for name,colors in self.custom_palettes.items()},
                                 "wavefield-palettes.json")

    def reset_defaults(self):
        if messagebox.askyesno("Reset settings","Restore all Wavefield settings? Your saved custom palettes will be kept.",parent=self.root):
            self.send("reset")

    def read_parent(self):
        try:
            for line in sys.stdin:
                try:
                    self.inbox.put(json.loads(line))
                except ValueError:
                    pass
        finally:
            self.inbox.put(None)

    def send(self,action,**payload):
        try:
            print(json.dumps({"action":action,**payload},ensure_ascii=False),flush=True)
        except (BrokenPipeError,OSError):
            self.root.destroy()

    def set_value(self,key,value):
        if not self.updating:
            self.send("set",settings={key:value})

    def on_geometry(self,_=None):
        if self.updating or not self.state.get("settings"):
            return
        selected=next((key for key,label in GEOMETRY_LABELS.items()
                       if label==self.geometry_var.get()),None)
        if selected is None:
            return
        self.effect_request_id+=1
        self.geometry_pending=(self.effect_request_id,selected,time.monotonic())
        self.send("set",settings={"geometry":selected},request_id=self.effect_request_id)
        self.refresh_geometry_controls()

    def refresh_geometry_controls(self):
        cfg=self.state.get("settings")
        if not cfg:
            return
        pending=self.geometry_pending
        if pending and pending[0]<=self.state.get("settings_ack",0):
            self.geometry_pending=None
            pending=None
        selected=pending[1] if pending else cfg.get("geometry","flat")
        self.geometry_var.set(GEOMETRY_LABELS.get(selected,"Flat"))
        self.geometry_combo.configure(state="readonly")
        if pending:
            status="Waiting for renderer…" if time.monotonic()-pending[2]<=3 else "No confirmation yet; check that Wavefield is running."
        elif self.state.get("frame_pending"):
            status="Settings received — waiting for the next visible frame."
        else:
            status={
                "flat":"Flat plane", "thistledown":"Inside the tunnel",
                "vortex":"Spiraling, breathing tunnel",
                "helix":"Open, twisting ribbon",
                "fracture":"Beat-driven splitting panels",
                "event-horizon":"Radial gravity well",
            }.get(selected,"Flat plane")
            status+=" · Press C to cycle geometries."
        self.geometry_status.configure(text=status)

    def toggle_effect(self,key):
        if self.updating or not self.state.get("settings"):
            return
        # A fast second click should reverse the requested setting, not an
        # older periodic state snapshot still in the pipe.
        current=self.effect_pending.get(key,(0,self.state["settings"][key],0))[1]
        self.effect_request_id+=1
        request_id=self.effect_request_id
        self.effect_pending[key]=(request_id,not current,time.monotonic())
        self.send("set",settings={key:not current},request_id=request_id)
        self.refresh_effect_controls()

    def refresh_effect_controls(self):
        cfg=self.state.get("settings")
        if not cfg:
            return
        actual=self.state.get("effects",cfg)
        ack=self.state.get("settings_ack",0)
        timed_out=False
        for key,button in self.effect_buttons.items():
            pending=self.effect_pending.get(key)
            if pending and pending[0]<=ack:
                del self.effect_pending[key]
                pending=None
            waiting=pending is not None
            requested=pending[1] if waiting else cfg[key]
            note=""
            if waiting:
                timed_out |= time.monotonic()-pending[2]>3.
                note="Waiting for renderer"
                caption="ON…" if requested else "OFF…"
                color="#314758"
            elif requested and not actual.get(key,False):
                note="Requires grid terrain" if key=="pulses" or not cfg["grid"] else "Requires spectrum sparks"
                caption="ON"
                color="#314758"
            elif not requested and key=="twist" and self.state.get("spin_active"):
                note="Finishing current revolution"
                caption="OFF"
                color=PANEL
            else:
                caption="ON" if requested else "OFF"
                color="#226c80" if requested else PANEL
            button.configure(text=caption,bg=color,fg=FG if requested else MUTED,
                             activebackground="#345a6c",activeforeground=FG,state="normal")
            self.effect_notes[key].configure(text=note)
            if note:
                self.effect_notes[key].pack(anchor="w")
            else:
                self.effect_notes[key].pack_forget()
        if timed_out:
            status="No confirmation yet. Make sure the visualizer is still running."
        elif self.effect_pending:
            status="Applying changes…"
        elif self.state.get("frame_pending"):
            status="Settings received — waiting for the next visible frame."
        else:
            status="Effects applied to the visualizer."
        self.effects_status.configure(text=status)

    def rotation_slider(self,parent,key,default,low,high,left,right):
        var=tk.DoubleVar(value=default)
        self.rotation_vars[key]=var
        readout=ttk.Label(parent,text=self.rotation_text(key,default),style="Accent.TLabel")
        readout.pack(anchor="e")
        self.rotation_labels[key]=readout
        scale=ttk.Scale(parent,from_=low,to=high,variable=var,orient="horizontal",
                        command=lambda value,k=key:self.on_rotation_change(k,value),state="disabled")
        scale.pack(fill="x",pady=(4,0))
        self.rotation_scales[key]=scale
        ends=ttk.Frame(parent)
        ends.pack(fill="x",pady=(4,0))
        ttk.Label(ends,text=left,style="Muted.TLabel").pack(side="left")
        ttk.Label(ends,text=right,style="Muted.TLabel").pack(side="right")

    @staticmethod
    def rotation_value(key,value):
        if key=="spin_rest":
            return max(SPIN_REST_RANGE[0],min(SPIN_REST_RANGE[1],round(float(value))))
        return round(max(SPIN_SPEED_RANGE[0],min(SPIN_SPEED_RANGE[1],round(float(value)*20)/20)),2)

    @staticmethod
    def rotation_text(key,value):
        if key=="spin_rest":
            return f"{value:.0f} s" if value else "No minimum rest"
        lo,hi=SPIN_DURATION_RANGE
        return f"{value:.2f}×  ·  {lo/value:.1f}–{hi/value:.1f} s per spin"

    def on_rotation_change(self,key,value):
        if self.updating or not self.state.get("settings"):
            return
        value=self.rotation_value(key,value)
        self.rotation_labels[key].configure(text=self.rotation_text(key,value))
        if key in self.rotation_after:
            self.root.after_cancel(self.rotation_after.pop(key))
        def apply():
            self.rotation_after.pop(key,None)
            self.send_rotation({key:self.rotation_value(key,self.rotation_vars[key].get())})
        self.rotation_after[key]=self.root.after(120,apply)
        self.rotation_status.configure(text="Applying changes…")

    def send_rotation(self,patch):
        self.effect_request_id+=1  # shared sequence with effect toggles
        request_id=self.effect_request_id
        for key,value in patch.items():
            self.rotation_pending[key]=(request_id,value,time.monotonic())
        self.send("set",settings=patch,request_id=request_id)
        self.rotation_status.configure(text="Applying changes…")

    def reset_rotation(self):
        if not self.state.get("settings"):
            return
        for timer in self.rotation_after.values():
            self.root.after_cancel(timer)
        self.rotation_after.clear()
        patch={"spin_rest":SPIN_REST_DEFAULT,"spin_speed":SPIN_SPEED_DEFAULT}
        self.updating=True
        try:
            for key,value in patch.items():
                self.rotation_vars[key].set(value)
                self.rotation_labels[key].configure(text=self.rotation_text(key,value))
        finally:
            self.updating=False
        self.send_rotation(patch)

    def refresh_rotation_controls(self):
        cfg=self.state.get("settings")
        if not cfg:
            return
        ack=self.state.get("settings_ack",0)
        for key in self.rotation_vars:
            pending=self.rotation_pending.get(key)
            if pending and pending[0]<=ack:
                del self.rotation_pending[key]
                pending=None
            self.rotation_scales[key].configure(state="normal")
            # Never overwrite a drag or an unconfirmed edit with a stale heartbeat.
            if key in self.rotation_after or pending:
                continue
            value=cfg[key]
            self.rotation_vars[key].set(value)
            self.rotation_labels[key].configure(text=self.rotation_text(key,value))
        spinning=self.state.get("spin_active",False)
        paused=self.state.get("paused",False)
        enabled=cfg["twist"]
        self.rotation_test.configure(state="normal" if enabled and not spinning and not paused else "disabled")
        wait=self.state.get("spin_wait",0.)
        if any(time.monotonic()-item[2]>3. for item in self.rotation_pending.values()):
            status="No confirmation yet. Make sure the visualizer is still running."
        elif self.rotation_after or self.rotation_pending:
            status="Applying changes…"
        elif paused:
            status="Animation paused — resume playback to test rotation."
        elif spinning:
            status="Full rotation in progress."
        elif not enabled:
            status="Rotation disabled — enable Music-driven rotation in Visual effects."
        elif wait>0:
            status=f"Resting · {wait:.1f} s until the next automatic spin is eligible."
        else:
            status="Ready for the next musical accent."
        self.rotation_status.configure(text=status)

    def on_display(self,_):
        value=self.display_choices.get(self.display_var.get())
        if value is not None:
            self.set_value("target_display",value)

    def copy_permission_command(self):
        command=self.permission_command.get()
        if command:
            self.root.clipboard_clear()
            self.root.clipboard_append(command)
            self.permission_copy.configure(text="Copied ✓")
            self.root.after(1800,lambda:self.permission_copy.configure(text="Copy command"))

    def refresh_permission_controls(self):
        command=self.state.get("audio_permission_command","")
        if self.state.get("audio_permission_required") and command:
            self.permission_command.set(command)
            if not self.permission_frame.winfo_manager():
                self.permission_frame.pack(fill="x",pady=(8,0))
        else:
            self.permission_frame.pack_forget()
            self.permission_command.set("")

    def on_audio(self,_):
        choice=self.audio_choices.get(self.input_var.get())
        if choice is not None and not self.updating:
            self.send("set",settings={"audio_mode":choice[0],"source":choice[1]})

    def on_gain(self,value):
        self.gain_label.configure(text=f"{float(value):.2f}×")
        if self.updating:
            return
        if self.gain_after is not None:
            self.root.after_cancel(self.gain_after)
        def apply():
            self.gain_after=None
            self.set_value("gain",round(self.gain_var.get(),2))
        self.gain_after=self.root.after(100,apply)

    def refresh_sources(self):
        if self.refreshing:
            return
        self.refreshing=True
        self.refresh_button.configure(state="disabled")
        self.source_status.configure(text="Scanning audio sources…")
        def worker():
            self.source_results.put(list_audio_sources())
        threading.Thread(target=worker,daemon=True).start()

    def rebuild_sources(self):
        choices={"Default system output":("system",""),"Synthetic demo (no audio capture)":("demo","")}
        for source in self.sources:
            label=("Output monitor — " if source["monitor"] else "Input — ")+source["description"]
            if label in choices:
                label += " ("+source["name"]+")"
            choices[label]=("source",source["name"])
        cfg=self.state.get("settings",{})
        selected=(cfg.get("audio_mode","system"),cfg.get("source","") if cfg.get("audio_mode")=="source" else "")
        if selected[0]=="source" and selected not in choices.values():
            choices["Unavailable — "+selected[1]]=selected
        temporary_label="Temporary demo — audio permission needed"
        if self.state.get("audio_permission_demo"):
            choices[temporary_label]=None
        self.audio_choices=choices
        self.input_combo.configure(values=list(choices))
        self.input_var.set(temporary_label if self.state.get("audio_permission_demo") else
                           next((k for k,v in choices.items() if v==selected),"Default system output"))

    def update_state(self,state):
        if not isinstance(state,dict) or state.get("type")!="state":
            return
        self.state=state
        cfg=state["settings"]
        self.updating=True
        try:
            displays={"Automatic — largest display":-1}
            for i,(w,h) in enumerate(state.get("displays",[])):
                displays[f"Display {i+1} — {w} × {h}"]=i
            selected=cfg.get("target_display",-1)
            if selected not in displays.values():
                displays[f"Disconnected display {selected+1} (automatic fallback)"]=selected
            self.display_choices=displays
            self.display_combo.configure(values=list(displays))
            self.display_var.set(next(k for k,v in displays.items() if v==selected))
            actual=state.get("actual_display",0)+1
            mode="Fullscreen" if state.get("fullscreen") else "Windowed"
            self.display_status.configure(text=state.get("display_status") or f"{mode} on display {actual}")
            self.full_button.configure(state="disabled" if state.get("moving") else "normal")
            self.rebuild_sources()
            self.audio_status.configure(text=state.get("audio_status",""))
            self.refresh_permission_controls()
            self.refresh_geometry_controls()
            self.refresh_effect_controls()
            self.refresh_rotation_controls()
            if self.gain_after is None:
                self.gain_var.set(cfg["gain"])
                self.gain_label.configure(text=f'{cfg["gain"]:.2f}×')
            self.refresh_palette_controls()
            self.height_var.set(f'{cfg["render_height"]}p')
            fps=cfg["fps"]
            self.fps_combo.configure(values=sorted({f"{n} FPS" for n in (*FPS_OPTIONS,fps)},key=lambda x:int(x.split()[0])))
            self.fps_var.set(f"{fps} FPS")
            self.pause_button.configure(text="Resume animation" if state.get("paused") else "Pause animation")
            sz=state.get("render_size",[0,0])
            self.stats.configure(text=f'{state.get("fps",0):.1f} FPS  ·  {sz[0]} × {sz[1]} render  ·  {state.get("spin_count",0)} spins')
            self.version.configure(text=f'v{state.get("version","")}')
            self.save_status.configure(text=state.get("save_status",""))
            if state.get("raise_window"):
                self.root.deiconify()
                self.root.lift()
                self.root.focus_force()
        finally:
            self.updating=False

    def poll(self):
        while True:
            try:
                state=self.inbox.get_nowait()
            except queue.Empty:
                break
            if state is None:
                self.root.destroy()
                return
            self.update_state(state)
        while True:
            try:
                items,status=self.source_results.get_nowait()
            except queue.Empty:
                break
            self.sources=items
            self.source_status.configure(text=status)
            self.refreshing=False
            self.refresh_button.configure(state="normal")
            self.updating=True
            self.rebuild_sources()
            self.updating=False
        if self.geometry_pending:
            self.refresh_geometry_controls()
        if self.effect_pending:
            self.refresh_effect_controls()
        if self.palette_pending:
            self.refresh_palette_controls()
        if self.rotation_pending:
            self.updating=True
            try:
                self.refresh_rotation_controls()
            finally:
                self.updating=False
        self.root.after(60,self.poll)

def main():
    root=tk.Tk(className=APP_WM_CLASS)
    try:
        icons = [tk.PhotoImage(master=root, file=str(path))
                 for size in (32,48,64,128) if (path := icon_path(size)) is not None]
        if icons:
            root.iconphoto(True, *icons)
    except (tk.TclError,OSError) as exc:
        print(f"Settings icon unavailable: {exc}",file=sys.stderr,flush=True)
    SettingsWindow(root)
    root.mainloop()

if __name__=="__main__":
    main()
