"""Facturacion Canopolis - reemplazo de Monica 8.5 (primera entrega)."""
import os, sys, datetime, traceback, subprocess
import json
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

# Todas las ventanas se pueden minimizar y salen en la barra de Windows: sin "transient" (que quita el botón de
# minimizar y las esconde junto con la principal; con "Mostrar escritorio" o Windows+D luego no volvían a abrir).
tk.Wm.wm_transient = tk.Wm.transient = lambda self, master=None: None

from db import calc_itbis, DB, APP_NAME, con_carpeta_app, leer_ubicacion, guardar_ubicacion, migrar_viejas, crear_subcarpetas, SUB, TIPOS, TIPOS_FACTURA, fmt_date, parse_date
from importer import import_backup
from contab import Contab
import ui_contab


def _centrar(w):
    """Deja la ventana en el centro de la pantalla (se usa en todas las ventanas al abrirse)."""
    try:
        w.update_idletasks()
        an, al = w.winfo_width(), w.winfo_height()
        if an <= 1 or al <= 1:
            an, al = w.winfo_reqwidth(), w.winfo_reqheight()
        x = max(0, (w.winfo_screenwidth() - an) // 2)
        y = max(0, (w.winfo_screenheight() - al) // 2 - 20)
        w.geometry(f"+{x}+{y}")
    except Exception:
        pass


_toplevel_init = tk.Toplevel.__init__
def _toplevel_centrado(self, *a, **k):
    _toplevel_init(self, *a, **k)
    self.after(1, lambda: _centrar(self))    # al abrir
    self.after(60, lambda: _centrar(self))   # otra vez cuando ya tiene su tamaño final
tk.Toplevel.__init__ = _toplevel_centrado
from pdf_factura import generar_factura, generar_conduce, generar_cotizacion, generar_nota, generar_recibo
import reportes
import costeo

VERSION = "1.96"
NOMBRE = "Diana"




def nombre_cobro(db, nro, nombre, monto, pid=None):
    """Cobro parcial: 'Pago parcial de factura N, X'. Cobro que salda una factura con cobros anteriores:
    'Pago final factura N, X'. Cobro completo de una vez: 'Cobro de factura N, X'."""
    t = db.leyenda_cobro(nro, monto, pid)
    c = f", {(nombre or '').strip()}" if (nombre or "").strip() else ""
    return {"parcial": f"Pago parcial de factura {nro}{c}", "final": f"Pago final factura {nro}{c}"}.get(t) or nombre_asiento("PAGO", nro, nombre)


def nombre_asiento(tipo, nro, nombre=""):
    """Nombre simple del asiento: 'Venta a X, factura 7313', 'Cobro de factura 7313, X', etc."""
    nombre = (nombre or "").strip()
    c = f", {nombre}" if nombre else ""
    return {"F": f"Venta a {nombre}, factura {nro}" if nombre else f"Venta, factura {nro}",
            "NC": f"Nota de crédito {nro}{c}", "ND": f"Nota de débito {nro}{c}", "O": f"Compra {nro}{c}",
            "G": f"Conduce {nro}{c}", "PAGO": f"Cobro de factura {nro}{c}",
            "APPAGO": f"Pago a suplidor, compra {nro}{c}"}.get(tipo, f"{tipo} {nro}{c}")

def quien_compra(nombre, vendedor):
    """Nombre para el asiento de una compra: si el proveedor es GENERICO y hay vendedor, va el vendedor;
    en cualquier otro caso va el nombre del proveedor."""
    nombre = (nombre or "").strip(); vendedor = (vendedor or "").strip()
    return vendedor if vendedor and nombre.upper().replace("É", "E") == "GENERICO" else nombre


def marcados_despues(db):
    """* = documento con 'Hacer después' (el documento o su cobro/pago). Devuelve (refs, facturas_con_cobro, compras_con_pago)."""
    try:
        refs = {r[0] for r in db.con.execute("SELECT ref FROM gl_despues")}
    except Exception:
        return set(), set(), set()
    fc = {r[0] for r in db.con.execute("SELECT nro FROM payments WHERE 'PAGO:'||id IN (SELECT ref FROM gl_despues)")}
    try:
        cp = {r[0] for r in db.con.execute("SELECT nro FROM ap_payments WHERE 'APPAGO:'||id IN (SELECT ref FROM gl_despues)")}
    except Exception:
        cp = set()
    return refs, fc, cp


def estrella(marca, nro):
    return f"*{nro}" if marca else nro

def _askyesno_si_no(title=None, message=None, **opts):
    """Pregunta con botones Sí / No (reemplaza el Yes/No de Windows)."""
    parent = opts.get("parent") or tk._default_root
    win = tk.Toplevel(parent)
    win.withdraw()
    win.title(title or "")
    win.resizable(False, False)
    try:
        if parent is not None and parent.winfo_viewable():
            win.transient(parent)
    except Exception:
        pass
    res = {"v": False}
    def responder(v):
        res["v"] = v
        win.destroy()
    cuerpo = ttk.Frame(win, padding=(18, 16, 18, 8))
    cuerpo.pack(fill="both", expand=True)
    try:
        ttk.Label(cuerpo, image="::tk::icons::question").grid(row=0, column=0, sticky="n", padx=(0, 12))
    except Exception:
        pass
    ttk.Label(cuerpo, text=message or "", justify="left", wraplength=460).grid(row=0, column=1, sticky="w")
    botones = ttk.Frame(win, padding=(18, 4, 18, 14))
    botones.pack(fill="x")
    b_no = ttk.Button(botones, text="No", width=10, command=lambda: responder(False))
    b_no.pack(side="right")
    b_si = ttk.Button(botones, text="Sí", width=10, command=lambda: responder(True))
    b_si.pack(side="right", padx=(0, 8))
    win.protocol("WM_DELETE_WINDOW", lambda: responder(False))
    win.bind("<Escape>", lambda e: responder(False))
    win.bind("<Return>", lambda e: responder(e.widget is not b_no))
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        if pw < 50 or ph < 50:
            raise ValueError
        x, y = px + (pw - w) // 2, py + (ph - h) // 3
    except Exception:
        x, y = (win.winfo_screenwidth() - w) // 2, (win.winfo_screenheight() - h) // 3
    win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
    win.deiconify()
    win.lift()
    win.attributes("-topmost", True)
    win.after(200, lambda: win.winfo_exists() and win.attributes("-topmost", False))
    try:
        win.bell()
    except Exception:
        pass
    b_si.focus_set()
    try:
        win.grab_set()
    except Exception:
        pass
    win.wait_window()
    return res["v"]


messagebox.askyesno = _askyesno_si_no
TERMINOS = ["Efectivo", "Transferencia/Cheque", "Tarjeta de crédito/débito", "15 Días", "30 Días", "45 Días", "60 Días", "Credito", "Otros"]
DIAS = {"15 Días": 15, "30 Días": 30, "45 Días": 45, "60 Días": 60, "Credito": 30}


# ---------------- utilidades ----------------
def sin_tildes(t):
    import unicodedata
    t = unicodedata.normalize("NFD", (t or "").lower())
    return " ".join("".join(ch for ch in t if unicodedata.category(ch) != "Mn").split())


def nombre_propio(t):
    """Nombres con la primera letra en mayúscula y el resto en minúscula, cuando vienen todo en mayúsculas o
    todo en minúsculas (si ya vienen mezclados se respetan)."""
    t = " ".join((t or "").split())
    if t and (t.isupper() or t.islower()):
        t = " ".join(w[:1].upper() + w[1:].lower() for w in t.split(" "))
    return t


def nombre_archivo(base):
    """Nombre de archivo válido en Windows: sin los caracteres que Windows no acepta."""
    for c in '\\/:*?"<>|':
        base = base.replace(c, "-")
    base = " ".join(base.split()).strip(" .") or "documento"
    return base[:150] + ".pdf"


def hoy_dmy():
    return datetime.date.today().strftime("%d-%m-%Y")


def dmy(s):
    d = parse_date(s) if isinstance(s, str) else s
    return d.strftime("%d/%m/%Y") if d else ""

def read_dmy(s):
    s = (s or "").strip()
    for f in ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, f).date()
        except ValueError:
            pass
    raise ValueError(f"Fecha no válida: '{s}'. Use DD/MM/AAAA")


class FechaEntry(ttk.Frame):
    """Fecha en tres casillas DD / MM / AAAA. DD y MM aceptan solo 2 digitos y AAAA 4;
    al completar una casilla pasa sola a la siguiente. Las / siempre se ven."""
    def __init__(self, parent, var):
        super().__init__(parent)
        self.var = var; self._sync = False
        self.vs = [tk.StringVar(), tk.StringVar(), tk.StringVar()]
        self.lens = (2, 2, 4); self.es = []
        for k, (v, n) in enumerate(zip(self.vs, self.lens)):
            if k: ttk.Label(self, text="/").pack(side="left")
            vc = (self.register(lambda P, n=n: P == "" or (P.isdigit() and len(P) <= n)), "%P")
            e = ttk.Entry(self, textvariable=v, width=n + 1, justify="center", validate="key", validatecommand=vc)
            e.pack(side="left"); self.es.append(e)
            e.bind("<FocusIn>", lambda ev, e=e: e.selection_range(0, "end"))
            e.bind("<KeyPress-BackSpace>", lambda ev, k=k: self._atras(k))
            e.bind("<<Paste>>", lambda ev: self._pegar())
            v.trace_add("write", lambda *a, k=k: self._cambio(k))
        self._desde_var()
        var.trace_add("write", lambda *a: self._desde_var())

    def _desde_var(self):
        if self._sync: return
        t = self.var.get().strip()
        try:
            p = read_dmy(t) if t else None
            partes = (f"{p.day:02d}", f"{p.month:02d}", f"{p.year:04d}") if p else ("", "", "")
        except ValueError:
            partes = ("", "", "")
        self._sync = True
        for v, x in zip(self.vs, partes): v.set(x)
        self._sync = False

    def _cambio(self, k):
        if self._sync: return
        d, m, a = (v.get() for v in self.vs)
        self._sync = True
        self.var.set(f"{d}/{m}/{a}" if (d or m or a) else "")
        self._sync = False
        if len(self.vs[k].get()) == self.lens[k] and k < 2 and self.focus_get() == self.es[k]:
            self.es[k + 1].focus_set(); self.es[k + 1].selection_range(0, "end")

    def _atras(self, k):
        e = self.es[k]
        if k and not self.vs[k].get() and not e.selection_present():
            p = self.es[k - 1]; p.focus_set(); p.icursor("end")
            self.vs[k - 1].set(self.vs[k - 1].get()[:-1]); return "break"
        return None

    def _pegar(self):
        try: dg = "".join(c for c in self.clipboard_get() if c.isdigit())[:8]
        except tk.TclError: return "break"
        self._sync = True
        self.vs[0].set(dg[:2]); self.vs[1].set(dg[2:4]); self.vs[2].set(dg[4:8])
        self._sync = False; self._cambio(2); return "break"

    def bind(self, seq=None, func=None, add=None):
        if seq == "<FocusOut>":
            for e in self.es: e.bind(seq, func, add)
            return
        return super().bind(seq, func, add)


def fecha_entry(parent, var, width=11):
    return FechaEntry(parent, var)

def pedir_fecha(parent, titulo, texto, inicial):
    """Ventana para escribir una fecha DD / MM / AAAA. OK o Enter acepta. Devuelve date o None."""
    top = tk.Toplevel(parent); top.title(titulo); top.transient(parent); top.grab_set(); top.resizable(False, False)
    v = tk.StringVar(value=inicial); res = {}
    ttk.Label(top, text=texto).pack(padx=14, pady=(12, 6))
    fe = FechaEntry(top, v); fe.pack(padx=14)
    def ok(*a):
        try:
            res["d"] = read_dmy(v.get())
        except ValueError as e:
            messagebox.showwarning("Fecha", str(e), parent=top); return
        top.destroy()
    bf = ttk.Frame(top); bf.pack(pady=10)
    ttk.Button(bf, text="OK", command=ok).pack(side="left", padx=6)
    ttk.Button(bf, text="Cancelar", command=top.destroy).pack(side="left", padx=6)
    top.bind("<Return>", ok); top.bind("<KP_Enter>", ok); top.bind("<Escape>", lambda e: top.destroy())
    try:
        fe.es[0].focus_set(); fe.es[0].select_range(0, "end")
    except Exception:
        pass
    top.wait_window()
    return res.get("d")

def pedir_hoy_o_fecha(parent, titulo):
    """Hoy (fecha del sistema) o Al DD / MM / AAAA. OK o Enter acepta. Devuelve date o None."""
    hoy = datetime.date.today()
    top = tk.Toplevel(parent); top.title(titulo); top.transient(parent); top.grab_set(); top.resizable(False, False)
    modo = tk.StringVar(value="hoy"); v = tk.StringVar(value=dmy(hoy)); res = {}
    fr = ttk.Frame(top); fr.pack(padx=14, pady=(12, 4), anchor="w")
    ttk.Radiobutton(fr, text=f"Hoy ({dmy(hoy)})", value="hoy", variable=modo).grid(row=0, column=0, sticky="w", pady=3)
    ttk.Radiobutton(fr, text="Al", value="al", variable=modo).grid(row=1, column=0, sticky="w", pady=3)
    fe = FechaEntry(fr, v); fe.grid(row=1, column=1, sticky="w", padx=6)
    for e in fe.es:
        e.bind("<FocusIn>", lambda ev: modo.set("al"), add="+")
    def ok(*a):
        if modo.get() == "hoy":
            res["d"] = hoy
        else:
            try:
                res["d"] = read_dmy(v.get())
            except ValueError as e:
                messagebox.showwarning("Fecha", str(e), parent=top); return
        top.destroy()
    bf = ttk.Frame(top); bf.pack(pady=10)
    ttk.Button(bf, text="OK", command=ok).pack(side="left", padx=6)
    ttk.Button(bf, text="Cancelar", command=top.destroy).pack(side="left", padx=6)
    top.bind("<Return>", ok); top.bind("<KP_Enter>", ok); top.bind("<Escape>", lambda e: top.destroy())
    top.focus_set()
    top.wait_window()
    return res.get("d")

def menu_edicion(root):
    """Clic derecho en cualquier casilla: Cortar, Copiar, Pegar, Borrar y Seleccionar todo."""
    m = tk.Menu(root, tearoff=0)
    def estado_editable(w):
        try:
            if hasattr(w, "instate") and (w.instate(["readonly"]) or w.instate(["disabled"])):
                return False
            return str(w.cget("state")) not in ("disabled", "readonly")
        except Exception:
            return True
    def hay_sel(w):
        try:
            if isinstance(w, tk.Text):
                return bool(w.tag_ranges("sel"))
            return w.selection_present()
        except Exception:
            return False
    def borrar(w):
        if isinstance(w, tk.Text):
            if w.tag_ranges("sel"): w.delete("sel.first", "sel.last")
            else: w.delete("1.0", "end")
        else:
            if w.selection_present(): w.delete("sel.first", "sel.last")
            else: w.delete(0, "end")
    def sel_todo(w):
        if isinstance(w, tk.Text):
            w.tag_add("sel", "1.0", "end-1c")
        else:
            w.selection_range(0, "end"); w.icursor("end")
    def mostrar(ev):
        w = ev.widget
        try:
            w.focus_set()
        except Exception:
            pass
        ed, sel = estado_editable(w), hay_sel(w)
        try:
            pegable = bool(root.clipboard_get())
        except Exception:
            pegable = False
        m.delete(0, "end")
        m.add_command(label="Cortar", state="normal" if ed and sel else "disabled", command=lambda: w.event_generate("<<Cut>>"))
        m.add_command(label="Copiar", state="normal" if sel else "disabled", command=lambda: w.event_generate("<<Copy>>"))
        m.add_command(label="Pegar", state="normal" if ed and pegable else "disabled", command=lambda: w.event_generate("<<Paste>>"))
        m.add_command(label="Borrar", state="normal" if ed else "disabled", command=lambda: borrar(w))
        m.add_separator()
        m.add_command(label="Seleccionar todo", command=lambda: sel_todo(w))
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()
        return "break"
    for clase in ("Entry", "TEntry", "TCombobox", "Text", "Spinbox", "TSpinbox"):
        root.bind_class(clase, "<Button-3>", mostrar, add="+")


def confirmar_existencias(db, lines, nro, titulo, parent=None, kind="F", doc="la factura"):
    """Avisa si algun producto no alcanza. Devuelve True si se puede seguir."""
    f = db.faltantes(lines, nro, kind)
    if not f:
        return True
    q = lambda n: f"{n:,.2f}".rstrip("0").rstrip(".")
    det = "\n".join(f"{c} {d}: hay {q(h)}, {doc} lleva {q(l)}, quedaría en {q(r)}" for c, d, h, l, r in f[:20])
    if len(f) > 20:
        det += f"\n... y {len(f) - 20} más"
    if kind == "F":   # prohibido facturar productos sin existencia o con existencia negativa
        messagebox.showwarning(titulo, "No se puede facturar: no hay existencia suficiente de:\n\n" + det +
                               "\n\nAjuste la existencia o quite esos productos de la factura.", parent=parent)
        return False
    return messagebox.askyesno(titulo, "No hay existencia suficiente de:\n\n" + det +
                               f"\n\n¿Crear {doc} de todos modos?", parent=parent)


def num(s, default=0.0):
    s = str(s).replace(",", "").strip()
    if not s:
        return default
    return float(s)

def m2(v):
    return f"{v:,.2f}"

def open_file(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass

ITBIS_OPC = ["0", "16", "18"]

def itbis_txt(v):
    try:
        return f"{float(v or 0):g}"
    except (TypeError, ValueError):
        return "0"

def tipo_nombre(t):
    return TIPOS.get(t, TIPOS[0])[0]


def menu_derecho(tv, parent, opciones):
    """Menu de clic derecho estilo Windows sobre la fila ya seleccionada con clic izquierdo."""
    mnu = tk.Menu(parent, tearoff=0)
    for t, cmd in opciones:
        mnu.add_command(label=t, command=cmd)
    mnu.add_separator()
    mnu.add_command(label="Cerrar", command=mnu.unpost)
    def abrir(ev):
        fila = tv.identify_row(ev.y)
        if not fila or fila not in tv.selection():
            return "break"
        try:
            mnu.tk_popup(ev.x_root, ev.y_root)
        finally:
            mnu.grab_release()
        return "break"
    tv.bind("<Button-3>", abrir)
    return mnu


class Picker(tk.Toplevel):
    """Ventana de busqueda: escribe para filtrar, doble clic o Enter para elegir."""
    def __init__(self, parent, title, cols, rows, widths=None, inicial=""):
        super().__init__(parent)
        self.title(title); self.result = None; self.rows = rows
        self.transient(parent); self.grab_set(); self.geometry("760x460")
        self.var = tk.StringVar(value=inicial)
        e = ttk.Entry(self, textvariable=self.var); e.pack(fill="x", padx=8, pady=6); e.focus_set()
        self.tv = ttk.Treeview(self, columns=cols, show="headings")
        for i, c in enumerate(cols):
            self.tv.heading(c, text=c); self.tv.column(c, width=(widths or [120]*len(cols))[i])
        self.tv.pack(fill="both", expand=True, padx=8)
        ttk.Button(self, text="Elegir", command=self.ok).pack(pady=6)
        self.var.trace_add("write", lambda *a: self.fill())
        self.tv.bind("<Double-1>", lambda e: self.ok())
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        e.bind("<Down>", lambda ev: (self.tv.focus_set(), self.tv.selection_set(self.tv.get_children()[:1])))
        self.fill(); self.wait_window()

    def fill(self):
        f = self.var.get().lower()
        self.tv.delete(*self.tv.get_children())
        for r in self.rows:
            if not f or f in " ".join(str(x) for x in r).lower():
                self.tv.insert("", "end", values=r)
        ch = self.tv.get_children()
        if ch: self.tv.selection_set(ch[0])

    def ok(self):
        sel = self.tv.selection()
        if sel:
            self.result = self.tv.item(sel[0], "values")
        self.destroy()


def form_dialog(parent, title, fields, values):
    """fields: list of (key, label, kind) kind in 'text','combo:a|b','num'. Returns dict or None."""
    top = tk.Toplevel(parent); top.title(title); top.transient(parent); top.grab_set()
    vars_ = {}; res = {}
    for i, (k, lab, kind) in enumerate(fields):
        ttk.Label(top, text=lab).grid(row=i, column=0, sticky="e", padx=6, pady=3)
        v = tk.StringVar(value=str(values.get(k, "") if values.get(k) is not None else ""))
        if kind.startswith("combo:"):
            w = ttk.Combobox(top, textvariable=v, values=kind[6:].split("|"), width=48)
        else:
            w = fecha_entry(top, v, 12) if kind == "date" else ttk.Entry(top, textvariable=v, width=50)
            if kind == "readonly": w.state(["readonly"])
        w.grid(row=i, column=1, sticky="w", padx=6, pady=3); vars_[k] = v
    def ok():
        for k, v in vars_.items(): res[k] = v.get().strip()
        top.destroy()
    bf = ttk.Frame(top); bf.grid(row=len(fields), column=0, columnspan=2, pady=8)
    ttk.Button(bf, text="Guardar", command=ok).pack(side="left", padx=6)
    ttk.Button(bf, text="Cancelar", command=top.destroy).pack(side="left", padx=6)
    top.wait_window()
    return res or None


KIND_NAME = {"F": "Factura", "Q": "Cotización", "G": "Conduce", "O": "Orden de compra",
             "NC": "Nota de crédito", "ND": "Nota de débito"}


SERVICIOS = {}   # servicios (no llevan inventario): código -> costo por unidad que le llegó del inventario por transferencia


def montos_doc(lines, discount=0):
    sub = round(sum(l["qty"] * l["price"] for l in lines), 2)
    itb = calc_itbis(lines, discount or 0)
    def de_inv(l):
        """Costo por unidad que sale del Inventario: todo en un producto normal; en un servicio, solo lo que
        le llegó del inventario por transferencia de costo."""
        code = (l.get("code") or "").strip(); c = l.get("cost") or 0
        return max(0, min(SERVICIOS[code], c)) if code in SERVICIOS else c
    return dict(sub=sub, desc=discount or 0, itb=itb, total=round(sub + itb - (discount or 0), 2),
                costo=round(sum(l["qty"] * de_inv(l) for l in lines), 2),
                costo_serv=round(sum(l["qty"] * ((l.get("cost") or 0) - de_inv(l)) for l in lines), 2),
                local=round(sum(l["qty"] * (l.get("cost_local") or 0) for l in lines), 2))


def info_documento(db, kind, nro, h, lines, discount=0, tipo=None, ncf=""):
    """Texto de referencia que se muestra arriba en la ventana de asiento (no llena montos)."""
    sub = round(sum(l["qty"] * l["price"] for l in lines), 2)
    itb = calc_itbis(lines, discount or 0)
    tot = round(sub + itb - (discount or 0), 2)
    costo = round(sum(l["qty"] * (l.get("cost") or 0) for l in lines), 2)
    nombre = h.get("name") or h.get("client") or ""
    txt = f"{KIND_NAME.get(kind, kind)} {nro}   {nombre}"
    if kind == "F":
        txt += "   VENTA LIBRE (sin comprobante)" if (tipo or 0) == 0 else f"   Con comprobante: {tipo_nombre(tipo)} {ncf or '(NCF al guardar)'}"
    gravado = round(sum(l["qty"] * l["price"] for l in lines if (l.get("itbis") or 0) > 0), 2)
    exento = round(sub - gravado, 2)
    txt += f"\nSubtotal {m2(sub)}" + (f"   Descuento {m2(discount)}" if discount else "")
    txt += f"   ITBIS {m2(itb)}" + ("  (exenta, sin ITBIS)" if itb == 0 else (f"  (gravado {m2(gravado)}, exento {m2(exento)})" if exento else ""))
    txt += f"   Total {m2(tot)}   Costo de la mercancía {m2(costo)}"
    return txt


def gen_doc(db, kind, nro, ruta):
    if kind == "G":
        return generar_conduce(db, nro, ruta)
    if kind in ("NC", "ND"):
        return generar_nota(db, kind, nro, ruta)
    return generar_cotizacion(db, kind, nro, ruta)

# ---------------- editor de factura / documentos ----------------
class InvoiceEditor(tk.Toplevel):
    def __init__(self, app, nro=None, kind="F", prefill=None, ref_invoice=0):
        super().__init__(app.root)
        self.app = app; self.db = app.db; self.saved = False; self.kind = kind; self.saved_nro = None
        self.ref_invoice = ref_invoice
        self.devol = tk.BooleanVar(value=True)
        self.dos = tk.BooleanVar(value=False)   # orden de compra: costo en origen + costo local
        kn = KIND_NAME[kind]
        self.title(f"{kn} nueva" if nro is None else f"Editar {kn.lower()} {nro}")
        self.geometry("1050x700"); self.transient(app.root); self.grab_set()
        self.lines = []      # dicts code,descr,qty,price,cost,itbis
        self.comments = []   # [pos, text]
        self.orig = None
        if prefill is not None:
            h, ls, cs = prefill
            self.lines = [dict(code=l["code"], descr=l["descr"], qty=l["qty"], price=l["price"],
                               cost=l["cost"], itbis=l["itbis"]) for l in ls]
            self.comments = [[c["pos"], c["text"]] for c in cs]
        if nro is not None:
            h, ls, cs = self.db.invoice_full(nro) if kind == "F" else self.db.odoc_full(kind, nro)
            self.orig = dict(h)
            if kind in ("NC", "ND"):
                self.ref_invoice = h["factura"]; self.devol.set(h["status"] == "Con devolución")
            self.lines = [dict(code=l["code"], descr=l["descr"], qty=l["qty"], price=l["price"],
                               cost=l["cost"], itbis=l["itbis"],
                               cost_local=(l["cost_local"] or 0) if "cost_local" in l.keys() else 0) for l in ls]
            self.comments = [[c["pos"], c["text"]] for c in cs]
            if kind == "O" and "dos_costos" in h.keys():
                self.dos.set(bool(h["dos_costos"]))
        self.build()
        if self.orig:
            self.load_header(self.orig)
        else:
            self.v["nro"].set(str(self.db.next_invoice_no() if kind == "F" else self.db.next_odoc_no(kind)))
            self.v["date"].set(dmy(datetime.date.today()))
            self.v["ship_via"].set(self.db.cfg("envio"))
            self.v["comment2"].set(self.db.cfg("coment2"))
            self.v["comment3"].set(self.db.cfg("coment3"))
            self.v["tipo"].set(tipo_nombre(1))
            self.v["terms"].set("Efectivo"); self.upd_due()
            if prefill is not None:
                ph = prefill[0]
                self.fill_client(ph["client"])
                for k in ("name", "dir1", "dir2", "dir3", "rnc", "terms", "ship_via", "seller", "ref"):
                    if ph[k]: self.v[k].set(ph[k])
                self.upd_due()
        self.refresh_lines()

    def build(self):
        self.v = {k: tk.StringVar() for k in ("nro", "date", "due", "client", "name", "dir1", "dir2", "dir3",
                                             "rnc", "terms", "ship_via", "seller", "ref", "comment1",
                                             "comment2", "comment3", "tipo", "ncf", "discount",
                                             "ship_to", "sdir1", "sdir2", "sdir3")}
        f = ttk.Frame(self); f.pack(fill="x", padx=8, pady=6)
        def L(r, c, t): ttk.Label(f, text=t).grid(row=r, column=c, sticky="e", padx=4, pady=2)
        def E(r, c, k, w=30, **kw):
            e = fecha_entry(f, self.v[k], w) if k in ("date", "due") else ttk.Entry(f, textvariable=self.v[k], width=w, **kw); e.grid(row=r, column=c, sticky="w", padx=4, pady=2); return e
        L(0, 0, f"{KIND_NAME[self.kind]} Nro."); E(0, 1, "nro", 10).state(["readonly"])
        if self.kind == "F":
            L(0, 2, "Tipo"); cb = ttk.Combobox(f, textvariable=self.v["tipo"], width=30, state="readonly",
                                                values=[tipo_nombre(t) for t in TIPOS_FACTURA])
            cb.grid(row=0, column=3, sticky="w", padx=4)
            L(0, 4, "NCF"); E(0, 5, "ncf", 24).state(["readonly"])
        if self.kind in ("NC", "ND"):
            inv = self.db.one("SELECT ncf FROM invoices WHERE nro=?", (self.ref_invoice,))
            ttk.Label(f, text=f"Afecta la factura {self.ref_invoice}   NCF modificado: {(inv['ncf'] if inv else '') or '(sin NCF)'}",
                      font=("Segoe UI", 10, "bold")).grid(row=0, column=2, columnspan=3, sticky="w", padx=6)
            if self.kind == "NC":
                ttk.Checkbutton(f, text="Devolver los productos al inventario", variable=self.devol).grid(
                    row=0, column=5, sticky="w")
        quien = "Proveedor" if self.kind == "O" else "Cliente"
        L(1, 0, quien); ce = E(1, 1, "client", 10)
        ttk.Button(f, text=f"Buscar {quien.lower()}", command=self.pick_client).grid(row=1, column=2, sticky="w")
        ce.bind("<Return>", lambda e: self.fill_client(self.v["client"].get().strip()))

        L(2, 0, "Nombre"); E(2, 1, "name", 45).grid(columnspan=3)
        L(3, 0, "Línea 1"); E(3, 1, "dir1", 45).grid(columnspan=3)
        L(4, 0, "Línea 2"); E(4, 1, "dir2", 45).grid(columnspan=3)
        L(5, 0, "Línea 3"); E(5, 1, "dir3", 45).grid(columnspan=3)
        L(6, 0, "Reg. Tribut."); E(6, 1, "rnc", 20)
        L(1, 4, "Fecha (DD/MM/AAAA)"); de = E(1, 5, "date", 12)
        de.bind("<FocusOut>", lambda e: self.upd_due())
        L(2, 4, "Condiciones"); tc = ttk.Combobox(f, textvariable=self.v["terms"], values=TERMINOS, width=12)
        tc.grid(row=2, column=5, sticky="w", padx=4); tc.bind("<<ComboboxSelected>>", lambda e: self.upd_due())
        L(3, 4, "Vencimiento"); E(3, 5, "due", 12)
        L(4, 4, "Envío"); E(4, 5, "ship_via", 14)
        L(5, 4, "Vendedor"); E(5, 5, "seller", 14)
        L(6, 4, "Referencia"); E(6, 5, "ref", 24)
        L(7, 0, "Comentario 1"); E(7, 1, "comment1", 45).grid(columnspan=3)
        L(7, 4, "Descuento"); E(7, 5, "discount", 12)
        L(8, 0, "Comentario 2"); E(8, 1, "comment2", 45).grid(columnspan=3)
        L(9, 0, "Comentario 3"); E(9, 1, "comment3", 45).grid(columnspan=3)

        lf = ttk.LabelFrame(self, text="Productos"); lf.pack(fill="both", expand=True, padx=8, pady=4)
        if self.kind == "O":
            sw = ttk.Frame(lf); sw.pack(fill="x", pady=(4, 0))
            self._sw = tk.Label(sw, cursor="hand2", font=("Verdana", 10, "bold"), padx=10, pady=2, relief="flat")
            self._sw.pack(side="left", padx=4)
            self._sw.bind("<Button-1>", lambda e: (self.dos.set(not self.dos.get()), self._cambio_dos()))
            ttk.Label(sw, text="Costo en origen y costo local").pack(side="left")
            ttk.Button(sw, text="Agregar línea", command=self.add_line).pack(side="left", padx=10)
        add = ttk.Frame(lf); add.pack(fill="x", pady=4)
        self.pv = {k: tk.StringVar() for k in ("code", "descr", "qty", "price", "local", "venta", "itbis", "csrv")}
        self.pv["itbis"].set("0")
        ttk.Label(add, text="Código").pack(side="left")
        pe = ttk.Entry(add, textvariable=self.pv["code"], width=12); pe.pack(side="left", padx=3)
        pe.bind("<Return>", lambda e: self.fill_product(self.pv["code"].get().strip()))
        ttk.Button(add, text="Buscar", command=self.pick_product).pack(side="left")
        ttk.Label(add, text="Descripción").pack(side="left", padx=(8, 0))
        ttk.Entry(add, textvariable=self.pv["descr"], width=38).pack(side="left", padx=3)
        ttk.Label(add, text="Cant.").pack(side="left")
        qe = ttk.Entry(add, textvariable=self.pv["qty"], width=8); qe.pack(side="left", padx=3)
        self._lbl_costo = ttk.Label(add, text="Costo" if self.kind == "O" else "Precio"); self._lbl_costo.pack(side="left")
        pr = ttk.Entry(add, textvariable=self.pv["price"], width=10); pr.pack(side="left", padx=3); self._ent_price = pr
        if self.kind == "O":
            self._lbl_local = ttk.Label(add, text="Costo local")
            self._ent_local = ttk.Entry(add, textvariable=self.pv["local"], width=10)
            ttk.Label(add, text="Precio venta").pack(side="left")
            ttk.Entry(add, textvariable=self.pv["venta"], width=10).pack(side="left", padx=3)
        self._lbl_itbis = ttk.Label(add, text="ITBIS %"); self._lbl_itbis.pack(side="left")
        ttk.Combobox(add, textvariable=self.pv["itbis"], values=ITBIS_OPC, width=4, state="readonly").pack(side="left", padx=3)
        if self.kind != "O":   # en la orden de compra el botón va al lado de "Costo en origen y costo local"
            ttk.Button(add, text="Agregar línea", command=self.add_line).pack(side="left", padx=6)
        pr.bind("<Return>", lambda e: self.add_line()); qe.bind("<Return>", lambda e: self.add_line())

        if self.kind == "O":
            cols = ("#", "Código", "Descripción / comentario", "Cantidad", "Costo en origen", "Costo local", "Costo", "ITBIS %",
                    "Subtotal", "Precio venta", "Existencia")
            anchos = (40, 100, 260, 70, 100, 90, 90, 60, 100, 90, 80)
        else:
            cols = ("#", "Código", "Descripción / comentario", "Cantidad", "Precio", "ITBIS %", "Subtotal", "Existencia")
            anchos = (40, 100, 340, 80, 100, 60, 110, 90)
        self.tv = ttk.Treeview(lf, columns=cols, show="headings", height=12)
        for c, w in zip(cols, anchos):
            self.tv.heading(c, text=c); self.tv.column(c, width=w, anchor="e" if c in ("Cantidad", "Precio", "Costo", "ITBIS %", "Subtotal", "Precio venta", "Existencia", "Costo en origen", "Costo local") else "w")
        self.tv.pack(fill="both", expand=True)
        if self.kind == "O":
            self._cambio_dos(inicio=True)
        self.tv.bind("<Double-1>", lambda e: self.edit_line())
        menu_derecho(self.tv, self, (("Cambiar cantidad/precio", self.edit_line), ("Quitar línea", self.del_line),
                                     ("Agregar comentario a la línea", self.add_comment)))
        bf = ttk.Frame(lf); bf.pack(fill="x", pady=4)
        ttk.Button(bf, text="Cambiar cantidad/precio", command=self.edit_line).pack(side="left", padx=3)
        ttk.Button(bf, text="Quitar línea", command=self.del_line).pack(side="left", padx=3)
        ttk.Button(bf, text="Agregar comentario a la línea", command=self.add_comment).pack(side="left", padx=3)
        ttk.Button(bf, text="Mensajes guardados", command=self.mensajes_guardados).pack(side="left", padx=3)
        self.tot = ttk.Label(bf, text="", font=("Segoe UI", 11, "bold")); self.tot.pack(side="right", padx=8)

        b = ttk.Frame(self); b.pack(fill="x", padx=8, pady=8)
        ttk.Button(b, text="Guardar y abrir PDF", command=self.save).pack(side="right", padx=4)
        ttk.Button(b, text="Cancelar", command=self.destroy).pack(side="right", padx=4)

    def _cambio_dos(self, inicio=False):
        """Toggle: apagado = como siempre (un costo); encendido = costo en origen + costo local por producto."""
        on = self.dos.get()
        self._sw.config(text=" ● ENCENDIDO " if on else " ○ APAGADO ", bg="#1b7f3b" if on else "#bdbdbd",
                        fg="white" if on else "black")
        self._lbl_costo.config(text="Costo en origen" if on else "Costo")
        if on:
            self._lbl_local.pack(side="left", after=self._ent_price)
            self._ent_local.pack(side="left", padx=3, after=self._lbl_local)
        else:
            self._lbl_local.pack_forget(); self._ent_local.pack_forget()
        todas = list(self.tv["columns"])
        self.tv["displaycolumns"] = todas if on else [c for c in todas if c not in ("Costo en origen", "Costo local")]
        if not inicio:
            self.refresh_lines()

    def load_header(self, h):
        h = dict(h)
        for k in ("tipo", "ncf"): h.setdefault(k, 0 if k == "tipo" else "")
        for k in ("ship_to", "sdir1", "sdir2", "sdir3"): h.setdefault(k, "")
        for k in self.v:
            if k == "tipo":
                self.v[k].set(tipo_nombre(h["tipo"] if h["ncf"] or h["tipo"] else 0))
            elif k in ("date", "due"):
                self.v[k].set(dmy(h[k]))
            elif k == "discount":
                self.v[k].set(m2(h["discount"]) if h["discount"] else "")
            else:
                self.v[k].set(h[k] if h[k] is not None else "")

    def tipo_code(self):
        n = self.v["tipo"].get()
        for t in TIPOS_FACTURA:
            if tipo_nombre(t) == n:
                return t
        return 0

    def upd_due(self):
        try:
            d = read_dmy(self.v["date"].get())
        except ValueError:
            return
        self.v["due"].set(dmy(d + datetime.timedelta(days=DIAS.get(self.v["terms"].get(), 0))))

    def pick_client(self):
        ct = "S" if self.kind == "O" else "C"
        rows = [(c["code"], c["name"], c["rnc"] or "", c["phone"] or "") for c in
                self.db.q("SELECT * FROM clients WHERE COALESCE(ctype,'C')=? AND COALESCE(active,1)=1 ORDER BY name", (ct,))]
        p = Picker(self, "Buscar proveedor" if ct == "S" else "Buscar cliente", ("Código", "Nombre", "RNC", "Teléfono"), rows, [90, 330, 140, 150])
        if p.result:
            self.fill_client(p.result[0])

    def fill_client(self, code):
        if not self.db.one("SELECT 1 FROM clients WHERE code=?", (code,)):
            messagebox.showwarning("Cliente", f"No existe el cliente '{code}'.", parent=self); return
        b = self.db.client_print_block(code)
        self.v["client"].set(code)
        for k in ("name", "dir1", "dir2", "dir3", "rnc"):
            self.v[k].set(b[k])
        if b["terms"] in TERMINOS:
            self.v["terms"].set(b["terms"])
        if self.kind == "O":
            self.v["ship_to"].set(self.db.cfg("emp_nombre").upper())
            self.v["sdir1"].set(self.db.cfg("emp_l1")); self.v["sdir2"].set(self.db.cfg("emp_l3")); self.v["sdir3"].set("")
        else:
            self.v["ship_to"].set("")
            for a, b2 in (("sdir1", "dir1"), ("sdir2", "dir2"), ("sdir3", "dir3")):
                self.v[a].set(self.v[b2].get())
        self.upd_due()

    def pick_product(self):
        rows = [(p["code"], p["descr"], m2(p["price"]), m2(self.db.stock(p["code"]))) for p in
                self.db.q("SELECT * FROM products WHERE active=1 ORDER BY code")]
        p = Picker(self, "Buscar producto", ("Código", "Descripción", "Precio", "Existencia"), rows, [110, 380, 110, 100])
        if p.result:
            self.fill_product(p.result[0])

    def fill_product(self, code):
        p = self.db.one("SELECT * FROM products WHERE code=?", (code,))
        if not p:
            messagebox.showwarning("Producto", f"No existe el producto '{code}'.", parent=self); return
        self.pv["code"].set(p["code"]); self.pv["descr"].set(p["descr"])
        if self.kind == "O":
            self.pv["price"].set(f"{(p['cost'] or 0):.2f}"); self.pv["venta"].set(f"{p['price']:.2f}")
        else:
            self.pv["price"].set(f"{p['price']:.2f}")
        if not self.pv["qty"].get(): self.pv["qty"].set("1")
        self.pv["itbis"].set(itbis_txt(p["itbis"]))


    def preguntar_costo_servicio(self, code, descr):
        """Servicio con costo 0 en una factura: una sola ventanita con la pregunta y la casilla del costo.
        Sí = ese costo vale solo para esta factura (va al Diario). No = sigue con costo 0. Vuelve a la factura."""
        w = tk.Toplevel(self); w.title("Servicio sin costo"); w.transient(self); w.resizable(False, False)
        res = {"v": None}; v = tk.StringVar()
        ttk.Label(w, text=f"{code} {descr} es un servicio y tiene costo 0.\n\n"
                          "¿Desea actualizar el costo de este servicio para esta factura?").pack(padx=14, pady=(12, 6))
        f = ttk.Frame(w); f.pack(padx=14)
        ttk.Label(f, text="Costo por unidad (RD$):").pack(side="left")
        e = ttk.Entry(f, textvariable=v, width=14); e.pack(side="left", padx=4)
        err = ttk.Label(w, text="", foreground="red"); err.pack()
        def si(*a):
            try:
                x = round(num(v.get()), 2)
                if x <= 0: raise ValueError
            except ValueError:
                err.config(text="Escriba un costo mayor que cero, o pulse No."); return
            res["v"] = x; w.destroy()
        b = ttk.Frame(w); b.pack(pady=10)
        ttk.Button(b, text="Sí, actualizar", command=si).pack(side="left", padx=6)
        ttk.Button(b, text="No", command=w.destroy).pack(side="left", padx=6)
        e.bind("<Return>", si); w.bind("<Escape>", lambda *a: w.destroy())
        w.update_idletasks()
        w.geometry(f"+{self.winfo_rootx() + (self.winfo_width() - w.winfo_width()) // 2}"
                   f"+{self.winfo_rooty() + (self.winfo_height() - w.winfo_height()) // 2}")
        w.grab_set(); e.focus_set(); self.wait_window(w)
        return res["v"]

    def add_line(self):
        code = self.pv["code"].get().strip()
        p = self.db.one("SELECT * FROM products WHERE code=?", (code,))
        if not p and self.kind in ("NC", "ND") and self.pv["descr"].get().strip():
            p = {"descr": self.pv["descr"].get().strip(), "price": 0, "cost": 0, "itbis": 0}
        if not p:
            messagebox.showwarning("Producto", "Elija un producto existente.", parent=self); return
        try:
            qty = num(self.pv["qty"].get(), 1)
            price = num(self.pv["price"].get(), (p["cost"] or 0) if self.kind == "O" else p["price"])
            local = num(self.pv["local"].get(), 0) if self.kind == "O" and self.dos.get() else 0
            price = round(price + local, 2)   # costo del producto = origen + local
            venta = self.pv["venta"].get().strip()
            if venta: num(venta)
        except ValueError:
            messagebox.showwarning("Producto", "Cantidad o precio no válido.", parent=self); return
        costo = p["cost"]
        if self.kind == "F" and code in SERVICIOS and not (costo or 0):
            nuevo = self.preguntar_costo_servicio(code, p["descr"])
            if nuevo: costo = nuevo   # solo para esta factura; la ficha del producto no cambia
        self.lines.append(dict(code=code, descr=self.pv["descr"].get() or p["descr"], qty=qty, price=price,
                               cost=costo, itbis=num(self.pv["itbis"].get(), 0), venta=venta, cost_local=local))
        for k in self.pv: self.pv[k].set("")
        self.pv["itbis"].set("0")
        self.refresh_lines()

    def refresh_lines(self):
        self.tv.delete(*self.tv.get_children())
        for i, l in enumerate(self.lines, 1):
            if self.kind == "O":
                loc = l.get("cost_local") or 0
                vals = [i, l["code"], l["descr"], m2(l["qty"]), m2(l["price"] - loc), m2(loc), m2(l["price"]),
                        itbis_txt(l["itbis"]), m2(l["qty"] * l["price"])]
            else:
                vals = [i, l["code"], l["descr"], m2(l["qty"]), m2(l["price"]), itbis_txt(l["itbis"]), m2(l["qty"] * l["price"])]
            if self.kind == "O":
                vals.append(m2(num(l["venta"])) if l.get("venta") else "")
            vals.append(m2(self.db.stock(l["code"])))
            self.tv.insert("", "end", iid=f"L{i}", values=vals)
            for k, (pos, txt) in enumerate(self.comments):
                if pos == i:
                    self.tv.insert("", "end", iid=f"C{k}", values=["", "", "   " + txt] + [""] * (len(vals) - 3))
        sub = sum(l["qty"] * l["price"] for l in self.lines)
        try: dsc = num(self.v["discount"].get())
        except ValueError: dsc = 0
        itb = calc_itbis([dict(l, itbis=l["itbis"] or 0) for l in self.lines], dsc)
        self.tot.config(text=f"Subtotal {m2(sub)}   ITBIS {m2(itb)}   TOTAL {m2(sub + itb - dsc)}")

    def sel(self):
        s = self.tv.selection()
        return s[0] if s else None

    def edit_line(self):
        s = self.sel()
        if not s: return
        if s.startswith("C"):
            k = int(s[1:])
            r = form_dialog(self, "Comentario", [("text", "Texto", "text")], {"text": self.comments[k][1]})
            if r is not None: self.comments[k][1] = r["text"]
        else:
            i = int(s[1:]) - 1; l = self.lines[i]
            dos = self.kind == "O" and self.dos.get()
            campos = [("descr", "Descripción", "text"), ("qty", "Cantidad", "num"),
                      ("price", ("Costo en origen" if dos else "Costo") if self.kind == "O" else "Precio", "num")]
            if dos:
                campos.append(("local", "Costo local", "num"))
            if self.kind == "O":
                campos.append(("venta", "Precio venta (vacío = no cambia)", "num"))
            campos.append(("itbis", "ITBIS %", "combo:" + "|".join(ITBIS_OPC)))
            r = form_dialog(self, "Línea", campos,
                            {"descr": l["descr"], "qty": l["qty"], "venta": l.get("venta", ""),
                             "price": round(l["price"] - ((l.get("cost_local") or 0) if dos else 0), 2), "local": l.get("cost_local") or 0,
                             "itbis": itbis_txt(l["itbis"])})
            if r is not None:
                try:
                    if r.get("venta"): num(r["venta"])
                    loc = num(r.get("local"), 0) if dos else 0
                    l.update(descr=r["descr"], qty=num(r["qty"]), price=round(num(r["price"]) + loc, 2), itbis=num(r["itbis"], 0))
                    if dos: l["cost_local"] = loc
                    if self.kind == "O": l["venta"] = r.get("venta", "")
                except ValueError:
                    messagebox.showwarning("Línea", "Valor no válido.", parent=self)
        self.refresh_lines()

    def del_line(self):
        s = self.sel()
        if not s: return
        if s.startswith("C"):
            del self.comments[int(s[1:])]
        else:
            i = int(s[1:])
            del self.lines[i - 1]
            self.comments = [[p if p < i else p - 1, t] for p, t in self.comments if p != i]
        self.refresh_lines()

    def mensajes_guardados(self):
        """Mensajes que se guardan una vez (p. ej. la cuenta de banco) y se ponen en el documento con un clic.
        Se pueden crear, editar y borrar. Se ponen debajo de la línea elegida (o de la última)."""
        con = self.db.con
        con.execute("CREATE TABLE IF NOT EXISTS mensajes_guardados(id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT, texto TEXT)")
        con.commit()
        w = tk.Toplevel(self); w.title("Mensajes guardados"); w.grab_set()
        tv = ttk.Treeview(w, columns=("n", "t"), show="headings", height=10)
        tv.heading("n", text="Nombre"); tv.heading("t", text="Mensaje")
        tv.column("n", width=180); tv.column("t", width=520)
        tv.pack(fill="both", expand=True, padx=10, pady=8)
        def cargar():
            tv.delete(*tv.get_children())
            for r in con.execute("SELECT id, nombre, texto FROM mensajes_guardados ORDER BY nombre"):
                tv.insert("", "end", iid=str(r[0]), values=(r[1], " / ".join((r[2] or "").splitlines())))
        def editor(mid=None):
            r = con.execute("SELECT nombre, texto FROM mensajes_guardados WHERE id=?", (mid,)).fetchone() if mid else ("", "")
            e = tk.Toplevel(w); e.title("Editar mensaje" if mid else "Nuevo mensaje"); e.grab_set()
            ttk.Label(e, text="Nombre (para encontrarlo)").pack(anchor="w", padx=10, pady=(10, 0))
            vn = tk.StringVar(value=r[0] or ""); ttk.Entry(e, textvariable=vn, width=50).pack(anchor="w", padx=10)
            ttk.Label(e, text="Mensaje (cada renglón sale como una línea en el documento)").pack(anchor="w", padx=10, pady=(8, 0))
            tx = tk.Text(e, width=70, height=6, font=("Verdana", 10)); tx.pack(padx=10); tx.insert("1.0", r[1] or "")
            def ok():
                t = tx.get("1.0", "end").strip()
                if not t:
                    messagebox.showwarning("Mensaje", "Escriba el mensaje.", parent=e); return
                n = vn.get().strip() or t.splitlines()[0][:40]
                if mid: con.execute("UPDATE mensajes_guardados SET nombre=?, texto=? WHERE id=?", (n, t, mid))
                else: con.execute("INSERT INTO mensajes_guardados(nombre, texto) VALUES(?,?)", (n, t))
                con.commit(); e.destroy(); cargar()
            bb = ttk.Frame(e); bb.pack(pady=8)
            ttk.Button(bb, text="Guardar", command=ok).pack(side="left", padx=4)
            ttk.Button(bb, text="Cancelar", command=e.destroy).pack(side="left", padx=4)
        def elegido():
            x = tv.selection()
            if not x: messagebox.showinfo("Mensajes", "Elija un mensaje.", parent=w)
            return int(x[0]) if x else None
        def poner(*a):
            mid = elegido()
            if not mid: return
            s_ = self.sel(); pos = len(self.lines)
            if s_ and s_.startswith("L"): pos = int(s_[1:])
            if not pos:
                messagebox.showinfo("Mensajes", "Primero agregue una línea de producto.", parent=w); return
            t = con.execute("SELECT texto FROM mensajes_guardados WHERE id=?", (mid,)).fetchone()[0]
            for renglon in (t or "").splitlines():
                if renglon.strip(): self.comments.append([pos, renglon.rstrip()])
            self.refresh_lines(); w.destroy()
        def borrar():
            mid = elegido()
            if mid and messagebox.askyesno("Mensajes", "¿Borrar este mensaje guardado?\n\nLos documentos que ya lo tienen no cambian.", parent=w):
                con.execute("DELETE FROM mensajes_guardados WHERE id=?", (mid,)); con.commit(); cargar()
        tv.bind("<Double-1>", poner)
        bb = ttk.Frame(w); bb.pack(pady=(0, 10))
        ttk.Button(bb, text="Poner en el documento", command=poner).pack(side="left", padx=4)
        ttk.Button(bb, text="Nuevo", command=editor).pack(side="left", padx=4)
        ttk.Button(bb, text="Editar", command=lambda: (lambda m: m and editor(m))(elegido())).pack(side="left", padx=4)
        ttk.Button(bb, text="Borrar", command=borrar).pack(side="left", padx=4)
        ttk.Button(bb, text="Cerrar", command=w.destroy).pack(side="left", padx=4)
        cargar()
        if not tv.get_children():
            con.execute("INSERT INTO mensajes_guardados(nombre, texto) VALUES(?,?)", ("Cuenta BHD", "Pagos a la cuenta de ahorros Canopolis # 2025602007\nRNC 130561974, la cuenta está en el BHD"))
            con.commit(); cargar()

    def add_comment(self):
        s = self.sel()
        pos = len(self.lines)
        if s and s.startswith("L"): pos = int(s[1:])
        if not pos:
            messagebox.showinfo("Comentario", "Primero agregue una línea de producto.", parent=self); return
        r = form_dialog(self, "Comentario", [("text", "Texto", "text")], {})
        if r and r["text"]:
            self.comments.append([pos, r["text"]]); self.refresh_lines()

    def save(self):
        if not self.lines:
            messagebox.showwarning("Factura", "La factura no tiene productos.", parent=self); return
        if not self.v["client"].get().strip():
            messagebox.showwarning("Factura", "Elija el cliente.", parent=self); return
        try:
            d = read_dmy(self.v["date"].get()); due = read_dmy(self.v["due"].get() or self.v["date"].get())
            dsc = num(self.v["discount"].get())
        except ValueError as e:
            messagebox.showwarning("Factura", str(e), parent=self); return
        h = {k: self.v[k].get().strip() for k in self.v}
        if self.kind != "F":
            for k in ("tipo", "ncf"): h.pop(k, None)
            h.update(nro=int(h["nro"]), date=fmt_date(d), due=fmt_date(due), discount=dsc)
            if self.kind == "O":
                h["dos_costos"] = 1 if self.dos.get() else 0
                if not self.dos.get():
                    for l in self.lines: l["cost_local"] = 0   # apagado: como siempre, un solo costo
            aviso = ""
            if self.kind == "G" and not getattr(self, "ref_invoice", None):
                existe = self.db.one("SELECT factura FROM odocs WHERE kind='G' AND nro=?", (h["nro"],))
                if not (existe and existe["factura"]) and not confirmar_existencias(
                        self.db, self.lines, h["nro"] if existe else None, "Conduce", self, "G", "el conduce"):
                    return
            if self.kind in ("NC", "ND"):
                h["factura"] = self.ref_invoice
                h["status"] = ("Con devolución" if self.devol.get() else "Sin devolución") if self.kind == "NC" else ""
            asiento = False
            if self.kind in ("NC", "ND") or (self.kind == "O" and self.app.db.one(
                    "SELECT 1 FROM odocs WHERE kind='O' AND nro=? AND status='Recibida'", (h["nro"],))):
                asiento = self.app.gl_doc(self, f"{self.kind}:{h['nro']}", f"Asiento de {KIND_NAME[self.kind].lower()} {h['nro']}",
                                          info_documento(self.db, self.kind, h["nro"], h, self.lines, dsc),
                                          nombre_asiento(self.kind, h['nro'], quien_compra(h.get('name', ''), h.get('seller', '')) if self.kind == "O" else h.get('name', '')), d,
                                          {"NC": "nc", "ND": "nd", "G": "conduce", "O": "compra"}[self.kind],
                                          dict(montos_doc(self.lines, dsc), devolucion=h.get("status") == "Con devolución",
                                               fiscal=self.kind in ("NC", "ND") and bool(self.db.one(
                                                   "SELECT tipo FROM invoices WHERE nro=?", (getattr(self, "ref_invoice", 0) or 0,)) and
                                                   (self.db.one("SELECT tipo FROM invoices WHERE nro=?", (self.ref_invoice,))[0] or 0) != 0)))
                if asiento is None:
                    return
            try:
                nro = self.db.save_odoc(self.kind, h, self.lines, [tuple(c) for c in self.comments])
                self.app.gl_grabar(self, asiento)
                if self.kind == "O":
                    for l in self.lines:
                        if l.get("venta"):
                            self.db.set_sale_price(l["code"], num(l["venta"]))
                if self.kind in ("NC", "ND") and not self.db.one("SELECT ncf FROM odocs WHERE kind=? AND nro=?", (self.kind, nro))[0]:
                    if not self.db.assign_odoc_ncf(self.kind, nro):
                        aviso = (f"No hay comprobantes disponibles para {KIND_NAME[self.kind].lower()}.\n"
                                 "Se guardó sin NCF; asígnelo después desde su pestaña con 'Asignar NCF'.")
                ruta = self.app.doc_path(self.kind, nro)
                gen_doc(self.db, self.kind, nro, ruta)
            except Exception as e:
                messagebox.showerror("Error", f"No se pudo guardar:\n{e}", parent=self); return
            self.saved = True; self.saved_nro = nro
            if aviso: messagebox.showwarning("Comprobante", aviso, parent=self)
            open_file(ruta); self.destroy(); return
        tipo = self.tipo_code()
        h.update(nro=int(h["nro"]), date=fmt_date(d), due=fmt_date(due), discount=dsc, tipo=tipo)
        if not confirmar_existencias(self.db, self.lines, h["nro"] if self.orig else None, "Factura", self):
            return
        asiento = self.app.gl_doc(self, f"F:{h['nro']}", f"Asiento de la factura {h['nro']}",
                                  info_documento(self.db, "F", h["nro"], h, self.lines, dsc, tipo, h.get("ncf")),
                                  nombre_asiento("F", h['nro'], h.get('name', '')), d,
                                  "venta", dict(montos_doc(self.lines, dsc), fiscal=(tipo or 0) != 0))
        if asiento is None:
            return
        aviso = ""
        ncf = h["ncf"]
        if self.orig and ncf and tipo != self.orig["tipo"]:
            if not messagebox.askyesno("NCF", "Cambió el tipo de una factura que ya tiene NCF.\n"
                                       "El NCF actual se quitará y la factura quedará pendiente de comprobante. ¿Seguir?", parent=self):
                return
            ncf = ""
        if not ncf and tipo != 0:
            ncf = self.db.take_ncf(tipo)
            if not ncf:
                aviso = (f"No hay comprobantes disponibles para '{tipo_nombre(tipo)}'.\n"
                         "La factura se guardó sin NCF (pendiente). Cuando cargue la secuencia nueva, "
                         "asígnelo desde Ventas > Asignar NCF.")
        h["ncf"] = ncf
        try:
            nro = self.db.save_invoice(h, self.lines, [tuple(c) for c in self.comments])
            self.app.gl_grabar(self, asiento)
            ruta = self.app.pdf_path(nro)
            generar_factura(self.db, nro, ruta)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo guardar:\n{e}", parent=self); return
        self.saved = True; self.saved_nro = nro
        if aviso:
            messagebox.showwarning("Comprobante", aviso, parent=self)
        open_file(ruta)
        self.destroy()


# ---------------- pestañas de cotizaciones / conduces / ordenes ----------------
class DocTab:
    def __init__(self, app, kind):
        self.app = app; self.db = app.db; self.kind = kind
        fr = ttk.Frame(app.nb)
        app.nb.add(fr, text={"Q": "Cotizaciones", "G": "Conduces", "O": "Órdenes de compra",
                             "NC": "Notas de crédito", "ND": "Notas de débito"}[kind])
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        first = self.db.one("SELECT MIN(date) FROM odocs WHERE kind=?", (kind,))[0]
        self.vd = tk.StringVar(value=dmy(first) if first else dmy(datetime.date.today()))
        # "Hasta" empieza en hoy, o en la fecha de la última factura si alguna tiene fecha posterior a hoy;
        # el rango se respeta tal cual: solo salen las facturas entre Desde y Hasta
        _ult = self.db.one("SELECT MAX(date) FROM invoices WHERE deleted=0")[0]
        self.vh = tk.StringVar(value=dmy(max(datetime.date.today(), datetime.date.fromisoformat(_ult)) if _ult else datetime.date.today())); self.vs = tk.StringVar()
        ttk.Label(top, text="Desde").pack(side="left", padx=3); fecha_entry(top, self.vd, 11).pack(side="left")
        ttk.Label(top, text="Hasta").pack(side="left", padx=3); fecha_entry(top, self.vh, 11).pack(side="left")
        ttk.Label(top, text="Buscar").pack(side="left", padx=(10, 3))
        e = ttk.Entry(top, textvariable=self.vs, width=25); e.pack(side="left"); e.bind("<Return>", lambda ev: self.load())
        ttk.Button(top, text="Mostrar", command=self.load).pack(side="left", padx=4)
        cols = ("Nro", "Fecha", "Proveedor" if kind == "O" else "Cliente", "Nombre", "Total",
                "NCF / Factura" if kind in ("NC", "ND") else "Estado")
        self.tv = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (70, 90, 80, 380, 120, 150)):
            self.tv.heading(c, text=c); self.tv.column(c, width=w, anchor="e" if c in ("Nro", "Total") else "w")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tv.yview); self.tv.configure(yscrollcommand=sb.set)
        b = ttk.Frame(fr); b.pack(side="bottom", fill="x", pady=4)
        sb.pack(side="right", fill="y"); self.tv.pack(fill="both", expand=True)
        self.tv.bind("<Double-1>", lambda ev: self.pdf())
        acts = [("Nuevo", self.new), ("Editar", self.edit), ("Ver / descargar PDF", self.pdf)]
        if kind in ("Q", "G"):
            acts.append(("Convertir en factura", self.to_invoice))
        if kind == "O":
            acts.append(("Marcar recibida / pendiente", self.toggle_recv))
            acts.append(("Costeo de importación", lambda: costeo.ListaCosteos(self.app)))
        if kind in ("NC", "ND"):
            acts.append(("Asignar NCF", self.assign_ncf))
        acts.append(("Eliminar", self.delete))
        for t, cmd in acts:
            ttk.Button(b, text=t, command=cmd).pack(side="left", padx=3)
        self.lbl = ttk.Label(b, text=""); self.lbl.pack(side="right", padx=8)
        if True:   # menu de clic derecho en todas estas pestanas
            self.mnu = tk.Menu(app.root, tearoff=0)
            for t, cmd in acts:
                if t != "Nuevo":
                    self.mnu.add_command(label=t, command=cmd)
            self.mnu.add_separator()
            self.mnu.add_command(label="Cerrar", command=self.mnu.unpost)
            self.tv.bind("<Button-3>", self.menu)

    def menu(self, ev):
        fila = self.tv.identify_row(ev.y)
        if not fila or fila not in self.tv.selection():
            return "break"
        try:
            self.mnu.tk_popup(ev.x_root, ev.y_root)
        finally:
            self.mnu.grab_release()
        return "break"

    def load(self):
        try:
            d1 = fmt_date(read_dmy(self.vd.get())); d2 = fmt_date(read_dmy(self.vh.get()))
        except ValueError as e:
            messagebox.showwarning("Fechas", str(e)); return
        self.tv.delete(*self.tv.get_children())
        s = self.vs.get().strip().lower(); n = 0; tot = 0
        mrc = marcados_despues(self.db)
        if self.kind == "O":   # órdenes de compra: verde = recibida, rojo = pendiente
            self.tv.tag_configure("recibida", foreground="#1b7f3b"); self.tv.tag_configure("pendiente", foreground="#c62828")
        for r in self.db.q("SELECT * FROM odocs WHERE kind=? AND deleted=0 AND date BETWEEN ? AND ? ORDER BY nro DESC",
                           (self.kind, d1, d2)):
            if s and s not in f"{r['nro']} {r['client']} {r['name']}".lower(): continue
            if self.kind in ("NC", "ND"):
                est = f"{r['ncf'] or '(sin NCF)'}  Fact. {r['factura']}"
            elif self.kind == "O":
                est = r["status"] or "Pendiente"
            else:
                est = f"Facturada ({r['factura']})" if r["factura"] else ""
            mk = f"{self.kind}:{r['nro']}" in mrc[0] or (self.kind == "O" and r["nro"] in mrc[2])
            tg = (("recibida",) if (r["status"] or "") == "Recibida" else ("pendiente",)) if self.kind == "O" else ()
            self.tv.insert("", "end", iid=str(r["nro"]), tags=tg, values=(estrella(mk, r["nro"]), dmy(r["date"]), r["client"], r["name"],
                                                                 m2(r["total"]), est))
            n += 1; tot += r["total"]
        self.lbl.config(text=f"{n} documentos   Total {m2(tot)}")

    def sel(self):
        s = self.tv.selection()
        if not s:
            messagebox.showinfo(KIND_NAME[self.kind], "Seleccione un documento."); return None
        return int(s[0])

    def new(self):
        if self.kind in ("NC", "ND"):
            r = form_dialog(self.app.root, KIND_NAME[self.kind], [("f", "Número de la factura afectada", "num")], {})
            if not r: return
            try: f = int(num(r["f"]))
            except ValueError: return
            self.app.nota(self.kind, f); return
        e = InvoiceEditor(self.app, None, self.kind); self.app.root.wait_window(e)
        if e.saved: self.app.refresh_all()

    def edit(self):
        n = self.sel()
        if n is None: return
        e = InvoiceEditor(self.app, n, self.kind); self.app.root.wait_window(e)
        if e.saved: self.app.refresh_all()

    def pdf(self):
        n = self.sel()
        if n is None: return
        ruta = self.app.doc_path(self.kind, n)
        try:
            gen_doc(self.db, self.kind, n, ruta)
        except PermissionError:
            messagebox.showwarning("PDF", "Ese PDF está abierto. Ciérrelo y vuelva a intentar."); return
        open_file(ruta)

    def to_invoice(self):
        n = self.sel()
        if n is None: return
        h, ls, cs = self.db.odoc_full(self.kind, n)
        if h["factura"]:
            if not messagebox.askyesno("Convertir", f"Este documento ya se facturó (factura {h['factura']}). ¿Hacer otra factura?"):
                return
        e = InvoiceEditor(self.app, None, "F", prefill=(h, ls, cs)); self.app.root.wait_window(e)
        if e.saved and e.saved_nro:
            self.db.set_odoc(self.kind, n, factura=e.saved_nro)
            self.app.refresh_all()

    def toggle_recv(self):
        n = self.sel()
        if n is None: return
        h = self.db.one("SELECT status FROM odocs WHERE kind='O' AND nro=?", (n,))
        nuevo = "Pendiente" if h["status"] == "Recibida" else "Recibida"
        msg = "Los productos se suman al inventario." if nuevo == "Recibida" else "Los productos se restan del inventario."
        if messagebox.askyesno("Orden de compra", f"¿Marcar la orden {n} como {nuevo}?\n{msg}"):
            if nuevo == "Recibida":
                h2, ls2, _ = self.db.odoc_full("O", n)
                fecha = parse_date(h2["date"]) or datetime.date.today()   # fecha de la orden (se puede cambiar antes de OK)
                asiento = self.app.gl_doc(self.app.root, f"O:{n}", f"Asiento de la compra recibida (orden {n})",
                                          info_documento(self.db, "O", n, dict(h2), [dict(x) for x in ls2], h2["discount"] or 0),
                                          f"Compra recibida orden {n} {quien_compra(h2['name'], h2['seller'])}".strip(), fecha,
                                          "compra", montos_doc([dict(x) for x in ls2], h2["discount"] or 0))
                if asiento is None: return
                self.db.costo_ficha_por_compra(n, True)   # costo promedio en la ficha (antes de sumar las cantidades)
                self.db.set_odoc("O", n, status=nuevo); self.app.gl_grabar(self.app.root, asiento)
                self.app.pagadas_directo([n])
            else:
                if not self.app.gl_anular(f"O:{n}", f"Orden {n} vuelve a pendiente"): return
                self.db.costo_ficha_por_compra(n, False)
                self.db.set_odoc("O", n, status=nuevo)
            self.app.refresh_all()

    def assign_ncf(self):
        n = self.sel()
        if n is None: return
        h = self.db.one("SELECT ncf FROM odocs WHERE kind=? AND nro=?", (self.kind, n))
        if h["ncf"]:
            messagebox.showinfo("NCF", f"Ya tiene NCF {h['ncf']}."); return
        ncf = self.db.assign_odoc_ncf(self.kind, n)
        if not ncf:
            messagebox.showwarning("NCF", "No hay comprobantes disponibles. Agregue la secuencia en 'Configuración > Comprobantes (NCF)'.")
        else:
            gen_doc(self.db, self.kind, n, self.app.doc_path(self.kind, n)); messagebox.showinfo("NCF", f"NCF {ncf}")
        self.app.refresh_all()

    def delete(self):
        n = self.sel()
        if n is None: return
        extra = {"G": "\nLos productos vuelven al inventario.",
                 "NC": "\nSi tenía devolución, los productos vuelven a salir del inventario."}.get(self.kind, "")
        if messagebox.askyesno("Eliminar", f"¿Eliminar {KIND_NAME[self.kind].lower()} {n}?{extra}"):
            if not self.app.gl_anular(f"{self.kind}:{n}", f"Anulación de {KIND_NAME[self.kind].lower()} {n}"): return
            self.db.delete_odoc(self.kind, n); self.app.refresh_all()


