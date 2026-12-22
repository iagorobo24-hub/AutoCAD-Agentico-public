"""Cinematic red/black/white README demo, rendered from actual synthetic DXFs.
No AutoCAD UI imitation or electrical validation. Optional native receipt.
"""
import csv, hashlib, json, math, sys
from pathlib import Path
from functools import lru_cache
import ezdxf
from PIL import Image, ImageDraw, ImageFont

W,H=1280,800
FPS=12
BG="#111113"; PANEL="#1b1b1e"; EDGE="#38383d"; WHITE="#f5f5f6"; GRAY="#b6b6bc"
RED="#ed3345"; RED2="#ff5661"; MUT="#7e7e85"; BLACK="#09090b"
S=3.0
CW,CH=2400,2640
FONT=Path("C:/Windows/Fonts")
@lru_cache(None)
def font(size,bold=False,mono=False):
    name="consola.ttf" if mono else ("segoeuib.ttf" if bold else "segoeui.ttf")
    p=FONT/name
    return ImageFont.truetype(str(p) if p.exists() else ("DejaVuSansMono.ttf" if mono else "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),size)
def text(d,x,y,s,size=20,color=WHITE,bold=False,mono=False,anchor=None):
    f=font(size,bold,mono);d.text((x,y),str(s),fill=color,font=f,anchor=anchor)
def box(d,b,fill,outline=None,r=8):d.rounded_rectangle(b,r,fill=fill,outline=outline,width=1)
def line(d,pts,fill=EDGE,width=1):d.line(pts,fill=fill,width=width,joint="curve")
def pos(v):return ((float(v[0])+100)*S,(800-float(v[1]))*S)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def ease(v):
    v=max(0,min(1,v));return v*v*(3-2*v)
def mix(a,b,u):return tuple(x+(y-x)*u for x,y in zip(a,b))

def render_doc(doc, count, white=False, dim=True, infra=True):
    bg="#f5f5f5" if white else "#111113"
    im=Image.new("RGB",(CW,CH),bg);d=ImageDraw.Draw(im)
    grid="#e8e8ea" if white else "#232326"; minor="#d6d6d8" if white else "#303035"
    for x in range(-100,701,25):
        line(d,(pos((x,-80)),pos((x,800))),minor if x%100==0 else grid,2)
    for y in range(-75,801,25):
        line(d,(pos((-100,y)),pos((700,y))),minor if y%100==0 else grid,2)
    colors={"PLATE":"#545459" if white else "#95959b","DIN":"#77777c","DUCT":"#929297" if white else "#65656d","LABEL":"#343438" if white else "#c9c9cd","DIM":"#b12030" if white else "#ff5562","ROUTE":"#c32535" if white else "#c93447","POWER":"#a51d2d" if white else "#ff5661","CONTROL":"#39393e" if white else "#e1e1e4","TERMINAL":"#a51d2d" if white else "#f36a75","0":"#57575b"}
    fill={"POWER":"#f5e1e4" if white else "#401f27","CONTROL":"#e6e6e8" if white else "#28282e","TERMINAL":"#f7e5e6" if white else "#3d2429"}
    def entity(e,parent=None):
        typ=e.dxftype();lay=parent or e.dxf.get("layer","0")
        c=colors.get(lay,colors["0"]); sw=4 if lay in ("POWER","CONTROL","TERMINAL","DIM") else 3
        if typ=="LWPOLYLINE":
            pts=[pos(a) for a in e.get_points("xy")]
            if e.closed:pts.append(pts[0])
            if len(pts)>1:line(d,pts,c,sw)
        elif typ=="LINE":line(d,(pos(e.dxf.start),pos(e.dxf.end)),c,sw)
        elif typ=="CIRCLE":
            x,y=pos(e.dxf.center);r=e.dxf.radius*S;d.ellipse((x-r,y-r,x+r,y+r),outline=c,width=sw)
        elif typ in ("TEXT","ATTRIB","MTEXT"):
            v=e.text if typ=="MTEXT" else e.dxf.text
            if not v:return
            x,y=pos(e.dxf.insert);h=e.dxf.char_height if typ=="MTEXT" else e.dxf.get("height",8)
            text(d,x,y,v,max(9,int(h*S*1.35)),colors["LABEL"] if typ=="ATTRIB" else c,typ=="ATTRIB",anchor="ls")
        elif typ=="DIMENSION":
            for child in e.virtual_entities():entity(child,"DIM")
        elif typ=="SOLID":
            pts=[pos(e.dxf.get(f"vtx{i}")) for i in range(4)];d.polygon(pts,fill=c)
    m=list(doc.modelspace())
    if infra:
        for e in m:
            if e.dxftype()=="INSERT":continue
            if not dim and e.dxf.layer in ("ROUTE","DIM"):continue
            entity(e)
    inserts=[e for e in m if e.dxftype()=="INSERT"]
    for e in inserts[:count]:
        layer=e.dxf.layer;children=list(e.virtual_entities())
        first=children[0]
        if first.dxftype()=="LWPOLYLINE":
            pts=[pos(v) for v in first.get_points("xy")]
            d.polygon([(x+7,y+9) for x,y in pts],fill="#d0d0d2" if white else "#08080a")
            d.polygon(pts,fill=fill[layer])
        for child in children:entity(child,layer)
        for a in e.attribs:
            if a.dxf.tag=="TAG":entity(a,"LABEL")
    return im

def viewport(im,center,zoom,size):
    # Crop the high-resolution drawing to an animated model-space camera.
    w,h=size;mx,my=pos(center);scale=S/zoom
    rect=(round(mx-w*scale/2),round(my-h*scale/2),round(mx+w*scale/2),round(my+h*scale/2))
    # Explicitly fill the camera canvas outside model bounds, not PIL's black crop padding.
    canvas=Image.new("RGB",(rect[2]-rect[0],rect[3]-rect[1]),"#f5f5f5" if im.getpixel((0,0))[0]>150 else "#111113")
    overlap=(max(0,rect[0]),max(0,rect[1]),min(im.width,rect[2]),min(im.height,rect[3]))
    if overlap[2]>overlap[0] and overlap[3]>overlap[1]:
        canvas.paste(im.crop(overlap),(overlap[0]-rect[0],overlap[1]-rect[1]))
    return canvas.resize(size,Image.Resampling.LANCZOS)

def main():
    root=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(exist_ok=True,parents=True)
    receipt=json.loads((root/"verification.json").read_text(encoding="utf-8"))
    names=("00-empty.dxf","01-infrastructure.dxf","02-components.dxf","03-panel.dxf")
    docs=[ezdxf.readfile(root/n) for n in names]
    for i,stage in enumerate(receipt["stages"]):
        assert sha(root/names[i])==stage["source_sha256"]
        assert sha(root/names[i+1])==stage["result_sha256"]
        assert all(c["passed"] for c in stage["checks"])
    assert receipt["components_placed"]==receipt["components_requested"] and receipt["bom_matches_blocks"] and not receipt["layout_issues"] and not receipt["cad_audit_errors"]
    count=receipt["components_placed"];ops=sum(s["operations"] for s in receipt["stages"]);checks=sum(len(s["checks"]) for s in receipt["stages"])
    inserts=[e for e in docs[2].modelspace() if e.dxftype()=="INSERT"]
    assert count==len(inserts)==26
    groups=[sum(e.dxf.layer==l for e in inserts) for l in ("POWER","CONTROL","TERMINAL")]
    assert groups==[7,7,12] and [e.dxf.layer for e in inserts]==["POWER"]*7+["CONTROL"]*7+["TERMINAL"]*12
    bom=list(csv.DictReader((root/"bom.csv").open(encoding="utf-8"),delimiter=";"))
    assert sum(int(x["cantidad"]) for x in bom)==count
    native_path=root/"native-review"/"native-check-summary.json"
    native=json.loads(native_path.read_text(encoding="utf-8")) if native_path.exists() else None
    native_ok=bool(native and native.get("dwg_reopened") and native.get("dwg_audit_errors")==0 and native.get("dwg_model_inserts")==count and native.get("dwg_model_dimensions")==2)
    # Runtime-cached geometry; each insert is taken from the staged DXF, in its actual order.
    cache={}
    def model(stage,n,white=False):
        key=(stage,n,white)
        if key not in cache:
            cache[key]=render_doc(docs[stage],n,white,stage==3,stage>0)
        return cache[key]
    steps=[
      ("01","SPECIFY","From order to drawing", "600 x 720 mm", "26 fictional devices", "Declared footprints and mounting zones",0,0,(300,348),.64,1.10),
      ("02","STRUCTURE","Build mounting infrastructure", "3 DIN rails", "5 duct zones", "447 typed CAD operations",1,0,(300,348),.64,1.7),
      ("03","POWER","Place power distribution", "7 devices", "Switch, protection, PSU, contactors", "Actual CAD block inserts",2,7,(300,560),1.20,2.1),
      ("04","CONTROL","Place PLC and I/O", "14 devices placed", "Controller, I/O and interface relays", "Deterministic rail allocation",2,14,(300,355),1.20,2.1),
      ("05","TERMINALS","Populate field terminals", "26 / 26 devices", "12 terminal blocks", "Tags and footprints retained",2,26,(300,155),1.20,2.0),
      ("06","DOCUMENT","Dimension and route spaces", "2 dimensions", "Routing corridors, not wiring", f"{ops} total typed CAD operations",3,26,(300,348),.64,2.0),
      ("07","VERIFY","Reopen and verify the DXF", f"{checks} checks passed", "BOM matches inserted blocks", "0 layout violations / 0 DXF audit errors",3,26,(300,348),.64,2.5),
    ]
    if native_ok:steps.append(("08","DWG","Native AutoCAD compatibility", "DWG reopened", "26 blocks / 2 dimensions", "AutoCAD 2021 Core Console / AUDIT: 0",3,26,(300,348),.64,2.9))
    nframes=[round(s[-1]*FPS) for s in steps]
    total=sum(nframes)
    frames=[];selected=[]
    def label(d,x,y,n,v):
        text(d,x,y,n,12,MUT,True,mono=True);text(d,x,y+18,v,25,WHITE,True)
    for idx,st in enumerate(steps):
        num,short,title,big,desc,detail,stage,goal,cam,z,_=st
        previous=steps[idx-1] if idx else st
        for f in range(nframes[idx]):
            a=f/max(1,nframes[idx]-1);progress=ease(a*2)
            center=mix(previous[8],cam,progress);zoom=previous[9]+(z-previous[9])*progress
            prev_n=previous[7];current=round(prev_n+(goal-prev_n)*ease(a*1.55)) if stage==2 else goal
            im=Image.new("RGB",(W,H),BG);d=ImageDraw.Draw(im)
            d.rectangle((0,0,W,7),fill=RED)
            # Brand header, editorial rather than a mock application.
            d.rectangle((30,29,37,67),fill=RED);text(d,51,26,"AUTOCAD AGENTICO",29,WHITE,True);text(d,51,62,"AGENT-ASSISTED DXF WORKFLOW",12,GRAY,True,mono=True)
            text(d,1247,34,"ENGINEERING  /  DEMO 01",16,GRAY,True,mono=True,anchor="ra")
            text(d,1247,60,"SYNTHETIC CAD DATA",12,RED2,True,mono=True,anchor="ra")
            line(d,((30,91),(1250,91)),EDGE)
            # Main viewport: moving camera on real CAD geometry, frame clips all model lines.
            vx,vy,vw,vh=30,117,820,592
            box(d,(vx,vy,vx+vw,vy+vh),BLACK,EDGE,8)
            d.rectangle((vx+1,vy+1,vx+vw-1,vy+35),fill="#27272b")
            text(d,vx+16,vy+8,"MODEL SPACE",15,WHITE,True,mono=True)
            text(d,vx+vw-16,vy+8,"DXF R2018  |  mm",14,GRAY,mono=True,anchor="ra")
            white=idx>=6
            patch=viewport(model(stage,current,white),center,zoom,(vw-2,vh-67))
            im.paste(patch,(vx+1,vy+36));d=ImageDraw.Draw(im)
            # Actual current block count and camera scale.
            d.rectangle((vx+1,vy+vh-30,vx+vw-1,vy+vh-1),fill="#27272b")
            text(d,vx+14,vy+vh-24,f"INSERTS  {current:02d}/{count:02d}",13,WHITE,mono=True)
            text(d,vx+vw-14,vy+vh-24,"GEOMETRY VIEW  /  "+("PAPER" if white else "MODEL"),13,GRAY,mono=True,anchor="ra")
            if idx==0:
                box(d,(300,243,580,528),PANEL,EDGE,12)
                text(d,440,267,"ORDER SPEC",22,RED2,True,anchor="ma")
                text(d,440,315,"600 x 720",38,WHITE,True,anchor="ma")
                text(d,440,360,"mm  /  mounting plate",15,GRAY,anchor="ma")
                line(d,((325,399),(555,399)),EDGE)
                text(d,440,421,"26 devices",26,WHITE,True,anchor="ma")
                text(d,440,465,"8 fictional references",16,GRAY,anchor="ma")
            x=877
            box(d,(x,117,1250,709),PANEL,EDGE,8)
            text(d,x+21,135,f"STEP {num} / {len(steps):02d}",15,RED2,True,mono=True)
            text(d,x+21,170,title,24,WHITE,True)
            line(d,((x+21,216),(1228,216)),EDGE)
            text(d,x+21,238,big,31,WHITE,True)
            text(d,x+21,283,desc,17,GRAY)
            # Fit detail to right panel width.
            s=16
            while font(s).getlength(detail)>327:s-=1
            text(d,x+21,312,detail,s,GRAY)
            line(d,((x+21,354),(1228,354)),EDGE)
            if idx<6:
                text(d,x+21,373,"PLACEMENT PROGRESS",13,MUT,True,mono=True)
                for j,(group,n) in enumerate(zip(("POWER","CONTROL","TERMINALS"),groups)):
                    yy=410+j*68;prev=sum(groups[:j]);value=max(0,min(n,current-prev))
                    text(d,x+21,yy,group,14,WHITE,True,mono=True);text(d,1228,yy,f"{value}/{n}",14,WHITE,True,mono=True,anchor="ra")
                    box(d,(x+21,yy+25,1228,yy+32),EDGE,None,3)
                    if value:box(d,(x+21,yy+25,x+21+(1228-x-21)*value/n,yy+32),RED,None,3)
                text(d,x+21,631,"HUMAN REVIEW REQUIRED",14,RED2,True,mono=True)
                text(d,x+21,658,"Geometry, not electrical approval.",15,GRAY)
            elif idx==6 and native_ok:
                text(d,x+21,371,"VERIFIED MATERIAL SCHEDULE",13,MUT,True,mono=True)
                for j,row in enumerate(bom):
                    yy=400+j*28
                    text(d,x+21,yy,row["descripcion"],15,GRAY)
                    text(d,1228,yy,row["cantidad"],16,WHITE,True,mono=True,anchor="ra")
                    line(d,((x+21,yy+23),(1228,yy+23)),EDGE)
                text(d,x+21,638,"BOM MATCHES 26 INSERTS",15,RED2,True,mono=True)
                text(d,x+21,665,"0 layout or DXF audit errors.",15,GRAY)
            else:
                text(d,x+21,371,"INDEPENDENT READBACK",13,MUT,True,mono=True)
                for j,(name,val) in enumerate([("Blocks placed",f"{count}/{count}"),("Layout conflicts","0"),("DXF audit errors","0"),("Readback checks",str(checks)),("Material schedule","MATCH")]):
                    yy=403+j*43
                    d.ellipse((x+22,yy+6,x+33,yy+17),fill=RED);text(d,x+43,yy,name,15,GRAY)
                    text(d,1228,yy,val,16,WHITE,True,mono=True,anchor="ra")
                    line(d,((x+21,yy+30),(1228,yy+30)),EDGE)
                text(d,x+21,638,"NATIVE CHECK PASSED" if idx==7 else "DXF VERIFIED",16,RED2,True,mono=True)
                text(d,x+21,665,"Not for construction.",15,GRAY)
            # Navigation; all labels stay legible in the README's reduced width.
            for j,item in enumerate(steps):
                sx=30+j*(1220/len(steps));ex=30+(j+1)*(1220/len(steps))-8
                box(d,(sx,730,ex,738),RED if j<=idx else EDGE,None,3)
                text(d,sx,747,item[1],12,WHITE if j==idx else GRAY,True,mono=True)
            text(d,30,781,"REAL STAGED DXF GEOMETRY  /  FICTIONAL COMPONENTS  /  NOT FOR CONSTRUCTION",12,MUT,True,mono=True,anchor="ls")
            text(d,1250,781,f"{(len(frames)+1)/total:05.1%}",12,RED2,True,mono=True,anchor="rs")
            if f==nframes[idx]-1:selected.append(im.copy())
            # Palette quantization keeps the README asset lean; preserve red and white.
            frames.append(im.quantize(colors=128,method=Image.Quantize.MEDIANCUT,dither=Image.Dither.NONE))
        # Bound cache: each phase only needs one model or its partial insert states.
        cache.clear()
    selected[-1].save(out/"panel-demo-poster.png",optimize=True)
    frames[0].save(out/"panel-demo.gif",save_all=True,append_images=frames[1:],duration=round(1000/FPS),loop=0,optimize=True,disposal=1)
    sheet=Image.new("RGB",(1280,400*math.ceil(len(selected)/2)),BG)
    for i,im in enumerate(selected):sheet.paste(im.resize((640,400),Image.Resampling.LANCZOS),(640*(i%2),400*(i//2)))
    sheet.save(root/"cinematic-contact-sheet.png")
    with Image.open(out/"panel-demo.gif") as gif:
        for i in range(gif.n_frames):gif.seek(i);gif.load()
        print(json.dumps({"frames":gif.n_frames,"size":gif.size,"bytes":(out/"panel-demo.gif").stat().st_size,"native_receipt":native_ok,"components":count,"operations":ops,"checks":checks}))
if __name__=="__main__":main()

