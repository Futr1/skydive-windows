"""Draw guide annotations without forwarding any input."""
import tkinter as tk
import re
import native


def decode(line,meta):
    if line=="clear":
        return ("clear",())
    if not meta or not (0<meta.get("scale",0)<100):
        return
    match=re.fullmatch(r"(circle|arrow|highlight) (\d+) (\d+) (\d+)(?: (\d+))?",line.strip())
    if not match:
        return
    verb=match[1]
    values=[int(n) for n in match.groups()[1:] if n is not None]
    if max(values)>65535 or len(values)!=(3 if verb=="circle" else 4):
        return
    left,top=(meta.get("region") or (0,0))[:2]
    a,b,c,*rest=[v/meta["scale"] for v in values]
    x,y=left+a,top+b
    if verb=="circle":
        return verb,(x-c,y-c,x+c,y+c)
    if verb=="arrow":
        return verb,(x,y,left+c,top+rest[0])
    return verb,(x,y,x+c,y+rest[0])


class Marks:
    def __init__(self,root):
        self.root=root
        self.active=[]

    def clear(self):
        for w in self.active:
            w.destroy()
        self.active.clear()

    def show(self,annotation):
        kind,coords=annotation
        if kind=="clear":
            self.clear()
            return
        if len(self.active)>=5:
            self.active.pop(0).destroy()
        x,y,u,v=map(round,coords)
        left,top=min(x,u)-18,min(y,v)-18
        width,height=abs(x-u)+36,abs(y-v)+36
        if width*height>10000000 or max(width,height)>8192:
            return
        win=tk.Toplevel(self.root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost",True,"-transparentcolor","#010203")
        canvas=tk.Canvas(win,bg="#010203",width=width,height=height,highlightthickness=0)
        canvas.pack()
        for color,stroke in [("white",8),("#2456ea",4)]:
            points=(x-left,y-top,u-left,v-top)
            if kind=="arrow":
                canvas.create_line(*points,fill=color,width=stroke,arrow=tk.LAST,arrowshape=(16,20,9))
            elif kind=="circle":
                canvas.create_oval(*points,outline=color,width=stroke)
            else:
                canvas.create_rectangle(*points,outline=color,width=stroke)
        native.protect(win,True)
        win.deiconify()
        native.user.SetWindowPos(native.gui.GetAncestor(win.winfo_id(),2),-1,left,top,width,height,0x10)
        self.active.append(win)
        def remove():
            if win in self.active:
                self.active.remove(win)
                win.destroy()
        win.after(3500,remove)