# ---------------- ventana principal ----------------
def dialogo_pago(parent, n, saldo, doc="factura", forma="Transferencia"):
    """Pago total (el sistema pone el saldo) o parcial (se escribe el monto). Devuelve (monto, fecha, forma, nota) o None."""
    top = tk.Toplevel(parent); top.title(f"Pago {doc} {n}"); top.transient(parent); top.grab_set(); top.resizable(False, False)
    tipo = tk.StringVar(value="total"); vm = tk.StringVar(value=f"{saldo:.2f}")
    vf = tk.StringVar(value=dmy(datetime.date.today())); vp = tk.StringVar(value=forma); vn = tk.StringVar()
    res = {}
    ttk.Label(top, text=f"{doc.capitalize()} {n}    Saldo pendiente: {m2(saldo)}", font=("Segoe UI", 10, "bold")).grid(
        row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 6))
    fr = ttk.Frame(top); fr.grid(row=1, column=0, columnspan=2, sticky="w", padx=10)
    em = ttk.Entry(top, textvariable=vm, width=16)
    def cambio(*a):
        if tipo.get() == "total":
            vm.set(f"{saldo:.2f}"); em.state(["readonly"])
        else:
            em.state(["!readonly"]); vm.set(""); em.focus_set()
    ttk.Radiobutton(fr, text="Pago total", value="total", variable=tipo, command=cambio).pack(side="left", padx=(0, 12))
    ttk.Radiobutton(fr, text="Pago parcial", value="parcial", variable=tipo, command=cambio).pack(side="left")
    filas = [("Monto", em), ("Fecha", fecha_entry(top, vf)),
             ("Forma de pago", ttk.Combobox(top, textvariable=vp, values=["Efectivo", "Transferencia", "Cheque", "Tarjeta"],
                                            width=14, state="readonly")),
             ("Nota", ttk.Entry(top, textvariable=vn, width=30))]
    for i, (lab, w) in enumerate(filas, 2):
        ttk.Label(top, text=lab).grid(row=i, column=0, sticky="e", padx=(10, 6), pady=3)
        w.grid(row=i, column=1, sticky="w", padx=(0, 10), pady=3)
    cambio()
    def ok():
        try:
            monto = saldo if tipo.get() == "total" else num(vm.get())
            fecha = read_dmy(vf.get())
        except ValueError as e:
            messagebox.showwarning("Pago", str(e) if "Fecha" in str(e) else "Monto no válido.", parent=top); return
        if monto <= 0:
            messagebox.showwarning("Pago", "Escriba el monto del pago parcial.", parent=top); return
        if monto > saldo + 0.005:
            if doc != "factura":
                messagebox.showwarning("Pago", f"El monto no puede ser mayor que el saldo ({m2(saldo)}).", parent=top); return
            if not messagebox.askyesno("Pago", f"El pago ({m2(monto)}) es mayor que el saldo ({m2(saldo)}).\n\n"
                                       f"El exceso de {m2(monto - saldo)} quedará como saldo a favor del cliente\n"
                                       "(cuenta de pasivo 'Pagos recibidos de clientes').\n\n¿Seguir?", parent=top):
                return
        res["r"] = (round(monto, 2), fecha, vp.get(), vn.get().strip() or ("Pago total" if tipo.get() == "total" else "Pago parcial"))
        top.destroy()
    bf = ttk.Frame(top); bf.grid(row=len(filas) + 2, column=0, columnspan=2, pady=10)
    ttk.Button(bf, text="Registrar pago", command=ok).pack(side="left", padx=6)
    ttk.Button(bf, text="Cancelar", command=top.destroy).pack(side="left", padx=6)
    top.wait_window()
    return res.get("r")


def elegir_carpeta_inicial(root):
    """La carpeta la escoge el usuario. Se pregunta la primera vez o si ya no se encuentra."""
    loc = leer_ubicacion()
    if loc and os.path.isdir(loc):
        return con_carpeta_app(loc)
    msg = (f"Elija dónde crear la carpeta '{APP_NAME}'.\nDentro de ella se guardará todo:\nlos datos, las facturas, conduces, cotizaciones,\n"
           "órdenes, notas, reportes y respaldos.") if not loc else (
           f"No se encuentra la carpeta:\n{loc}\n\nElija dónde está, o una carpeta nueva.")
    while True:
        messagebox.showinfo("Carpeta del programa", msg, parent=root)
        d = filedialog.askdirectory(title="Carpeta del programa", mustexist=False, parent=root)
        if not d:
            if messagebox.askyesno("Carpeta del programa", "Sin carpeta el programa no puede abrir.\n¿Salir?", parent=root):
                root.destroy(); sys.exit(0)
            continue
        d = os.path.normpath(d)
        if os.path.basename(d).lower() != APP_NAME.lower():
            d = os.path.join(d, APP_NAME)
        try:
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, ".prueba_escritura"); open(p, "w").close(); os.remove(p)
        except OSError as e:
            messagebox.showwarning("Carpeta del programa", f"No se puede usar esa carpeta:\n{e}", parent=root); continue
        migrar_viejas(d); crear_subcarpetas(d); guardar_ubicacion(d)
        return d


class App:
    def __init__(self):
        self.root = tk.Tk(); self.root.withdraw(); menu_edicion(self.root)
        self.root.bind("<Map>", self._restaurar_ventanas, add="+")
        loc = elegir_carpeta_inicial(self.root)
        self.db = DB(loc=loc)
        self.gl = Contab(self.db)
        if not self.db.cfg("fix_servicio_1001"):   # "transporte" (1001) es un servicio: no lleva inventario
            self.db.con.execute("UPDATE products SET servicio=1 WHERE code='1001' AND lower(trim(descr))='transporte'")
            self.db.set_cfg("fix_servicio_1001", "1")
        if not self.db.cfg("fix_costo_inv_serv"):
            # servicios que ya recibieron o pasaron costo por transferencia: se anota cuánto de su costo vino del inventario
            for t in self.db.q("SELECT origen, detalle FROM cost_transfers WHERE reversada=0"):
                dt = json.loads(t["detalle"])
                self.db.con.execute("UPDATE products SET costo_inv=COALESCE(costo_inv,0)-? WHERE code=? AND COALESCE(servicio,0)=1",
                                    (dt["origen"][2], dt["origen"][0]))
                for c_, q_, add_ in dt["destinos"]:
                    self.db.con.execute("UPDATE products SET costo_inv=COALESCE(costo_inv,0)+? WHERE code=? AND COALESCE(servicio,0)=1", (add_, c_))
            self.db.set_cfg("fix_costo_inv_serv", "1")
        if not self.db.cfg("fix_serv_negativos"):
            # un servicio no lleva inventario: se quitan sus movimientos de existencia (quedaba en -1), sin asientos
            for code in self.db.servicios():
                if self.db.con.execute("SELECT COUNT(*) FROM gl_jv WHERE ref IN (SELECT 'AJ:'||rowid FROM stock_moves "
                                       "WHERE code=? AND kind='A')", (code,)).fetchone()[0]:
                    continue   # si algún ajuste suyo tiene asiento, no se toca
                self.db.con.execute("DELETE FROM stock_moves WHERE code=?", (code,))
                self.db.con.execute("UPDATE products SET stock_base=0 WHERE code=?", (code,))
            self.db.set_cfg("fix_serv_negativos", "1")
        SERVICIOS.clear(); SERVICIOS.update(self.db.servicios())
        try:
            self.renombrar_pdfs_viejos()
        except Exception:
            pass
        ui_contab.H.update(fecha_entry=fecha_entry, read_dmy=read_dmy, dmy=dmy, Picker=Picker,
                           open_file=open_file, form_dialog=form_dialog)
        self.root.deiconify()
        self.root.title(f"{NOMBRE} {VERSION}  -  Facturación y Contabilidad")
        self.root.geometry("1200x720")
        _centrar(self.root)
        try:
            base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
            self.root.iconbitmap(default=os.path.join(base, "icono.ico"))
        except Exception:
            pass
        try:
            ttk.Style().theme_use("vista" if sys.platform.startswith("win") else "clam")
        except tk.TclError:
            pass
        self.root.configure(bg="#f4f4f4")
        self.banner = tk.Label(self.root, text="", bg="#fff3cd", fg="#7a5200", anchor="w",
                               font=("Segoe UI", 10, "bold"), padx=8)
        self.banner.pack(fill="x")
        nb = ttk.Notebook(self.root); nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.nb = nb
        self.tab_ventas(ttk.Frame(nb)); self.tab_clientes(ttk.Frame(nb)); self.tab_productos(ttk.Frame(nb))
        self.tab_cxc(ttk.Frame(nb))
        self.tab_cxp(ttk.Frame(nb))
        self.docs = {k: DocTab(self, k) for k in ("Q", "G", "O", "NC", "ND")}
        self.diario = ui_contab.DiarioTab(self)
        self.tab_reportes(ttk.Frame(nb)); self.tab_respaldo(ttk.Frame(nb)); self.tab_config(ttk.Frame(nb))
        self.catalogo = ui_contab.CuentasTab(self, self.nb_cfg)
        self.rep_cont = ui_contab.ReportesContTab(self, self.rep_cont_box, self.nb_cfg, self.resp_cont_box)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh_all()
        if not self.db.one("SELECT 1 FROM invoices LIMIT 1"):
            self.root.after(300, lambda: messagebox.showinfo(
                "Bienvenido", "Para empezar, vaya a la pestaña 'Respaldo' y pulse\n"
                              "'Importar respaldo de Monica' (el .zip o la carpeta, por ejemplo JUEVES)."))

    # ----- contabilidad: asiento de cada documento -----
    def gl_doc(self, parent, ref, titulo, info, descr, fecha, op=None, montos=None):
        """None = no guardar el documento; False = no lleva asiento; tupla = asiento listo (automatico)."""
        return ui_contab.pedir_asiento_documento(parent, self.gl, ref, titulo, info, descr, fecha, op, montos)

    def gl_grabar(self, parent, r):
        if r:
            ui_contab.grabar_asiento_documento(parent, self.gl, r)
            ref = (r[0] or {}).get("ref") or ""
            try:   # ya tiene su asiento: se le quita el *
                self.gl.con.execute("DELETE FROM gl_despues WHERE ref=?", (ref,)); self.gl.con.commit()
            except Exception:
                pass
            if ref.startswith("F:"):
                try:
                    self.cobradas_directo([int(ref[2:])], parent)
                except ValueError:
                    pass
            if ref.startswith("O:"):
                try:
                    self.pagadas_directo([int(ref[2:])], parent)   # solo actúa si la orden ya está Recibida
                except ValueError:
                    pass

    NOTA_DIRECTO = "Cobrada directo en el asiento de la factura"

    def _directo_pendiente(self, n):
        """Monto cobrado directo (en el asiento de la factura, sin pasar por CxC) que aún no está registrado
        como cobro en Facturación. Sirve para pago total o parcial: total de la factura menos lo que el
        asiento cargó a Cuentas por cobrar, menos lo ya registrado así."""
        gl, db = self.gl, self.db
        cxc = ui_contab.cta_auto(gl, "cxc")
        jid = gl.asiento_de(f"F:{n}")
        if not cxc or not jid: return 0.0
        inv = db.one("SELECT total FROM invoices WHERE nro=? AND deleted=0", (n,))
        if not inv: return 0.0
        a_cxc = gl.con.execute("SELECT COALESCE(SUM(amount),0) FROM gl_lines WHERE jv_id=? AND account_id=?",
                               (jid, cxc)).fetchone()[0] or 0
        ya = db.one("SELECT COALESCE(SUM(amount),0) FROM payments WHERE nro=? AND note=?", (n, self.NOTA_DIRECTO))[0] or 0
        directo = round((inv["total"] or 0) - a_cxc - ya, 2)
        return max(0.0, min(directo, db.invoice_saldo(n)))

    def cobradas_directo(self, nros, parent=None):
        """Facturas cuyo asiento cobró todo o parte directo a banco/caja (sin CxC) y que en Facturación siguen
        con saldo: registra solo ese cobro (total o parcial), sin preguntar. Se registra en Facturación SIN otro
        asiento (el dinero ya entró con el asiento de la factura)."""
        from tkinter import simpledialog
        gl, db = self.gl, self.db
        gl.con.execute("CREATE TABLE IF NOT EXISTS gl_ya_en_diario(ref TEXT PRIMARY KEY, fecha TEXT)")
        hechos = 0
        for n in nros:
            monto = self._directo_pendiente(n)
            if monto <= 0.005: continue
            inv = db.one("SELECT date, name, total FROM invoices WHERE nro=?", (n,))
            saldo = db.invoice_saldo(n)
            tipo = "todo" if abs(monto - saldo) < 0.005 else "una parte"
            v = monto   # automático: el dinero ya entró con el asiento de la factura, no se pregunta
            db.add_payment(n, round(v, 2), "Contado", parse_date(inv["date"]) or datetime.date.today(), self.NOTA_DIRECTO)
            pid = db.one("SELECT MAX(id) FROM payments")[0]
            gl.con.execute("INSERT OR REPLACE INTO gl_ya_en_diario(ref, fecha) VALUES(?,?)",
                           (f"PAGO:{pid}", datetime.date.today().isoformat())); gl.con.commit()
            hechos += 1
        if hechos: self.refresh_all()
        return hechos

    NOTA_DIRECTO_C = "Pagada directo en el asiento de la compra"

    def _pago_directo_pendiente(self, n):
        """Compra recibida cuyo asiento pagó todo o parte directo (banco, tarjeta, línea de crédito: sin pasar por
        Suplidores por pagar) y que en Facturación sigue como cuenta por pagar: total de la compra menos lo que
        el asiento acreditó a Suplidores por pagar, menos lo ya registrado así."""
        gl, db = self.gl, self.db
        cxp = ui_contab.cta_auto(gl, "cxp")
        jid = gl.asiento_de(f"O:{n}")
        if not cxp or not jid: return 0.0
        o = db.one("SELECT total FROM odocs WHERE kind='O' AND nro=? AND deleted=0 AND status='Recibida'", (n,))
        if not o: return 0.0
        a_cxp = -(gl.con.execute("SELECT COALESCE(SUM(amount),0) FROM gl_lines WHERE jv_id=? AND account_id=?",
                                 (jid, cxp)).fetchone()[0] or 0)
        ya = db.one("SELECT COALESCE(SUM(amount),0) FROM ap_payments WHERE nro=? AND note=?", (n, self.NOTA_DIRECTO_C))[0] or 0
        directo = round((o["total"] or 0) - a_cxp - ya, 2)
        return max(0.0, min(directo, db.ap_saldo(n)))

    def compras_pagadas_directo(self):
        out = []
        for r in self.gl.con.execute("SELECT ref FROM gl_jv WHERE ref LIKE 'O:%'").fetchall():
            try:
                n = int(r["ref"][2:])
            except ValueError:
                continue
            if self._pago_directo_pendiente(n) > 0.005:
                out.append(n)
        return out

    def pagadas_directo(self, nros, parent=None):
        """Registra en Facturación (SIN otro asiento) lo que el asiento de la compra ya pagó directo, para que
        deje de salir en Cuentas por pagar. Automático, sin preguntar (igual que las facturas cobradas directo)."""
        gl, db = self.gl, self.db
        gl.con.execute("CREATE TABLE IF NOT EXISTS gl_ya_en_diario(ref TEXT PRIMARY KEY, fecha TEXT)")
        hechos = 0
        for n in nros:
            monto = self._pago_directo_pendiente(n)
            if monto <= 0.005: continue
            o = db.one("SELECT date, name, total FROM odocs WHERE kind='O' AND nro=?", (n,))
            saldo = db.ap_saldo(n)
            tipo = "toda" if abs(monto - saldo) < 0.005 else "una parte"
            db.add_ap_payment(n, round(monto, 2), "Directo", parse_date(o["date"]) or datetime.date.today(), self.NOTA_DIRECTO_C)
            pid = db.one("SELECT MAX(id) FROM ap_payments")[0]
            gl.con.execute("INSERT OR REPLACE INTO gl_ya_en_diario(ref, fecha) VALUES(?,?)",
                           (f"APPAGO:{pid}", datetime.date.today().isoformat())); gl.con.commit()
            hechos += 1
        if hechos: self.refresh_all()
        return hechos

    def facturas_cobradas_directo(self):
        """Facturas con cobro directo en su asiento que todavía no está registrado en Facturación."""
        out = []
        for r in self.gl.con.execute("SELECT ref FROM gl_jv WHERE ref LIKE 'F:%'").fetchall():
            try:
                n = int(r["ref"][2:])
            except ValueError:
                continue
            if self._directo_pendiente(n) > 0.005:
                out.append(n)
        return out

    # ----- contabilizar asientos pendientes -----
    def pendientes_contables(self, d1, d2):
        """Documentos de Facturación entre d1 y d2 (AAAA-MM-DD) que no tienen asiento. Lista ordenada por fecha."""
        gl, db = self.gl, self.db
        out = []
        gl.con.execute("CREATE TABLE IF NOT EXISTS gl_ya_en_diario(ref TEXT PRIMARY KEY, fecha TEXT)")
        ya = {r[0] for r in gl.con.execute("SELECT ref FROM gl_ya_en_diario")}
        gl.con.execute("CREATE TABLE IF NOT EXISTS gl_despues(ref TEXT PRIMARY KEY, fecha TEXT)")
        despues = {r[0] for r in gl.con.execute("SELECT ref FROM gl_despues")}   # 'Hacer después': siempre se proponen
        gl.con.execute("CREATE TABLE IF NOT EXISTS gl_agrupado(ref TEXT PRIMARY KEY, principal TEXT, op TEXT, montos TEXT)")
        agr = {r[0]: r[1] for r in gl.con.execute("SELECT ref, principal FROM gl_agrupado")}
        def tiene(ref):
            """Tiene asiento propio, o va dentro del asiento de otro documento de la misma operación y día."""
            return bool(gl.asiento_de(ref) or (ref in agr and gl.asiento_de(agr[ref])))
        def ok(ref, fecha):
            if ref in despues: return not tiene(ref)   # con *: siempre pendiente hasta que tenga su asiento
            return d1 <= (fecha or "")[:10] <= d2 and ref not in ya and not tiene(ref)
        def fd(s):
            return dmy(parse_date(s[:10])) if s else ""
        def a_credito(fecha, vence, terms):
            """Factura/compra a crédito: vence después de su fecha y no es de contado/efectivo."""
            if (terms or "").strip().lower() in ("efectivo", "contado", "cash", "transferencia/cheque"): return False
            return bool(vence) and (vence or "")[:10] > (fecha or "")[:10]
        def lns(rows):
            return [dict(code=r["code"] or "", qty=r["qty"] or 0, price=r["price"] or 0, cost=r["cost"] or 0, itbis=r["itbis"] or 0,
                         cost_local=(r["cost_local"] or 0) if "cost_local" in r.keys() else 0) for r in rows]
        # cuentas de ventas: si el asiento de una factura no lleva a ventas lo mismo que la factura, también queda pendiente
        cv = {c for c in (ui_contab.cta_auto(gl, "ventas_fiscal"), ui_contab.cta_auto(gl, "ventas_libres")) if c}
        for x in (db.cfg("gl_cuentas_ventas") or "").split(","):
            c = gl.cuenta_por_codigo(x.strip()) if x.strip() else None
            if c: cv.add(c["id"])
        GRUPOS = {"venta": ("ventas", "inventario", "costo"), "nd": ("ventas",), "nc": ("ventas", "inventario", "costo"),
                  "compra": ("inventario",), "cobro": ("cxc",), "cobro_exceso": ("cxc",), "pago": ("cxp",), "ajuste": ("inventario",)}
        def grupo(k):
            if k == "ventas": return cv
            c = ui_contab.cta_auto(gl, k)
            return {c} if c else set()
        def descuadrada(ref, op, montos):
            """El asiento existe pero no lleva a ventas / inventario / costo / CxC / CxP lo mismo que el documento."""
            jid = gl.asiento_de(ref)
            if not jid or ref in ya: return False
            try:
                esp = ui_contab.lineas_auto(gl, op, montos)
                for o2, m2j in gl.con.execute("SELECT op, montos FROM gl_agrupado WHERE principal=?", (ref,)).fetchall():
                    esp += ui_contab.lineas_auto(gl, o2, json.loads(m2j))
            except Exception:
                return False
            for k in GRUPOS.get(op, ()):
                g = grupo(k)
                if not g: continue
                e = sum(l["amount"] for l in esp if l["account_id"] in g)
                v = gl.con.execute(f"SELECT COALESCE(SUM(amount),0) FROM gl_lines WHERE jv_id=? AND account_id IN ({','.join('?' * len(g))})",
                                   (jid, *g)).fetchone()[0] or 0
                if abs(round(v - e, 2)) >= 0.01: return True
            return False
        def revisar(ref, fecha, op, montos):
            """(incluir, no_cuadra): sin asiento -> se propone; con asiento que no cuadra -> se propone para reemplazarlo."""
            if ok(ref, fecha): return True, False
            if d1 <= (fecha or "")[:10] <= d2 and descuadrada(ref, op, montos): return True, True
            return False, False
        NOCUADRA = "EL ASIENTO ACTUAL NO CUADRA CON EL DOCUMENTO: al dar OK se reemplaza por este.\n"
        for h in db.q("SELECT * FROM invoices WHERE deleted=0 AND (date BETWEEN ? AND ? OR 'F:'||nro IN (SELECT ref FROM gl_despues)) "
                      "ORDER BY date, nro", (d1, d2)):
            ref = f"F:{h['nro']}"
            ls = lns(db.q("SELECT * FROM lines WHERE nro=? ORDER BY pos", (h["nro"],)))
            dsc = h["discount"] or 0
            mnt = dict(montos_doc(ls, dsc), fiscal=(h["tipo"] or 0) != 0)
            inc, mal = revisar(ref, h["date"], "venta", mnt)
            if not inc: continue
            out.append(dict(fecha=h["date"][:10], ref=ref, tipo="Factura", titulo=f"Asiento de la factura {h['nro']}"
                            + ("  (NO CUADRA con la factura)" if mal else ""),
                            info=(NOCUADRA if mal else "")
                                 + f"FACTURA con fecha {fd(h['date'])}\n" + info_documento(db, "F", h["nro"], dict(h), ls, dsc, h["tipo"], h["ncf"]),
                            descr=nombre_asiento("F", h['nro'], h['name']), op="venta", montos=mnt, raiz=ref))
        for h in db.q("SELECT * FROM odocs WHERE deleted=0 AND kind IN ('NC','ND','O') AND (date BETWEEN ? AND ? "
                      "OR kind||':'||nro IN (SELECT ref FROM gl_despues)) "
                      "ORDER BY date, nro", (d1, d2)):
            k = h["kind"]
            if k == "G" and (h["factura"] or 0): continue
            if k == "O" and h["status"] != "Recibida": continue
            if k in ("NC", "ND") and h["factura"] and ref not in despues:
                fi = db.one("SELECT date FROM invoices WHERE nro=?", (h["factura"],))
                if fi and (fi[0] or "")[:10] < d1: continue   # nota de una factura anterior al rango
            ref = f"{k}:{h['nro']}"
            ls = lns(db.q("SELECT * FROM olines WHERE kind=? AND nro=? ORDER BY pos", (k, h["nro"])))
            dsc = h["discount"] or 0
            fiscal = False
            if k in ("NC", "ND") and h["factura"]:
                t = db.one("SELECT tipo FROM invoices WHERE nro=?", (h["factura"],))
                fiscal = bool(t and (t[0] or 0) != 0)
            op = {"NC": "nc", "ND": "nd", "G": "conduce", "O": "compra"}[k]
            mnt = dict(montos_doc(ls, dsc), devolucion=h["status"] == "Con devolución", fiscal=fiscal)
            inc, mal = revisar(ref, h["date"], op, mnt)
            if not inc: continue
            out.append(dict(fecha=h["date"][:10], ref=ref, tipo=KIND_NAME[k], titulo=f"Asiento de {KIND_NAME[k].lower()} {h['nro']}"
                            + ("  (NO CUADRA)" if mal else ""),
                            info=(NOCUADRA if mal else "") + f"{KIND_NAME[k].upper()} con fecha {fd(h['date'])}\n" + info_documento(db, k, h["nro"], dict(h), ls, dsc),
                            descr=nombre_asiento(k, h['nro'], quien_compra(h['name'], h['seller']) if k == "O" else h['name']), op=op, montos=mnt,
                            raiz=f"F:{h['factura']}" if k in ("NC", "ND") and h["factura"] else ref))
        for p in db.q("SELECT p.*, i.name, i.date AS fdate, i.due AS fdue, i.terms AS fterms FROM payments p LEFT JOIN invoices i ON i.nro=p.nro "
                      "WHERE (p.date BETWEEN ? AND ? OR 'PAGO:'||p.id IN (SELECT ref FROM gl_despues)) ORDER BY p.date, p.id", (d1, d2)):
            ref = f"PAGO:{p['id']}"
            inc, mal = revisar(ref, p["date"], "cobro", dict(monto=p["amount"] or 0))
            if not inc: continue
            if (p["fdate"] or "")[:10] < d1 and not a_credito(p["fdate"], p["fdue"], p["fterms"]) and ref not in despues:
                continue   # cobro de una factura de contado anterior al rango: ya está en el resumen de ese mes
            out.append(dict(fecha=p["date"][:10], ref=ref, tipo="Cobro", titulo=f"Asiento del cobro de la factura {p['nro']}" + ("  (NO CUADRA)" if mal else ""),
                            info=(NOCUADRA if mal else "") + f"COBRO con fecha {fd(p['date'])} de la factura {p['nro']} (factura con fecha {fd(p['fdate'])}"
                                 f"{', a crédito' if (p['fdate'] or '')[:10] < d1 else ''})   {p['name'] or ''}\nMonto {m2(p['amount'] or 0)}   Forma: {p['method'] or ''}",
                            descr=nombre_cobro(db, p['nro'], p['name'], p["amount"] or 0, p["id"]), op="cobro", montos=dict(monto=p["amount"] or 0), raiz=f"F:{p['nro']}"))
        for p in db.q("SELECT p.*, o.name, o.date AS fdate, o.due AS fdue, o.terms AS fterms FROM ap_payments p LEFT JOIN odocs o ON o.kind='O' AND o.nro=p.nro "
                      "WHERE (p.date BETWEEN ? AND ? OR 'APPAGO:'||p.id IN (SELECT ref FROM gl_despues)) ORDER BY p.date, p.id", (d1, d2)):
            ref = f"APPAGO:{p['id']}"
            inc, mal = revisar(ref, p["date"], "pago", dict(monto=p["amount"] or 0))
            if not inc: continue
            if (p["fdate"] or "")[:10] < d1 and not a_credito(p["fdate"], p["fdue"], p["fterms"]) and ref not in despues:
                continue   # pago de una compra de contado anterior al rango
            out.append(dict(fecha=p["date"][:10], ref=ref, tipo="Pago a suplidor", titulo=f"Asiento del pago de la compra {p['nro']}" + ("  (NO CUADRA)" if mal else ""),
                            info=(NOCUADRA if mal else "") + f"PAGO A SUPLIDOR con fecha {fd(p['date'])}, compra {p['nro']} (compra con fecha {fd(p['fdate'])})   {p['name'] or ''}\nMonto {m2(p['amount'] or 0)}   Forma: {p['method'] or ''}",
                            descr=nombre_asiento("APPAGO", p['nro'], p['name']), op="pago", montos=dict(monto=p["amount"] or 0), raiz=f"O:{p['nro']}"))
        hoy_iso = datetime.date.today().isoformat()
        for m in db.q("SELECT s.rowid AS id, s.code, s.qty, s.date, s.cost, p.descr, p.cost AS pcost FROM stock_moves s "
                      "LEFT JOIN products p ON p.code=s.code WHERE s.kind='A' AND (s.date BETWEEN ? AND ? "
                      "OR COALESCE(s.date,'')='' OR 'AJ:'||s.rowid IN (SELECT ref FROM gl_despues))", (d1, d2)):
            ref = f"AJ:{m['id']}"
            if m["code"] in SERVICIOS: continue   # un servicio no lleva inventario: su ajuste no va al diario
            viejo = not m["date"]   # ajuste viejo sin fecha: se muestra una vez con fecha de hoy
            costo = m["cost"] if (m["cost"] or 0) else (m["pcost"] or 0)
            val = round((m["qty"] or 0) * costo, 2)
            inc, mal = revisar(ref, m["date"] or hoy_iso, "ajuste", dict(monto=val))
            if not inc: continue
            m = dict(m); m["cost"] = costo; m["date"] = m["date"] or hoy_iso
            if viejo: m["descr"] = (m["descr"] or "") + "  (ajuste viejo sin fecha: si ya está en el diario, márquelo así)"
            out.append(dict(fecha=m["date"][:10], ref=ref, tipo="Ajuste de inventario", titulo=f"Asiento del ajuste de inventario {m['code']}" + ("  (NO CUADRA)" if mal else ""),
                            info=(NOCUADRA if mal else "") + f"AJUSTE DE INVENTARIO con fecha {fd(m['date'])}   {m['code']} {m['descr'] or ''}\n"
                                 f"Cantidad {(m['qty'] or 0):+,.2f}   Costo unitario {m2(m['cost'] or 0)}   Valor {m2(val)}",
                            descr=f"Ajuste de inventario {fd(m['date'])} {m['code']}", op="ajuste", montos=dict(monto=val), raiz=ref))
        out.sort(key=lambda x: (x["fecha"], x["ref"]))
        return out

    def transito_por_pasar(self):
        """Solo las cuentas en tránsito con dinero (la 2da caja chica no entra en la conciliación)."""
        return [(c, v) for c, v in self.balances_por_pasar() if "transito" in sin_tildes(c["name"])]

    def balances_por_pasar(self):
        """[(cuenta, monto)] de Segunda caja chica y cuentas en tránsito: lo que entró desde la fecha de arranque
        (movimiento neto desde esa fecha) si es mayor que cero. Lo anterior a la fecha de arranque no se toca."""
        import unicodedata
        def norm(s):
            t = "".join(ch for ch in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(ch) != "Mn")
            return " ".join(t.replace(".", " ").split())   # "2da. caja chica" = "2da caja chica"
        d1 = (self.gl.arranque() or "")[:10]
        if not d1: return []
        out = []
        for c in self.gl.cuentas():
            if any(k in norm(c["name"]) for k in ("segunda caja chica", "2da caja chica", "en transito")):
                v = self.gl.con.execute("SELECT COALESCE(SUM(l.amount),0) FROM gl_lines l JOIN gl_jv j ON j.id=l.jv_id "
                                        "WHERE l.account_id=? AND j.date>=?", (c["id"], d1)).fetchone()[0]
                v = round(v or 0, 2)
                # saldo anterior a la fecha de arranque: se ofrece una sola vez (si no es real se marca y no vuelve)
                if not self.db.cfg(f"gl_viejo_ok_{c['id']}"):
                    viejo = self.gl.con.execute("SELECT COALESCE(SUM(l.amount),0) FROM gl_lines l JOIN gl_jv j ON j.id=l.jv_id "
                                                "WHERE l.account_id=? AND j.date<?", (c["id"], d1)).fetchone()[0]
                    viejo = round(viejo or 0, 2)
                    if viejo > 0: v = round(v + viejo, 2)
                if v > 0: out.append((c, v))
        return out

    def pasar_caja_chica(self, solo_transito=False):
        """Ofrece pasar lo que hay en 2da caja chica / en tránsito (desde la fecha de arranque) a Canopolis o
        Miguel Canahuate BHD. Cada asiento se aprueba (OK) o se rechaza (queda pendiente)."""
        import unicodedata
        def norm(s):
            t = "".join(ch for ch in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(ch) != "Mn")
            return " ".join(t.replace(".", " ").split())   # "2da. caja chica" = "2da caja chica"
        gl = self.gl; hoy = datetime.date.today()
        d1 = (gl.arranque() or "")[:10]
        for caja, saldo in (self.transito_por_pasar() if solo_transito else self.balances_por_pasar()):
            ctas = gl.cuentas()
            nom = f"{caja['code']} {caja['name']}"
            viejo_inc = 0
            if not self.db.cfg(f"gl_viejo_ok_{caja['id']}"):
                viejo = round(gl.con.execute("SELECT COALESCE(SUM(l.amount),0) FROM gl_lines l JOIN gl_jv j ON j.id=l.jv_id "
                                             "WHERE l.account_id=? AND j.date<?", (caja["id"], d1)).fetchone()[0] or 0, 2)
                if viejo > 0:
                    r = messagebox.askyesnocancel(nom, f"{nom} tenía un saldo de {m2(viejo)} antes del {dmy(parse_date(d1))}.\n\n"
                                                  "¿Ese saldo es real y lo va a depositar ahora?\n\n"
                                                  "Sí = se incluye en el depósito\nNo = no es real: no se vuelve a mostrar\n"
                                                  "Cancelar = decidir después")
                    if r is None:
                        saldo = round(saldo - viejo, 2)
                    elif r is False:
                        self.db.set_cfg(f"gl_viejo_ok_{caja['id']}", "1"); saldo = round(saldo - viejo, 2)
                    else:
                        viejo_inc = viejo
                    if saldo <= 0.005: continue
            destinos = [c for c in ctas if not c["suspended"] and c["id"] != caja["id"] and
                        any(x in norm(c["name"]) for x in ("canopolis", "miguel canahuate"))]
            if not destinos:
                messagebox.showwarning(nom, f"{nom} tiene {m2(saldo)} por depositar, pero no encontré activas "
                                       "las cuentas Canopolis ni Miguel Canahuate BHD en el catálogo."); continue
            # uno por uno: cada entrada a la caja desde la fecha de arranque (lo que ya salió se descuenta de las más viejas)
            ent = gl.con.execute("SELECT j.date, j.descr, j.number, l.amount FROM gl_lines l JOIN gl_jv j ON j.id=l.jv_id "
                                 "WHERE l.account_id=? AND j.date>=? AND l.amount>0 ORDER BY j.date, j.id", (caja["id"], d1)).fetchall()
            items = []
            sobra = round(sum(r["amount"] for r in ent) - (saldo - viejo_inc), 2)
            if viejo_inc > 0.005: items.append((viejo_inc, f"saldo anterior al {dmy(parse_date(d1))}", "Depósito saldo anterior"))
            for r in ent:
                v = round(r["amount"], 2)
                if sobra > 0.005:
                    q = min(sobra, v); sobra = round(sobra - q, 2); v = round(v - q, 2)
                if v > 0.005:
                    import re
                    mm = re.match(r"\s*cobro (?:de )?factura\s+[^\s,]+,?\s+(.*)", r["descr"] or "", re.I)
                    simple = f"Depósito cobro venta a {mm.group(1).strip()}" if mm and mm.group(1).strip() else f"Depósito {(r['descr'] or '').strip()}".strip()
                    items.append((v, f"asiento {r['number'] or ''} del {dmy(parse_date(r['date'][:10]))}  {r['descr'] or ''}".strip(), simple))
            if not items: items = [(saldo, "", f"Depósito {caja['name'].lower()}")]
            for saldo, quien, simple in items:
                top = tk.Toplevel(self.root); top.title(f"Balance de {caja['name']}"); top.transient(self.root); top.grab_set()
                top.resizable(False, False)
                ttk.Label(top, text=f"{nom} tiene {m2(saldo)} por depositar ({quien}).\n\n"
                                    "¿Desea pasar ese balance a otra cuenta?", justify="left", padding=14).pack(anchor="w")
                elegido = {"c": None}
                for c in destinos:
                    ttk.Button(top, text=f"Pasar a {c['code']} {c['name']}", width=50,
                               command=lambda c=c: (elegido.update(c=c), top.destroy())).pack(padx=14, pady=3)
                ttk.Button(top, text="No pasar el balance", width=50, command=top.destroy).pack(padx=14, pady=(8, 14))
                self.root.wait_window(top)
                c = elegido["c"]
                if not c: continue
                pre = [dict(amount=saldo, code=c["code"], sub1=None, sub2=None, sub3=None, name=""),
                       dict(amount=-saldo, code=caja["code"], sub1=None, sub2=None, sub3=None, name="")]
                d = ui_contab.AsientoDialog(self.root, gl, modo="guardar", titulo=f"Pasar balance de {caja['name']}",
                                            info=f"Débito {c['code']} {c['name']}   Crédito {nom}   Monto {m2(saldo)}\n"
                                                 "Revise el asiento y dé OK para grabarlo.",
                                            descr=simple, fecha=hoy, prellenar=pre,
                                            hacer_despues=True, texto_despues="Procesar después")
                self.root.wait_window(d)
                if d.result and d.result != "DESPUES":
                    self.refresh_all()
                    messagebox.showinfo(nom, f"Se pasó {m2(saldo)} a {c['code']} {c['name']}.")

    def cuadrar_valores(self, solo_revisar=False):
        """Cuadrar valores Fact & Drio. Gral: compara Ventas, Inventario, CxC y CxP de Facturación (lo que manda)
        con el Diario General y sugiere un asiento de ajuste por cada diferencia. Cada asiento se aprueba (OK),
        se cambia y se aprueba, o se rechaza (Cancelar = no se graba y la diferencia sigue)."""
        gl, db = self.gl, self.db
        hoy = datetime.date.today()
        if not gl.arranque():
            if solo_revisar: return 0
            messagebox.showwarning("Cuadrar valores", "Falta la fecha de arranque en Configuración > Contabilidad."); return
        d1 = gl.arranque()[:10]; d2 = hoy.isoformat()
        def cta(k):
            c = ui_contab.cta_auto(gl, k)
            return gl.cuenta(c) if c else None
        faltan = [n for k, n in (("cxc", "Cuentas por cobrar"), ("cxp", "Cuentas por pagar a suplidores"),
                                 ("inventario", "Inventario"), ("ventas_fiscal", "Ventas con comprobante"),
                                 ("ventas_libres", "Ventas libres")) if not cta(k)]
        if faltan:
            if solo_revisar: return 0
            messagebox.showwarning("Cuadrar valores", "Faltan estas cuentas en Configuración > Contabilidad > "
                                   "Cuentas automáticas:\n   " + "\n   ".join(faltan)); return
        sal = dict((c["id"], v) for c, v in gl.balanza(hoy.year, hoy.month))
        def mov(cid):
            r = gl.con.execute("SELECT COALESCE(SUM(l.amount),0) FROM gl_lines l JOIN gl_jv j ON j.id=l.jv_id "
                               "WHERE l.account_id=? AND j.date BETWEEN ? AND ?", (cid, d1, d2)).fetchone()[0]
            return round(r or 0, 2)
        # ---- Facturación
        cxc_f = round(sum(s for _, s in db.open_invoices(None)), 2)   # saldos a favor van a un pasivo, no restan aqui
        cxp_f = round(sum(s for _, s in db.open_payables(None)), 2)
        exist = db.stock_al(hoy)
        inv_f = round(sum(exist.get(p["code"], 0) * ((p["costo_inv"] or 0) if p["servicio"] else (p["cost"] or 0))
                          for p in db.q("SELECT code, cost, servicio, costo_inv FROM products")), 2)
        vf = {True: 0.0, False: 0.0}
        for r in db.q("SELECT subtotal, discount, tipo FROM invoices WHERE deleted=0 AND date BETWEEN ? AND ?", (d1, d2)):
            vf[(r["tipo"] or 0) != 0] += (r["subtotal"] or 0) - (r["discount"] or 0)
        for r in db.q("SELECT o.kind, o.subtotal, o.discount, i.tipo FROM odocs o LEFT JOIN invoices i ON i.nro=o.factura "
                      "WHERE o.kind IN ('NC','ND') AND o.deleted=0 AND o.date BETWEEN ? AND ?", (d1, d2)):
            neto = (r["subtotal"] or 0) - (r["discount"] or 0)
            vf[(r["tipo"] or 0) != 0] += neto if r["kind"] == "ND" else -neto
        # ---- conceptos: (nombre, cuenta, facturación, diario, signo)  signo 1 = saldo deudor, -1 = acreedor
        filas = [("Cuentas por cobrar (saldo al " + dmy(hoy) + ")", cta("cxc"), cxc_f, round(sal.get(cta("cxc")["id"], 0), 2), 1),
                 ("Inventario (valor al " + dmy(hoy) + ")", cta("inventario"), inv_f, round(sal.get(cta("inventario")["id"], 0), 2), 1),
                 ("Cuentas por pagar (saldo al " + dmy(hoy) + ")", cta("cxp"), cxp_f, round(-sal.get(cta("cxp")["id"], 0), 2), -1)]
        cf, cl = cta("ventas_fiscal"), cta("ventas_libres")
        per = f"del {dmy(parse_date(d1))} al {dmy(hoy)}"
        # cuentas de ventas que se usan en el diario (se pregunta una vez; se cambia en Configuración > Contabilidad)
        lista = db.cfg("gl_cuentas_ventas") or ""
        if not lista and solo_revisar:
            lista = ",".join(dict.fromkeys([cf["code"], cl["code"]]))
        if not lista:
            from tkinter import simpledialog
            lista = simpledialog.askstring("Cuentas de ventas", "¿Qué cuentas de ventas usa en el Diario General?\n"
                                           "Escriba los números separados por coma (se pregunta una sola vez;\n"
                                           "se cambia en Configuración > Contabilidad).",
                                           initialvalue=",".join(dict.fromkeys([cf["code"], cl["code"]])), parent=self.root)
            if not lista: return
            db.set_cfg("gl_cuentas_ventas", lista)
        cods = [x.strip() for x in lista.split(",") if x.strip()]
        ctas_v = [gl.cuenta_por_codigo(x) for x in cods]
        if any(c is None for c in ctas_v):
            if solo_revisar: return 0
            messagebox.showwarning("Cuadrar valores", f"Alguna cuenta de ventas no existe: {lista}\n"
                                   "Corríjala en Configuración > Contabilidad."); return
        ids_v = {c["id"] for c in ctas_v}
        if ids_v != {cf["id"], cl["id"]}:
            # varias cuentas de ventas: se compara el total; el ajuste va a ventas libres (se puede cambiar en la ventana)
            filas.append((f"Ventas, cuentas {', '.join(cods)} ({per})", cl, round(vf[True] + vf[False], 2),
                          -round(sum(mov(i) for i in ids_v), 2), -1))
        elif cf["id"] == cl["id"]:
            filas.append((f"Ventas ({per})", cf, round(vf[True] + vf[False], 2), -mov(cf["id"]), -1))
        else:
            filas.append((f"Ventas con comprobante ({per})", cf, round(vf[True], 2), -mov(cf["id"]), -1))
            filas.append((f"Ventas libres ({per})", cl, round(vf[False], 2), -mov(cl["id"]), -1))
        txt = "\n".join(f"{n}\n     Facturación {m2(f)}    Diario {m2(d)}    Diferencia {m2(round(f - d, 2))}"
                         for n, c, f, d, s in filas)
        txt += ("\n\nInventario de Facturación = existencia por último costo de compra (igual que el reporte "
                "'Valor del inventario').")
        # ajustes que el usuario pidió no volver a recordar (concepto + diferencia exacta; si la diferencia cambia, vuelve a salir)
        # documentos pendientes (con * o sin asiento): su monto NO se globaliza en un ajuste; se hacen uno por uno en Conciliar
        pmov, npend = {}, 0
        try:
            for p in self.pendientes_contables(d1, d2):
                npend += 1
                for l in ui_contab.lineas_auto(gl, p["op"], p["montos"]):
                    pmov[l["account_id"]] = pmov.get(l["account_id"], 0) + l["amount"]
                jid = gl.asiento_de(p["ref"])
                if jid:   # asiento que no cuadra: cuenta solo lo que le falta
                    for l in gl.con.execute("SELECT account_id, amount FROM gl_lines WHERE jv_id=?", (jid,)).fetchall():
                        pmov[l[0]] = pmov.get(l[0], 0) - (l[1] or 0)
        except Exception:
            pmov, npend = {}, 0
        def pend_de(n, c):
            ids = ids_v if n.startswith("Ventas, cuentas") else {c["id"]}
            return round(sum(pmov.get(i, 0) for i in ids), 2)
        filas_aj = [(n, c, f, round(d + s_ * pend_de(n, c), 2), s_) for n, c, f, d, s_ in filas]
        ign = set(x for x in (db.cfg("gl_cuadre_ignorar") or "").split("\n") if x)
        clave = lambda x: f"{x[0].split(' (')[0]}|{round(x[2] - x[3], 2):.2f}"
        difs = [x for x in filas_aj if abs(round(x[2] - x[3], 2)) >= 0.005 and clave(x) not in ign]
        omit = [x for x in filas_aj if abs(round(x[2] - x[3], 2)) >= 0.005 and clave(x) in ign]
        explicadas = npend and any(abs(round(a[2] - a[3], 2)) >= 0.005 for a in filas)
        if solo_revisar:
            return len(difs)
        if not self._ventana_cuadre(filas, omit, difs, per, hoy, npend if explicadas else 0):
            return
        hechos = norec = despues = 0
        for i, (n, c, f, d, s) in enumerate(difs, 1):
            dif = round((f - d) * s, 2)
            if n.startswith("Inventario") and not messagebox.askyesno(
                    "Inventario", f"Inventario: Facturación {m2(f)}, Diario {m2(d)}.\n\n"
                    "Facturación valora la existencia al último costo de compra; el diario acumula el costo real de "
                    "cada movimiento. Parte o toda la diferencia puede venir solo de ese método.\n\n"
                    "¿Ajustar igual el diario al valor de Facturación?", default="no"):
                continue
            pre = [dict(amount=dif, code=c["code"], sub1=None, sub2=None, sub3=None, name=""),
                   dict(amount=-dif, code="", sub1=None, sub2=None, sub3=None, name="")]
            dlg = ui_contab.AsientoDialog(self.root, gl, modo="guardar",
                                          titulo=f"Ajuste {i} de {len(difs)}: {n.split(' (')[0]}",
                                          info=f"{n}\nFacturación {m2(f)}   Diario {m2(d)}   Ajuste a {c['code']} {c['name']}: "
                                               f"{m2(abs(dif))} {'débito' if dif > 0 else 'crédito'}\n"
                                               "Escriba o busque (F2) la contrapartida en la segunda línea. OK = aprobar, Cancelar = rechazar.",
                                          descr=f"Ajuste de {n.split(' (')[0].lower()} {dmy(hoy)}", fecha=hoy, prellenar=pre,
                                          no_recordar=True, hacer_despues=True)
            self.root.wait_window(dlg)
            if dlg.result == "DESPUES":
                despues += 1
            elif dlg.result == "NOREC":
                ign.add(clave((n, c, f, d, s))); db.set_cfg("gl_cuadre_ignorar", "\n".join(sorted(ign))); norec += 1
            elif dlg.result: hechos += 1
        self.refresh_all()
        messagebox.showinfo("Cuadrar valores Fact & Drio. Gral", f"Ajustes grabados: {hechos}\n"
                            f"Para hacer después: {despues}\nNo se volverán a recordar: {norec}\n"
                            f"Rechazados (siguen con diferencia): {len(difs) - hechos - norec - despues}")

    def asientos_conduces(self):
        """Asientos de conduces (de antes de la 1.8): los conduces ya no llevan asiento y duplican el costo."""
        return self.gl.con.execute("SELECT id, number, date, descr, amount FROM gl_jv WHERE ref LIKE 'G:%' "
                                   "AND ref NOT LIKE '%#anulado%' ORDER BY date").fetchall()

    def borrar_asientos_conduces(self):
        filas = self.asientos_conduces()
        borrados = 0
        for r in filas:
            if messagebox.askyesno("Asientos de conduces",
                                   f"Asiento {r['number'] or ''} del {dmy(r['date'])}: {r['descr']}   Monto {m2(r['amount'] or 0)}\n\n"
                                   "Los conduces ya no llevan asiento (el costo va con la factura) y este lo duplica.\n"
                                   "El conduce en Facturación no se toca.\n\n¿Borrar este asiento?", icon="warning"):
                try:
                    self.gl.borrar_asiento(r["id"]); borrados += 1
                except Exception as e:
                    messagebox.showwarning("Asientos de conduces", str(e))
        if borrados: self.refresh_all()
        return borrados

    def _ventana_cuadre(self, filas, omit, difs, per, hoy, npend=0):
        """Tabla del cuadre: Concepto | Facturación | Diario General | Diferencia (verde = cuadra, rojo = diferencia).
        Devuelve True si el usuario quiere revisar los ajustes."""
        fuente = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
        VERDE, ROJO, CAB, BORDE, GRIS = "#1b7f3b", "#c62828", "#e8eef7", "#9a9a9a", "#555555"
        top = tk.Toplevel(self.root); top.title("Cuadrar valores Fact & Drio. Gral"); top.configure(bg="white")
        top.transient(self.root); top.grab_set(); top.resizable(False, False)
        tk.Label(top, text=f"Cuadre Facturación vs Diario General al {dmy(hoy)}", bg="white",
                 font=(fuente, 12, "bold")).pack(anchor="w", padx=14, pady=(12, 6))
        marco = tk.Frame(top, bg=BORDE, bd=0, padx=1, pady=1); marco.pack(fill="x", padx=14)
        tabla = tk.Frame(marco, bg="white"); tabla.pack(fill="both")
        anchos = (24, 14, 14, 11)
        for j, (t, w) in enumerate(zip(("Concepto", "Facturación", "Diario General", "Diferencia"), anchos)):
            tk.Label(tabla, text=t, bg=CAB, font=(fuente, 10, "bold"), width=w, relief="raised", bd=1,
                     padx=6, pady=4).grid(row=0, column=j, sticky="nsew")
        ign = {id(x) for x in omit}
        for i, (n, c, f, d, s) in enumerate(filas, 1):
            dif = round(f - d, 2)
            hay = abs(dif) >= 0.005
            color = ROJO if hay else VERDE
            peso = "bold" if hay else "normal"
            nombre = n.split(" (")[0] + ("*" if n.startswith("Ventas") else "") + ("  (no se recuerda)" if id((n, c, f, d, s)) in ign or any(x[0] == n for x in omit) else "")
            vals = (nombre, m2(f), m2(d), m2(dif))
            for j, (v, w) in enumerate(zip(vals, anchos)):
                tk.Label(tabla, text=v, bg="white", fg=color, font=(fuente, 10, peso), width=w,
                         anchor="w" if j == 0 else "e", padx=6, pady=5).grid(row=i, column=j, sticky="nsew")
        tk.Label(tabla, text="", bg="white", pady=4).grid(row=len(filas) + 1, column=0)
        nota = f"* Ventas {per}.  Saldos al {dmy(hoy)}.\nInventario al último costo de compra (igual que el reporte 'Valor del inventario')."
        tk.Label(top, text=nota, bg="white", fg=GRIS, justify="left", font=(fuente, 9)).pack(anchor="w", padx=14, pady=8)
        res = {"ok": False}
        bf = tk.Frame(top, bg="white")
        if difs:
            tk.Label(top, text=f"✖ Hay {len(difs)} diferencia(s). Al pulsar OK sale el asiento de ajuste de cada una, "
                               "uno por uno (OK / Cancelar / Hacer después).", bg="white", fg=ROJO,
                     font=(fuente, 11, "bold"), wraplength=640, justify="left").pack(anchor="w", padx=14)
            bf.pack(anchor="e", padx=14, pady=10)
            ttk.Button(bf, text="OK", width=12,
                       command=lambda: (res.update(ok=True), top.destroy())).pack(side="left", padx=4)
            top.protocol("WM_DELETE_WINDOW", lambda: (res.update(ok=True), top.destroy()))
        else:
            tk.Label(top, text=(f"✔ La diferencia es de {npend} documento(s) pendiente(s) (con *). Se asientan uno por uno en Conciliar, sin ajuste global."
                                if npend else "✔ Todo cuadra. No hace falta ajuste." if not omit else "✔ No hay ajustes por revisar."),
                     wraplength=640, justify="left",
                     bg="white", fg=VERDE, font=(fuente, 11, "bold")).pack(anchor="w", padx=14)
            bf.pack(anchor="e", padx=14, pady=10)
            ttk.Button(bf, text="OK", width=12, command=top.destroy).pack()
        top.bind("<Escape>", lambda e: top.destroy())
        self.root.wait_window(top)
        return res["ok"]

    def hay_pendientes(self):
        """Para el parpadeo del botón: solo documentos de Facturación sin asiento o ventas cobradas directo
        que siguen pendientes. Las diferencias de cuadre no lo hacen parpadear (se revisan al pulsarlo)."""
        a = (self.gl.arranque() or "")[:10]
        if not a: return False
        try:
            if self.pendientes_contables(a, datetime.date.today().isoformat()): return True
            return bool(self.facturas_cobradas_directo()) or bool(self.asientos_conduces()) or bool(self.compras_pagadas_directo())
        except Exception:
            return False

    def _preguntar_revisar(self, titulo, texto):
        """Confirmación con tres botones: Sí (empezar), Hacer después, Cancelar. True solo con Sí."""
        top = tk.Toplevel(self.root); top.title(titulo); top.transient(self.root); top.grab_set(); top.resizable(False, False)
        ttk.Label(top, text=texto, justify="left", padding=16).pack(anchor="w")
        res = {"ok": False}
        bf = ttk.Frame(top, padding=(16, 0, 16, 14)); bf.pack(anchor="e")
        ttk.Button(bf, text="Sí, empezar", width=14, command=lambda: (res.update(ok=True), top.destroy())).pack(side="left", padx=4)
        ttk.Button(bf, text="Hacer después", width=14, command=top.destroy).pack(side="left", padx=4)
        ttk.Button(bf, text="Cancelar", width=12, command=top.destroy).pack(side="left", padx=4)
        top.bind("<Escape>", lambda e: top.destroy())
        self.root.wait_window(top)
        return res["ok"]

    def revisar_todo(self):
        """Un solo botón: 1) asientos pendientes de Facturación, 2) depósito de 2da caja chica / en tránsito,
        3) cuadre de valores Facturación vs Diario General."""
        hoy = datetime.date.today()
        rg = ui_contab.pedir_rango(self, "Conciliar Facturación y Diario",
                                   dmy(parse_date((self.gl.arranque() or hoy.isoformat())[:10])), dmy(hoy))
        if not rg: return
        if self.asientos_conduces():
            self.borrar_asientos_conduces()
        self.contabilizar_pendientes(todos=True, rg=rg)
        directas = self.facturas_cobradas_directo()
        if directas:
            self.cobradas_directo(directas)
        pagadas = self.compras_pagadas_directo()
        if pagadas:
            self.pagadas_directo(pagadas)
        if self.transito_por_pasar():   # dinero en tránsito: la conciliación ofrece cada depósito, uno por uno (2da caja chica no)
            self.pasar_caja_chica(solo_transito=True)
        self.cuadrar_valores()
        self.refresh_all()

    def contabilizar_pendientes(self, todos=False, rg=None):
        """todos=True (botón Revisar): sin pedir fechas ni confirmar; salen TODOS los pendientes desde la fecha de
        arranque hasta hoy (y los de 'Hacer después' de cualquier fecha), uno por uno."""
        hoy = datetime.date.today()
        if todos:
            rg = rg or ((self.gl.arranque() or hoy.isoformat())[:10], hoy.isoformat())
        else:
            rg = ui_contab.pedir_rango(self, "Contabilizar asientos pendientes", dmy(hoy.replace(day=1)), dmy(hoy))
            if not rg: return
        pend = self.pendientes_contables(*rg)
        if not pend:
            if not todos:
                messagebox.showinfo("Asientos pendientes", "No hay documentos de Facturación sin asiento en esas fechas.")
            return
        cuenta = {}
        for p in pend: cuenta[p["tipo"]] = cuenta.get(p["tipo"], 0) + 1
        det = "\n".join(f"   {t}: {n}" for t, n in cuenta.items())
        if not todos and not messagebox.askyesno("Asientos pendientes", f"Hay {len(pend)} documento(s) sin asiento:\n{det}\n\n"
                                   "Se abre el asiento de cada uno ya lleno. Revíselo, cámbielo si hace falta y dé OK.\n"
                                   "Si ya lo registró a mano en el diario, pulse 'Ya está en el diario' y no se vuelve a pedir.\n"
                                   "Si cierra la ventana sin OK, ese documento se salta y queda pendiente.\n\n¿Empezar?"):
            return
        # misma operación y mismo día (factura + su cobro, nota de esa factura; compra + su pago): una sola ventana
        grupos, orden = {}, []
        for p in pend:
            k = (p.get("raiz") or p["ref"], p["fecha"])
            if k not in grupos: grupos[k] = []; orden.append(k)
            grupos[k].append(p)
        pend = []
        for k in orden:
            g = grupos[k]
            g.sort(key=lambda x: 0 if x["ref"] == k[0] else 1)   # primero el documento principal (factura / compra)
            if len(g) == 1:
                pend.append(g[0]); continue
            p0 = dict(g[0]); p0["miembros"] = g[1:]
            p0["descr"] = " + ".join(x["descr"] for x in g)
            p0["titulo"] = " + ".join(x["titulo"] for x in g)
            p0["info"] = "\n\n".join(x["info"] for x in g)
            pend.append(p0)
        hechos = saltados = marcados = 0
        orig = self.gl.contabiliza
        self.gl.contabiliza = lambda fecha: True   # aqui se contabiliza aunque sea antes de la fecha de arranque
        try:
            for i, p in enumerate(pend, 1):
                mb = p.get("miembros") or []
                r = ui_contab.asiento_automatico(self.root, self.gl, p["ref"], p["descr"],
                                                 datetime.date.fromisoformat(p["fecha"]), p["op"], p["montos"],
                                                 f"{p['titulo']}   ({i} de {len(pend)})", p["info"], ya_en_diario=True,
                                                 extra=[(x["op"], x["montos"]) for x in mb])
                refs = [p["ref"]] + [x["ref"] for x in mb]
                if r == "DESPUES":   # queda pendiente con su * (todos los documentos de esa operación y día)
                    for rf in refs:
                        self.gl.con.execute("INSERT OR IGNORE INTO gl_despues(ref, fecha) VALUES(?,?)",
                                            (rf, datetime.date.today().isoformat()))
                    self.gl.con.commit()
                    saltados += 1
                    continue
                if r == "YA":
                    for rf in refs:
                        self.gl.con.execute("INSERT OR REPLACE INTO gl_ya_en_diario(ref, fecha) VALUES(?,?)",
                                            (rf, datetime.date.today().isoformat()))
                        self.gl.con.execute("DELETE FROM gl_despues WHERE ref=?", (rf,))   # no se recuerda: se quita el *
                    self.gl.con.commit(); marcados += 1
                    continue
                if r:
                    try:
                        self.gl_grabar(self.root, r); hechos += 1
                        for x in mb:   # los demás documentos del mismo día van dentro de este asiento
                            self.gl.con.execute("INSERT OR REPLACE INTO gl_agrupado(ref, principal, op, montos) VALUES(?,?,?,?)",
                                                (x["ref"], p["ref"], x["op"], json.dumps(x["montos"])))
                            self.gl.con.execute("DELETE FROM gl_despues WHERE ref=?", (x["ref"],))
                        self.gl.con.commit()
                    except Exception as e:
                        messagebox.showerror("Asientos pendientes", f"No se pudo grabar el asiento de {p['descr']}:\n{e}")
                        saltados += 1
                    continue
                saltados += 1
                if r is None and i < len(pend) and not messagebox.askyesno(
                        "Asientos pendientes", f"Se saltó: {p['descr']}.\n¿Seguir con los demás?"):
                    break
        finally:
            self.gl.contabiliza = orig
        self.refresh_all()
        messagebox.showinfo("Asientos pendientes", f"Asientos grabados: {hechos}\nYa estaban en el diario: {marcados}\n"
                            f"Saltados (siguen pendientes): {saltados}"
                            + (f"\nNo revisados: {len(pend) - hechos - saltados - marcados}" if len(pend) - hechos - saltados - marcados else ""))

    def gl_anular(self, ref, descr, parent=None):
        return ui_contab.anular_documento(parent or self.root, self.gl, ref, descr)

    def doc_path(self, kind, nro):
        tipo = {"Q": "cotización", "G": "conduce", "O": "orden de compra", "NC": "nota de crédito", "ND": "nota de débito"}[kind]
        r = self.db.one("SELECT name, client FROM odocs WHERE kind=? AND nro=?", (kind, nro))
        quien = (r["name"] or r["client"] or "") if r else ""
        return os.path.join(self.db.carpeta(kind), nombre_archivo(f"{nombre_propio(quien)} {tipo} {nro}"))

    def pdf_path(self, nro):
        r = self.db.one("SELECT name, client FROM invoices WHERE nro=?", (nro,))
        quien = (r["name"] or r["client"] or "") if r else ""
        return os.path.join(self.db.carpeta("F"), nombre_archivo(f"{nombre_propio(quien)} factura número {nro}"))

    def _restaurar_ventanas(self, e=None):
        """Al volver a abrir la ventana principal (barra de tareas, Windows+D), se reabren las ventanas de Diana que
        quedaron minimizadas, y la que espera respuesta queda al frente."""
        if e is not None and e.widget is not self.root: return
        def todas(w):
            for c in w.winfo_children():
                if isinstance(c, tk.Toplevel):
                    yield c; yield from todas(c)
        try:
            ventanas = list(todas(self.root))
            for w in ventanas:
                if w.winfo_exists() and w.state() == "iconic": w.deiconify()
            g = self.root.grab_current()
            if g is not None and g.winfo_toplevel() is not self.root:
                g.winfo_toplevel().lift(); g.winfo_toplevel().focus_force()
        except Exception:
            pass

    def renombrar_pdfs_viejos(self):
        """Una sola vez: los PDF guardados con los nombres viejos (fa_7297.pdf, guia_55.pdf, Estado_Cta_X_fecha.pdf...)
        pasan a los nombres nuevos. No borra ni cambia el contenido; si el nombre nuevo ya existe le agrega (2), (3)..."""
        import re
        if self.db.cfg("pdf_nombres_1_71"):
            return
        def mover(carpeta, viejo, nuevo):
            dst = os.path.join(carpeta, nuevo); i = 2
            while os.path.exists(dst):
                dst = os.path.join(carpeta, f"{nuevo[:-4]} ({i}).pdf"); i += 1
            try:
                os.rename(os.path.join(carpeta, viejo), dst)
            except OSError:
                pass   # abierto o sin permiso: se queda con su nombre
        c = self.db.carpeta("F")
        for f in os.listdir(c):
            m = re.fullmatch(r"fa_(\d+)\.pdf", f, re.I)
            if m:
                mover(c, f, os.path.basename(self.pdf_path(int(m.group(1)))))
        for kind, pref in (("Q", "es"), ("G", "guia"), ("O", "orden"), ("NC", "nc"), ("ND", "nd")):
            c = self.db.carpeta(kind)
            for f in os.listdir(c):
                m = re.fullmatch(pref + r"_(\d+)\.pdf", f, re.I)
                if m:
                    mover(c, f, os.path.basename(self.doc_path(kind, int(m.group(1)))))
        c = self.db.carpeta("F")
        for f in os.listdir(c):
            m = re.fullmatch(r"recibo_(\d+)(?:_(\d+))?\.pdf", f, re.I)
            if m:
                n = int(m.group(1)); r = self.db.one("SELECT name, client FROM invoices WHERE nro=?", (n,))
                quien = nombre_propio((r["name"] or r["client"] or "") if r else "")
                if m.group(2):
                    num = f"recibo {m.group(2)}"
                else:
                    ids = [x["id"] for x in self.db.q("SELECT id FROM payments WHERE nro=? ORDER BY id", (n,))]
                    num = f"recibo {ids[0]}" if len(ids) == 1 else ("recibos " + ", ".join(str(i) for i in ids) if ids else "recibo")
                mover(c, f, nombre_archivo(f"{quien} {num} fact {n}"))
        c = self.db.carpeta("R")
        for f in os.listdir(c):
            m = re.fullmatch(r"(Estado_Cta_Prov_|Estado_Cta_|Saldos_por_pagar|Saldos_vencidos)(.*?)_?(\d{4})(\d{2})(\d{2})_\d{6}\.pdf", f, re.I)
            if not m:
                continue
            tipo, quien, fecha = m.group(1).lower(), m.group(2).strip("_"), f"{m.group(5)}-{m.group(4)}-{m.group(3)}"
            if tipo.startswith("saldos_por"):
                nuevo = f"Cuentas por pagar al {fecha}"
            elif tipo.startswith("saldos_v"):
                nuevo = f"Cuentas por cobrar al {fecha}"
            elif quien.lower() == "todos":
                nuevo = f"Todos los {'suplidores' if 'prov' in tipo else 'clientes'} estado de cuenta {fecha}"
            else:
                nuevo = f"{self.nombre_cliente(quien)} estado de cuenta {fecha}"
            mover(c, f, nombre_archivo(nuevo))
        self.db.set_cfg("pdf_nombres_1_71", "1")

    def nombre_cliente(self, code):
        r = self.db.one("SELECT name FROM clients WHERE code=?", (code,))
        return nombre_propio((r["name"] if r else "") or code)

    def refresh_all(self):
        if not getattr(self, "_en_directo", False):   # facturas cobradas directo en su asiento: nunca quedan pendientes de cobro
            self._en_directo = True
            try:
                d = self.facturas_cobradas_directo()
                if d: self.cobradas_directo(d)
                c = self.compras_pagadas_directo()
                if c: self.pagadas_directo(c)
            except Exception:
                pass
            finally:
                self._en_directo = False
        self.load_ventas(); self.load_clientes(); self.load_productos(); self.load_seq(); self.load_cxc(); self.load_cxp(); self.update_banner()
        for t in getattr(self, "docs", {}).values(): t.load()
        for t in (getattr(self, "diario", None), getattr(self, "catalogo", None)):
            if t: t.load()
        try:
            if getattr(self, "_pagadas_cargar", None): self._pagadas_cargar()
        except Exception:
            self._pagadas_cargar = None

    def update_banner(self):
        avisos = self.db.low_sequences()
        pend = self.db.one("SELECT COUNT(*) FROM invoices WHERE deleted=0 AND (ncf IS NULL OR ncf='') AND date>=?",
                           (fmt_date(datetime.date.today() - datetime.timedelta(days=90)),))[0]
        txt = []
        if avisos: txt.append("Comprobantes: " + " | ".join(avisos))
        if pend: txt.append(f"Facturas recientes sin NCF: {pend}")
        self.banner.config(text="   ".join(txt) if txt else "Comprobantes OK")
        self.banner.config(bg="#fff3cd" if txt else "#e6f4ea", fg="#7a5200" if txt else "#1e6b34")

    # ----- Ventas -----
    def tab_ventas(self, fr):
        self.nb.add(fr, text="Ventas")
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        first = self.db.one("SELECT MIN(date) FROM invoices")[0]
        self.vd = tk.StringVar(value=dmy(first) if first else dmy(datetime.date.today()))
        self.vh = tk.StringVar(value=dmy(datetime.date.today()))
        self.vs = tk.StringVar(); self.vf = tk.StringVar(value="Todas")
        ttk.Label(top, text="Desde").pack(side="left", padx=3); fecha_entry(top, self.vd, 11).pack(side="left")
        ttk.Label(top, text="Hasta").pack(side="left", padx=3); fecha_entry(top, self.vh, 11).pack(side="left")
        ttk.Label(top, text="Buscar").pack(side="left", padx=(10, 3))
        se = ttk.Entry(top, textvariable=self.vs, width=25); se.pack(side="left")
        se.bind("<Return>", lambda e: self.load_ventas())
        ttk.Combobox(top, textvariable=self.vf, state="readonly", width=22,
                     values=["Todas", "Con saldo pendiente", "Sin NCF (pendientes)"] + [tipo_nombre(t) for t in TIPOS_FACTURA]
                     ).pack(side="left", padx=6)
        ttk.Button(top, text="Mostrar", command=self.load_ventas).pack(side="left", padx=4)
        ttk.Button(top, text="Desde la primera factura", command=self.rango_total).pack(side="left", padx=4)
        cols = ("Nro", "Fecha", "Cliente", "Nombre", "NCF", "Tipo", "Total", "Saldo", "Estado")
        self.tv_v = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (70, 85, 70, 280, 170, 170, 100, 100, 90)):
            self.tv_v.heading(c, text=c)
            self.tv_v.column(c, width=w, anchor="e" if c in ("Total", "Saldo", "Nro") else "w")
        self.tv_v.tag_configure("Vencida", foreground="#c00000")
        self.tv_v.tag_configure("Pendiente", foreground="#1a7f37")
        self.tv_v.tag_configure("Pagada", foreground="#0b4fd6")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tv_v.yview); self.tv_v.configure(yscrollcommand=sb.set)
        b = ttk.Frame(fr); b.pack(side="bottom", fill="x", pady=4)
        sb.pack(side="right", fill="y"); self.tv_v.pack(fill="both", expand=True)
        self.tv_v.bind("<Double-1>", lambda e: self.ver_pdf())
        for t, cmd in (("Nueva factura", self.nueva), ("Facturación rápida", self.facturacion_rapida), ("Editar", self.editar), ("Ver / descargar PDF", self.ver_pdf),
                       ("Marcar pagada", self.marcar_pagada),
                       ("Marcar NO pagada (corregir)", self.marcar_no_pagada),
                       ("Asignar NCF", self.asignar_ncf), ("Nota de crédito", lambda: self.nota("NC")),
                       ("Nota de débito", lambda: self.nota("ND")), ("Eliminar (devuelve inventario)", self.eliminar)):
            ttk.Button(b, text=t, command=cmd).pack(side="left", padx=3)
        self.lbl_v = ttk.Label(b, text=""); self.lbl_v.pack(side="right", padx=8)
        # Menu contextual (clic derecho) con las opciones de la factura
        self.menu_v = tk.Menu(self.root, tearoff=0)
        for t, cmd in (("Editar", self.editar), ("Ver / descargar PDF", self.ver_pdf),
                       ("Marcar pagada", self.marcar_pagada),
                       ("Recibo de pago", self.recibo_pago),
                       ("Marcar NO pagada (corregir)", self.marcar_no_pagada),
                       ("Asignar NCF", self.asignar_ncf), ("Nota de crédito", lambda: self.nota("NC")),
                       ("Nota de débito", lambda: self.nota("ND")), ("Eliminar (devuelve inventario)", self.eliminar)):
            self.menu_v.add_command(label=t, command=cmd)
        self.menu_v.add_separator()
        self.menu_v.add_command(label="Cerrar", command=self.menu_v.unpost)
        self.tv_v.bind("<Button-3>", self.menu_ventas)

    def rango_total(self):
        first = self.db.one("SELECT MIN(date) FROM invoices")[0]
        if first: self.vd.set(dmy(first))
        self.vh.set(dmy(datetime.date.today())); self.load_ventas()

    def load_ventas(self):
        try:
            d1 = fmt_date(read_dmy(self.vd.get())); d2 = fmt_date(read_dmy(self.vh.get()))
        except ValueError as e:
            messagebox.showwarning("Fechas", str(e)); return
        self.tv_v.delete(*self.tv_v.get_children())
        s = self.vs.get().strip().lower(); f = self.vf.get()
        pays = {r[0]: r[1] for r in self.db.q("SELECT nro, SUM(amount) FROM payments GROUP BY nro")}
        tot = 0; n = 0
        mrc = marcados_despues(self.db)
        for r in self.db.q("SELECT * FROM invoices WHERE deleted=0 AND date BETWEEN ? AND ? ORDER BY nro DESC", (d1, d2)):
            saldo = round(r["saldo_base"] - pays.get(r["nro"], 0), 2)
            tipo = r["tipo"] if r["ncf"] else 0
            if s and s not in f"{r['nro']} {r['client']} {r['name']} {r['ncf']}".lower(): continue
            if f == "Con saldo pendiente" and saldo <= 0.005: continue
            if f == "Sin NCF (pendientes)" and r["ncf"]: continue
            if f not in ("Todas", "Con saldo pendiente", "Sin NCF (pendientes)") and tipo_nombre(tipo) != f: continue
            estado = "Pagada" if saldo <= 0.005 else ("Vencida" if r["due"] and r["due"] < fmt_date(datetime.date.today()) else "Pendiente")
            mk = f"F:{r['nro']}" in mrc[0] or r["nro"] in mrc[1]
            self.tv_v.insert("", "end", iid=str(r["nro"]), tags=(estado,), values=(
                estrella(mk, r["nro"]), dmy(r["date"]), r["client"], r["name"], r["ncf"] or "(sin NCF)",
                tipo_nombre(tipo), m2(r["total"]), m2(saldo), estado))
            tot += r["total"]; n += 1
        self.lbl_v.config(text=f"{n} facturas   Total {m2(tot)}")

    def menu_ventas(self, ev):
        fila = self.tv_v.identify_row(ev.y)
        if not fila or fila not in self.tv_v.selection():
            return "break"
        try:
            self.menu_v.tk_popup(ev.x_root, ev.y_root)
        finally:
            self.menu_v.grab_release()
        return "break"

    def sel_v(self):
        s = self.tv_v.selection()
        if not s:
            messagebox.showinfo("Ventas", "Seleccione una factura."); return None
        return int(s[0])

    def nueva(self):
        e = InvoiceEditor(self); self.root.wait_window(e)
        if e.saved: self.refresh_all()

    def facturacion_rapida(self):
        """Crea la factura a partir del PDF de Factura Dominicana (GTI)."""
        from gti import leer_gti
        top = tk.Toplevel(self.root); top.title("Facturación rápida"); top.transient(self.root); top.grab_set()
        top.resizable(False, False)
        ruta = tk.StringVar()
        ttk.Label(top, text="Por favor subir factura Dominicana GTI", font=("Segoe UI", 11, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(12, 8))
        ttk.Entry(top, textvariable=ruta, width=60).grid(row=1, column=0, columnspan=2, padx=(12, 4))
        ttk.Button(top, text="Aquí", command=lambda: ruta.set(filedialog.askopenfilename(
            parent=top, title="Factura Dominicana GTI", filetypes=[("PDF", "*.pdf")]) or ruta.get())).grid(row=1, column=2, padx=(0, 12))
        ok = {}
        bf = ttk.Frame(top); bf.grid(row=2, column=0, columnspan=3, pady=12)
        ttk.Button(bf, text="OK", command=lambda: (ok.setdefault("r", ruta.get().strip()), top.destroy())).pack(side="left", padx=6)
        ttk.Button(bf, text="Cancelar", command=top.destroy).pack(side="left", padx=6)
        top.wait_window()
        path = ok.get("r")
        if not path: return
        try:
            g = leer_gti(path)
        except Exception as e:
            messagebox.showerror("Facturación rápida", f"No se pudo leer el PDF:\n{e}"); return
        if self.completar_desde_gti(g):
            return
        errores = []
        if not g["ncf"]: errores.append("No se encontró el e-NCF en el PDF.")
        elif g["tipo"] not in TIPOS_FACTURA or not g["tipo"]:
            errores.append(f"El comprobante {g['ncf'][:3]} no es una factura que maneje el programa "
                           "(se aceptan E31, E32, E44, E45 y E46). Las notas de crédito y débito se registran a mano.")
        if not g["items"]: errores.append("No se encontraron productos en el PDF.")
        # cliente: por RNC; si no trae RNC (consumidor final), por nombre
        cl = None; consumidor = False
        if g["rnc"]:
            mismos = [c for c in self.db.q("SELECT * FROM clients WHERE COALESCE(ctype,'C')='C' AND COALESCE(active,1)=1 ORDER BY name, code")
                      if "".join(ch for ch in (c["rnc"] or "") if ch.isdigit()) == g["rnc"]]
            if len(mismos) == 1:
                cl = mismos[0]
                # si la ficha no tiene teléfono o dirección, se completan con los de la GTI (nunca se reemplaza lo que hay)
                cambios = {}
                if not (cl["phone"] or "").strip() and g.get("cliente_tel"): cambios["phone"] = g["cliente_tel"]
                if not ((cl["addr1"] or "") + (cl["addr2"] or "") + (cl["addr3"] or "")).strip() and g.get("cliente_dir"):
                    cambios["addr1"] = g["cliente_dir"]
                if cambios:
                    self.db.con.execute(f"UPDATE clients SET {', '.join(k + '=?' for k in cambios)} WHERE code=?",
                                        (*cambios.values(), cl["code"])); self.db.con.commit()
                    cl = self.db.one("SELECT * FROM clients WHERE code=?", (cl["code"],))
            elif len(mismos) > 1:
                # mismo RNC con varias sucursales: el usuario elige a cual corresponde
                rows = [(c["code"], c["name"], " ".join(x for x in (c["addr1"], c["addr2"], c["addr3"]) if x)) for c in mismos]
                p = Picker(self.root, f"RNC {g['rnc']}: ¿a cuál sucursal corresponde esta factura?",
                           ("Código", "Cliente", "Dirección"), rows, [90, 280, 360])
                if not p.result: return
                cl = self.db.one("SELECT * FROM clients WHERE code=?", (p.result[0],))
            else:
                # el cliente no existe: se crea con los datos de la GTI y el código que le toca en Diana
                cod = self.db.next_client_code("A")
                dias = (g["vence"] - g["fecha"]).days if g["vence"] and g["fecha"] else 0
                terms = "Efectivo" if dias <= 0 else next((t for t, n in DIAS.items() if n == dias and t != "Credito"), "Credito")
                nom = (g["cliente_nombre"] or "").strip()
                if messagebox.askyesno("Facturación rápida",
                                       f"No hay cliente con RNC {g['rnc']} en Diana.\n\n¿Crearlo con los datos de la factura?\n\n"
                                       f"Código:   {cod}\nNombre:   {nom}\nRNC:   {g['rnc']}\n"
                                       f"Dirección:   {g.get('cliente_dir') or ''}\nTeléfono:   {g.get('cliente_tel') or ''}\n"
                                       f"Condiciones:   {terms}"):
                    self.db.save_client(dict(code=cod, name=nom, addr1=g.get("cliente_dir") or "", phone=g.get("cliente_tel") or "",
                                             rnc=g["rnc"], terms=terms, ctype="C"))
                    cl = self.db.one("SELECT * FROM clients WHERE code=?", (cod,))
                    try: self.load_clientes()
                    except Exception: pass
                else:
                    errores.append(f"No hay cliente con RNC {g['rnc']} ({g['cliente_nombre']}).")
        else:
            # sin RNC: si la GTI trae el nombre de un cliente (p. ej. un cliente con RNC que compra con factura de
            # consumidor final E32), se propone ese cliente; si dice "Consumidor final" o no trae nombre, va al independiente
            indep = self.db.one("SELECT * FROM clients WHERE code='CLIENTE'") or \
                self.db.one("SELECT * FROM clients WHERE upper(name) LIKE '%INDEPENDIENTE%' ORDER BY code")
            nom = (g["cliente_nombre"] or "").strip()
            if nom.endswith(":") or nom.upper().startswith(("RNC", "CÉDULA", "CEDULA", "TELÉFONO", "TELEFONO", "DIRECCIÓN", "DIRECCION")):
                nom = ""
            todos = [c for c in self.db.q("SELECT * FROM clients WHERE COALESCE(ctype,'C')='C' AND COALESCE(active,1)=1 ORDER BY name, code")]
            def elegir(titulo):
                rows = [(c["code"], c["name"], c["rnc"] or "") for c in todos]
                p = Picker(self.root, titulo, ("Código", "Cliente", "RNC"), rows, [110, 450, 140])
                return self.db.one("SELECT * FROM clients WHERE code=?", (p.result[0],)) if p.result else None
            es_cf = not nom or sin_tildes(nom) == "consumidor final"
            if not es_cf:
                iguales = [c for c in todos if sin_tildes(c["name"]) == sin_tildes(nom)
                           and not (indep and c["code"] == indep["code"])]
                if not iguales:   # nombre parecido: uno contiene al otro (p. ej. "Reino Animal" y "Reino Animal SRL")
                    n0 = sin_tildes(nom)
                    iguales = [c for c in todos if c["name"] and (n0 in sin_tildes(c["name"]) or sin_tildes(c["name"]) in n0)
                               and len(sin_tildes(c["name"])) >= 4 and not (indep and c["code"] == indep["code"])]
                if len(iguales) == 1 and messagebox.askyesno(
                        "Facturación rápida", f"La GTI trae el cliente \"{nom}\" sin RNC.\n\n"
                        f"¿Es {iguales[0]['name']} (código {iguales[0]['code']})?"):
                    cl = iguales[0]
                elif len(iguales) > 1:
                    cl = elegir(f"Hay varios clientes \"{nom}\": ¿a cuál corresponde esta factura?")
                    if cl is None: return
                if cl is None:
                    r = messagebox.askyesnocancel("Facturación rápida", f"La GTI trae el cliente \"{nom}\" sin RNC.\n\n"
                                                  "Sí = elegir el cliente de la lista\nNo = dejarla como consumidor final")
                    if r is None: return
                    if r:
                        cl = elegir(f"Elija el cliente para la factura de \"{nom}\"")
                        if cl is None: return
            elif messagebox.askyesno("Facturación rápida", "La factura es de consumidor final.\n\n¿Asignar esta factura a un cliente?"):
                cl = elegir("Elija el cliente para esta factura")
                if cl is None: return
            if cl is None:
                cl = indep
                if cl is None: errores.append("No existe el cliente independiente en el programa.")
                consumidor = True
        lines = []
        for it in g["items"]:
            # el codigo debe ser identico al del inventario (sin importar mayusculas/minusculas); el nombre puede variar
            pr = self.db.one("SELECT * FROM products WHERE upper(trim(code))=upper(trim(?)) ORDER BY code", (str(it["code"]),))
            if not pr:
                errores.append(f"No existe el producto {it['code']} ({it['descr']})."); continue
            precio = round(it["total"] / it["qty"], 4) if it["descuento"] and it["qty"] else it["price"]
            lines.append(dict(code=pr["code"], descr=pr["descr"], qty=it["qty"], price=precio, cost=pr["cost"] or 0,
                              itbis=(pr["itbis"] or 0) if g["itbis"] else 0))
        if g["ncf"]:
            usado = self.db.ncf_usado(g["ncf"])
            if usado: errores.append(f"El e-NCF {g['ncf']} ya está en la factura {usado}.")
        if g["emisor_rnc"] and self.db.cfg("emp_l5") and g["emisor_rnc"] != "".join(ch for ch in self.db.cfg("emp_l5") if ch.isdigit()):
            errores.append(f"La factura es de otro emisor (RNC {g['emisor_rnc']}).")
        if errores:
            messagebox.showwarning("Facturación rápida", "No se creó la factura:\n\n" + "\n".join(errores)); return
        sub = sum(l["qty"] * l["price"] for l in lines)
        itb = sum(l["qty"] * l["price"] * l["itbis"] / 100 for l in lines)
        if abs(sub + itb - g["total"]) > 0.05:
            if not messagebox.askyesno("Facturación rápida", f"El total de la GTI es {m2(g['total'])} y la suma de los productos da "
                                       f"{m2(sub + itb)}.\n¿Crear la factura igual?"):
                return
        if g["fecha"] and g["fecha"] > datetime.date.today():
            # la GTI trae fecha de emisión posterior a hoy: se avisa antes de guardar (la fecha debe ser la de la DGII)
            if not messagebox.askyesno("Facturación rápida",
                                       f"El e-NCF {g['ncf']} trae fecha de emisión {g['fecha'].strftime('%d/%m/%Y')}, "
                                       f"posterior a hoy ({datetime.date.today().strftime('%d/%m/%Y')}).\n\n"
                                       "Revise en Factura Dominicana si esa fecha es correcta.\n\n"
                                       "¿Guardar la factura con esa fecha?"):
                return
        if not confirmar_existencias(self.db, lines, None, "Facturación rápida"):
            return
        nro = self.db.next_invoice_no()   # siempre el numero que corresponde en el programa
        b = self.db.client_print_block(cl["code"])
        if consumidor:
            # consumidor final: la factura lleva el nombre que trae la GTI, nunca el de la ficha del cliente independiente
            nom_gti = (g["cliente_nombre"] or "").strip()
            if not nom_gti or nom_gti.endswith(":") or nom_gti.upper().startswith(("RNC", "CÉDULA", "CEDULA", "TELÉFONO", "TELEFONO", "DIRECCIÓN", "DIRECCION")):
                nom_gti = "Consumidor final"
            b = dict(b, name="Consumidor final" if nom_gti.lower() == "consumidor final" else nombre_propio(nom_gti), dir1="", dir2="", dir3="", rnc="")
        dias = (g["vence"] - g["fecha"]).days if g["vence"] and g["fecha"] else 0
        terms = "Efectivo" if dias <= 0 else next((t for t, n in DIAS.items() if n == dias and t != "Credito"), "Credito")
        h = dict(nro=nro, date=fmt_date(g["fecha"] or datetime.date.today()), due=fmt_date(g["vence"] or g["fecha"]),
                 client=cl["code"], name=b["name"], dir1=b["dir1"], dir2=b["dir2"], dir3=b["dir3"], rnc=b["rnc"],
                 terms=terms, ship_via=self.db.cfg("envio"), seller="", ref="", comment1="",
                 comment2=self.db.cfg("coment2"), comment3=self.db.cfg("coment3"),
                 ncf=self.db.ncf_desde_gti(g["ncf"]), tipo=g["tipo"], discount=0,
                 ecf_cod=g["codigo_seguridad"], ecf_firma=g["fecha_firma"], ecf_qr=g["qr"])
        asiento = self.gl_doc(self.root, f"F:{nro}", f"Asiento de la factura {nro}",
                              info_documento(self.db, "F", nro, h, lines, 0, g["tipo"], g["ncf"]),
                              nombre_asiento("F", nro, b["name"]), g["fecha"] or datetime.date.today(),
                              "venta", dict(montos_doc(lines, 0), fiscal=(g["tipo"] or 0) != 0))
        if asiento is None:
            return
        try:
            self.db.save_invoice(h, lines, [])
            self.gl_grabar(self.root, asiento)
            ruta = self.pdf_path(nro); generar_factura(self.db, nro, ruta)
        except Exception as e:
            messagebox.showerror("Facturación rápida", f"No se pudo crear la factura:\n{e}"); return
        self.refresh_all()
        messagebox.showinfo("Facturación rápida", f"Factura {nro} creada para {b['name']}\n"
                            f"e-NCF {g['ncf']}   Total {m2(sub + itb)}\nSe descontó el inventario.")
        open_file(ruta)

    def completar_desde_gti(self, g):
        """Si el e-NCF de la GTI ya esta en una factura del programa (y el numero interno coincide),
        no crea factura nueva: completa en esa factura lo que le falte (QR, codigo de seguridad, firma)."""
        if not g.get("ncf"):
            return False
        nro = self.db.ncf_usado(g["ncf"])
        if nro is None:
            return False
        interno = (g.get("interno") or "").strip()
        if interno and interno.isdigit() and int(interno) != int(nro):
            return False   # el e-NCF esta en otra factura: sigue el flujo normal (avisa el error)
        emp = "".join(ch for ch in (self.db.cfg("emp_l5") or "") if ch.isdigit())
        if g.get("emisor_rnc") and emp and g["emisor_rnc"] != emp:
            return False
        h = self.db.one("SELECT * FROM invoices WHERE nro=?", (nro,))
        nuevo = {}
        if g.get("qr") and not h["ecf_qr"]: nuevo["ecf_qr"] = g["qr"]
        if g.get("codigo_seguridad") and not (h["ecf_cod"] or "").strip(): nuevo["ecf_cod"] = g["codigo_seguridad"]
        if g.get("fecha_firma") and not (h["ecf_firma"] or "").strip(): nuevo["ecf_firma"] = g["fecha_firma"]
        if not nuevo:
            messagebox.showinfo("Facturación rápida", f"La factura {nro} con e-NCF {g['ncf']} ya existe y está completa.\n"
                                "No se creó ninguna factura nueva."); return True
        try:
            self.db.con.execute("UPDATE invoices SET " + ", ".join(f"{k}=?" for k in nuevo) + " WHERE nro=?",
                                (*nuevo.values(), nro))
            self.db.con.commit()
            ruta = self.pdf_path(nro); generar_factura(self.db, nro, ruta)
        except Exception as e:
            messagebox.showerror("Facturación rápida", f"No se pudo completar la factura {nro}:\n{e}"); return True
        nombres = {"ecf_qr": "código QR", "ecf_cod": "código de seguridad", "ecf_firma": "fecha de firma digital"}
        self.refresh_all()
        messagebox.showinfo("Facturación rápida", f"La factura {nro} con e-NCF {g['ncf']} ya existía.\n"
                            "No se creó factura nueva. Se le añadió: " + ", ".join(nombres[k] for k in nuevo) + ".")
        open_file(ruta)
        return True

    def editar(self):
        n = self.sel_v()
        if n is None: return
        e = InvoiceEditor(self, n); self.root.wait_window(e)
        if e.saved: self.refresh_all()

    def ver_pdf(self):
        n = self.sel_v()
        if n is None: return
        ruta = self.pdf_path(n)
        try:
            generar_factura(self.db, n, ruta)
        except PermissionError:
            messagebox.showwarning("PDF", "El PDF de esa factura está abierto. Ciérrelo y vuelva a intentar."); return
        open_file(ruta)

    def pagar(self, n=None):
        n = n if n is not None else self.sel_v()
        if n is None: return
        saldo = self.db.invoice_saldo(n)
        r = form_dialog(self.root, f"Pago factura {n}", [("amount", "Monto", "num"), ("date", "Fecha (DD/MM/AAAA)", "date"),
                        ("method", "Forma de pago", "combo:Efectivo|Transferencia|Cheque|Tarjeta"), ("note", "Nota", "text")],
                        {"amount": f"{saldo:.2f}", "date": dmy(datetime.date.today()), "method": "Transferencia"})
        if not r: return
        try:
            monto, fecha = num(r["amount"]), read_dmy(r["date"])
        except ValueError as e:
            messagebox.showwarning("Pago", str(e)); return
        self.registrar_cobro(n, monto, r["method"], fecha, r["note"])

    def marcar_pagada(self, n=None):
        n = n if n is not None else self.sel_v()
        if n is None: return
        saldo = self.db.invoice_saldo(n)
        if saldo <= 0.005:
            messagebox.showinfo("Pago", "Esa factura ya está pagada."); return
        r = dialogo_pago(self.root, n, saldo)
        if not r: return
        monto, fecha, forma, nota = r
        self.registrar_cobro(n, monto, forma, fecha, nota)

    def registrar_cobro(self, n, monto, forma, fecha, nota):
        inv = self.db.one("SELECT name FROM invoices WHERE nro=?", (n,))
        sig = (self.db.one("SELECT MAX(id) FROM payments")[0] or 0) + 1
        saldo = max(0.0, self.db.invoice_saldo(n))
        exceso = round(monto - saldo, 2)
        op, montos = ("cobro_exceso", dict(monto=monto, saldo=saldo)) if exceso > 0.005 else ("cobro", dict(monto=monto))
        asiento = self.gl_doc(self.root, f"PAGO:{sig}", f"Asiento del cobro de la factura {n}",
                              f"Cobro de la factura {n}   {inv['name'] if inv else ''}\nMonto {m2(monto)}   Forma: {forma}"
                              + (f"\nSaldo a favor del cliente (exceso): {m2(exceso)}" if exceso > 0.005 else ""),
                              nombre_cobro(self.db, n, inv['name'] if inv else '', monto), fecha, op, montos)
        if asiento is None: return
        self.db.add_payment(n, monto, forma, fecha, nota)
        pid = self.db.one("SELECT MAX(id) FROM payments")[0]
        if asiento and pid != sig:
            asiento[0]["ref"] = f"PAGO:{pid}"
        self.gl_grabar(self.root, asiento)
        self.refresh_all()
        if messagebox.askyesno("Recibo de pago", f"Pago registrado en la factura {n}.\n\n¿Emitir el recibo de pago?"):
            self.recibo_pago(n, pid)

    def recibo_pago(self, n=None, pid=None):
        n = n if n is not None else self.sel_v()
        if n is None: return
        if not self.db.one("SELECT COUNT(*) FROM payments WHERE nro=?", (n,))[0]:
            messagebox.showinfo("Recibo de pago", f"La factura {n} no tiene pagos registrados."); return
        r = self.db.one("SELECT name, client FROM invoices WHERE nro=?", (n,))
        quien = nombre_propio((r["name"] or r["client"] or "") if r else "")
        ids = [pid] if pid else [x["id"] for x in self.db.q("SELECT id FROM payments WHERE nro=? ORDER BY id", (n,))]
        num = f"recibo {ids[0]}" if len(ids) == 1 else "recibos " + ", ".join(str(i) for i in ids)
        ruta = os.path.join(self.db.carpeta("F"), nombre_archivo(f"{quien} {num} fact {n}"))
        try:
            generar_recibo(self.db, n, ruta, pid)
        except PermissionError:
            messagebox.showwarning("PDF", "Ese recibo está abierto. Ciérrelo y vuelva a intentar."); return
        open_file(ruta)

    def anular_cobros(self, n):
        for p in self.db.q("SELECT id FROM payments WHERE nro=?", (n,)):
            if not self.gl_anular(f"PAGO:{p['id']}", f"Anulación de cobro de la factura {n}"):
                return False
        return True

    def marcar_no_pagada(self):
        n = self.sel_v()
        if n is None: return
        inv = self.db.one("SELECT total FROM invoices WHERE nro=?", (n,))
        saldo = self.db.invoice_saldo(n)
        if saldo >= inv["total"] - 0.005:
            messagebox.showinfo("Corregir", f"La factura {n} no tiene pagos; ya está con su saldo completo."); return
        if messagebox.askyesno("Corregir factura", f"La factura {n} aparece pagada (saldo {m2(saldo)}).\n\n"
                               f"¿Marcarla como NO pagada?\nSe quitan sus pagos y queda con saldo {m2(inv['total'])}."):
            (self.anular_cobros(n) and self.db.mark_unpaid(n)); self.refresh_all()

    def asignar_ncf(self):
        n = self.sel_v()
        if n is None: return
        inv = self.db.one("SELECT * FROM invoices WHERE nro=?", (n,))
        if inv["ncf"]:
            messagebox.showinfo("NCF", f"La factura {n} ya tiene NCF {inv['ncf']}."); return
        opciones = [tipo_nombre(t) for t in (1, 2, 14, 15, 16)]
        r = form_dialog(self.root, f"Asignar NCF a la factura {n}", [("tipo", "Tipo de comprobante", "combo:" + "|".join(opciones))],
                        {"tipo": tipo_nombre(inv["tipo"] or 1)})
        if not r: return
        tipo = next((t for t in (1, 2, 14, 15, 16) if tipo_nombre(t) == r["tipo"]), 1)
        ncf = self.db.assign_ncf(n, tipo)
        if not ncf:
            messagebox.showwarning("NCF", "No hay comprobantes disponibles de ese tipo. Agregue la secuencia en 'Configuración > Comprobantes (NCF)'.")
        else:
            generar_factura(self.db, n, self.pdf_path(n))
            messagebox.showinfo("NCF", f"Factura {n}: NCF {ncf}")
        self.refresh_all()

    def eliminar(self):
        n = self.sel_v()
        if n is None: return
        if messagebox.askyesno("Eliminar", f"¿Eliminar la factura {n}?\nLos productos vuelven al inventario."):
            if not self.gl_anular(f"F:{n}", f"Anulación de la factura {n}"): return
            self.db.delete_invoice(n); self.refresh_all()

    # ----- Clientes -----
    def tab_clientes(self, fr):
        self.nb.add(fr, text="Clientes")
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        self.cs = tk.StringVar()
        ttk.Label(top, text="Buscar").pack(side="left", padx=3)
        e = ttk.Entry(top, textvariable=self.cs, width=30); e.pack(side="left")
        self.cs.trace_add("write", lambda *a: self.load_clientes())
        self.cprov = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Ver proveedores", variable=self.cprov, command=self.load_clientes).pack(side="left", padx=6)
        ttk.Button(top, text="Nuevo cliente", command=lambda: self.edit_client(None)).pack(side="left", padx=6)
        ttk.Button(top, text="Nuevo proveedor", command=lambda: self.edit_client(None, prov=True)).pack(side="left", padx=2)
        ttk.Button(top, text="Editar", command=lambda: self.edit_client(self.tv_c.selection()[0] if self.tv_c.selection() else None, True)).pack(side="left")
        ttk.Button(top, text="Eliminar", command=self.del_client).pack(side="left", padx=6)
        self.cinact = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Ver inactivos", variable=self.cinact, command=self.load_clientes).pack(side="left", padx=6)
        cols = ("Código", "Nombre", "RNC", "Teléfono", "Dirección", "Ciudad", "Condiciones", "Saldo")
        self.tv_c = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (70, 280, 120, 150, 250, 120, 90, 100)):
            self.tv_c.heading(c, text=c); self.tv_c.column(c, width=w, anchor="e" if c == "Saldo" else "w")
        self.tv_c.pack(fill="both", expand=True)
        self.tv_c.bind("<Double-1>", lambda e: self.edit_client(self.tv_c.selection()[0] if self.tv_c.selection() else None, True))
        menu_derecho(self.tv_c, self.root, (("Editar", lambda: self.edit_client(self.tv_c.selection()[0] if self.tv_c.selection() else None, True)),
                                            ("Eliminar", self.del_client)))
        self.tv_c.tag_configure("off", foreground="#888")

    def load_clientes(self):
        self.tv_c.delete(*self.tv_c.get_children())
        s = self.cs.get().lower()
        pays = {r[0]: r[1] for r in self.db.q("SELECT nro, SUM(amount) FROM payments GROUP BY nro")}
        saldo = {}
        for r in self.db.q("SELECT nro,client,saldo_base FROM invoices WHERE deleted=0"):
            saldo[r["client"]] = saldo.get(r["client"], 0) + r["saldo_base"] - pays.get(r["nro"], 0)
        ct = "S" if self.cprov.get() else "C"
        ver_inact = self.cinact.get()
        for c in self.db.q("SELECT * FROM clients WHERE COALESCE(ctype,'C')=? ORDER BY name", (ct,)):
            if s and s not in f"{c['code']} {c['name']} {c['rnc']} {c['phone']}".lower(): continue
            inact = (c["active"] if "active" in c.keys() and c["active"] is not None else 1) == 0
            if inact != ver_inact: continue
            self.tv_c.insert("", "end", iid=c["code"], tags=("off",) if inact else (), values=(c["code"], c["name"] + ("  (inactivo)" if inact else ""),
                                                               c["rnc"], c["phone"], c["addr1"],
                                                               c["city"], c["terms"], m2(saldo.get(c["code"], 0))))

    def del_client(self):
        """Sin facturas ni documentos: se elimina. Con facturas: no se puede eliminar, se ofrece inactivarlo.
        Si ya está inactivo, se ofrece reactivarlo."""
        sel = self.tv_c.selection()
        if not sel:
            messagebox.showinfo("Clientes", "Seleccione un cliente."); return
        code = sel[0]
        c = self.db.one("SELECT * FROM clients WHERE code=?", (code,))
        if not c: return
        nom = f"{c['code']} {c['name']}"
        if "active" in c.keys() and c["active"] == 0:
            if messagebox.askyesno("Clientes", f"{nom} está inactivo.\n\n¿Reactivarlo?"):
                self.db.con.execute("UPDATE clients SET active=1 WHERE code=?", (code,)); self.db.con.commit()
                self.load_clientes()
            return
        usa = self.db.one("SELECT COUNT(*) FROM invoices WHERE client=?", (code,))[0] + \
              self.db.one("SELECT COUNT(*) FROM odocs WHERE client=?", (code,))[0]
        if usa:
            if messagebox.askyesno("Clientes", f"{nom} tiene facturas o documentos emitidos ({usa}) y no se puede eliminar.\n\n"
                                   "¿Inactivarlo? Queda guardado con sus facturas, pero ya no sale para facturarle\n"
                                   "(se ve con 'Ver inactivos' y se puede reactivar)."):
                self.db.con.execute("UPDATE clients SET active=0 WHERE code=?", (code,)); self.db.con.commit()
                self.load_clientes()
            return
        if messagebox.askyesno("Clientes", f"{nom} no tiene facturas ni documentos.\n\n¿Eliminarlo? No se puede deshacer.", icon="warning"):
            self.db.con.execute("DELETE FROM clients WHERE code=?", (code,)); self.db.con.commit()
            self.load_clientes()

    def edit_client(self, code, need=False, prov=False):
        if need and not code:
            messagebox.showinfo("Clientes", "Seleccione un cliente."); return
        vals = dict(self.db.one("SELECT * FROM clients WHERE code=?", (code,))) if code else {"code": self.db.next_client_code("B" if prov else "A"), "terms": "Efectivo", "ctype": "S" if prov else "C"}
        fields = [("code", "Código", "readonly" if code else "text"), ("name", "Nombre", "text"), ("rnc", "RNC / Cédula", "text"),
                  ("phone", "Teléfono", "text"), ("fax", "Fax", "text"), ("addr1", "Dirección", "text"), ("addr2", "Dirección 2", "text"),
                  ("addr3", "Dirección 3", "text"), ("city", "Ciudad", "text"), ("email", "Correo", "text"),
                  ("contact", "Contacto", "text"), ("terms", "Condiciones", "combo:" + "|".join(TERMINOS))]
        r = form_dialog(self.root, "Cliente", fields, vals)
        if not r: return
        if not r["code"] or not r["name"]:
            messagebox.showwarning("Cliente", "Código y nombre son obligatorios."); return
        if not code and self.db.one("SELECT 1 FROM clients WHERE code=?", (r["code"],)):
            messagebox.showwarning("Cliente", "Ese código ya existe."); return
        r["ctype"] = vals.get("ctype") or "C"
        self.db.save_client(r); self.load_clientes()

    # ----- Productos -----
    def tab_productos(self, fr):
        self.nb.add(fr, text="Inventario")
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        self.ps = tk.StringVar(); self.pinact = tk.BooleanVar(value=False)
        ttk.Label(top, text="Buscar").pack(side="left", padx=3)
        ttk.Entry(top, textvariable=self.ps, width=30).pack(side="left")
        self.ps.trace_add("write", lambda *a: self.load_productos())
        ttk.Checkbutton(top, text="Ver desactivados", variable=self.pinact, command=self.load_productos).pack(side="left", padx=6)
        ttk.Button(top, text="Nuevo producto", command=lambda: self.edit_prod(None)).pack(side="left", padx=6)
        ttk.Button(top, text="Editar", command=lambda: self.edit_prod(self.sel_p(), True)).pack(side="left")
        ttk.Button(top, text="Ajustar existencia", command=self.ajustar).pack(side="left", padx=6)
        ttk.Button(top, text="Desactivar / activar", command=self.toggle_prod).pack(side="left")
        ttk.Button(top, text="Eliminar producto", command=self.eliminar_prod).pack(side="left", padx=6)
        ttk.Button(top, text="Transferencia de costo", command=self.transferir_costo).pack(side="left", padx=6)
        ttk.Button(top, text="Ver transferencias", command=self.ver_transferencias).pack(side="left")
        cols = ("Código", "Descripción", "Precio", "Precio 2", "Costo", "ITBIS %", "Existencia", "Estado")
        self.tv_p = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (110, 380, 100, 100, 100, 70, 100, 90)):
            self.tv_p.heading(c, text=c); self.tv_p.column(c, width=w, anchor="w" if c in ("Código", "Descripción", "Estado") else "e")
        self.tv_p.pack(fill="both", expand=True)
        self.tv_p.bind("<Double-1>", lambda e: self.edit_prod(self.sel_p(), True))
        self.mnu_p = tk.Menu(self.root, tearoff=0)
        self.mnu_p.add_command(label="Editar", command=lambda: self.edit_prod(self.sel_p(), True))
        self.mnu_p.add_command(label="Ajustar existencia", command=self.ajustar)
        self.mnu_p.add_command(label="Desactivar / activar", command=self.toggle_prod)
        self.mnu_p.add_command(label="Eliminar producto", command=self.eliminar_prod)
        self.mnu_p.add_command(label="Transferencia de costo", command=self.transferir_costo)
        self.mnu_p.add_separator()
        self.mnu_p.add_command(label="Cerrar", command=self.mnu_p.unpost)
        self.tv_p.bind("<Button-3>", self.prod_menu)

    def prod_menu(self, ev):
        fila = self.tv_p.identify_row(ev.y)
        if not fila or fila not in self.tv_p.selection():
            return "break"
        try:
            self.mnu_p.tk_popup(ev.x_root, ev.y_root)
        finally:
            self.mnu_p.grab_release()
        return "break"

    def sel_p(self):
        s = self.tv_p.selection(); return s[0] if s else None

    def load_productos(self):
        SERVICIOS.clear(); SERVICIOS.update(self.db.servicios())
        self.tv_p.delete(*self.tv_p.get_children())
        s = self.ps.get().lower()
        mv = {r[0]: r[1] for r in self.db.q("SELECT code, SUM(qty) FROM stock_moves GROUP BY code")}
        for p in self.db.q("SELECT * FROM products ORDER BY code"):
            if not p["active"] and not self.pinact.get(): continue
            if s and s not in f"{p['code']} {p['descr']}".lower(): continue
            self.tv_p.insert("", "end", iid=p["code"], values=(p["code"], p["descr"], m2(p["price"]), m2(p["price2"] or 0),
                                                               m2(p["cost"] or 0), m2(p["itbis"] or 0),
                                                               m2((p["stock_base"] or 0) + mv.get(p["code"], 0)),
                                                               "Activo" if p["active"] else "Desactivado"))

    def edit_prod(self, code, need=False):
        if need and not code:
            messagebox.showinfo("Productos", "Seleccione un producto."); return
        vals = dict(self.db.one("SELECT * FROM products WHERE code=?", (code,))) if code else {"itbis": "0", "price2": 0, "cost": 0, "stock_base": 0}
        vals["itbis"] = itbis_txt(vals.get("itbis"))
        fields = [("code", "Código", "readonly" if code else "text"), ("descr", "Descripción", "text"), ("price", "Precio", "num"),
                  ("price2", "Precio 2", "num"), ("cost", "Costo", "num"), ("itbis", "ITBIS %", "combo:" + "|".join(ITBIS_OPC)), ("category", "Categoría", "text"),
                  ("servicio", "Servicio (sin inventario)", "combo:No|Sí")]
        vals["servicio"] = "Sí" if vals.get("servicio") else "No"
        if not code: fields.append(("stock_base", "Existencia inicial", "num"))
        r = form_dialog(self.root, "Producto", fields, vals)
        if not r: return
        if not r["code"] or not r["descr"]:
            messagebox.showwarning("Producto", "Código y descripción son obligatorios."); return
        if not code and self.db.one("SELECT 1 FROM products WHERE code=?", (r["code"],)):
            messagebox.showwarning("Producto", "Ese código ya existe."); return
        try:
            d = dict(code=r["code"], descr=r["descr"], price=num(r["price"]), price2=num(r["price2"]), cost=num(r["cost"]),
                     itbis=num(r["itbis"]), category=r["category"], active=vals.get("active", 1),
                     servicio=1 if r.get("servicio") == "Sí" else 0)
            if not code: d["stock_base"] = num(r["stock_base"])
        except ValueError:
            messagebox.showwarning("Producto", "Número no válido."); return
        self.db.save_product(d); SERVICIOS.clear(); SERVICIOS.update(self.db.servicios()); self.load_productos()

    def ajustar(self):
        code = self.sel_p()
        if not code:
            messagebox.showinfo("Productos", "Seleccione un producto."); return
        r = form_dialog(self.root, f"Existencia de {code}", [("qty", "Existencia real", "num")], {"qty": f"{self.db.stock(code):.2f}"})
        if not r: return
        try:
            diff = num(r["qty"]) - self.db.stock(code)
        except ValueError:
            return
        if abs(diff) < 1e-9:
            return
        p = self.db.one("SELECT descr, cost FROM products WHERE code=?", (code,))
        sig = (self.db.one("SELECT MAX(rowid) FROM stock_moves")[0] or 0) + 1
        asiento = self.gl_doc(self.root, f"AJ:{sig}", f"Asiento del ajuste de inventario {code}",
                              f"Ajuste de inventario {code} {p['descr'] if p else ''}\nCantidad {diff:+,.2f}   "
                              f"Costo unitario {m2(p['cost'] or 0) if p else '0.00'}   Valor {m2(diff * ((p['cost'] or 0) if p else 0))}",
                              f"Ajuste inventario {code}", datetime.date.today(),
                              "ajuste", dict(monto=round(diff * ((p['cost'] or 0) if p else 0), 2)))
        if asiento is None: return
        cur = self.db.con.execute("INSERT INTO stock_moves(nro,code,qty,kind,date,cost) VALUES(0,?,?,'A',?,?)",
                                  (code, diff, datetime.date.today().isoformat(), (p["cost"] or 0) if p else 0)); self.db.con.commit()
        if asiento and cur.lastrowid != sig:
            asiento[0]["ref"] = f"AJ:{cur.lastrowid}"
        self.gl_grabar(self.root, asiento)
        self.load_productos()

    # ----- Transferencia de costo -----
    def _prods_con_existencia(self, excluir=()):
        out = []
        for p in self.db.q("SELECT code, descr, cost FROM products WHERE active=1 ORDER BY code"):
            st = self.db.stock(p["code"])
            if st > 0.005 and p["code"] not in excluir:
                out.append((p["code"], p["descr"], m2(st), m2(p["cost"] or 0)))
        return out

    def transferir_costo(self):
        """Baja el costo de un producto en existencia y lo reparte, en partes iguales por unidad, entre otros
        productos en existencia. El valor total del inventario no cambia."""
        inv = ui_contab.cta_auto(self.gl, "inventario")
        if not inv:
            messagebox.showwarning("Transferencia de costo", "Falta la cuenta de Inventario en Cuentas automáticas."); return
        top = tk.Toplevel(self.root); top.title("Transferencia de costo"); top.transient(self.root); top.grab_set()
        st = dict(origen=None, dest=[])
        f1 = ttk.LabelFrame(top, text="Producto de origen (se le reduce el costo)"); f1.pack(fill="x", padx=10, pady=6)
        lo = ttk.Label(f1, text="(ninguno)", width=80); lo.grid(row=0, column=0, columnspan=4, sticky="w", padx=6, pady=3)
        def elegir_origen():
            pk = Picker(top, "Producto de origen", ("Código", "Descripción", "Existencia", "Costo"),
                        self._prods_con_existencia([d for d in st["dest"]]), [110, 380, 90, 100])
            if pk.result:
                st["origen"] = pk.result[0]; refrescar()
        ttk.Button(f1, text="Buscar", command=elegir_origen).grid(row=1, column=0, padx=6, pady=3, sticky="w")
        v_u = tk.StringVar(); v_t = tk.StringVar(); bloq = [False]
        ttk.Label(f1, text="Reducir por unidad RD$").grid(row=1, column=1, sticky="e")
        ttk.Entry(f1, textvariable=v_u, width=14).grid(row=1, column=2, sticky="w", padx=4)
        ttk.Label(f1, text="o en total RD$").grid(row=1, column=3, sticky="e")
        ttk.Entry(f1, textvariable=v_t, width=14).grid(row=1, column=4, sticky="w", padx=4)
        f2 = ttk.LabelFrame(top, text="Productos de destino (reciben el costo, repartido por unidad)"); f2.pack(fill="x", padx=10, pady=6)
        def agregar():
            ex = [st["origen"]] + st["dest"]
            pk = Picker(top, "Producto de destino", ("Código", "Descripción", "Existencia", "Costo"),
                        self._prods_con_existencia(ex), [110, 380, 90, 100])
            if pk.result:
                st["dest"].append(pk.result[0]); refrescar()
        def quitar():
            s_ = tv.selection()
            if s_ and s_[0] in st["dest"]:
                st["dest"].remove(s_[0]); refrescar()
        ttk.Button(f2, text="Agregar producto", command=agregar).pack(side="left", padx=6, pady=3)
        ttk.Button(f2, text="Quitar producto", command=quitar).pack(side="left", padx=6, pady=3)
        cols = ("Código", "Descripción", "Existencia", "Costo antes", "Costo después", "Cambio total")
        tv = ttk.Treeview(top, columns=cols, show="headings", height=10)
        for c, w in zip(cols, (100, 330, 90, 110, 110, 120)):
            tv.heading(c, text=c); tv.column(c, width=w, anchor="w" if c in ("Código", "Descripción") else "e")
        tv.pack(fill="both", expand=True, padx=10)
        aviso = ttk.Label(top, text="", foreground="red"); aviso.pack(padx=10, anchor="w")
        def calcular():
            """Devuelve (por_unidad, total, n_origen, [(code, qty, costo, suma_por_unidad)]) o un texto de error."""
            o = st["origen"]
            if not o: return "Elija el producto de origen."
            no = self.db.stock(o)
            p = self.db.one("SELECT cost FROM products WHERE code=?", (o,)); co = (p["cost"] or 0) if p else 0
            try:
                pu = num(v_u.get()); tot = num(v_t.get())
            except ValueError:
                return "Monto no válido."
            if pu <= 0 and tot <= 0: return "Escriba el monto a reducir (por unidad o en total)."
            if pu <= 0: pu = round(tot / no, 2)
            tot = round(pu * no, 2)
            if pu > co + 0.005: return f"No se puede reducir más que el costo del origen ({m2(co)})."
            if not st["dest"]: return "Agregue al menos un producto de destino."
            ds = [(c, self.db.stock(c), (self.db.one("SELECT cost FROM products WHERE code=?", (c,))["cost"] or 0)) for c in st["dest"]]
            ud = sum(q for _, q, _ in ds)
            if ud <= 0.005: return "Los productos de destino no tienen existencia."
            return pu, tot, no, co, [(c, q, cd, tot / ud) for c, q, cd in ds]
        def refrescar(*a):
            if bloq[0]: return
            tv.delete(*tv.get_children())
            o = st["origen"]
            if o:
                p = self.db.one("SELECT descr, cost FROM products WHERE code=?", (o,))
                lo.config(text=f"{o} - {p['descr']}   Existencia {m2(self.db.stock(o))}   Costo {m2(p['cost'] or 0)}")
            r = calcular()
            if isinstance(r, str):
                aviso.config(text=r)
                for c in st["dest"]:
                    p = self.db.one("SELECT descr, cost FROM products WHERE code=?", (c,))
                    tv.insert("", "end", iid=c, values=(c, p["descr"], m2(self.db.stock(c)), m2(p["cost"] or 0), "", ""))
                return
            pu, tot, no, co, ds = r
            aviso.config(text=f"Se pasan RD$ {m2(tot)} en total. El valor del inventario no cambia.")
            po = self.db.one("SELECT descr FROM products WHERE code=?", (o,))
            tv.insert("", "end", iid="__o", values=(o, po["descr"] + "  (origen)", m2(no), m2(co), m2(co - pu), m2(-tot)))
            for c, q, cd, add in ds:
                p = self.db.one("SELECT descr FROM products WHERE code=?", (c,))
                tv.insert("", "end", iid=c, values=(c, p["descr"], m2(q), m2(cd), m2(cd + add), m2(add * q)))
        v_u.trace_add("write", lambda *a: (bloq.__setitem__(0, True), v_t.set("") if v_u.get().strip() else None,
                                           bloq.__setitem__(0, False), refrescar()))
        v_t.trace_add("write", lambda *a: (bloq.__setitem__(0, True), v_u.set("") if v_t.get().strip() else None,
                                           bloq.__setitem__(0, False), refrescar()))
        def aceptar():
            r = calcular()
            if isinstance(r, str):
                messagebox.showwarning("Transferencia de costo", r, parent=top); return
            pu, tot, no, co, ds = r
            o = st["origen"]
            nombres = ", ".join(c for c, *_ in ds)
            if not messagebox.askyesno("Transferencia de costo",
                                       f"¿Pasar RD$ {m2(tot)} de costo de {o} a {nombres}?\n\n"
                                       f"{o} queda a {m2(co - pu)} por unidad.", parent=top):
                return
            hoy = datetime.date.today()
            con = self.db.con
            det = json.dumps(dict(origen=[o, no, pu], destinos=[[c, q, add] for c, q, cd, add in ds]))
            tid = con.execute("INSERT INTO cost_transfers(date, origen, monto, detalle) VALUES(?,?,?,?)",
                              (hoy.isoformat(), o, tot, det)).lastrowid
            try:
                descr = f"Transferencia de costo de {o} a {nombres} {hoy.strftime('%d/%m/%Y')}"
                jid = self.gl.guardar_asiento(dict(date=hoy.isoformat(), descr=descr, ref=f"TC:{tid}"),
                                              [dict(account_id=inv, amount=tot, name=f"Costo pasado a {nombres}"),
                                               dict(account_id=inv, amount=-tot, name=f"Costo reducido a {o}")])
            except Exception as e:
                con.execute("DELETE FROM cost_transfers WHERE id=?", (tid,)); con.commit()
                messagebox.showwarning("Transferencia de costo", f"No se pudo hacer el asiento:\n{e}", parent=top); return
            con.execute("UPDATE products SET cost=? WHERE code=?", (round(co - pu, 2), o))
            con.execute("UPDATE products SET costo_inv=COALESCE(costo_inv,0)-? WHERE code=? AND COALESCE(servicio,0)=1", (pu, o))
            for c, q, cd, add in ds:
                con.execute("UPDATE products SET cost=? WHERE code=?", (cd + add, c))
                con.execute("UPDATE products SET costo_inv=COALESCE(costo_inv,0)+? WHERE code=? AND COALESCE(servicio,0)=1", (add, c))
            con.execute("UPDATE cost_transfers SET jv_id=? WHERE id=?", (jid, tid)); con.commit()
            top.destroy(); self.load_productos()
            messagebox.showinfo("Transferencia de costo", f"Listo. Se pasaron RD$ {m2(tot)} de {o} a {nombres}.")
        bf = ttk.Frame(top); bf.pack(pady=8)
        ttk.Button(bf, text="OK", command=aceptar).pack(side="left", padx=6)
        ttk.Button(bf, text="Cancelar", command=top.destroy).pack(side="left", padx=6)
        sel = self.sel_p()
        if sel and self.db.stock(sel) > 0.005:
            st["origen"] = sel
        refrescar()

    def ver_transferencias(self):
        top = tk.Toplevel(self.root); top.title("Transferencias de costo"); top.transient(self.root); top.grab_set()
        cols = ("Nro.", "Fecha", "Origen", "Monto", "Destinos", "Estado")
        tv = ttk.Treeview(top, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (60, 90, 110, 110, 380, 100)):
            tv.heading(c, text=c); tv.column(c, width=w, anchor="e" if c in ("Nro.", "Monto") else "w")
        tv.pack(fill="both", expand=True, padx=10, pady=6)
        def cargar():
            tv.delete(*tv.get_children())
            for r in self.db.q("SELECT * FROM cost_transfers ORDER BY id DESC"):
                d = json.loads(r["detalle"])
                tv.insert("", "end", iid=str(r["id"]), values=(r["id"], dmy(r["date"]), r["origen"], m2(r["monto"]),
                          ", ".join(x[0] for x in d["destinos"]), "Reversada" if r["reversada"] else "Aplicada"))
        def reversar():
            s_ = tv.selection()
            if not s_: return
            r = self.db.one("SELECT * FROM cost_transfers WHERE id=?", (int(s_[0]),))
            if r["reversada"]:
                messagebox.showinfo("Transferencias de costo", "Esa transferencia ya está reversada.", parent=top); return
            d = json.loads(r["detalle"]); o, no, pu = d["origen"]
            if not messagebox.askyesno("Reversar", f"¿Reversar la transferencia {r['id']} de RD$ {m2(r['monto'])}?\n\n"
                                       f"{o} vuelve a subir {m2(pu)} por unidad y los destinos bajan lo que recibieron.", parent=top):
                return
            con = self.db.con
            for c, q, add in d["destinos"]:
                p = self.db.one("SELECT cost FROM products WHERE code=?", (c,))
                if p and (p["cost"] or 0) - add < -0.005:
                    messagebox.showwarning("Reversar", f"{c} ya no tiene costo suficiente para reversar.", parent=top); return
            hoy = datetime.date.today()
            try:
                self.gl.reversar_ref(f"TC:{r['id']}", hoy, f"Reverso transferencia de costo {r['id']} de {o} {hoy.strftime('%d/%m/%Y')}")
            except Exception as e:
                messagebox.showwarning("Reversar", f"No se pudo reversar el asiento:\n{e}", parent=top); return
            con.execute("UPDATE products SET cost=cost+? WHERE code=?", (pu, o))
            con.execute("UPDATE products SET costo_inv=COALESCE(costo_inv,0)+? WHERE code=? AND COALESCE(servicio,0)=1", (pu, o))
            for c, q, add in d["destinos"]:
                con.execute("UPDATE products SET cost=MAX(cost-?,0) WHERE code=?", (add, c))
                con.execute("UPDATE products SET costo_inv=COALESCE(costo_inv,0)-? WHERE code=? AND COALESCE(servicio,0)=1", (add, c))
            con.execute("UPDATE cost_transfers SET reversada=1 WHERE id=?", (r["id"],)); con.commit()
            cargar(); self.load_productos()
        bf = ttk.Frame(top); bf.pack(pady=6)
        ttk.Button(bf, text="Reversar", command=reversar).pack(side="left", padx=6)
        ttk.Button(bf, text="Cerrar", command=top.destroy).pack(side="left", padx=6)
        cargar()

    def eliminar_prod(self):
        code = self.sel_p()
        if not code:
            messagebox.showinfo("Productos", "Seleccione un producto."); return
        p = self.db.one("SELECT descr FROM products WHERE code=?", (code,))
        ok, motivo = self.db.can_delete_product(code)
        if not ok:
            act = self.db.one("SELECT active FROM products WHERE code=?", (code,))[0]
            if not act:
                messagebox.showinfo("Eliminar producto", f"No se puede eliminar {code} - {p['descr']}.\n\n{motivo}\n"
                                    "Ya está desactivado."); return
            if messagebox.askyesno("Eliminar producto", f"No se puede eliminar {code} - {p['descr']}.\n\n{motivo}\n\n"
                                   "¿Desactivarlo? Queda guardado con su historial, pero ya no sale para vender ni comprar\n"
                                   "(se ve con 'Ver desactivados' y se puede activar con 'Desactivar / activar')."):
                self.db.con.execute("UPDATE products SET active=0 WHERE code=?", (code,)); self.db.con.commit()
                self.load_productos()
            return
        if messagebox.askyesno("Confirmar", f"¿Eliminar definitivamente el producto\n{code} - {p['descr']}?\n\n"
                                            "Las facturas viejas lo siguen mostrando con su código y descripción."):
            self.db.delete_product(code); self.load_productos()

    def toggle_prod(self):
        code = self.sel_p()
        if not code:
            messagebox.showinfo("Productos", "Seleccione un producto."); return
        p = self.db.one("SELECT descr, active FROM products WHERE code=?", (code,))
        accion = "desactivar" if p["active"] else "activar"
        if not messagebox.askyesno("Confirmar", f"¿Seguro que desea {accion} el producto\n{code} - {p['descr']}?"):
            return
        self.db.con.execute("UPDATE products SET active=1-active WHERE code=?", (code,)); self.db.con.commit()
        self.load_productos()

    def nota(self, kind, nro=None):
        n = nro if nro is not None else self.sel_v()
        if n is None: return
        h, ls, cs = self.db.invoice_full(n)
        if not h or h["deleted"]:
            messagebox.showwarning(KIND_NAME[kind], f"No existe la factura {n}."); return
        pre = (h, ls if kind == "NC" else [], [])
        e = InvoiceEditor(self, None, kind, prefill=pre, ref_invoice=n); self.root.wait_window(e)
        if e.saved: self.refresh_all()

    # ----- Cuentas por pagar -----
    def tab_cxp(self, fr):
        self.nb.add(fr, text="Cuentas por pagar")
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        self.pc = tk.StringVar(); self.pn = tk.StringVar(value="(todos los proveedores)")
        ttk.Label(top, text="Proveedor").pack(side="left", padx=3)
        ttk.Entry(top, textvariable=self.pc, width=10).pack(side="left")
        ttk.Button(top, text="Buscar", command=self.cxp_pick).pack(side="left", padx=3)
        ttk.Button(top, text="Todos", command=lambda: (self.pc.set(""), self.pn.set("(todos los proveedores)"), self.load_cxp())).pack(side="left")
        ttk.Label(top, textvariable=self.pn, font=("Segoe UI", 10, "bold")).pack(side="left", padx=8)
        r2 = ttk.Frame(fr); r2.pack(fill="x", pady=4)
        hoy = datetime.date.today()
        self.pd = tk.StringVar(value=dmy(hoy - datetime.timedelta(days=30))); self.ph = tk.StringVar(value=dmy(hoy))
        ttk.Label(r2, text="Estado de cuenta  Desde").pack(side="left", padx=3)
        fecha_entry(r2, self.pd, 11).pack(side="left")
        ttk.Label(r2, text="Hasta").pack(side="left", padx=3)
        fecha_entry(r2, self.ph, 11).pack(side="left")
        ttk.Button(r2, text="Estado de cuenta proveedor (PDF)", command=self.pdf_estado_p).pack(side="left", padx=6)
        ttk.Button(r2, text="Saldos vencidos por pagar (PDF)", command=self.pdf_saldos_p).pack(side="left", padx=6)
        cols = ("Compra", "Fecha", "Vence", "Proveedor", "Nombre", "Total", "Saldo", "Días vencida")
        self.tv_p2 = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (70, 90, 90, 80, 320, 120, 120, 90)):
            self.tv_p2.heading(c, text=c)
            self.tv_p2.column(c, width=w, anchor="e" if c in ("Compra", "Total", "Saldo", "Días vencida") else "w")
        self.tv_p2.column("Días vencida", width=95, minwidth=80, stretch=False, anchor="center")
        self.tv_p2.tag_configure("venc", foreground="#b00020")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tv_p2.yview); self.tv_p2.configure(yscrollcommand=sb.set)
        b = ttk.Frame(fr); b.pack(side="bottom", fill="x", pady=4)
        sb.pack(side="right", fill="y"); self.tv_p2.pack(fill="both", expand=True)
        ttk.Button(b, text="Marcar pagada", command=self.cxp_marcar).pack(side="left", padx=3)
        self.lbl_p2 = ttk.Label(b, text="", font=("Segoe UI", 10, "bold")); self.lbl_p2.pack(side="right", padx=8)
        self.mnu_p2 = tk.Menu(self.root, tearoff=0)
        self.mnu_p2.add_command(label="Marcar pagada", command=self.cxp_marcar)
        self.mnu_p2.add_separator()
        self.mnu_p2.add_command(label="Cerrar", command=self.mnu_p2.unpost)
        self.tv_p2.bind("<Button-3>", self.cxp_menu)

    def cxp_menu(self, ev):
        fila = self.tv_p2.identify_row(ev.y)
        if not fila or fila not in self.tv_p2.selection():
            return "break"
        try:
            self.mnu_p2.tk_popup(ev.x_root, ev.y_root)
        finally:
            self.mnu_p2.grab_release()
        return "break"

    def cxp_pick(self):
        rows = [(c["code"], c["name"]) for c in self.db.q("SELECT * FROM clients WHERE ctype='S' ORDER BY name")]
        p = Picker(self.root, "Buscar proveedor", ("Código", "Nombre"), rows, [100, 420])
        if p.result:
            self.pc.set(p.result[0]); self.pn.set(p.result[1]); self.load_cxp()

    def load_cxp(self):
        self.tv_p2.delete(*self.tv_p2.get_children())
        hoy = datetime.date.today(); tot = 0
        mrc = marcados_despues(self.db)
        for o, saldo in self.db.open_payables(self.pc.get().strip() or None):
            due = parse_date(o["due"]) or parse_date(o["date"])
            dias = (hoy - due).days if due else 0
            mk = f"O:{o['nro']}" in mrc[0] or o["nro"] in mrc[2]
            self.tv_p2.insert("", "end", iid=str(o["nro"]), tags=("venc",) if dias > 0 else (), values=(
                estrella(mk, o["nro"]), dmy(o["date"]), dmy(o["due"]), o["client"], o["name"], m2(o["total"]), m2(saldo),
                dias if dias > 0 else ""))
            tot += saldo
        self.lbl_p2.config(text=f"Total por pagar {m2(tot)}")

    def cxp_sel(self):
        s = self.tv_p2.selection()
        if not s:
            messagebox.showinfo("Cuentas por pagar", "Seleccione una compra."); return None
        return int(s[0])

    def cxp_pagar(self):
        n = self.cxp_sel()
        if n is None: return
        r = form_dialog(self.root, f"Pago compra {n}", [("amount", "Monto", "num"), ("date", "Fecha (DD/MM/AAAA)", "date"),
                        ("method", "Forma de pago", "combo:Transferencia|Efectivo|Cheque|Tarjeta"), ("note", "Nota", "text")],
                        {"amount": f"{self.db.ap_saldo(n):.2f}", "date": dmy(datetime.date.today()), "method": "Transferencia"})
        if not r: return
        try:
            monto, fecha = num(r["amount"]), read_dmy(r["date"])
        except ValueError as e:
            messagebox.showwarning("Pago", str(e)); return
        self.registrar_pago_suplidor(n, monto, r["method"], fecha, r["note"])

    def cxp_marcar(self):
        n = self.cxp_sel()
        if n is None: return
        s = self.db.ap_saldo(n)
        if s <= 0.005:
            messagebox.showinfo("Pago", "Esa compra ya está pagada."); return
        r = dialogo_pago(self.root, n, s, doc="compra")
        if not r: return
        monto, fecha, forma, nota = r
        self.registrar_pago_suplidor(n, monto, forma, fecha, nota)

    def registrar_pago_suplidor(self, n, monto, forma, fecha, nota):
        o = self.db.one("SELECT name FROM odocs WHERE kind='O' AND nro=?", (n,))
        sig = (self.db.one("SELECT MAX(id) FROM ap_payments")[0] or 0) + 1
        asiento = self.gl_doc(self.root, f"APPAGO:{sig}", f"Asiento del pago de la compra {n}",
                              f"Pago a suplidor, compra {n}   {o['name'] if o else ''}\nMonto {m2(monto)}   Forma: {forma}",
                              nombre_asiento("APPAGO", n, o['name'] if o else ''), fecha, "pago", dict(monto=monto))
        if asiento is None: return
        try:
            self.db.add_ap_payment(n, monto, forma, fecha, nota)
        except ValueError as e:
            messagebox.showwarning("Pago", str(e)); return
        pid = self.db.one("SELECT MAX(id) FROM ap_payments")[0]
        if asiento and pid != sig:
            asiento[0]["ref"] = f"APPAGO:{pid}"
        self.gl_grabar(self.root, asiento)
        self.refresh_all()

    def pdf_estado_p(self):
        try:
            d1, d2 = read_dmy(self.pd.get()), read_dmy(self.ph.get())
        except ValueError as e:
            messagebox.showwarning("Fechas", str(e)); return
        code = self.pc.get().strip()
        provs = [code] if code else sorted({o["client"] for o, _ in self.db.open_payables()})
        ruta = self.rep_path(f"{self.nombre_cliente(code) if code else 'Todos los suplidores'} estado de cuenta {hoy_dmy()}", fijo=True)
        reportes.estado_cuenta(self.db, provs, d1, d2, ruta, ap=True); open_file(ruta)

    def pdf_saldos_p(self):
        first = self.db.one("SELECT MIN(date) FROM ap_ledger")[0] or fmt_date(datetime.date.today())
        hoy = datetime.date.today()
        ruta = self.rep_path(f"Cuentas por pagar al {hoy_dmy()}", fijo=True)
        reportes.saldos_vencidos(self.db, parse_date(first), hoy, hoy, ruta, ap=True); open_file(ruta)

    # ----- Cuentas por cobrar -----
    def tab_cxc(self, fr):
        self.nb.add(fr, text="Cuentas por cobrar")
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        self.xc = tk.StringVar(); self.xn = tk.StringVar(value="(todos los clientes)")
        ttk.Label(top, text="Cliente").pack(side="left", padx=3)
        ex = ttk.Entry(top, textvariable=self.xc, width=18); ex.pack(side="left")
        ex.bind("<Return>", lambda e: self.cxc_pick())
        ttk.Button(top, text="Buscar", command=self.cxc_pick).pack(side="left", padx=3)
        ttk.Button(top, text="Todos", command=lambda: (self.xc.set(""), self.xn.set("(todos los clientes)"), self.load_cxc())).pack(side="left")
        ttk.Label(top, textvariable=self.xn, font=("Segoe UI", 10, "bold")).pack(side="left", padx=8)
        r2 = ttk.Frame(fr); r2.pack(fill="x", pady=4)
        hoy = datetime.date.today()
        self.xd = tk.StringVar(value=dmy(hoy - datetime.timedelta(days=30))); self.xh = tk.StringVar(value=dmy(hoy))
        ttk.Label(r2, text="Estado de cuenta  Desde").pack(side="left", padx=3)
        fecha_entry(r2, self.xd, 11).pack(side="left")
        ttk.Label(r2, text="Hasta").pack(side="left", padx=3)
        fecha_entry(r2, self.xh, 11).pack(side="left")
        ttk.Button(r2, text="Estado de cuenta (PDF)", command=self.pdf_estado).pack(side="left", padx=6)
        ttk.Separator(r2, orient="vertical").pack(side="left", fill="y", padx=10)
        first = self.db.one("SELECT MIN(date) FROM invoices")[0]
        self.sd = tk.StringVar(value=dmy(first) if first else dmy(hoy)); self.sh = tk.StringVar(value=dmy(hoy))
        self.sa = tk.StringVar(value=dmy(hoy))
        ttk.Label(r2, text="Saldos vencidos  Facturas desde").pack(side="left", padx=3)
        fecha_entry(r2, self.sd, 11).pack(side="left")
        ttk.Label(r2, text="al").pack(side="left", padx=3)
        fecha_entry(r2, self.sa, 11).pack(side="left")
        ttk.Button(r2, text="Saldos vencidos (PDF)", command=self.pdf_saldos).pack(side="left", padx=6)
        cols = ("Nro", "Fecha", "Vence", "Cliente", "Nombre", "Total", "Saldo", "Días vencida")
        self.tv_x = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (70, 90, 90, 70, 330, 110, 110, 90)):
            self.tv_x.heading(c, text=c)
            self.tv_x.column(c, width=w, anchor="e" if c in ("Nro", "Total", "Saldo", "Días vencida") else "w")
        self.tv_x.column("Días vencida", width=95, minwidth=80, stretch=False, anchor="center")
        self.tv_x.tag_configure("venc", foreground="#b00020")
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tv_x.yview); self.tv_x.configure(yscrollcommand=sb.set)
        b = ttk.Frame(fr); b.pack(side="bottom", fill="x", pady=4)
        sb.pack(side="right", fill="y"); self.tv_x.pack(fill="both", expand=True)
        ttk.Button(b, text="Marcar pagada", command=lambda: self.cxc_do(self.marcar_pagada)).pack(side="left", padx=3)
        ttk.Button(b, text="Ver factura (PDF)", command=lambda: self.cxc_do(self.ver_pdf_nro)).pack(side="left", padx=3)
        ttk.Button(b, text="Pagadas recientemente", command=self.cxc_pagadas).pack(side="left", padx=12)
        self.mnu_x = tk.Menu(self.root, tearoff=0)
        self.mnu_x.add_command(label="Ver factura", command=lambda: self.cxc_do(self.ver_pdf_nro))
        self.mnu_x.add_command(label="Pagar", command=lambda: self.cxc_do(self.marcar_pagada))
        self.mnu_x.add_command(label="Recibo de pago", command=lambda: self.cxc_do(self.recibo_pago))
        self.mnu_x.add_separator()
        self.mnu_x.add_command(label="Cancelar", command=lambda: self.mnu_x.unpost())
        self.tv_x.bind("<Button-3>", self.cxc_menu)
        self.lbl_x = ttk.Label(b, text="", font=("Segoe UI", 10, "bold")); self.lbl_x.pack(side="right", padx=8)

    def cxc_pick(self):
        rows = [(c["code"], c["name"], c["rnc"] or "") for c in self.db.q("SELECT * FROM clients WHERE COALESCE(ctype,'C')='C' ORDER BY name")]
        txt = self.xc.get().strip()
        if txt:
            t = txt.lower()
            if not any(t in " ".join(str(x) for x in r).lower() for r in rows):
                messagebox.showinfo("Cuentas por cobrar", f"Cliente no encontrado: {txt}"); return
        p = Picker(self.root, "Buscar cliente", ("Código", "Nombre", "RNC"), rows, [90, 380, 150], inicial=txt)
        if p.result:
            cod = str(p.result[0]); nom = str(p.result[1])
            for r in rows:
                if str(r[0]).strip().lower() == cod.strip().lower():
                    cod, nom = r[0], r[1]; break
            self.xc.set(cod); self.xn.set(nom); self.load_cxc()

    def load_cxc(self):
        self.tv_x.delete(*self.tv_x.get_children())
        code = self.xc.get().strip() or None
        hoy = datetime.date.today(); tot = 0
        mrc = marcados_despues(self.db)
        for inv, saldo in self.db.open_invoices(code):
            due = parse_date(inv["due"]) or parse_date(inv["date"])
            dias = (hoy - due).days if due else 0
            mk = f"F:{inv['nro']}" in mrc[0] or inv["nro"] in mrc[1]
            self.tv_x.insert("", "end", iid=str(inv["nro"]), tags=("venc",) if dias > 0 else (), values=(
                estrella(mk, inv["nro"]), dmy(inv["date"]), dmy(inv["due"]), inv["client"], inv["name"], m2(inv["total"]), m2(saldo),
                dias if dias > 0 else ""))
            tot += saldo
        self.lbl_x.config(text=f"Total por cobrar {m2(tot)}")

    def cxc_menu(self, ev):
        fila = self.tv_x.identify_row(ev.y)
        if not fila:
            return
        self.tv_x.selection_set(fila); self.tv_x.focus(fila)
        try:
            self.mnu_x.tk_popup(ev.x_root, ev.y_root)
        finally:
            self.mnu_x.grab_release()

    def cxc_pagadas(self):
        top = tk.Toplevel(self.root); top.title("Pagadas recientemente"); top.transient(self.root)
        ttk.Label(top, text="Últimas 12 facturas pagadas por completo").pack(anchor="w", padx=10, pady=(10, 4))
        cols = ("Nro", "Fecha", "Cliente", "Total", "Pagada el")
        tv = ttk.Treeview(top, columns=cols, show="headings", height=12)
        for c, w in zip(cols, (70, 90, 330, 110, 90)):
            tv.heading(c, text=c); tv.column(c, width=w, anchor="e" if c in ("Nro", "Total") else "w")
        tv.pack(fill="both", expand=True, padx=10)
        def cargar():
            tv.delete(*tv.get_children())
            if not top.winfo_exists(): return
            tv.delete(*tv.get_children())
            for inv, fp in self.db.pagadas_recientes(12):
                tv.insert("", "end", iid=str(inv["nro"]), values=(inv["nro"], dmy(inv["date"]), inv["name"], m2(inv["total"]), dmy(fp)))
        self._pagadas_cargar = cargar   # se actualiza sola cada vez que se registra un cobro con la ventana abierta
        def sel():
            s = tv.selection()
            if not s:
                messagebox.showinfo("Pagadas recientemente", "Seleccione una factura.", parent=top); return None
            return int(s[0])
        def ver():
            n = sel()
            if n is not None: self.ver_pdf_nro(n)
        def reversar():
            n = sel()
            if n is None: return
            inv = self.db.one("SELECT total FROM invoices WHERE nro=?", (n,))
            if messagebox.askyesno("Corregir factura", f"La factura {n} aparece pagada.\n\n¿Marcarla como NO pagada?\n"
                                   f"Se quitan sus pagos y queda con saldo {m2(inv['total'])}.", parent=top):
                (self.anular_cobros(n) and self.db.mark_unpaid(n)); self.refresh_all(); cargar()
        bf = ttk.Frame(top); bf.pack(fill="x", padx=10, pady=10)
        def recibo():
            n = sel()
            if n is not None: self.recibo_pago(n)
        ttk.Button(bf, text="Ver factura", command=ver).pack(side="left", padx=3)
        ttk.Button(bf, text="Recibo de pago", command=recibo).pack(side="left", padx=3)
        ttk.Button(bf, text="Marcar NO pagada (corregir)", command=reversar).pack(side="left", padx=3)
        ttk.Button(bf, text="Cerrar", command=top.destroy).pack(side="right", padx=3)
        tv.bind("<Double-1>", lambda e: ver())
        mnu = tk.Menu(top, tearoff=0)
        mnu.add_command(label="Ver factura", command=ver)
        mnu.add_command(label="Recibo de pago", command=recibo)
        mnu.add_command(label="Marcar NO pagada (corregir)", command=reversar)
        mnu.add_separator()
        mnu.add_command(label="Cerrar", command=mnu.unpost)
        def menu(ev):
            fila = tv.identify_row(ev.y)
            if not fila or fila not in tv.selection():
                return "break"
            try:
                mnu.tk_popup(ev.x_root, ev.y_root)
            finally:
                mnu.grab_release()
            return "break"
        tv.bind("<Button-3>", menu)
        cargar()

    def cxc_do(self, fn):
        s = self.tv_x.selection()
        if not s:
            messagebox.showinfo("Cuentas por cobrar", "Seleccione una factura."); return
        fn(int(s[0]))

    def ver_pdf_nro(self, n):
        ruta = self.pdf_path(n)
        try:
            generar_factura(self.db, n, ruta)
        except PermissionError:
            messagebox.showwarning("PDF", "Ese PDF está abierto. Ciérrelo y vuelva a intentar."); return
        open_file(ruta)

    def rep_path(self, nombre, fijo=False):
        d = self.db.carpeta("R")
        base = nombre[:-4] if nombre.lower().endswith(".pdf") else nombre
        if fijo:
            return os.path.join(d, nombre_archivo(base))
        return os.path.join(d, f"{base}_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf")

    def pdf_estado(self):
        try:
            d1, d2 = read_dmy(self.xd.get()), read_dmy(self.xh.get())
        except ValueError as e:
            messagebox.showwarning("Fechas", str(e)); return
        code = self.xc.get().strip()
        if code:
            clientes = [code]
        else:
            if not messagebox.askyesno("Estado de cuenta", "No eligió cliente.\n¿Hacer el estado de cuenta de todos los clientes con balance?"):
                return
            clientes = sorted({inv["client"] for inv, _ in self.db.open_invoices()})
        ruta = self.rep_path(f"{self.nombre_cliente(code) if code else 'Todos los clientes'} estado de cuenta {hoy_dmy()}", fijo=True)
        try:
            ruta, hechos, fallos = reportes.estado_cuenta(self.db, clientes, d1, d2, ruta)
        except Exception as e:
            messagebox.showerror("Estado de cuenta", f"No se pudo hacer el estado de cuenta:\n{e}"); return
        if fallos:
            det = "\n".join(f"{c}: {m}" for c, m in fallos[:15]) + ("\n..." if len(fallos) > 15 else "")
            messagebox.showwarning("Estado de cuenta", f"Se hicieron {len(hechos)} de {len(clientes)} clientes.\n"
                                   f"Problemas:\n{det}")
        elif not code:
            messagebox.showinfo("Estado de cuenta", f"Estados de cuenta hechos: {len(hechos)} clientes.")
        open_file(ruta)

    def pdf_saldos(self):
        try:
            d1, al = read_dmy(self.sd.get()), read_dmy(self.sa.get())
            d2 = al   # "hasta" es la misma fecha "al"
        except ValueError as e:
            messagebox.showwarning("Fechas", str(e)); return
        ruta = self.rep_path(f"Cuentas por cobrar al {al.strftime('%d-%m-%Y')}", fijo=True)
        reportes.saldos_vencidos(self.db, d1, d2, al, ruta); open_file(ruta)

    # ----- Reportes -----
    def tab_reportes(self, fr):
        self.nb.add(fr, text="Reportes")
        box = ttk.LabelFrame(fr, text="Reportes de facturación", padding=12); box.pack(side="left", anchor="nw", padx=(20, 10), pady=16)
        self.rep_cont_box = ttk.Frame(fr); self.rep_cont_box.pack(side="left", anchor="nw", padx=10, pady=16)
        hoy = datetime.date.today()
        self.rd = tk.StringVar(value=dmy(hoy.replace(day=1))); self.rh = tk.StringVar(value=dmy(hoy))
        ttk.Label(box, text="Desde").grid(row=0, column=0, sticky="e"); fecha_entry(box, self.rd, 12).grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(box, text="Hasta").grid(row=0, column=2, sticky="e"); fecha_entry(box, self.rh, 12).grid(row=0, column=3, sticky="w", padx=4)
        ttk.Button(box, text="Desde la primera factura", command=lambda: self.rd.set(dmy(self.db.one("SELECT MIN(date) FROM invoices")[0] or fmt_date(hoy)))).grid(row=0, column=4, padx=8)
        items = [("Ventas por fechas", lambda a, b, r: reportes.relacion_facturas(self.db, a, b, r)),
                 ("Facturas por NCF", lambda a, b, r: reportes.facturas_por_ncf(self.db, a, b, r)),
                 ("ITBIS cobrado", lambda a, b, r: reportes.itbis_cobrado(self.db, a, b, r)),
                 ("Facturas por producto", lambda a, b, r: reportes.facturas_por_producto(self.db, a, b, r)),
                 ("Ventas por cliente", lambda a, b, r, x: reportes.ventas_por_cliente(self.db, a, b, r, x)),
                 ("Ventas por producto", lambda a, b, r, x: reportes.ventas_por_producto(self.db, a, b, r, x)),
                 ("Valor del inventario (a una fecha determinada)", lambda a, b, r: reportes.valor_inventario(self.db, b, r)),
                 ("Órdenes de compra", lambda a, b, r: reportes.ordenes_compra(self.db, a, b, r)),
                 ("Saldos vencidos (a una fecha determinada)", lambda a, b, r: reportes.saldos_vencidos(self.db, a, b, b, r)),
                 ("Llenado de IT1", lambda a, b, r: reportes.llenado_it1(self.db, b, r))]
        for i, (lab, fn) in enumerate(items):
            ttk.Button(box, text=lab, width=48, command=lambda lab=lab, fn=fn: self.run_rep(lab, fn)).grid(
                row=1 + i, column=0, columnspan=5, sticky="w", pady=3)

    def elegir_para_reporte(self, lab):
        """Ventas por cliente / producto: se elige uno o todos. Devuelve codigo, '' = todos, None = cancelado."""
        if lab == "Ventas por cliente":
            rows = [("(Todos)", "Todos los clientes")] + [(c["code"], c["name"]) for c in self.db.q(
                "SELECT code, name FROM clients WHERE COALESCE(ctype,'C')='C' ORDER BY name")]
            p = Picker(self.root, "Ventas por cliente: elija el cliente", ("Código", "Cliente"), rows, [120, 560])
        else:
            rows = [("(Todos)", "Todos los productos")] + [(x["code"], x["descr"]) for x in self.db.q(
                "SELECT code, descr FROM products ORDER BY code")]
            p = Picker(self.root, "Ventas por producto: elija el producto", ("Código", "Producto"), rows, [120, 560])
        if not p.result: return None
        return "" if p.result[0] == "(Todos)" else p.result[0]

    def run_rep(self, lab, fn):
        try:
            a, b = read_dmy(self.rd.get()), read_dmy(self.rh.get())
        except ValueError as e:
            if not lab.startswith(("Valor del inventario", "Saldos vencidos", "Llenado de IT1")):
                messagebox.showwarning("Fechas", str(e)); return
            a = b = datetime.date.today()
        if lab in ("Ventas por cliente", "Ventas por producto"):
            x = self.elegir_para_reporte(lab)
            if x is None: return
            fn = (lambda f, x: lambda a, b, r: f(a, b, r, x or None))(fn, x)
        if lab.startswith("Saldos vencidos"):
            d = pedir_hoy_o_fecha(self.root, "Saldos vencidos")
            if d is None: return
            primera = self.db.one("SELECT MIN(date) FROM invoices WHERE deleted=0")[0]
            a = parse_date(primera) if primera else d
            b = d
        elif lab == "Llenado de IT1":
            hoy = datetime.date.today()
            ult = (hoy.replace(day=1) - datetime.timedelta(days=1))
            while True:
                d = pedir_fecha(self.root, "Llenado de IT1", "Último día del mes:", dmy(ult))
                if d is None: return
                if (d + datetime.timedelta(days=1)).day == 1: break
                fin_mes = (d.replace(day=28) + datetime.timedelta(days=4))
                fin_mes = fin_mes - datetime.timedelta(days=fin_mes.day)
                messagebox.showwarning("Llenado de IT1", f"{dmy(d)} no es el último día del mes.\n"
                                       f"El último día de ese mes es {dmy(fin_mes)}.")
                ult = fin_mes
            a, b = d.replace(day=1), d
        elif lab.startswith("Valor del inventario"):
            d = pedir_fecha(self.root, "Valor del inventario", "Inventario a la fecha:", dmy(datetime.date.today()))
            if d is None: return
            b = d
        self.root.config(cursor="watch"); self.root.update()
        try:
            ruta = fn(a, b, self.rep_path(lab.split(" (")[0].replace(" ", "_")))
        except Exception as e:
            self.root.config(cursor=""); messagebox.showerror("Reporte", f"No se pudo generar:\n{e}"); return
        self.root.config(cursor=""); open_file(ruta)

    # ----- Comprobantes -----
    def tab_seq(self, fr, nb):
        nb.add(fr, text="Comprobantes (NCF)")
        top = ttk.Frame(fr); top.pack(fill="x", pady=4)
        ttk.Button(top, text="Agregar secuencia nueva", command=lambda: self.edit_seq(None)).pack(side="left", padx=3)
        ttk.Button(top, text="Editar", command=lambda: self.edit_seq(self.sel_s(), True)).pack(side="left", padx=3)
        ttk.Button(top, text="Activar / desactivar", command=self.toggle_seq).pack(side="left", padx=3)
        ttk.Label(top, text="Avisar cuando queden").pack(side="left", padx=(20, 3))
        self.av = tk.StringVar(value=self.db.cfg("aviso_pocos"))
        ttk.Entry(top, textvariable=self.av, width=5).pack(side="left")
        ttk.Button(top, text="Guardar aviso", command=lambda: (self.db.set_cfg("aviso_pocos", int(num(self.av.get(), 10))), self.refresh_all())).pack(side="left", padx=3)
        cols = ("Id", "Tipo", "Prefijo (como en Monica)", "Siguiente NCF", "Siguiente nro.", "Último autorizado", "Quedan", "Estado", "Autorización")
        self.tv_s = ttk.Treeview(fr, columns=cols, show="headings")
        for c, w in zip(cols, (40, 200, 160, 190, 100, 120, 80, 90, 100)):
            self.tv_s.heading(c, text=c); self.tv_s.column(c, width=w)
        self.tv_s.tag_configure("low", background="#fff3cd"); self.tv_s.tag_configure("off", foreground="#888")
        self.tv_s.pack(fill="both", expand=True)
        menu_derecho(self.tv_s, self.root, (("Editar", lambda: self.edit_seq(self.sel_s(), True)),
                                            ("Activar / desactivar", self.toggle_seq)))
        ttk.Label(fr, text="Según la DGII: e-CF = E + tipo (2) + secuencial de 10 dígitos = 13 caracteres.  "
                           "Serie B = B + tipo (2) + secuencial de 8 dígitos = 11 caracteres.").pack(anchor="w", padx=6, pady=4)

    def sel_s(self):
        s = self.tv_s.selection(); return int(s[0]) if s else None

    def load_seq(self):
        self.tv_s.delete(*self.tv_s.get_children())
        lim = int(self.db.cfg("aviso_pocos") or 10)
        for s in self.db.q("SELECT * FROM sequences ORDER BY active DESC, id DESC"):
            q = self.db.seq_remaining(s)
            tag = "off" if not s["active"] else ("low" if q <= lim else "")
            self.tv_s.insert("", "end", iid=str(s["id"]), tags=(tag,), values=(
                s["id"], tipo_nombre(s["tipo"]), s["fixed"], self.db.ncf_text(s["fixed"], s["next_num"], s["digitos"]),
                s["next_num"], s["limit_num"], q, "Activa" if s["active"] else "Inactiva", dmy(s["auth_date"])))

    def edit_seq(self, sid, need=False):
        from db import COD_B, COD_E
        if need and not sid:
            messagebox.showinfo("Comprobantes", "Seleccione una secuencia."); return
        orden = (1, 2, 14, 15, 16, 3, 4)
        tipos = [tipo_nombre(t) for t in orden]
        SER_E, SER_B = "Electrónico (e-CF, 13 caracteres)", "Tradicional (serie B, 11 caracteres)"
        old = dict(self.db.one("SELECT * FROM sequences WHERE id=?", (sid,))) if sid else None
        vals = dict(old) if old else {"next_num": 1, "tipo": 1}
        limpio = ((old or {}).get("fixed") or "").lstrip(".*")
        vals["serie"] = SER_B if limpio.startswith("B") else SER_E
        vals["tipo_n"] = tipo_nombre(vals["tipo"]); vals["auth"] = dmy(vals.get("auth_date"))
        r = form_dialog(self.root, "Secuencia de comprobantes", [
            ("serie", "Comprobante", "combo:" + SER_E + "|" + SER_B),
            ("tipo_n", "Tipo", "combo:" + "|".join(tipos)),
            ("next_num", "Primer número a usar", "num"), ("limit_num", "Último número autorizado", "num")], vals)
        if not r: return
        try:
            tipo = next(t for t in orden if tipo_nombre(t) == r["tipo_n"])
            nx = int(num(r["next_num"])); lm = int(num(r["limit_num"]))
            au = (old or {}).get("auth_date") or ""   # la fecha de autorización ya no se pide; la que había se conserva
        except (ValueError, StopIteration) as e:
            messagebox.showwarning("Comprobantes", f"Dato no válido. {e}"); return
        es_e = r["serie"] == SER_E
        fixed, dig, largo = ("E" + COD_E[tipo], 10, 13) if es_e else ("B" + COD_B[tipo], 8, 11)
        if old and old["tipo"] == tipo and ((old["fixed"] or "").lstrip(".*")[:3] == fixed):
            fixed = old["fixed"]   # se respeta el prefijo guardado (p. ej. con los puntos de Monica): el NCF no cambia
        if nx < 1 or lm < nx:
            messagebox.showwarning("Comprobantes", "El último número autorizado debe ser mayor o igual al primero."); return
        n1, n2 = self.db.ncf_text(fixed, nx, dig), self.db.ncf_text(fixed, lm, dig)
        if len(n1.lstrip(".*")) != largo or len(n2.lstrip(".*")) != largo:
            messagebox.showwarning("Comprobantes", f"El NCF no da {largo} caracteres ({n2.lstrip('.*')}). "
                                                   "Revise los números autorizados."); return
        if not messagebox.askyesno("Comprobantes", f"{tipo_nombre(tipo)}\n\nPrimer NCF:   {n1.lstrip('.*')}\n"
                                   f"Último NCF:   {n2.lstrip('.*')}\nCantidad:   {lm - nx + 1}\n\n¿Guardar la secuencia?"):
            return
        try:
            if sid:
                self.db.con.execute("UPDATE sequences SET tipo=?,name=?,fixed=?,digitos=?,next_num=?,limit_num=?,auth_date=? WHERE id=?",
                                    (tipo, tipo_nombre(tipo), fixed, dig, nx, lm, au, sid))
            else:
                if messagebox.askyesno("Comprobantes", "¿Desactivar las otras secuencias de este mismo tipo?"):
                    self.db.con.execute("UPDATE sequences SET active=0 WHERE tipo=?", (tipo,))
                self.db.con.execute("INSERT INTO sequences(tipo,name,fixed,digitos,next_num,limit_num,active,auth_date) "
                                    "VALUES(?,?,?,?,?,?,1,?)", (tipo, tipo_nombre(tipo), fixed, dig, nx, lm, au))
            self.db.con.commit()
        except Exception as e:
            messagebox.showwarning("Comprobantes", f"No se pudo guardar: {e}"); return
        self.refresh_all()
        pend = self.db.one("SELECT COUNT(*) FROM invoices WHERE deleted=0 AND (ncf IS NULL OR ncf='') AND tipo=?", (tipo,))[0]
        if pend:
            messagebox.showinfo("Comprobantes", f"Hay {pend} factura(s) de este tipo sin NCF. En 'Ventas', filtre "
                                                "'Sin NCF (pendientes)' y use 'Asignar NCF'.")

    def toggle_seq(self):
        sid = self.sel_s()
        if not sid: return
        self.db.con.execute("UPDATE sequences SET active=1-active WHERE id=?", (sid,)); self.db.con.commit()
        self.refresh_all()

    # ----- Respaldo -----
    def tab_respaldo(self, fr):
        self.nb.add(fr, text="Respaldo")
        box = ttk.Frame(fr); box.pack(anchor="nw", padx=20, pady=20)
        ttk.Button(box, text="Importar respaldo de Monica (.zip)", command=lambda: self.importar(True), width=45).pack(anchor="w", pady=4)
        ttk.Button(box, text="Importar respaldo de Monica (carpeta)", command=lambda: self.importar(False), width=45).pack(anchor="w", pady=4)
        self.resp_cont_box = ttk.Frame(box); self.resp_cont_box.pack(anchor="w")
        ttk.Button(box, text="Hacer respaldo ahora", command=self.respaldar, width=45).pack(anchor="w", pady=4)
        ttk.Button(box, text="Restaurar un respaldo de este programa", command=self.restaurar, width=45).pack(anchor="w", pady=4)
        ttk.Button(box, text="Abrir carpeta del programa", command=lambda: open_file(self.db.loc), width=45).pack(anchor="w", pady=4)
        uf = ttk.LabelFrame(box, text="Carpeta del programa (datos, documentos y respaldos)"); uf.pack(anchor="w", fill="x", pady=(14, 4))
        self.vbk = tk.StringVar(value=self.db.loc)
        ttk.Entry(uf, textvariable=self.vbk, width=70).pack(side="left", padx=6, pady=6)
        ttk.Button(uf, text="Elegir carpeta...", command=self.elegir_carpeta_bk).pack(side="left", padx=3)
        ttk.Button(uf, text="Guardar ubicación", command=self.guardar_carpeta_bk).pack(side="left", padx=3)
        ttk.Label(box, text=f"(se usa una carpeta llamada '{APP_NAME}' en el lugar que elija; si no existe, se crea y todo se mueve ahí)").pack(anchor="w")
        self.lbl_r = ttk.Label(box, text="", justify="left"); self.lbl_r.pack(anchor="w", pady=12)
        self.lbl_r.config(text=self.texto_respaldo())

    def elegir_carpeta_bk(self):
        d = filedialog.askdirectory(title=f"Dónde crear la carpeta {APP_NAME}", mustexist=False)
        if d:
            self.vbk.set(os.path.normpath(d)); self.guardar_carpeta_bk()

    def guardar_carpeta_bk(self):
        carpeta = self.vbk.get().strip()
        if not carpeta:
            messagebox.showwarning("Carpeta", "Escriba o elija una carpeta."); self.vbk.set(self.db.loc); return
        if carpeta:
            try:
                os.makedirs(carpeta, exist_ok=True)   # si no existe, se crea
                prueba = os.path.join(carpeta, ".prueba_escritura")
                open(prueba, "w").close(); os.remove(prueba)
            except OSError as e:
                messagebox.showwarning("Respaldos", f"No se puede usar esa carpeta:\n{carpeta}\n\n{e}"); return
            carpeta = os.path.normpath(carpeta)
            if os.path.basename(carpeta).lower() != APP_NAME.lower():
                carpeta = os.path.join(carpeta, APP_NAME)
            self.vbk.set(carpeta)
        try:
            nueva = self.db.cambiar_ubicacion(carpeta)
        except OSError as e:
            messagebox.showwarning("Respaldos", f"No se pudo mover a esa carpeta:\n{e}"); return
        self.vbk.set(nueva)
        self.lbl_r.config(text=self.texto_respaldo())
        messagebox.showinfo("Carpeta", f"Todo se guarda ahora en:\n{nueva}")

    def texto_respaldo(self):
        return (f"Carpeta: {self.db.loc}\n"
                "Dentro: datos.db y las carpetas " + ", ".join(SUB.values()) + ".\n"
                "Al cerrar se hace un respaldo en Respaldos\\Cierre, solo si hubo cambios desde el último respaldo.\n"
                "Los manuales y los de antes de importar o restaurar van a Respaldos\\Antes de cerrar.\n"
                "Al importar un respaldo de Monica se actualizan sus datos; lo que hizo en este programa se conserva.")

    def importar(self, zip_):
        path = filedialog.askopenfilename(title="Respaldo de Monica", filetypes=[("Zip", "*.zip")]) if zip_ else \
            filedialog.askdirectory(title="Carpeta del respaldo de Monica (ej. JUEVES)")
        if not path: return
        self.db.backup("antes_de_importar")
        self.root.config(cursor="watch"); self.root.update()
        try:
            rep = import_backup(self.db, path, lambda m: (self.banner.config(text=m), self.root.update()))
        except Exception as e:
            self.root.config(cursor="")
            messagebox.showerror("Importar", f"No se pudo importar:\n{e}"); return
        self.root.config(cursor="")
        msg = (f"Importado:\n  Clientes: {rep['clientes']}\n  Productos: {rep['productos']}\n  Secuencias: {rep['secuencias']}\n"
               f"  Facturas: {rep['facturas']}\n  Facturas borradas en Monica: {rep['facturas_borradas']}\n"
               f"  Cotizaciones: {rep.get('Q', 0)}\n  Conduces: {rep.get('G', 0)}\n  Órdenes de compra: {rep.get('O', 0)}\n"
               f"  Notas de crédito: {rep.get('NC', 0)}")
        if rep["conflictos"]:
            msg += "\n\nAvisos:\n" + "\n".join(rep["conflictos"][:15])
            if len(rep["conflictos"]) > 15: msg += f"\n... y {len(rep['conflictos'])-15} más"
        self.rango_total()
        self.refresh_all(); messagebox.showinfo("Importar", msg)

    def respaldar(self):
        p = self.db.backup("manual"); messagebox.showinfo("Respaldo", f"Respaldo guardado:\n{p}")

    def restaurar(self):
        p = filedialog.askopenfilename(title="Respaldo a restaurar", initialdir=self.db.backup_dir(),
                                       filetypes=[("Respaldo", "*.db")])
        if not p: return
        if not messagebox.askyesno("Restaurar", "Se reemplazarán los datos actuales por ese respaldo\n"
                                                "(antes se guarda un respaldo de lo actual). ¿Seguir?"):
            return
        import sqlite3
        self.db.backup("antes_de_restaurar")
        src = sqlite3.connect(p)
        with self.db.con:
            src.backup(self.db.con)
        src.close()
        self.gl.preparar()
        self.refresh_all(); messagebox.showinfo("Restaurar", "Listo.")

    # ----- Configuracion -----
    def tab_config(self, fr):
        self.nb.add(fr, text="Configuración")
        self.nb_cfg = ttk.Notebook(fr); self.nb_cfg.pack(fill="both", expand=True, padx=4, pady=4)
        emp = ttk.Frame(self.nb_cfg); self.nb_cfg.add(emp, text="Empresa")
        self.tab_seq(ttk.Frame(self.nb_cfg), self.nb_cfg)
        box = ttk.Frame(emp); box.pack(anchor="nw", padx=20, pady=20)
        items = [("emp_nombre", "Nombre de la empresa"), ("emp_l1", "Línea 1"), ("emp_l2", "Línea 2"), ("emp_l3", "Línea 3"),
                 ("emp_l4", "Línea 4"), ("emp_l5", "Línea 5"), ("lugar", "Lugar de expedición"), ("envio", "Envío (por defecto)"),
                 ("coment2", "Comentario 2 (por defecto)"), ("coment3", "Comentario 3 (por defecto)"),
                 ("max_respaldos", "Respaldos automáticos a conservar"),
                 ("msg_fact1", "Mensaje de factura 1"), ("msg_fact2", "Mensaje de factura 2"),
                 ("msg_fact3", "Mensaje de factura 3")]
        self.cv = {}
        for i, (k, lab) in enumerate(items):
            ttk.Label(box, text=lab).grid(row=i, column=0, sticky="e", padx=6, pady=3)
            v = tk.StringVar(value=self.db.cfg(k)); self.cv[k] = v
            ttk.Entry(box, textvariable=v, width=50).grid(row=i, column=1, sticky="w")
        ttk.Button(box, text="Guardar", command=self.save_cfg).grid(row=len(items) + 1, column=1, sticky="w", pady=10)

    def save_cfg(self):
        for k, v in self.cv.items(): self.db.set_cfg(k, v.get())
        messagebox.showinfo("Configuración", "Guardado.")

    def on_close(self):
        try:
            self.db.backup("cierre")
        except Exception as e:
            if not messagebox.askyesno("Respaldo", f"No se pudo hacer el respaldo al cerrar:\n{e}\n\n¿Cerrar igual?"):
                return
        self.db.close(); self.root.destroy()

    def run(self):
        self.root.mainloop()


_MUTEX = None


def ya_abierto():
    """True si Diana ya está abierta en esta computadora (Windows). En ese caso trae su ventana al frente."""
    global _MUTEX
    if os.name != "nt":
        return False
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        _MUTEX = k32.CreateMutexW(None, False, "Canopolis_Diana_una_sola_vez")   # se suelta solo al cerrar el programa
        if k32.GetLastError() != 183:   # 183 = ya existe: hay otra Diana abierta
            return False
        u32 = ctypes.windll.user32
        encontrada = []
        PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def ver(h, _):
            buf = ctypes.create_unicode_buffer(300)
            u32.GetWindowTextW(ctypes.c_void_p(h), buf, 300)
            if buf.value.startswith(NOMBRE + " ") and "Facturación y Contabilidad" in buf.value and u32.IsWindowVisible(ctypes.c_void_p(h)):
                encontrada.append(h); return False
            return True
        u32.EnumWindows(PROC(ver), 0)
        if encontrada:
            h = ctypes.c_void_p(encontrada[0])
            if u32.IsIconic(h): u32.ShowWindow(h, 9)   # 9 = restaurar si está minimizada
            u32.SetForegroundWindow(h)
        u32.MessageBoxW(None, f"{NOMBRE} ya está abierto en esta computadora.\n\nUse la ventana que ya está abierta.", NOMBRE, 0x40 | 0x40000)
        return True
    except Exception:
        return False   # si la comprobación falla, el programa abre normal


def main():
    if ya_abierto():
        return
    try:
        App().run()
    except Exception:
        err = traceback.format_exc()
        try:
            with open(os.path.join(leer_ubicacion() or os.environ.get("TEMP", os.path.expanduser("~")), "error.log"), "a", encoding="utf-8") as f:
                f.write(f"\n--- {datetime.datetime.now()} ---\n{err}")
        except Exception:
            pass
        try:
            messagebox.showerror("Error", err)
        except Exception:
            print(err)


if __name__ == "__main__":
    main()
